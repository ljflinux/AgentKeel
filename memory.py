"""记忆层（v0.7）——跨会话持久化：长期记忆 + 会话存档。

v0.6 之前 Agent 的全部状态在内存里的 messages，终端一关全部遗忘
（素材库 5.3 的原始问题）。本模块把两样东西落进 SQLite：

1. 长期记忆（M2）：remember / recall 背后的存储。
   - **检索代替回放**是设计哲学：存得全（SQLite 任意容量）+ 取得精
     （recall 按需 top-k），全量回放既撑爆预算又稀释注意力
   - 中文全文检索用 FTS5 的 trigram 分词器（unicode61 对中文无效，
     这是素材库 5.3 记录的 Hermes 踩坑）。trigram 要求 token ≥ 3 字符，
     短查询在 recall 里单独兜底
   - **author 列**是多角色协调（5.3 末节）的落地点：谁写的记谁，
     recall 结果带来源——"analyst 记的"和"sre 记的"可信度可以不同

2. 会话存档（M1/M4）：messages 逐条落库（agent 列标记 lead/subagent），
   会话摘要存 sessions 表。**存档 ≠ 回灌**：落库是为了 --resume 重放、
   调试与审计，绝不自动回进当前上下文。

分层边界：本模块是**纯存储层**——只依赖 sqlite3 标准库，不 import 任何
项目模块、不发起任何 LLM 调用（M4 的摘要编排属于入口层 main.py）。
因此所有函数都能离线单测，且被 tools / runtime / main / subagent
任意方向导入都不会成环。

DB 位置：默认项目根 data/agentkeel.db（记忆是 Agent 的长期资产，
跟着项目走而不是跟着任务工作区走）；AGENT_MEMORY_DB 环境变量可覆盖
（单测靠它把 DB 指到临时目录）。
"""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

# M3 热记忆注入的字符预算：注入式记忆必须小（每轮都重复计费、稀释注意力）；
# 检索式记忆（整张表）不怕大——这个不对称就是"检索代替回放"的代价结构
MEMORY_INJECTION_BUDGET = 2000

# 记忆库是 Agent 的私有笔记而非共享世界状态：写在项目 data/ 下
_DEFAULT_DB = Path(__file__).parent / "data" / "agentkeel.db"


def db_path() -> Path:
    """解析记忆库路径。每次现场读环境变量（不缓存）——单测改 AGENT_MEMORY_DB
    后立即生效，无需重载模块。"""
    return Path(os.getenv("AGENT_MEMORY_DB") or _DEFAULT_DB)


def _connect() -> sqlite3.Connection:
    """打开连接。行访问用 sqlite3.Row（按列名取值，可读性优先）。"""
    p = db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def _db():
    """业务函数的统一连接入口：用完保证关闭。

    细节坑（容易想当然）：sqlite3 的 `with conn` 只管事务——正常结束
    commit、异常 rollback——**不管关闭**。不显式 close 时靠 CPython
    引用计数兜底，连接何时释放就不确定了；REPL 长会话每轮多次开连接，
    Windows 上文件句柄/锁的确定性释放是卫生底线。_connect 保留公开，
    供单测直接操作 DB（如构造损坏库文件）。
    """
    conn = _connect()
    try:
        with conn:            # 内层 with：事务边界（commit / rollback）
            yield conn
    finally:
        conn.close()


def init_db() -> None:
    """建表（幂等，启动时调一次——提前暴露 DB 不可用，而不是第一次
    remember 时才炸）。三组表：长期记忆 + FTS 索引 + 会话存档。"""
    with _db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS memories (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                content    TEXT NOT NULL,
                category   TEXT NOT NULL DEFAULT 'fact',
                author     TEXT NOT NULL DEFAULT 'lead',
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );
            CREATE TABLE IF NOT EXISTS messages (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                agent      TEXT NOT NULL DEFAULT 'lead',
                role       TEXT NOT NULL,
                content    TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_messages_session
                ON messages(session_id, id);
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                summary    TEXT,
                alias      TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );
        """)
        # v0.13.2：alias 列——8 位随机 id 不可记，别名是 --resume 的可读
        # 句柄。老库原地迁移（幂等）：上面的建表语句只对全新库生效，
        # 已存在的旧表靠 PRAGMA 检查补列。UNIQUE 索引防两个会话共用
        # 一个别名（SQLite 的 UNIQUE 不去重 NULL——未命名的会话互不
        # 冲突，约束只管起了名的）。
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(sessions)")}
        if "alias" not in cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN alias TEXT")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_sessions_alias "
            "ON sessions(alias)")
        # FTS5 trigram 需要 SQLite ≥ 3.34；老环境优雅降级——跳过索引，
        # recall 自动退回 LIKE 扫描（慢但正确）
        if sqlite3.sqlite_version_info >= (3, 34, 0):
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                    content, category, author,
                    content='memories', tokenize='trigram'
                );
            """)
            # 升级回填：老 SQLite 建的库没有 FTS 表，换新运行时后补建出的
            # 是空索引——旧记忆在 FTS 路径下"失明"（查询不报错、结果为空，
            # LIKE 兜底永不触发）。两个实测踩坑记在这里：
            # 1. 判断索引空不空不能用 COUNT(*) FTS 表——external-content 模式
            #    下它量的是内容表，空索引也返回非零；可靠的是 %_docsize 影子表
            #    （每条索引一条，FTS5 文件格式的稳定组成部分）
            # 2. 修复用官方的 rebuild 命令（重读整张内容表重建索引，幂等），
            #    别手写 INSERT...SELECT 回填——同样的语句在内存库与事务边界
            #    不同的组合下行为不一致
            n_mem = conn.execute(
                "SELECT COUNT(*) AS n FROM memories").fetchone()["n"]
            try:
                n_idx = conn.execute(
                    "SELECT COUNT(*) AS n FROM memories_fts_docsize").fetchone()["n"]
            except sqlite3.OperationalError:
                n_idx = n_mem   # 影子表不可得时无法判断，保守跳过
            if n_mem > n_idx:
                conn.execute(
                    "INSERT INTO memories_fts (memories_fts) VALUES ('rebuild')")


# ────────────────────────────────────────────────────────────────────────
# M2：长期记忆——remember / recall 的存储侧
# ────────────────────────────────────────────────────────────────────────
def save_memory(content: str, category: str = "fact",
                author: str = "lead") -> str:
    """写入一条长期记忆，返回确认文案（含编号，模型可向用户复述）。

    FTS 外部内容表（content='memories'）不自动同步，手动写一份索引——
    两行 INSERT 就是"存得全"的全部成本。v0.7 不做 forget（不做清单：
    记忆审计交给 author 列 + 用户直接看 DB）。
    """
    try:
        with _db() as conn:
            cur = conn.execute(
                "INSERT INTO memories (content, category, author) VALUES (?, ?, ?)",
                (content, category, author))
            if _has_fts(conn):
                conn.execute(
                    "INSERT INTO memories_fts (rowid, content, category, author) "
                    "VALUES (?, ?, ?, ?)",
                    (cur.lastrowid, content, category, author))
        return f"已记住（#{cur.lastrowid}，类别 {category}，记录者 {author}）"
    except Exception as e:
        return f"错误：记忆写入失败（{e}）"


def recall_memories(query: str, top_k: int = 3) -> str:
    """按关键词检索长期记忆 + 已归档的会话摘要（v0.9 起双来源）。

    查询语义：query 按空白拆成多个关键词，**取 AND**（各词都出现才算命中）
    ——与搜索引擎的直觉一致。FTS 是字面子串匹配（trigram 对中文不分词），
    关键词必须用记忆原文中真实出现的字串；这是"检索代替回放"的使用前提。

    两个来源、两种检索路径（I19：结果必须带来源标签，出处不明不可采信）：
    - memories 表：FTS trigram（快），失败/缺失降级 LIKE（慢但正确）
    - sessions.summary：只走 LIKE——会话一行一条、量级小，LIKE 足够；
      不上 FTS 是刻意的：external-content 表遇 UPDATE（重新归档覆盖摘要）
      要手工同步索引，坑多收益小（v0.7 FTS 回填的坑见 init_db 注释）。
      规模诚实：会话数上千后再考虑给摘要建索引。

    四道兜底，对应几类真实故障（边界四问的产物）：
    1. 拆词后无 ≥3 字符的词：trigram 天然匹配不到 → 显式提示，不给空结果误导
    2. 每个词包进双引号做短语查询 → FTS 语法字符（NEAR/OR/引号）全部免疫
    3. FTS 索引仍报错（如老版本差异）→ OperationalError → 降级 LIKE
    4. 无 FTS 表（老 SQLite 建库时跳过）→ 直接 LIKE
    """
    q = query.strip()
    words = [w for w in q.split() if len(w) >= 3]
    if not words:
        return ("提示：每个检索关键词至少 3 个字符（trigram 分词限制），"
                "且要用记忆原文中出现的字串，多个关键词用空格分隔（取交集）。")
    try:
        with _db() as conn:
            if _has_fts(conn):
                # 短语查询：词包进双引号并转义内部引号——语法字符免疫
                phrases = " AND ".join(
                    '"' + w.replace('"', '""') + '"' for w in words)
                try:
                    rows = conn.execute(
                        "SELECT m.content, m.category, m.author, m.created_at "
                        "FROM memories_fts f JOIN memories m ON m.id = f.rowid "
                        "WHERE memories_fts MATCH ? ORDER BY rank LIMIT ?",
                        (phrases, top_k)).fetchall()
                except sqlite3.OperationalError:
                    rows = _like_search(conn, words, top_k)
            else:
                rows = _like_search(conn, words, top_k)
            # v0.9：归档摘要同查（多词 AND 同语义；NULL/空摘要跳过——
            # 没归档过或归档失败的会话没有可检索的内容）
            conds = " AND ".join("summary LIKE ? ESCAPE '\\'" for _ in words)
            params = [f"%{_escape_like(w)}%" for w in words]
            session_rows = conn.execute(
                f"SELECT session_id, alias, summary, created_at FROM sessions "
                f"WHERE summary IS NOT NULL AND summary != '' AND {conds} "
                f"ORDER BY rowid DESC LIMIT ?",
                (*params, top_k)).fetchall()
    except Exception as e:
        return f"错误：记忆检索失败（{e}）"

    if not rows and not session_rows:
        return (f"未检索到与'{q}'相关的记忆或会话摘要。"
                f"提示：关键词要用原文中的字串（检索是字面匹配，不懂同义词）。")
    lines = [f"检索到 {len(rows)} 条记忆、{len(session_rows)} 条会话摘要："]
    for r in rows:
        lines.append(f"- 【记忆】{r['content']}（{r['category']}，"
                     f"记录者 {r['author']}，{r['created_at'][:10]}）")
    for r in session_rows:
        # 摘要是几百字级的 LLM 生成文本，截到 300 字——attention 经济：
        # recall 的职责是"告诉你哪段历史相关"，全文细读交给 --resume
        summary = r["summary"]
        if len(summary) > 300:
            summary = summary[:300] + "…[已截断]"
        # v0.13.2：有别名时带出来——recall 报出的句柄要能直接喂给 --resume
        alias_tag = f" alias={r['alias']}" if r["alias"] else ""
        lines.append(f"- 【会话摘要 session={r['session_id']}{alias_tag} "
                     f"{r['created_at'][:10]}】{summary}")
    return "\n".join(lines)


def _has_fts(conn: sqlite3.Connection) -> bool:
    """FTS 索引表是否存在（老 SQLite 环境没有）。"""
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE name = 'memories_fts'").fetchone()
    return row is not None


def _escape_like(word: str) -> str:
    """LIKE 通配符转义：% / _ 是模式字符，词内容里出现会扩大匹配；
    反斜杠本身也要先翻倍（它是 ESCAPE 指定的转义符）。"""
    return word.replace(chr(92), chr(92) * 2).replace("%", r"\%").replace("_", r"\_")


def _like_search(conn: sqlite3.Connection, words: list[str], top_k: int) -> list:
    """LIKE 降级检索：慢但正确，FTS 不可用/查询报错时兜底。
    与 FTS 同语义：多词 AND；%/_ 通配符转义防词内容干扰模式。"""
    conds = " AND ".join("content LIKE ? ESCAPE '\\'" for _ in words)
    params = [f"%{_escape_like(w)}%" for w in words]
    return conn.execute(
        f"SELECT content, category, author, created_at FROM memories "
        f"WHERE {conds} ORDER BY id DESC LIMIT ?",
        (*params, top_k)).fetchall()


def injection_block(budget: int = MEMORY_INJECTION_BUDGET) -> str:
    """M3 热记忆注入：偏好类（preference）记忆渲染成 system prompt 块。

    只取 preference——fact/project 靠 recall 按需查（检索制），每轮
    常驻上下文的必须是最小集。按行累加到预算为止（不切半行），
    超预算截断并提示走 recall——注入块的"装不下"正是检索制的广告。
    """
    try:
        with _db() as conn:
            rows = conn.execute(
                "SELECT content, author, created_at FROM memories "
                "WHERE category = 'preference' ORDER BY id DESC").fetchall()
    except Exception as e:
        return f"【长期记忆加载失败：{e}】"

    if not rows:
        return ""
    header = "【长期记忆（用户偏好，启动时注入）】"
    lines, total = [], len(header)
    dropped = 0
    for r in rows:
        line = f"- {r['content']}（{r['author']}，{r['created_at'][:10]}）"
        if total + len(line) > budget:
            dropped += 1
            continue
        lines.append(line)
        total += len(line) + 1
    if not lines:
        return ""
    block = header + "\n" + "\n".join(lines)
    if dropped:
        block += f"\n…[另有 {dropped} 条未注入，超预算，可用 recall 工具检索]"
    return block


# ────────────────────────────────────────────────────────────────────────
# M1/M4：会话存档——落库与重放
# ────────────────────────────────────────────────────────────────────────
def log_message(session_id: str, agent: str, role: str, content: str) -> None:
    """追加一条会话消息。agent 列区分 lead / subagent:<名字>——
    存档是全量的（调试/审计/将来蒸馏），但重放（load_messages）只取
    lead 的：这是"存档 ≠ 回灌"在 schema 层的表达。"""
    with _db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO sessions (session_id) VALUES (?)",
            (session_id,))
        conn.execute(
            "INSERT INTO messages (session_id, agent, role, content) "
            "VALUES (?, ?, ?, ?)",
            (session_id, agent, role, content))


def load_messages(session_id: str) -> list[dict]:
    """取出某会话的 lead 侧问答（user/assistant），供 --resume 重放。

    不含 SubAgent 消息、不含中间 tool 往返（v0.7 落库范围就是 QA 骨架）
    ——意外红利：重放的消息里没有 tool_call_id，v0.3 担心的
    "tool_call_id 重映射"问题从根上不存在了。"""
    try:
        with _db() as conn:
            rows = conn.execute(
                "SELECT role, content FROM messages "
                "WHERE session_id = ? AND agent = 'lead' ORDER BY id",
                (session_id,)).fetchall()
    except Exception:
        return []
    return [{"role": r["role"], "content": r["content"]} for r in rows]


def session_exists(session_id: str) -> bool:
    """会话是否落过库。自兜异常返回 False（DB 损坏等价于"会话不存在"）：
    它站在 --resume 的启动校验链上，这里抛异常会把 init_db 好不容易
    兜住的故障重新炸进启动流程（F16）——记忆库不可用不拦主流程。"""
    try:
        with _db() as conn:
            row = conn.execute(
                "SELECT 1 FROM sessions WHERE session_id = ?",
                (session_id,)).fetchone()
            return row is not None
    except Exception:
        return False


def session_message_count(session_id: str) -> int:
    """会话消息总数（含 SubAgent 过程）。存储层的通用查询 API——归档
    判空已改用 load_messages（归档对象 = 重放对象，只看 lead 侧），
    本函数留给调试/审计用。"""
    with _db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM messages WHERE session_id = ?",
            (session_id,)).fetchone()
    return row["n"] if row else 0


def save_summary(session_id: str, summary: str) -> None:
    """写入/覆盖会话摘要（M4）。v0.7 先落库；v0.9 检索接入兑现——
    recall_memories 会 LIKE 扫描本列（来源标签【会话摘要】，I19）。"""
    with _db() as conn:
        conn.execute(
            "INSERT INTO sessions (session_id, summary) VALUES (?, ?) "
            "ON CONFLICT(session_id) DO UPDATE SET summary = excluded.summary",
            (session_id, summary))


# ────────────────────────────────────────────────────────────────────────
# 会话别名（v0.13.2）——8 位随机 id 不可记，别名是 --resume 的可读句柄
# ────────────────────────────────────────────────────────────────────────
# 别名上限：句柄要能口头转述，32 字符足够；不限上限的话一个手滑就
# 把 /rename 敲成往里贴一段日志
_ALIAS_MAX = 32


def set_alias(session_id: str, alias: str) -> str:
    """给会话起/改别名，返回确认或错误文案（给 /rename 直接打印）。

    校验三关（诚实失败：哪条不满足就明说，不静默改写用户的输入）：
    非空、长度 ≤ 32、不含空白（--resume <别名> 按单个参数解析，带
    空格的别名天然用不了）。重名拒绝并指出占用者——UNIQUE 索引是
    兜底，前置查询是为了给出可读的报错。同会话重复调用 = 改名，
    旧别名随之释放（UNIQUE 不再挡别人）。
    """
    alias = alias.strip()
    if not alias:
        return "错误：别名不能为空。"
    if len(alias) > _ALIAS_MAX:
        return f"错误：别名过长（最多 {_ALIAS_MAX} 字符）。"
    if any(ch.isspace() for ch in alias):
        return "错误：别名不能包含空白字符（--resume 按单参数解析）。"
    try:
        with _db() as conn:
            row = conn.execute(
                "SELECT session_id FROM sessions WHERE alias = ? AND session_id != ?",
                (alias, session_id)).fetchone()
            if row:
                return (f"错误：别名 '{alias}' 已被会话 {row['session_id']} 占用，"
                        f"请换一个。")
            # 会话行在首条消息落库时才创建（log_message 的 INSERT OR
            # IGNORE）——刚开还没说话就 /rename 会 UPDATE 落空，先补行
            conn.execute(
                "INSERT OR IGNORE INTO sessions (session_id) VALUES (?)",
                (session_id,))
            conn.execute(
                "UPDATE sessions SET alias = ? WHERE session_id = ?",
                (alias, session_id))
    except Exception as e:
        return f"错误：别名写入失败（{e}）"
    return (f"已把会话 {session_id} 命名为 '{alias}'——"
            f"以后 --resume {alias} 即可恢复。")


def session_alias(session_id: str) -> str | None:
    """查会话的别名（未命名返回 None）。自兜异常——投影与提示路径
    不该把 DB 故障炸回 REPL（与 session_exists 同一纪律）。"""
    try:
        with _db() as conn:
            row = conn.execute(
                "SELECT alias FROM sessions WHERE session_id = ?",
                (session_id,)).fetchone()
    except Exception:
        return None
    return row["alias"] if row else None


def resolve_session(key: str) -> str | None:
    """把用户给的会话标识解析成 session_id（--resume 的入口）。

    解析顺序刻意定死：**先精确 id、后别名**——别名是自由文本，撞上
    某个真实 id 时（比如有人把别名起成别的会话的 id）必须 id 优先，
    显式 id 永远指向它自己。都不中返回 None，调用方决定回退策略。
    """
    key = key.strip()
    if not key:
        return None
    try:
        with _db() as conn:
            row = conn.execute(
                "SELECT session_id FROM sessions WHERE session_id = ?",
                (key,)).fetchone()
            if row:
                return row["session_id"]
            row = conn.execute(
                "SELECT session_id FROM sessions WHERE alias = ?",
                (key,)).fetchone()
    except Exception:
        return None
    return row["session_id"] if row else None


def list_sessions(limit: int = 20) -> list[dict]:
    """/sessions 的存储侧：最近会话（新→旧），含别名、建档时间、
    消息数与摘要状态。消息数用相关子查询——会话表量级小（一行一个
    会话），不索引也够用；规模上来再考虑 COUNT 落列。"""
    try:
        with _db() as conn:
            rows = conn.execute(
                "SELECT s.session_id AS session_id, s.alias AS alias, "
                "       s.summary AS summary, s.created_at AS created_at, "
                "       (SELECT COUNT(*) FROM messages m "
                "        WHERE m.session_id = s.session_id) AS n_messages "
                "FROM sessions s ORDER BY s.rowid DESC LIMIT ?",
                (limit,)).fetchall()
    except Exception:
        return []
    return [dict(r) for r in rows]

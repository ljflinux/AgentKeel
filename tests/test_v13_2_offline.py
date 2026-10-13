"""v0.13.2 离线单测——会话可读性：别名 + /sessions 列表 + --resume 认别名。

对应 v0.13.2 三件事：
- sessions.alias 列：init_db 幂等迁移老库（PRAGMA 检查 + ALTER TABLE）
  + UNIQUE 索引防重名（SQLite 的 UNIQUE 不去重 NULL）
- 存储侧：set_alias（校验三关 / 重名报错指出占用者 / 改名释放旧名）、
  session_alias、resolve_session（先精确 id 后别名——别名撞 id 时
  id 必须赢）、list_sessions
- 入口侧：resolve_resume 纯函数（_parse_skill_install_arg 同款抽出
  纪律）+ /rename、/sessions 处理器

运行：python tests/test_v13_2_offline.py（全部通过打印 ALL PASS）
每条用例必须自包 _memdb（standalone 不走 conftest 的兜底夹具）——
本套件首版漏包一条，测试 fixture 直接写进了真实 data/agentkeel.db
（教训记进 conftest 注释与 ReleaseNotes）。

另有一条断言纪律来自同一次事故：set_alias 返回错误文案而不是抛异常
——**必须对返回值做断言**，否则存储层失败被用例静默吞掉（首版正是
set_alias 写失败没被察觉，后续断言在错误的前提上继续跑）。
"""
import contextlib
import io
import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main
import commands as commands_mod
import memory


@contextlib.contextmanager
def _memdb(init: bool = True):
    """AGENT_MEMORY_DB 指到临时目录（memory 每次现场读环境变量，
    改了立即生效、无需重载模块）。默认顺手 init_db()——空文件没有
    表，log_message 会 OperationalError；迁移用例传 init=False 自造
    老 schema。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v132_db_")
    saved = os.environ.get("AGENT_MEMORY_DB")
    os.environ["AGENT_MEMORY_DB"] = str(Path(d) / "test.db")
    if init:
        memory.init_db()
    try:
        yield Path(d)
    finally:
        if saved is None:
            os.environ.pop("AGENT_MEMORY_DB", None)
        else:
            os.environ["AGENT_MEMORY_DB"] = saved
        shutil.rmtree(d, ignore_errors=True)


def _new_session(sid: str, content: str = "你好") -> None:
    """造一个落过库的会话（sessions 行由 log_message 的 INSERT OR
    IGNORE 惰性创建——与真实链路一致）。"""
    memory.log_message(sid, "lead", "user", content)


def _alias_cols() -> set[str]:
    with memory._db() as conn:
        return {r["name"] for r in conn.execute("PRAGMA table_info(sessions)")}


# ── ① alias 列与迁移 ──────────────────────────────────────────────────

def test_migration_adds_alias_to_old_db():
    """v0.13.1 及之前建的老库（sessions 无 alias 列）→ init_db 原地
    补列 + 建 UNIQUE 索引，老数据原样保留、别名功能立即可用。"""
    with _memdb(init=False) as d:
        db = d / "test.db"
        conn = sqlite3.connect(db)
        conn.executescript("""
            CREATE TABLE sessions (
                session_id TEXT PRIMARY KEY,
                summary TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );
            INSERT INTO sessions (session_id) VALUES ('legacy01');
        """)
        conn.commit()
        conn.close()
        assert "alias" not in _alias_cols(), "前置：老库确实没有 alias 列"

        memory.init_db()

        assert "alias" in _alias_cols()
        with memory._db() as conn:
            names = {r["name"] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'")}
            assert "idx_sessions_alias" in names
            row = conn.execute(
                "SELECT session_id FROM sessions").fetchone()
            assert row["session_id"] == "legacy01", "迁移不得动老数据"
        r = memory.set_alias("legacy01", "老会话")
        assert "已把会话" in r, f"set_alias 返回值必须断言：{r}"
        assert memory.session_alias("legacy01") == "老会话"


def test_fresh_db_schema_and_unique_index():
    """全新库：建表语句自带 alias 列；UNIQUE 索引拦住重名（IntegrityError），
    但多个 NULL 互不冲突——未命名的会话不受约束。"""
    with _memdb():
        assert "alias" in _alias_cols()
        with memory._db() as conn:
            conn.execute(
                "INSERT INTO sessions (session_id, alias) VALUES ('s1', 'x')")
            try:
                conn.execute(
                    "INSERT INTO sessions (session_id, alias) VALUES ('s2', 'x')")
                raised = False
            except sqlite3.IntegrityError:
                raised = True
            assert raised, "重名必须被 UNIQUE 索引拦下"
        _new_session("a1")
        _new_session("a2")        # 两个 NULL 别名——若索引去重 NULL 这里就炸


# ── ② set_alias：校验 / 重名 / 改名释放 ────────────────────────────────

def test_set_alias_success_and_readback():
    with _memdb():
        _new_session("sess0001")
        r = memory.set_alias("sess0001", "weread冒烟")
        assert "已把会话 sess0001" in r and "--resume weread冒烟" in r, r
        assert memory.session_alias("sess0001") == "weread冒烟"


def test_set_alias_validation_rejects():
    with _memdb():
        _new_session("sess0001")
        for bad in ("", "   ", "a" * 33, "含 空格", "含\t制表"):
            r = memory.set_alias("sess0001", bad)
            assert r.startswith("错误："), (bad, r)
            assert memory.session_alias("sess0001") is None, bad
        # 边界内：恰好 32 字符放行（返回值断言纪律——失败不许静默）
        r = memory.set_alias("sess0001", "a" * 32)
        assert "已把会话" in r, r


def test_set_alias_duplicate_names_owner_then_freed():
    with _memdb():
        _new_session("sess0001")
        _new_session("sess0002")
        assert "已把会话" in memory.set_alias("sess0001", "dup")
        r = memory.set_alias("sess0002", "dup")
        assert "已被会话 sess0001 占用" in r, "重名报错必须指出占用者"
        assert memory.session_alias("sess0002") is None
        # 改名释放旧别名：sess0001 挪走后 sess0002 可以捡起来
        assert "已把会话" in memory.set_alias("sess0001", "dup2")
        assert "已把会话" in memory.set_alias("sess0002", "dup")


def test_set_alias_before_first_message_then_log_keeps_it():
    """/rename 在首条消息之前发生：会话行还不存在，set_alias 的
    INSERT OR IGNORE 先补行；随后的 log_message（INSERT OR IGNORE）
    不得把别名冲掉。"""
    with _memdb():
        r = memory.set_alias("fresh001", "早起鸟")
        assert "已把会话" in r, r
        _new_session("fresh001")
        assert memory.session_alias("fresh001") == "早起鸟"


# ── ③ resolve_session：id 优先于别名 ──────────────────────────────────

def test_resolve_id_wins_over_alias_collision():
    """别名是自由文本，可能撞上别人的 id——解析顺序必须 id 优先，
    显式 id 永远指向它自己（sess0002 的别名故意起成 sess0001 的 id）。"""
    with _memdb():
        _new_session("aaaa1111")
        _new_session("bbbb2222")
        assert "已把会话" in memory.set_alias("bbbb2222", "aaaa1111")
        assert memory.resolve_session("aaaa1111") == "aaaa1111", "id 必须优先"
        assert memory.resolve_session("bbbb2222") == "bbbb2222"


def test_resolve_by_alias_strip_and_miss():
    with _memdb():
        _new_session("sess0001")
        assert "已把会话" in memory.set_alias("sess0001", "weread")
        assert memory.resolve_session("weread") == "sess0001"
        assert memory.resolve_session("  weread  ") == "sess0001", "首尾空白容忍"
        assert memory.resolve_session("nope") is None
        assert memory.resolve_session("") is None
        assert memory.resolve_session("   ") is None


# ── ④ list_sessions ──────────────────────────────────────────────────

def test_list_sessions_order_fields_limit():
    with _memdb():
        _new_session("old00001")
        _new_session("mid00001")
        _new_session("new00001")
        # 存储层失败返回文案不抛异常——返回值必须断言（事故教训）
        assert "已把会话" in memory.set_alias("new00001", "最新会话")
        memory.save_summary("new00001", "摘要内容")
        rows = memory.list_sessions()
        assert [r["session_id"] for r in rows[:2]] == ["new00001", "mid00001"], \
            f"新→旧（rowid DESC），实际：{[r['session_id'] for r in rows]}"
        top = rows[0]
        assert top["alias"] == "最新会话"
        assert top["summary"] == "摘要内容"
        assert top["n_messages"] == 1
        assert top["created_at"], "建档时间必须带出来"
        assert len(memory.list_sessions(limit=1)) == 1


# ── ⑤ 入口侧：resolve_resume 纯函数 + 处理器 ──────────────────────────

def test_resolve_resume_note_texts():
    with _memdb():
        _new_session("sess0001")
        assert "已把会话" in memory.set_alias("sess0001", "projx")
        sid, note = main.resolve_resume("sess0001")
        assert (sid, note) == ("sess0001", ""), "直接命中 id 不打映射提示"
        sid, note = main.resolve_resume("projx")
        assert sid == "sess0001" and "projx" in note and "sess0001" in note, note
        sid, note = main.resolve_resume("ghost")
        assert sid is None and "未找到" in note and "/sessions" in note, note


def test_rename_handler_flow():
    with _memdb():
        sid = "sess0001"
        _new_session(sid)
        saved = commands_mod._current_session
        commands_mod._current_session = sid
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                commands_mod.COMMANDS["/rename"][1](None, None, [], "")
            out = buf.getvalue()
            assert "未命名" in out and "/rename <别名>" in out, out

            buf = io.StringIO()
            with redirect_stdout(buf):
                commands_mod.COMMANDS["/rename"][1](None, None, [], "我的项目")
            out = buf.getvalue()
            assert "[rename] 已把会话" in out and "--resume 我的项目" in out, out
            assert memory.session_alias(sid) == "我的项目"

            buf = io.StringIO()
            with redirect_stdout(buf):
                commands_mod.COMMANDS["/rename"][1](None, None, [], "")
            assert "'我的项目'" in buf.getvalue(), buf.getvalue()
        finally:
            commands_mod._current_session = saved


def test_sessions_handler_lists_marks_and_validates():
    with _memdb():
        _new_session("old00001")
        _new_session("new00001", "第二轮")
        assert "已把会话" in memory.set_alias("new00001", "书单查询")
        saved = commands_mod._current_session
        commands_mod._current_session = "new00001"
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                commands_mod.COMMANDS["/sessions"][1](None, None, [], "")
            out = buf.getvalue()
            assert "old00001" in out and "new00001" in out
            assert "（未命名）" in out and "书单查询" in out
            assert "未归档" in out
            assert "--resume" in out, "恢复句柄提示必须在"
            cur_line = next(l for l in out.splitlines() if "new00001" in l)
            assert cur_line.lstrip().startswith("*"), "当前会话标 *"
        finally:
            commands_mod._current_session = saved

        buf = io.StringIO()
        with redirect_stdout(buf):
            commands_mod.COMMANDS["/sessions"][1](None, None, [], "abc")
        assert "参数应是条数" in buf.getvalue()


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    for fn in fns:
        try:
            fn()
        except Exception:
            print(f"  FAIL {fn.__name__}")
            raise
        print(f"  PASS {fn.__name__}")
    print(f"ALL PASS ({len(fns)} tests)")

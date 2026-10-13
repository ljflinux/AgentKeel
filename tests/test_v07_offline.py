"""v0.7 离线单测——不依赖真实 LLM，验证记忆系统与上下文预算收口。

对应素材库 5.3（记忆 M1-M4 + 多角色记忆协调）与 5.2（L1 源头截断收口）：
- M2：remember/recall 闭环、author 来源、短查询/FTS 语法双兜底
- M1：会话落库与重放（lead 骨架、agent 列过滤）
- M3：热记忆注入的预算与投影差异（SubAgent 不注入）
- M4：退出归档的失败容忍（归档挂了不影响退出）
- L1：execute_tool 收口处全局兜底截断

运行：python tests/test_v07_offline.py（全部通过打印 ALL PASS）
记忆库走 AGENT_MEMORY_DB 指到的临时目录，不碰真实 data/。
"""
import json
import os
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import commands as commands_mod

import main as entry            # 归档编排函数住在这里（archive_session）
import memory
import runtime
import tools
from provider import ProviderConfig
from tools import clamp_result, execute_tool

CFG = ProviderConfig(provider="test", api_key="x", base_url="y",
                     model="fake", context_window=10000)


def _fresh_db():
    """把记忆库指到新建的临时目录——每个测试独立，互不污染、不碰真实库。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v07_")
    os.environ["AGENT_MEMORY_DB"] = os.path.join(d, "mem.db")
    memory.init_db()


def _response_of(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _final(content: str):
    return _response_of(SimpleNamespace(tool_calls=None, content=content))


def _fake_client(script):
    """假客户端：按剧本顺序响应；剧本耗尽再被调用即断言失败。"""
    def create(**kwargs):
        return script.pop(0)
    return SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create)))


def _boom_client(err):
    """每次调用都抛给定异常的假客户端——注入故障用。"""
    def create(**kwargs):
        raise err
    return SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create)))


# ── L1：源头截断 ──────────────────────────────────────────────────────────

def test_clamp_result_unified():
    """clamp_result 是全项目唯一截断实现：短的原样；长的截断并标注原长。"""
    assert clamp_result("short", 10) == "short"
    long = "x" * 500
    out = clamp_result(long, 100)
    assert out.startswith("x" * 100)
    assert "500" in out and "已截断" in out, out


def test_execute_tool_global_clamp():
    """L1 收口兜底：任何工具的超长结果在 execute_tool 出口被压到全局预算内。

    用临时注册的假工具验证（注册-恢复三张表——顺带重演 register 的
    原子性动作）；工具自己没做任何截断，兜底必须发生在收口处。
    """
    saved = (list(tools.TOOL_SCHEMA), dict(tools.TOOL_FUNCTIONS),
             dict(tools.TOOL_PERMISSION))
    tools.TOOL_FUNCTIONS["explode"] = lambda: "y" * 9000
    tools.TOOL_PERMISSION["explode"] = "read"
    try:
        result = execute_tool("explode", {})
        assert "已截断" in result, "收口处应兜底截断"
        assert len(result) < tools.MAX_TOOL_RESULT_CHARS + 100, len(result)
    finally:
        tools.TOOL_SCHEMA[:] = saved[0]
        tools.TOOL_FUNCTIONS.clear()
        tools.TOOL_FUNCTIONS.update(saved[1])
        tools.TOOL_PERMISSION.clear()
        tools.TOOL_PERMISSION.update(saved[2])


# ── M2：长期记忆工具 ──────────────────────────────────────────────────────

def test_remember_recall_roundtrip():
    """remember → recall 闭环（走工具层：顺带验证 read 级直通与文案形状）。

    query 用记忆原文中的字串、空格分词取交集——FTS trigram 是字面匹配，
    这是"检索代替回放"哲学的使用前提（schema 描述里已告知模型）。"""
    _fresh_db()
    saved_note = execute_tool("remember", {
        "content": "用户的服务器是 Ubuntu 24.04", "category": "fact"})
    assert "已记住" in saved_note, saved_note
    out = execute_tool("recall", {"query": "服务器 Ubuntu"})
    assert "Ubuntu 24.04" in out, out
    assert "fact" in out, out   # 类别随条目展示
    # 交集语义：含记忆里不存在的词 → 不命中（字面匹配，宁缺勿滥）
    out = execute_tool("recall", {"query": "服务器 Windows"})
    assert "未检索到" in out, out


def test_recall_short_query_and_syntax_safety():
    """三道兜底：短词提示；FTS 语法字符（短语包装）不崩；无 FTS 表走 LIKE。"""
    _fresh_db()
    execute_tool("remember", {"content": "项目部署在内网 k8s 集群"})
    # trigram 每词最少 3 字符——拆词后全短必须显式提示
    out = execute_tool("recall", {"query": "集群"})
    assert "至少 3 个字符" in out, out
    # FTS 保留字/引号：短语包装后应正常解析、不抛异常
    out = execute_tool("recall", {"query": '内网 "k8s" NEAR 集群'})
    assert "k8s" in out, out
    # 老 SQLite 没有 FTS 表：删掉索引表强制走 LIKE 降级，仍能命中
    with memory._connect() as conn:
        conn.execute("DROP TABLE memories_fts")
    out = execute_tool("recall", {"query": "k8s"})
    assert "k8s 集群" in out, out


def test_remember_author_tracks_delegate():
    """author 记录者跟踪：SubAgent 干活期间（_CURRENT_AUTHOR 挂 soul 名）
    remember 的记录者是 subagent:<名字>，还原后回到 lead。"""
    _fresh_db()
    prev = tools._CURRENT_AUTHOR
    try:
        tools._CURRENT_AUTHOR = "subagent:sre"
        execute_tool("remember", {"content": "目标机器时区是 UTC+8"})
        tools._CURRENT_AUTHOR = "lead"
        execute_tool("remember", {"content": "用户偏好简体中文回复",
                                  "category": "preference"})
    finally:
        tools._CURRENT_AUTHOR = prev
    out = execute_tool("recall", {"query": "机器时区"})
    assert "subagent:sre" in out, out
    out = execute_tool("recall", {"query": "简体中文回复"})
    assert "lead" in out, out


# ── M3：热记忆注入 ────────────────────────────────────────────────────────

def test_injection_block_budget_and_filter():
    """注入块只取 preference；按行累加到预算为止，超预算行丢弃并提示。"""
    _fresh_db()
    memory.save_memory("这条是 fact 不该被注入", category="fact")
    memory.save_memory("偏好一：回复要用简体中文", category="preference")
    memory.save_memory("偏好二：" + "细节" * 400, category="preference")  # ~830 字
    block = memory.injection_block(budget=500)
    assert "偏好一" in block
    assert "不该被注入" not in block          # fact 不进注入块
    assert "偏好二" not in block               # 超预算的整行丢弃（不切半行）
    assert "未注入" in block                   # 丢弃有提示，指引走 recall
    assert len(block) <= 500 + 200             # 预算硬限（提示行放宽计数）


def test_memory_injection_projection():
    """投影差异：Lead 的 system prompt 含记忆块；include_memory=False 不含。"""
    _fresh_db()
    # v0.10 快照：换库后必须强制重采——否则这里读到的是此前测试（可能
    # 指向真实/别的临时库）缓存进 system prompt 的旧记忆前缀
    runtime.reset_prompt_cache()
    memory.save_memory("用户偏好深色主题", category="preference")
    lead_prompt = runtime.build_system_prompt()
    assert "长期记忆" in lead_prompt and "深色主题" in lead_prompt
    sub_prompt = runtime.build_system_prompt(
        "你是专家", include_memory=False)
    assert "长期记忆" not in sub_prompt
    assert "工作目录" in sub_prompt            # 环境块其余部分仍在


# ── M1/M4：会话存档与归档 ────────────────────────────────────────────────

def test_session_archive_roundtrip():
    """落库全量（含 SubAgent，agent 列标记）、重放只取 lead 侧问答骨架。"""
    _fresh_db()
    sid = "sess001"
    memory.log_message(sid, "lead", "user", "帮我查服务器系统")
    memory.log_message(sid, "lead", "assistant", "是 Ubuntu 24.04")
    # SubAgent 过程落库（存档 ≠ 回灌：load_messages 不返回它们）
    memory.log_message(sid, "subagent:analyst", "user", "调研任务")
    memory.log_message(sid, "subagent:analyst", "assistant", "调研结论")
    assert memory.session_message_count(sid) == 4
    assert memory.session_exists(sid)
    history = memory.load_messages(sid)
    assert [m["role"] for m in history] == ["user", "assistant"]
    assert history[0]["content"] == "帮我查服务器系统"
    assert all("调研" not in m["content"] for m in history)


def test_archive_session_happy_path():
    """M4：有内容的会话归档——LLM 摘要一次、存进 sessions.summary。"""
    _fresh_db()
    sid = "sess002"
    memory.log_message(sid, "lead", "user", "查服务器系统")
    memory.log_message(sid, "lead", "assistant", "Ubuntu 24.04")
    script = [_final("用户查询了服务器系统，确认为 Ubuntu 24.04。")]
    commands_mod.archive_session(_fake_client(script), CFG, sid)
    assert script == [], "应恰好调用一次摘要 LLM"
    with memory._connect() as conn:
        row = conn.execute("SELECT summary FROM sessions WHERE session_id = ?",
                           (sid,)).fetchone()
    assert row and "Ubuntu" in row["summary"], row


def test_archive_empty_and_failure_tolerant():
    """M4 的两条纪律：空会话不值得一次 LLM 调用；归档失败绝不影响退出。"""
    _fresh_db()
    sid_empty = "sessE"
    memory.log_message(sid_empty, "lead", "user", "hi")
    memory.log_message(sid_empty, "lead", "assistant", "hello")
    # 空会话：load_messages 走 lead 过滤为空才跳过——直接构造无 lead 消息的会话
    _fresh_db()
    script = []   # 若被调用即失败
    commands_mod.archive_session(_fake_client(script), CFG, "no-such-session")
    assert script == [], "空会话不应触发摘要 LLM"
    # LLM 断连：archive_session 吞掉异常（打印警告），调用方安全继续
    from provider import LLMUnavailableError
    memory.log_message("sessF", "lead", "user", "q")
    memory.log_message("sessF", "lead", "assistant", "a")
    commands_mod.archive_session(
        _boom_client(LLMUnavailableError("网络断了")), CFG, "sessF")


def test_broken_db_degrades_gracefully():
    """F16 回归：DB 文件损坏时，--resume 启动校验链上的 session_exists
    必须返回 False（等价"会话不存在"）而不是抛异常炸崩 REPL 启动；
    load_messages 同样降级为空列表——记忆库不可用不拦主流程（F13 纪律
    要在整条调用链上成立，不能在下一个调用点失守）。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v07_broken_")
    db_file = os.path.join(d, "mem.db")
    os.environ["AGENT_MEMORY_DB"] = db_file
    with open(db_file, "wb") as f:
        f.write(b"this is definitely not a sqlite database")
    assert memory.session_exists("whatever") is False
    assert memory.load_messages("whatever") == []


# ── 审计轮补强：独立复审指出的覆盖缺口 ──────────────────────────────────

def test_delegate_end_to_end_logging_and_author():
    """delegate 真实路径端到端：SubAgent 消息带 agent 标签落库、remember
    的 author 经挂载机制成为 subagent:<名字>（I13 的真实路径，而非此前
    手改全局变量的短路版）、结束后还原、结论原样回传。
    用 sre（白名单含 remember）——analyst 只有 recall 记不了。"""
    import subagent

    _fresh_db()

    def _tool_call_resp(call_id, name, args):
        tc = SimpleNamespace(id=call_id,
                             function=SimpleNamespace(
                                 name=name, arguments=json.dumps(args)))
        return _response_of(SimpleNamespace(tool_calls=[tc], content=None))

    script = [_tool_call_resp("c1", "remember",
                              {"content": "目标机器时区是 Asia/Shanghai"}),
              _final("调研完成")]
    subagent.set_context(_fake_client(script), CFG, 3, session_id="sessD")
    prev = tools._CURRENT_AUTHOR
    try:
        out = subagent.delegate("sre", "调研机器时区")
    finally:
        subagent.set_context(None, CFG, 3, session_id=None)
        tools._CURRENT_AUTHOR = prev
    assert out == "调研完成", out
    assert tools._CURRENT_AUTHOR == prev, "author 应在 delegate 结束后还原"
    # author 挂载真实生效：SubAgent 期间 remember 落库的记录者带 soul 名
    out = execute_tool("recall", {"query": "Shanghai"})
    assert "subagent:sre" in out, out
    # SubAgent 过程带 agent 标签落库（存档 ≠ 回灌：不出现在 lead 重放中）
    with memory._connect() as conn:
        rows = conn.execute(
            "SELECT agent, role FROM messages WHERE session_id = 'sessD' "
            "ORDER BY id").fetchall()
    assert [(r["agent"], r["role"]) for r in rows] == [
        ("subagent:sre", "user"), ("subagent:sre", "assistant")], rows
    assert memory.load_messages("sessD") == []


def test_fts_path_no_silent_degrade():
    """FTS 护栏：把 LIKE 降级桩成必炸——健康库上的检索仍要命中。
    若未来 FTS 查询写坏（OperationalError 静默降级 LIKE），所有断言
    照样绿、回归无从察觉；这道护栏让降级路径在测试里大声失败。"""
    _fresh_db()
    execute_tool("remember", {"content": "项目部署在内网 k8s 集群"})
    orig = memory._like_search

    def _boom(*a, **k):
        raise RuntimeError("LIKE 不该被触发（FTS 路径应正常工作）")

    memory._like_search = _boom
    try:
        out = execute_tool("recall", {"query": "内网 k8s"})
    finally:
        memory._like_search = orig
    assert "k8s 集群" in out, out


def test_fts_backfill_after_upgrade():
    """升级回填：老 SQLite 建的库（无 FTS 表、已有记忆）跨版本升级后，
    init_db 必须回填索引——否则旧记忆在 FTS 路径下永久失明且无警告
    （查询不报错、结果为空，LIKE 兜底永不触发）。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v07_upgrade_")
    os.environ["AGENT_MEMORY_DB"] = os.path.join(d, "mem.db")
    # 手工构造"老版本"库：只有 memories 表、没有 FTS 索引
    with memory._connect() as conn:
        conn.execute("""CREATE TABLE memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content    TEXT NOT NULL,
            category   TEXT NOT NULL DEFAULT 'fact',
            author     TEXT NOT NULL DEFAULT 'lead',
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')))""")
        conn.execute("INSERT INTO memories (content, category) "
                     "VALUES ('用户的服务器是 Ubuntu 24.04', 'fact')")
    memory.init_db()   # 升级后首次打开：建出 FTS 并回填
    out = execute_tool("recall", {"query": "服务器 Ubuntu"})
    assert "Ubuntu 24.04" in out, out


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  PASS  {name}")
            except AssertionError as e:
                failed += 1
                print(f"  FAIL  {name}: {e}")
    print("ALL PASS" if not failed else f"{failed} FAILED")
    sys.exit(1 if failed else 0)

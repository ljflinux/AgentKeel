"""v0.9 离线单测——Extensions 机制 / 多层 SubAgent / 归档摘要接入 recall / LLM_TIMEOUT。

对应 SPEC：
- AC16（零扩展零开销）、AC17（guard 拦截 bash）、AC18（三层派生链 + author 链）、
  AC19（recall 命中会话摘要带来源标签）
- I16（内核存活：setup/callback 异常不崩内核）、I17（register_tool 三表原子）、
  I18（block 必须有反馈：两条路径各自收到 reason）、I19（recall 结果带来源标签）

运行：python tests/test_v09_offline.py（全部通过打印 ALL PASS）
约定：钩子注册表是模块级全局——每个钩子类用例开头 extensions._reset()，
不依赖 pytest fixture（本套件保持 pytest / 裸脚本双可跑）。
"""
import io
import os
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import extensions
from extensions import ExtensionAPI, ExtensionBlock
import memory
from provider import ProviderConfig, create_client, load_provider_config
from react import run_react
import subagent
from soul import Soul, max_subagent_depth
import tools

CFG = ProviderConfig(provider="test", api_key="x", base_url="y",
                     model="fake", context_window=10000)


def _fresh_db():
    """记忆库指到新建临时目录——每个测试独立，不碰真实 data/。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v09_")
    os.environ["AGENT_MEMORY_DB"] = os.path.join(d, "mem.db")
    memory.init_db()


def _response_of(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _final(content: str):
    return _response_of(SimpleNamespace(tool_calls=None, content=content))


def _tool_call_msg(name: str, arguments: str):
    call = SimpleNamespace(id="call_1",
                           function=SimpleNamespace(name=name,
                                                    arguments=arguments))
    return _response_of(SimpleNamespace(tool_calls=[call], content=None))


def _fake_client(script, calls: list | None = None):
    """假客户端：按剧本顺序响应；calls 传入时记录每次调用的 kwargs
    ——供断言"模型实际看到了什么"（I18 的 tool 结果回填路径）。"""
    def create(**kwargs):
        if calls is not None:
            calls.append(kwargs)
        return script.pop(0)
    return SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create)))


def _save_tables():
    # _TOOL_ORIGIN 也进快照（审计轮）：它同属注册会改写的全局表，
    # 漏掉就会把扩展工具的出身标记泄漏进后续用例/套件
    return (list(tools.TOOL_SCHEMA), dict(tools.TOOL_FUNCTIONS),
            dict(tools.TOOL_PERMISSION), dict(tools._TOOL_ORIGIN))


def _restore_tables(saved):
    tools.TOOL_SCHEMA[:] = saved[0]
    tools.TOOL_FUNCTIONS.clear()
    tools.TOOL_FUNCTIONS.update(saved[1])
    tools.TOOL_PERMISSION.clear()
    tools.TOOL_PERMISSION.update(saved[2])
    tools._TOOL_ORIGIN.clear()
    tools._TOOL_ORIGIN.update(saved[3])


# ── 形态 A：能力注册（I17）──────────────────────────────────────────────

def test_register_tool_atomic_and_idempotent():
    """register_tool 三表原子注册（I17）；重名幂等跳过；可查可调。"""
    saved = _save_tables()
    extensions._reset()
    try:
        api = ExtensionAPI("t1")
        schema = {"type": "function", "function": {
            "name": "fake_tool",
            "description": "测试工具",
            "parameters": {"type": "object", "properties": {}}}}

        def fake_tool():
            return "ok"

        api.register_tool(schema, fake_tool, permission="read")
        api.register_tool(schema, fake_tool)   # 第二次：幂等，不重复
        names = [t["function"]["name"] for t in tools.TOOL_SCHEMA]
        assert names.count("fake_tool") == 1
        assert tools.TOOL_FUNCTIONS["fake_tool"] is fake_tool
        assert tools.TOOL_PERMISSION["fake_tool"] == "read"
    finally:
        _restore_tables(saved)
        extensions._reset()


def test_register_tool_default_permission_strict():
    """缺省 permission = "execute"（默认最严）——v0.5"未登记按最严"的老
    原则前移到注册时刻。"""
    saved = _save_tables()
    extensions._reset()
    try:
        api = ExtensionAPI("t2")
        api.register_tool(
            {"type": "function", "function": {
                "name": "risky_tool", "description": "d",
                "parameters": {"type": "object", "properties": {}}}},
            lambda: "x")
        assert tools.TOOL_PERMISSION["risky_tool"] == "execute"
    finally:
        _restore_tables(saved)
        extensions._reset()


def test_register_command_binding():
    """register_command 挂进传入的命令表；未挂载时告警并忽略（不炸）。"""
    commands = {}
    api = ExtensionAPI("t3", commands)
    api.register_command("/ping", "测试命令", lambda c, g, h: None)
    assert "/ping" in commands and commands["/ping"][0] == "测试命令"
    # 未绑定命令表的 API：告警忽略，不抛异常
    orphan = ExtensionAPI("t4")
    orphan.register_command("/x", "d", lambda c, g, h: None)   # 不应炸


# ── 形态 B：钩子语义（notify / transform / block + I16）─────────────────

def test_transform_chain_in_registration_order():
    """transform 语义：多扩展按注册顺序链式改写，前一个输出是后一个输入。"""
    extensions._reset()
    seen = []
    ExtensionAPI("first").on("after_tool_result",
                             lambda result, name: (seen.append("first"),
                                                   result + "-1")[1])
    ExtensionAPI("second").on("after_tool_result",
                              lambda result, name: (seen.append("second"),
                                                    result + "-2")[1])
    out = extensions.transform("after_tool_result", "base", "bash")
    assert out == "base-1-2", out
    assert seen == ["first", "second"]      # 顺序 = 注册顺序
    extensions._reset()


def test_block_short_circuits_chain():
    """block 语义：ExtensionBlock 短路整个链，后续回调不再执行。"""
    extensions._reset()
    reached = []

    def blocker(result, name):
        raise ExtensionBlock("禁止返回该结果")

    def never(result, name):
        reached.append("never")
        return result

    ExtensionAPI("a").on("after_tool_result", blocker)
    ExtensionAPI("b").on("after_tool_result", never)
    try:
        extensions.transform("after_tool_result", "x", "bash")
        raise AssertionError("应抛出 ExtensionBlock")
    except ExtensionBlock as e:
        assert e.reason == "禁止返回该结果"
    assert reached == [], "block 后续回调不应执行"
    extensions._reset()


def test_callback_exception_degrades_to_notify():
    """I16：回调抛普通异常 → 告警降级 notify，链上其余回调照常执行，
    原值不丢失。"""
    extensions._reset()

    def boom(value, name):
        raise RuntimeError("扩展坏了")

    ExtensionAPI("bad").on("before_llm_request", boom)
    ExtensionAPI("good").on("before_llm_request",
                            lambda m, n: m if False else None)
    messages = [{"role": "user", "content": "hi"}]
    out = extensions.transform("before_llm_request", messages)
    assert out is messages, "回调崩溃后应返回原值"
    extensions._reset()


def test_unknown_event_rejected_at_setup():
    """on() 注册未知事件名立即报错——fail-fast 在 setup 阶段，
    而不是上线后每次事件都静默不触发。"""
    extensions._reset()
    try:
        ExtensionAPI("t").on("befor_llm_request", lambda m: None)   # 拼错
        raise AssertionError("应拒绝未知事件名")
    except ValueError as e:
        assert "before_llm_request" in str(e)   # 报错列出合法事件
    extensions._reset()


def test_discover_missing_and_empty_dir():
    """AC16：目录不存在 / 为空 → 空清单（零扩展零开销）。"""
    assert extensions.discover(Path(tempfile.mkdtemp()) / "no-such") == []
    assert extensions.discover(Path(tempfile.mkdtemp())) == []


def test_load_all_setup_exception_skips_extension():
    """I16：setup 抛异常的扩展被跳过并告警，坏扩展不拦启动、
    好扩展照常加载；钩子按文件名顺序注册。"""
    extensions._reset()
    d = Path(tempfile.mkdtemp(prefix="agentkeel_v09_ext_"))
    (d / "a_bad.py").write_text(
        "def setup(api):\n"
        "    raise RuntimeError('我启动就崩')\n", encoding="utf-8")
    (d / "b_good.py").write_text(
        "def setup(api):\n"
        "    api.on('session_start', lambda: None)\n", encoding="utf-8")
    try:
        loaded = extensions.load_all(commands={}, directory=d)
        assert loaded == ["b_good"], loaded          # 坏的跳过，好的在
        assert "session_start" in extensions._hooks  # 好扩展钩子已注册
    finally:
        extensions._reset()


def test_load_all_real_dir_loads_guard():
    """随库发布的 guard 扩展可被真实发现加载；register_command 走
    传入的命令表。"""
    extensions._reset()
    commands = {}
    try:
        loaded = extensions.load_all(commands)
        assert "guard" in loaded, loaded
        assert "tool_call" in extensions._hooks
        # guard 直接行为（AC17 的单元面）：危险命令 block，安全命令放行
        #（v0.10 起清单收编进内核 tools.check_dangerous，口径从子串匹配
        # 精确化——"rm -rf /tmp/x" 是合法清理命令不再误伤，拦截用例改用
        # 真正的根目录目标；扩展 reason 带命令原文，断言不受影响）
        try:
            extensions.transform("tool_call",
                                 {"command": "rm -rf /"}, "bash")
            raise AssertionError("危险命令应被拦截")
        except ExtensionBlock as e:
            assert "rm -rf /" in e.reason
        out = extensions.transform("tool_call",
                                   {"command": "echo hi"}, "bash")
        assert out == {"command": "echo hi"}   # notify：参数原样
        out = extensions.transform("tool_call", {"path": "."}, "list_dir")
        assert out == {"path": "."}            # 非 bash 工具不表态
    finally:
        extensions._reset()


# ── I18：block 的两条路径都要有反馈 ──────────────────────────────────────

def test_before_llm_request_block_returns_answer():
    """I18 路径二：before_llm_request 拦截 → reason 作为本轮回答返回；
    LLM 一次都不该被调（短路在调用前）。"""
    extensions._reset()
    ExtensionAPI("gate").on(
        "before_llm_request",
        lambda messages: (_ for _ in ()).throw(ExtensionBlock("预算耗尽")))
    script = [_final("不应到达")]
    client = _fake_client(script)
    try:
        answer = run_react("hi", client, CFG, 5)
    finally:
        extensions._reset()
    assert answer == "[扩展拦截] 预算耗尽", answer
    assert len(script) == 1, "拦截后不应再调 LLM"


def test_tool_call_block_feeds_model():
    """I18 路径一 + AC17 端到端：Lead 调 bash 危险命令 → guard 拦截 →
    reason 作为 tool 结果回填给模型（I1 配对不破）→ 模型给出最终回答。"""
    extensions._reset()
    commands = {}
    extensions.load_all(commands)            # 加载真实 guard
    calls = []
    script = [
        _tool_call_msg("bash", '{"command": "format c:"}'),
        _final("收到拦截提示，已放弃该命令"),
    ]
    client = _fake_client(script, calls)
    try:
        answer = run_react("清理磁盘", client, CFG, 5)
    finally:
        extensions._reset()
    assert answer == "收到拦截提示，已放弃该命令", answer
    assert len(calls) == 2
    # 第二次调用（模型看到的 messages）里，tool 结果是拦截文案——
    # 不是异常、不是静默（F8 / I18 的回填路径）
    tool_msgs = [m for m in calls[1]["messages"]
                 if isinstance(m, dict) and m.get("role") == "tool"]
    assert tool_msgs and "[扩展拦截]" in tool_msgs[-1]["content"], tool_msgs
    assert "format" in tool_msgs[-1]["content"]


# ── ② 多层 SubAgent（AC18 / I12 / I13 链式 author）──────────────────────

def test_max_depth_parsing():
    """MAX_SUBAGENT_DEPTH 解析：缺省 2 / 合法值生效 / 非数字回退默认 /
    小于 1 钳到 1。"""
    saved = os.environ.get("MAX_SUBAGENT_DEPTH")
    try:
        os.environ.pop("MAX_SUBAGENT_DEPTH", None)
        assert max_subagent_depth() == 2
        os.environ["MAX_SUBAGENT_DEPTH"] = "3"
        assert max_subagent_depth() == 3
        os.environ["MAX_SUBAGENT_DEPTH"] = "abc"
        assert max_subagent_depth() == 2      # 回退 + 告警（不静默）
        os.environ["MAX_SUBAGENT_DEPTH"] = "0"
        assert max_subagent_depth() == 1      # 最小钳到 1
        os.environ["MAX_SUBAGENT_DEPTH"] = "-5"
        assert max_subagent_depth() == 1
    finally:
        if saved is None:
            os.environ.pop("MAX_SUBAGENT_DEPTH", None)
        else:
            os.environ["MAX_SUBAGENT_DEPTH"] = saved


def test_nested_delegation_chain_and_author():
    """AC18 三层链路：Lead → pm → analyst 全链跑通；
    author 链式命名（subagent:pm / subagent:pm>analyst）落进存档；
    全程一个假客户端剧本按序消费（Shared Runtime）。"""
    _fresh_db()
    extensions._reset()
    saved_tables = _save_tables()   # 快照先于注册（注册本身也是要还原的变更）
    subagent.register()
    saved_ctx = (subagent._client, subagent._cfg, subagent._max_iterations)
    script = [
        _tool_call_msg("delegate", '{"soul": "pm", "task": "协调调研X"}'),
        # pm（深度 1，MAX=2 下有 delegate）→ 派 analyst
        _tool_call_msg("delegate", '{"soul": "analyst", "task": "调研X"}'),
        _final("analyst 结论：X 为真"),       # analyst（深度 2，无 delegate）
        _final("pm 汇总：X 为真"),            # pm
        _final("Lead 最终：X 为真"),          # Lead
    ]
    sid = "sess09ab"
    subagent.set_context(_fake_client(script), CFG, 5, session_id=sid)
    try:
        answer = run_react("帮我调研X", subagent._client, CFG, 5)
    finally:
        subagent.set_context(*saved_ctx)
        _restore_tables(saved_tables)
        extensions._reset()
    assert answer == "Lead 最终：X 为真", answer
    # author 链式命名落库（I13 的 v0.9 延伸）。注意表里只有 SubAgent 侧：
    # v0.7 的落库分工是"SubAgent 过程由 delegate 落库、lead QA 由 main
    # 入口落库"——本用例直接调 run_react（不经 main），没有 lead 行
    # 恰恰证明内核不自记、归档点在入口（存档 ≠ 回灌的分工面）
    with memory._db() as conn:
        agents = {r["agent"] for r in conn.execute(
            "SELECT DISTINCT agent FROM messages WHERE session_id = ?",
            (sid,)).fetchall()}
    assert agents == {"subagent:pm", "subagent:pm>analyst"}, agents


def test_depth_context_restored_after_nested():
    """嵌套派生结束后，深度/派生链/记录者三个模块级状态精确还原——
    多层派生不污染后续轮次（finally 恢复的正确性）。"""
    _fresh_db()
    extensions._reset()
    saved_tables = _save_tables()   # 快照先于注册（注册本身也是要还原的变更）
    subagent.register()
    saved_ctx = (subagent._client, subagent._cfg, subagent._max_iterations)
    script = [
        _tool_call_msg("delegate", '{"soul": "pm", "task": "协调"}'),
        _tool_call_msg("delegate", '{"soul": "analyst", "task": "调研"}'),
        _final("analyst 完成"),
        _final("pm 完成"),
        _final("Lead 完成"),
    ]
    subagent.set_context(_fake_client(script), CFG, 5, session_id="sess09cd")
    try:
        run_react("开始", subagent._client, CFG, 5)
    finally:
        subagent.set_context(*saved_ctx)
        _restore_tables(saved_tables)
        extensions._reset()
    assert subagent._current_depth == 0
    assert subagent._current_chain == []
    assert tools._CURRENT_AUTHOR == "lead"


def test_delegate_reports_incomplete_at_budget_cap():
    """v0.17 patch（stocks 冒烟实测）：SubAgent 撞迭代上限时，delegate 的
    控制台文案必须说"未完成"，不得谎报"完成…结论已回传"——失败占位文案
    本来就如实回传 Lead（I4），撒谎的只是屏幕投影，骗的是人不是模型。
    cap 错位制造触顶：子代理 cap=1 第一轮耗尽，Lead cap=2 还能消化回传。"""
    _fresh_db()
    extensions._reset()
    saved_tables = _save_tables()   # 快照先于注册（注册本身也是要还原的变更）
    subagent.register()
    saved_ctx = (subagent._client, subagent._cfg, subagent._max_iterations)
    script = [
        _tool_call_msg("delegate", '{"soul": "analyst", "task": "调研X"}'),
        # 子代理（cap=1）第 1 轮产出工具调用即耗尽 → 兜底出口
        _tool_call_msg("list_dir", '{"path": "."}'),
        _final("Lead 收到失败状态"),
    ]
    subagent.set_context(_fake_client(script), CFG, 1)
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            answer = run_react("帮我调研X", subagent._client, CFG, 2)
    finally:
        subagent.set_context(*saved_ctx)
        _restore_tables(saved_tables)
        extensions._reset()
    assert answer == "Lead 收到失败状态", answer
    out = buf.getvalue()
    assert "未完成" in out and "迭代上限" in out, out
    assert "结论已回传" not in out, "触顶时谎报完成"


def test_pm_soul_whitelist():
    """随库发布的 pm 角色：白名单含 delegate + 记忆读写，深度 1 下
    delegate 保留（MAX=2）、深度 2 下被裁（I12）。

    delegate 必须自己注册并还原（v0.13 教训）：tools_for_soul 会把
    不在 TOOL_SCHEMA 里的白名单项裁掉——本用例不能依赖前面用例泄漏
    的注册残留，那是在测运气不是测行为。"""
    from soul import load_soul, tools_for_soul
    saved_tables = (list(tools.TOOL_SCHEMA), dict(tools.TOOL_FUNCTIONS),
                    dict(tools.TOOL_PERMISSION), dict(tools._TOOL_ORIGIN))
    try:
        subagent.register()
        pm = load_soul("pm")
        assert "delegate" in pm.allowed_tools
        _, f1 = tools_for_soul(pm, depth=1)
        _, f2 = tools_for_soul(pm, depth=2)
        assert "delegate" in f1 and "delegate" not in f2
    finally:
        tools.TOOL_SCHEMA[:] = saved_tables[0]
        tools.TOOL_FUNCTIONS.clear()
        tools.TOOL_FUNCTIONS.update(saved_tables[1])
        tools.TOOL_PERMISSION.clear()
        tools.TOOL_PERMISSION.update(saved_tables[2])
        tools._TOOL_ORIGIN.clear()
        tools._TOOL_ORIGIN.update(saved_tables[3])


# ── ③ recall 接入归档摘要（I19 / AC19）──────────────────────────────────

def test_recall_hits_session_summary_with_label():
    """AC19：归档摘要可被 recall 命中，带【会话摘要】+ session id + 日期
    标签；记忆命中带【记忆】标签（I19 双来源可分辨）。"""
    _fresh_db()
    memory.save_memory("用户的部署环境是 Kubernetes", author="lead")
    memory.save_summary("sessSUM01", "本次会话讨论了 Kubernetes 的部署方案")
    out = memory.recall_memories("Kubernetes")
    assert "【记忆】" in out and "Kubernetes" in out, out
    assert "【会话摘要 session=sessSUM01" in out, out
    # 无摘要的会话不会出现；日期来自归档时间
    assert "sessNOPE" not in out


def test_recall_multiword_and_across_sources():
    """多词 AND 语义在双来源上一致：两词都在才命中；含不存在词不命中。"""
    _fresh_db()
    memory.save_summary("sessAND1", "讨论了 Kubernetes 部署与回滚方案")
    assert "sessAND1" in memory.recall_memories("Kubernetes 部署")
    assert "未检索到" in memory.recall_memories("Kubernetes 不存在的词")
    # 短词保护（<3 字符）依旧生效
    assert "提示" in memory.recall_memories("ab cd")


def test_recall_no_hits_message():
    """双来源都未命中 → 明确的空结果提示（不误导）。"""
    _fresh_db()
    out = memory.recall_memories("毫无关联的词组")
    assert "未检索到" in out and "字面匹配" in out, out


# ── 捎带：LLM_TIMEOUT ────────────────────────────────────────────────────

def _load_cfg_with(timeout: str | None) -> ProviderConfig:
    saved = {k: os.environ.get(k)
             for k in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL",
                       "LLM_CONTEXT_WINDOW", "LLM_TIMEOUT")}
    try:
        os.environ.update({"LLM_API_KEY": "test", "LLM_MODEL": "fake",
                           "LLM_CONTEXT_WINDOW": "1000"})
        os.environ["LLM_BASE_URL"] = "https://example.com/v4"
        if timeout is None:
            os.environ.pop("LLM_TIMEOUT", None)
        else:
            os.environ["LLM_TIMEOUT"] = timeout
        return load_provider_config()
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_llm_timeout_parsing_and_client():
    """LLM_TIMEOUT：缺省 None（SDK 默认 600s）/ 合法值进 cfg 并传给
    client / 非法值告警回退 None / 非正数同样回退。"""
    assert _load_cfg_with(None).timeout is None
    cfg = _load_cfg_with("45")
    assert cfg.timeout == 45.0
    client = create_client(cfg)
    assert client.timeout == 45.0, "timeout 应传到 SDK 客户端"
    assert _load_cfg_with("abc").timeout is None
    assert _load_cfg_with("-5").timeout is None
    assert _load_cfg_with("0").timeout is None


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

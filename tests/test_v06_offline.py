"""v0.6 离线单测——不依赖真实 LLM，验证 Soul 文件化与 SubAgent 机制。

对应 SPEC：AC10（delegate 端到端：Lead 派活 → SubAgent 执行 → 结论回传）、
AC11（Soul 工具白名单：SubAgent 看不到且调不了未授权工具）、
不变量 I12（递归深度——v0.6 硬性 1，v0.9 改写为深度公式，本套件
按"MAX=1 即 v0.6 行为"的口径保持回归）。
运行：python tests/test_v06_offline.py（全部通过打印 ALL PASS）
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tools
from provider import ProviderConfig
from react import run_react
import subagent
from soul import Soul, list_souls, load_soul, tools_for_soul
from runtime import build_system_prompt
from tools import execute_tool


CFG = ProviderConfig(provider="test", api_key="x", base_url="y",
                     model="fake", context_window=10000)


def _response_of(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _final(content: str):
    return _response_of(SimpleNamespace(tool_calls=None, content=content))


def _tool_call_msg(name: str, arguments: str):
    call = SimpleNamespace(id="call_1",
                           function=SimpleNamespace(name=name,
                                                    arguments=arguments))
    return _response_of(SimpleNamespace(tool_calls=[call], content=None))


def _fake_client(script):
    """假客户端：按剧本顺序响应——Shared Runtime 下 Lead 与 SubAgent 共用。"""
    def create(**kwargs):
        return script.pop(0)
    return SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create)))


def test_soul_files_parse():
    """仓库自带的示例 Soul 能正确解析：description / tools / 正文。"""
    analyst = load_soul("analyst")
    assert analyst.name == "analyst"
    assert "只读" in analyst.description
    # v0.7：analyst 加 recall（能查记忆不能写）；v0.13：加 load_skill
    #（技能元数据统一注入，白名单必须放行装载，否则模型看得见够不着）
    assert set(analyst.allowed_tools) == {"tavily_search", "read_file", "list_dir",
                                          "recall", "load_skill"}
    assert "资料分析专家" in analyst.system

    sre = load_soul("sre")
    assert "bash" in sre.allowed_tools


def test_load_soul_errors():
    """非法名字（路径注入）/ 不存在 → 明确报错且报错里带可用清单。"""
    for bad in ("../etc", r"..\\x", "a/b", ""):
        try:
            load_soul(bad)
            raise AssertionError(f"应拒绝非法名字 {bad!r}")
        except ValueError:
            pass
    try:
        load_soul("no-such-soul")
        raise AssertionError("应报不存在")
    except ValueError as e:
        assert "analyst" in str(e), f"报错应列出可用清单: {e}"


def test_tools_for_soul_scope():
    """工具白名单裁剪：sre 拿到写/执行 + 记忆读写（v0.7）；analyst 只读 + recall。"""
    schema, functions = tools_for_soul(load_soul("sre"), depth=1)
    names = {t["function"]["name"] for t in schema}
    assert names == {"bash", "write_file", "read_file", "list_dir",
                     "remember", "recall", "load_skill"}
    assert set(functions) == names


def test_depth1_no_delegate():
    """不变量 I12（v0.9 深度公式）：有 delegate ⟺ 深度 d < MAX_SUBAGENT_DEPTH。

    MAX=1：深度 1 已到顶——白名单不写、显式写了 delegate、不限工具（None）
    三种配置都拿不到（= v0.6"递归深度硬性 1"的精确回归）。
    MAX=2：深度 1 保留 delegate（中层协调者的存在前提），深度 2 到顶——
    白名单显式写了也裁掉。"""
    # MAX=2 分支断言 delegate "在"表里——前提是 delegate 已注册（v0.9 起注册
    # 走 extensions.builtin.register_tool；此用例按字母序先于注册用例执行，
    # 必须自己注册并还原，否则"在"的断言建立在一个未注册的工具上）。
    # 快照必须先于 register()：注册本身就是要还原的变更（v0.13 教训——
    # 先注册后快照会把 delegate 漏进同进程的后续用例）
    saved_tables = (list(tools.TOOL_SCHEMA), dict(tools.TOOL_FUNCTIONS),
                    dict(tools.TOOL_PERMISSION), dict(tools._TOOL_ORIGIN))
    subagent.register()
    saved = os.environ.get("MAX_SUBAGENT_DEPTH")
    try:
        os.environ["MAX_SUBAGENT_DEPTH"] = "1"
        _, f1 = tools_for_soul(Soul("a", "d", "s", None), depth=1)
        _, f2 = tools_for_soul(Soul("a", "d", "s", ["delegate", "bash"]), depth=1)
        assert "delegate" not in f1 and "delegate" not in f2
        os.environ["MAX_SUBAGENT_DEPTH"] = "2"
        _, f3 = tools_for_soul(Soul("pm", "d", "s", None), depth=1)
        assert "delegate" in f3, "深度 1 在 MAX=2 下应可继续派生"
        _, f4 = tools_for_soul(Soul("a", "d", "s", ["delegate"]), depth=2)
        _, f5 = tools_for_soul(Soul("a", "d", "s", None), depth=2)
        assert "delegate" not in f4 and "delegate" not in f5
    finally:
        if saved is None:
            os.environ.pop("MAX_SUBAGENT_DEPTH", None)
        else:
            os.environ["MAX_SUBAGENT_DEPTH"] = saved
        tools.TOOL_SCHEMA[:] = saved_tables[0]
        tools.TOOL_FUNCTIONS.clear()
        tools.TOOL_FUNCTIONS.update(saved_tables[1])
        tools.TOOL_PERMISSION.clear()
        tools.TOOL_PERMISSION.update(saved_tables[2])
        tools._TOOL_ORIGIN.clear()
        tools._TOOL_ORIGIN.update(saved_tables[3])


def test_execute_tool_allowed_check():
    """纵深防御第二道：schema 裁剪之外的幻觉调用被 execute_tool 硬拒。"""
    result = execute_tool("bash", {"command": "echo hi"},
                          confirm=lambda d, name, args: True,
                          allowed_tools={"tavily_search"})
    assert "无权" in result, result


def test_register_delegate_atomic_and_idempotent():
    """register() 原子注册三张表（schema/functions/permission）且幂等。"""
    saved_schema = list(tools.TOOL_SCHEMA)
    saved_functions = dict(tools.TOOL_FUNCTIONS)
    saved_perm = dict(tools.TOOL_PERMISSION)
    saved_origin = dict(tools._TOOL_ORIGIN)
    try:
        subagent.register()
        subagent.register()   # 第二次应被重入保护拦下
        names = [t["function"]["name"] for t in tools.TOOL_SCHEMA]
        assert names.count("delegate") == 1, f"应恰好注册一次: {names}"
        assert tools.TOOL_FUNCTIONS["delegate"] is subagent.delegate
        assert tools.TOOL_PERMISSION["delegate"] == "read"
        enum = next(t for t in tools.TOOL_SCHEMA
                    if t["function"]["name"] == "delegate"
                    )["function"]["parameters"]["properties"]["soul"]["enum"]
        assert set(enum) == set(list_souls())
    finally:
        tools.TOOL_SCHEMA[:] = saved_schema
        tools.TOOL_FUNCTIONS.clear()
        tools.TOOL_FUNCTIONS.update(saved_functions)
        tools.TOOL_PERMISSION.clear()
        tools.TOOL_PERMISSION.update(saved_perm)
        tools._TOOL_ORIGIN.clear()
        tools._TOOL_ORIGIN.update(saved_origin)


def test_delegate_end_to_end():
    """AC10：Lead 调 delegate → SubAgent（analyst）独立执行 → 结论回传 →
    Lead 汇总出最终回答。全程一个假客户端（Shared Runtime 的直观体现）。"""
    # 保存三张表（先于注册！）+ 注册 delegate——测试完恢复，不污染同进程
    # 其他用例（v0.13 教训：先注册后快照 = delegate 永久留下）
    saved_tables = (list(tools.TOOL_SCHEMA), dict(tools.TOOL_FUNCTIONS),
                    dict(tools.TOOL_PERMISSION), dict(tools._TOOL_ORIGIN))
    subagent.register()
    saved = (subagent._client, subagent._cfg, subagent._max_iterations)
    script = [
        _tool_call_msg("delegate", '{"soul": "analyst", "task": "调研X"}'),
        _final("专家结论：X 成立"),          # SubAgent 的最终回答
        _final("最终回答：根据专家结论，X 成立"),
    ]
    subagent.set_context(_fake_client(script), CFG, 5)
    try:
        answer = run_react("帮我调研X", subagent._client, CFG, 5)
    finally:
        subagent.set_context(*saved)
        tools.TOOL_SCHEMA[:] = saved_tables[0]
        tools.TOOL_FUNCTIONS.clear()
        tools.TOOL_FUNCTIONS.update(saved_tables[1])
        tools.TOOL_PERMISSION.clear()
        tools.TOOL_PERMISSION.update(saved_tables[2])
        tools._TOOL_ORIGIN.clear()
        tools._TOOL_ORIGIN.update(saved_tables[3])
    assert answer == "最终回答：根据专家结论，X 成立", answer


def test_delegate_unknown_soul_returns_message():
    """不存在的 soul → 错误文案返回给模型（不抛异常，F5 哲学）。"""
    subagent.set_context(_fake_client([]), CFG, 5)
    try:
        result = subagent.delegate("no-such-soul", "任务")
    finally:
        subagent.set_context(None, None, 10)
    assert "错误" in result and "analyst" in result, result


def test_env_prompt_projects_experts():
    """投影差异（5.4.3）：Lead 的环境块含专家花名册；SubAgent 的不含。"""
    lead_prompt = build_system_prompt()
    assert "可用专家" in lead_prompt and "analyst" in lead_prompt
    sub_prompt = build_system_prompt("你是专家", include_experts=False)
    assert "可用专家" not in sub_prompt
    assert "工作目录" in sub_prompt   # 环境块其余部分仍在（I2/AC7）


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

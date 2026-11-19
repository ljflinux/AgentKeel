"""v0.5 离线单测——不依赖真实 LLM，验证写/执行工具的权限分级与确认门。

对应 SPEC：AC8（bash 确认门，含拒绝路径）、AC9（write_file 沙箱边界）、
不变量 I8（沙箱逃逸不得发生）、I9（危险操作未经确认不得执行）、
I7（最终回答非空——审计轮补充的回归用例）。
运行：python tests/test_v05_offline.py（全部通过打印 ALL PASS）

注意：沙箱相关用例依赖 AGENT_WORKSPACE 已设置（本项目 .env 已配）；
未设置时沙箱用例自动跳过并打印 SKIP——无沙箱环境下"越界"概念不存在。
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from provider import ProviderConfig
from react import run_react
from tools import (AUTO_APPROVE, TOOL_PERMISSION, TOOL_SCHEMA, bash,
                   execute_tool, parse_tool_arguments, write_file)


def allow(_description: str, name: str = "", arguments: dict | None = None) -> bool:
    """测试用确认回调：总是允许。"""
    return True


def deny(_description: str, name: str = "", arguments: dict | None = None) -> bool:
    """测试用确认回调：总是拒绝。"""
    return False


def _raise_fail(msg: str):
    raise AssertionError(msg)


def _spy_confirm(_description: str, name: str = "", arguments: dict | None = None) -> bool:
    """测试用确认回调：一旦被调用就失败（用于断言"不该弹确认门"的场景）。"""
    _raise_fail(f"不应触发确认门，却收到了: {_description}")
    return True  # 不可达；仅为满足类型


def test_tool_schema_contract():
    """工具表 9 个（v0.13 起含 load_skill），且写/执行工具的 schema 描述里告知需要确认。"""
    names = [t["function"]["name"] for t in TOOL_SCHEMA]
    assert set(names) == {"tavily_search", "qweather_now", "list_dir",
                          "read_file", "write_file", "bash",
                          "remember", "recall", "load_skill"}, names
    bash_schema = next(t for t in TOOL_SCHEMA if t["function"]["name"] == "bash")
    assert "确认" in bash_schema["function"]["description"], "模型应被预先告知 bash 要确认"


def test_permission_levels():
    """权限分级表：只读 7 个（v0.13：load_skill 只读知识库也归 read）
    / write 1 个 / execute 1 个。"""
    reads = {n for n, lv in TOOL_PERMISSION.items() if lv == "read"}
    assert reads == {"tavily_search", "qweather_now", "list_dir", "read_file",
                     "remember", "recall", "load_skill"}
    assert TOOL_PERMISSION["write_file"] == "write"
    assert TOOL_PERMISSION["bash"] == "execute"


def test_read_level_never_asks_confirm():
    """read 级无条件自动放行（白名单为空也一样）——回归用例：首版把 read
    也送进了确认门（线上冒烟暴露），违反 SPEC §7"read 自动放行"。"""
    saved = set(AUTO_APPROVE)
    AUTO_APPROVE.clear()                 # 模拟 .env 里 AGENT_AUTO_APPROVE 为空
    try:
        result = execute_tool("list_dir", {"path": "."}, confirm=_spy_confirm)
        assert "错误" not in result[:20], f"应直接执行而非确认/报错: {result[:80]}"
    finally:
        AUTO_APPROVE.clear()
        AUTO_APPROVE.update(saved)


def test_bash_always_requires_confirm():
    """不变量 I9：execute 级恒需确认——AUTO_APPROVE 含 execute 也无效。"""
    # 模拟用户把 execute 写进白名单的误配置
    saved = set(AUTO_APPROVE)
    AUTO_APPROVE.add("execute")
    try:
        called = []
        result = execute_tool("bash", {"command": "echo hi"},
                              confirm=lambda d, name, args: called.append(d) or True)
        assert called, "bash 即使在白名单也必须走确认回调（I9）"
        assert "exit_code=0" in result
    finally:
        AUTO_APPROVE.clear()
        AUTO_APPROVE.update(saved)


def test_bash_deny_path():
    """AC8 拒绝路径：确认回调返回 False → 不执行，返回拒绝文案给模型。"""
    result = execute_tool("bash", {"command": "echo should-not-run"}, confirm=deny)
    assert "用户拒绝" in result, result
    assert "should-not-run" not in result.replace(
        "请勿原样重试", ""), "拒绝文案不应回显命令内容之外的东西"


def test_bash_exec_and_truncation():
    """AC8 允许路径 + 输出截断：echo 大量文本应被截断并注明。"""
    result = execute_tool(
        "bash", {"command": "python -c \"print('x' * 5000)\""}, confirm=allow)
    assert "exit_code=0" in result
    assert "输出已截断" in result, f"超长输出应被截断: {result[:200]}"


def test_write_file_confirm_gate():
    """write 级默认要确认：拒绝则不落盘；允许则成功写入。"""
    target = os.path.join(os.environ.get("AGENT_WORKSPACE", os.getcwd()),
                          "_v05_test_write.txt")
    denied = execute_tool("write_file", {"path": target, "content": "no"},
                          confirm=deny)
    assert "用户拒绝" in denied
    assert not os.path.exists(target), "拒绝后不得产生文件"

    ok = execute_tool("write_file", {"path": target, "content": "hello v0.5"},
                      confirm=allow)
    assert "已写入" in ok
    with open(target, encoding="utf-8") as f:
        assert f.read() == "hello v0.5"
    os.remove(target)


def test_write_file_sandbox_escape():
    """不变量 I8：工作区外的路径必须拒绝（依赖 AGENT_WORKSPACE 已设置）。"""
    if not os.getenv("AGENT_WORKSPACE"):
        print("SKIP（未设置 AGENT_WORKSPACE，无沙箱边界可言）")
        return
    result = write_file(r"D:\VibeCoding\_v05_escape.txt", "escape")
    assert "不在工作区" in result, f"越界写入应被拒绝: {result}"
    assert not os.path.exists(r"D:\VibeCoding\_v05_escape.txt")


def test_auto_approve_skips_write_confirm():
    """白名单生效面：write 级在 AUTO_APPROVE 中时跳过确认回调。"""
    saved = set(AUTO_APPROVE)
    AUTO_APPROVE.add("write")
    try:
        target = os.path.join(os.environ.get("AGENT_WORKSPACE", os.getcwd()),
                              "_v05_auto.txt")
        result = execute_tool(
            "write_file", {"path": target, "content": "auto"},
            confirm=lambda d, name, args: _raise_fail("write 级在白名单内不应触发确认"))
        assert "已写入" in result
        os.remove(target)
    finally:
        AUTO_APPROVE.clear()
        AUTO_APPROVE.update(saved)


# ── 审计轮回归用例（2026-10-09）：模型侧畸形输出不得崩穿循环 ──────────

def test_parse_tool_arguments():
    """参数解析防护四象限：合法 / 空串 / 截断 JSON / 非对象。"""
    args, err = parse_tool_arguments('{"command": "echo hi"}')
    assert err is None and args == {"command": "echo hi"}

    args, err = parse_tool_arguments("")            # 模型没给参数
    assert err is None and args == {}

    args, err = parse_tool_arguments('{"command": "echo hi"')   # 截断（length 场景）
    assert args is None and "JSON" in err

    args, err = parse_tool_arguments('["not", "an", "object"]')  # 合法 JSON 但非对象
    assert args is None and "JSON 对象" in err


def _fake_llm_client(responses):
    """假客户端：按剧本返回预设的 response 对象（走 chat_completion 收口）。"""
    script = list(responses)

    def create(**kwargs):
        return script.pop(0)

    return SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def _response_of(message):
    """把 assistant 消息包装成 response 对象（run_react 取 .choices[0].message）。"""
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _msg_with_tool_call(arguments: str):
    """构造一条带单个 tool_call 的 assistant 消息（arguments 可注入畸形 JSON）。"""
    call = SimpleNamespace(id="call_1",
                           function=SimpleNamespace(name="list_dir",
                                                    arguments=arguments))
    return _response_of(SimpleNamespace(tool_calls=[call], content=None))


def test_react_malformed_args_no_crash():
    """畸形工具参数 → 错误回填给模型（不崩循环），下一轮正常给最终回答。

    对应审计轮 B1：finish_reason=length 截断 arguments 是高发场景，
    此前 json.loads 裸调会让 JSONDecodeError 崩穿 REPL。
    """
    cfg = ProviderConfig(provider="test", api_key="x", base_url="y",
                         model="fake", context_window=10000)
    final_msg = _response_of(SimpleNamespace(tool_calls=None, content="任务完成"))
    client = _fake_llm_client([_msg_with_tool_call('{"path": "."'),   # 截断的 JSON
                              final_msg])
    answer = run_react("列出文件", client, cfg, max_iterations=3)
    assert answer == "任务完成", f"循环应存活并给出最终回答: {answer!r}"


def test_react_none_content_fallback():
    """无 tool_calls 且 content=None → 占位文案而非 None（不变量 I7 非空回答）。"""
    cfg = ProviderConfig(provider="test", api_key="x", base_url="y",
                         model="fake", context_window=10000)
    empty_msg = _response_of(SimpleNamespace(tool_calls=None, content=None))
    client = _fake_llm_client([empty_msg])
    answer = run_react("你好", client, cfg, max_iterations=3)
    assert isinstance(answer, str) and answer.strip(), f"I7 违反: {answer!r}"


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

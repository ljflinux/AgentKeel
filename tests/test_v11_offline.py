"""v0.11 离线单测——Spinner 等待动画 / 安静模式 /verbose 开关。

对应 SPEC v0.11 两项（① Spinner ② /quiet 安静模式）：
- Spinner：非 TTY 退化为静态一行（无 \\r 动画——测试/管道安全）；
  TTY 仿真下帧轮换 + 退出清行
- verbose 开关：set_verbose/is_verbose 状态位；安静模式下 react 工具行
  只打摘要不打结果正文、iter 行折叠、[done] 保留；LLM 完成行紧凑化
- /quiet 命令：显示/切换/未知参数不动状态

运行：python tests/test_v11_offline.py（全部通过打印 ALL PASS）
打印路径走 capsys 同款 redirect_stdout；stdout 是捕获流（非 TTY），
Spinner 自动走静态分支——线程路径用仿真 TTY 流单独钉。
"""
import io
import os
import sys
import tempfile
import time
from contextlib import redirect_stdout
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import commands as commands_mod

import console
import extensions
import memory
import runtime
import subagent
import tools
from console import Spinner, is_verbose, set_verbose
from provider import ProviderConfig, chat_completion
from react import run_react

CFG = ProviderConfig(provider="test", api_key="x", base_url="y",
                     model="fake", context_window=10000)


def _fresh_db():
    """记忆库指到新建临时目录——每个测试独立，不碰真实 data/。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v11_")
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


class _RecordingClient:
    """按剧本顺序响应，记录 kwargs。"""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self.script.pop(0)

    @property
    def chat(self):
        return SimpleNamespace(completions=SimpleNamespace(create=self._create))


def _usage_response(prompt, completion):
    """带 usage 的响应——断言 [llm] 完成行的对账格式用。"""
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(
            tool_calls=None, content="好"))],
        usage=SimpleNamespace(
            prompt_tokens=prompt, completion_tokens=completion,
            prompt_tokens_details=SimpleNamespace(cached_tokens=0)))


class _FakeTtyStream:
    """仿真 TTY：isatty()=True、记录全部 write——Spinner 的线程动画路径
    只有在"终端"上才走，测试用这个流把它钉住（不依赖真实终端）。"""

    def __init__(self):
        self.chunks = []
        self.encoding = "utf-8"

    def isatty(self):
        return True

    def write(self, s):
        self.chunks.append(s)

    def flush(self):
        pass

    @property
    def output(self):
        return "".join(self.chunks)


# ══ ① Spinner ════════════════════════════════════════════════════════════

def test_spinner_non_tty_static_no_animation():
    """非 TTY（捕获流/管道/重定向）：进入时打一次静态行、退出零输出、
    全程无 \\r 动画——日志与测试输出必须保持干净，线程整个跳过。"""
    buf = io.StringIO()
    with redirect_stdout(buf):
        with Spinner("思考中"):
            pass                       # 立即退出——不该有任何帧
    out = buf.getvalue()
    assert "思考中" in out, out
    assert "\r" not in out, "非 TTY 不该有行内刷新动画"
    assert out.count("思考中") == 1, out


def test_spinner_tty_animates_and_cleans_up():
    """TTY 仿真：帧持续轮换（0.4s ≥ 3 帧）、行尾有已耗时秒数、退出时
    清行动画行（\r + 空格覆盖 + \r 收尾）——"程序活着"的可见性。"""
    fake = _FakeTtyStream()
    saved = sys.stdout
    sys.stdout = fake
    try:
        with Spinner("模型思考中"):
            time.sleep(0.4)            # 0.1s 帧间隔 → 至少 3 帧
    finally:
        sys.stdout = saved
    out = fake.output
    assert out.count("\r") >= 3, f"应有多次行内刷新: {out!r}"
    assert "模型思考中" in out and "(0s)" in out, out   # 帧 = 帧符+文本+计时
    assert out.endswith("\r" + " " * 79 + "\r"), out[-90:]


def test_verbose_toggle_roundtrip():
    """verbose 状态位：set/is 成对生效（/quiet 与打印点共用的开关）。"""
    saved = is_verbose()
    try:
        set_verbose(False)
        assert is_verbose() is False
        set_verbose(True)
        assert is_verbose() is True
    finally:
        set_verbose(saved)


# ══ ② 安静模式：react 工具行折叠 ═════════════════════════════════════════

def test_quiet_mode_react_tool_line_brief():
    """安静模式 react：工具行只打 `· 名字(参数摘要) ⏱`——结果正文不上屏
    （几十页搜索内容的解药；正文仍在 messages 里，模型看得见）；iter 行
    折叠；[done] 与最终回答保留。详细模式对照：一切照旧（v0.10 行为）。"""
    _fresh_db()
    runtime.reset_prompt_cache()
    script = [_tool_call_msg("list_dir", '{"path": "."}'), _final("看完了")]

    saved = is_verbose()
    try:
        set_verbose(False)
        buf = io.StringIO()
        with redirect_stdout(buf):
            answer = run_react("列目录", _RecordingClient(list(script)),
                               CFG, max_iterations=3)
        out = buf.getvalue()
        assert answer == "看完了"
        assert "· list_dir(.)" in out, out          # 名字 + 参数摘要
        assert "⏱" in out and "[done]" in out, out  # 耗时与完成行不折叠
        assert "[iter" not in out, out              # iter 行折叠
        # 结果正文不上屏：详细模式会打印 -> list_dir{'path': '.'} = {…}
        assert "->" not in out, out

        set_verbose(True)
        buf = io.StringIO()
        with redirect_stdout(buf):
            run_react("列目录", _RecordingClient(list(script)),
                      CFG, max_iterations=3)
        out = buf.getvalue()
        assert "->" in out and "[iter" in out, out  # 详细模式行为不变
    finally:
        set_verbose(saved)


def test_quiet_mode_llm_completion_line_compact():
    """安静模式 [llm] 完成行折叠为一行紧凑对账（token/cache 仍在——
    v0.10 对账纪律不随安静模式消失）；详细模式保留"完成，耗时"全格式。"""
    saved = is_verbose()
    try:
        set_verbose(False)
        buf = io.StringIO()
        with redirect_stdout(buf):
            chat_completion(_RecordingClient([_usage_response(300, 40)]),
                            CFG, [{"role": "user", "content": "hi"}])
        out = buf.getvalue()
        assert "prompt=300" in out and "completion=40" in out, out
        assert "cache=0" in out, out
        assert "完成，耗时" not in out, out          # 全格式只属于详细模式
        assert "思考中" in out, out                  # 非 TTY：Spinner 静态行

        set_verbose(True)
        buf = io.StringIO()
        with redirect_stdout(buf):
            chat_completion(_RecordingClient([_usage_response(300, 40)]),
                            CFG, [{"role": "user", "content": "hi"}])
        out = buf.getvalue()
        assert "完成，耗时" in out and "prompt=300" in out, out
    finally:
        set_verbose(saved)


# ══ ② /quiet 命令 ════════════════════════════════════════════════════════

def test_quiet_command_show_toggle_and_reject():
    """/quiet 命令：无参显示当前模式；on/off 切换；未知参数不改状态。"""
    import main as entry

    saved = is_verbose()
    try:
        set_verbose(True)
        buf = io.StringIO()
        with redirect_stdout(buf):
            commands_mod.COMMANDS["/quiet"][1](None, CFG, [], "")
        assert "详细模式" in buf.getvalue()

        buf = io.StringIO()
        with redirect_stdout(buf):
            commands_mod.COMMANDS["/quiet"][1](None, CFG, [], "on")
        assert is_verbose() is False
        assert "安静模式" in buf.getvalue()

        commands_mod.COMMANDS["/quiet"][1](None, CFG, [], "bogus")
        assert is_verbose() is False, "未知参数不得改变状态"

        commands_mod.COMMANDS["/quiet"][1](None, CFG, [], "off")
        assert is_verbose() is True
    finally:
        set_verbose(saved)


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

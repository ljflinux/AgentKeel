"""v0.12 离线单测——/q 快退 + /archive、CLI 单发编排（run_turn）、
行编辑器语义层、双击 ESC 判定、终端感知确认门。

对应 SPEC v0.12 四项：
- 方案 A：退出与归档解耦——/q 即时退出（骨架已实时落库），/archive
  显式归档；F20 的 Ctrl+C 收口从出口层搬到 /archive 处理器（v08 套件）
- run_turn：对话/单发共用的派发收口——成功落库、三类失败返回 None
  不落库（F15 纪律）、watcher 启停对称
- lineedit：按键事件语义层（纯状态机，单测喂事件序列——平台读键
  薄层不进单测）；双击 ESC 判定纯函数；宽字符显示宽度
- 确认门：_repl_confirm 语义（y/N 默认拒绝 + EOF 拒绝）

运行：python tests/test_v12_offline.py（全部通过打印 ALL PASS）
"""
import contextlib
import io
import os
import sqlite3
import sys
import tempfile
import time
from contextlib import redirect_stdout
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import commands as commands_mod

import extensions
import lineedit
import memory
import runtime
import tools
import main as entry
from lineedit import (K_BACKSPACE, K_CHAR, K_DOWN, K_ENTER, K_HOME, K_LEFT,
                      K_RIGHT, K_UP, LineEditor, display_width, is_double_esc)
from provider import ContextWindowExceededError, LLMUnavailableError

CFG = SimpleNamespace(provider="test", api_key="x", base_url="y",
                      model="fake", context_window=10000, timeout=30)


@contextlib.contextmanager
def redirect_stdin(target):
    """contextlib 只给了 stdout/stderr 版——stdin 的小号替代品
    （input() 在 sys.stdin 被替换后走 readline，StringIO 可用）。"""
    saved = sys.stdin
    sys.stdin = target
    try:
        yield
    finally:
        sys.stdin = saved


def _fresh_db():
    """记忆库指到新建临时目录 + prompt 缓存重置（同 v11 套件的模式）。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v12_")
    os.environ["AGENT_MEMORY_DB"] = os.path.join(d, "mem.db")
    memory.init_db()
    runtime.reset_prompt_cache()


def _log_qa(sid, q="旧问题", a="旧回答"):
    memory.log_message(sid, "lead", "user", q)
    memory.log_message(sid, "lead", "assistant", a)


def _summary_client(summary="摘要文本"):
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **k: SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(tool_calls=None, content=summary))]))))


def _db_summary(sid):
    conn = sqlite3.connect(memory.db_path())
    try:
        row = conn.execute("SELECT summary FROM sessions WHERE session_id=?",
                           (sid,)).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


# ══ ① 方案 A：/q 快退 + /archive 显式归档 ════════════════════════════════

def test_registry_adds_archive_and_quit_stays_quit():
    """命令表：/archive 入册；/q 仍归一化自 /quit /exit 且返回 quit 信号
    ——语义文案换成"快速退出"，但退出信号机制不变。"""
    assert "/archive" in commands_mod.COMMANDS, commands_mod.COMMANDS.keys()
    assert commands_mod.COMMANDS["/q"][1](None, CFG, []) == "quit"
    assert commands_mod.parse_slash("/quit") == ("/q", "")
    assert commands_mod.parse_slash("/exit") == ("/q", "")


def test_archive_command_empty_session_skips_llm():
    """空会话 /archive：不值得一次 LLM 调用（archive_session 的判空）
    ——零调用、零输出、无异常。"""
    _fresh_db()
    saved = commands_mod._current_session
    commands_mod._current_session = "emptySess"
    try:
        calls = []
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
            create=lambda **k: calls.append(k))))
        buf = io.StringIO()
        with redirect_stdout(buf):
            commands_mod.COMMANDS["/archive"][1](client, CFG, [], "")
        assert calls == [], "空会话不该产生 LLM 调用"
        assert buf.getvalue() == "", buf.getvalue()
    finally:
        commands_mod._current_session = saved


def test_archive_command_happy_path_saves_summary():
    """/archive 正路：读当前会话骨架 → 摘要 LLM → sessions.summary 落库
    + 打印"已归档"。归档对象 = 骨架（重放对象），不是内存 history。"""
    _fresh_db()
    _log_qa("archSess")
    saved = commands_mod._current_session
    commands_mod._current_session = "archSess"
    try:
        buf = io.StringIO()
        with redirect_stdout(buf):
            commands_mod.COMMANDS["/archive"][1](_summary_client("这是一份摘要"),
                                          CFG, [], "")
        out = buf.getvalue()
        assert "已归档" in out, out
        assert _db_summary("archSess") == "这是一份摘要", "摘要应落 sessions 表"
    finally:
        commands_mod._current_session = saved


# ══ ② run_turn：对话/单发共用的派发收口 ══════════════════════════════════

def _patch_kernels(monkey_attrs):
    """替换 main 命名空间里的内核函数（run_turn 的编排测试不跑真内核）。"""
    saved = {}
    for name, fn in monkey_attrs.items():
        saved[name] = getattr(entry, name)
        setattr(entry, name, fn)
    return saved


def _restore_kernels(saved):
    for name, fn in saved.items():
        setattr(entry, name, fn)


def test_run_turn_success_logs_and_keeps_history_threading():
    """run_turn 正路：路由 → 内核 → 打印回答 → QA 骨架落库；返回
    (answer, history)——history 原样返回（压缩结果跨轮复用的通道），
    QA 对的追加是调用方（REPL）的责任，run_turn 不做。"""
    _fresh_db()
    saved = _patch_kernels({
        "route": lambda text, c, g: SimpleNamespace(mode="react", reason="测试"),
        "run_react": lambda *a, **k: "最终回答",
        "compact_history": lambda c, g, h: h,
    })
    try:
        history = [{"role": "user", "content": "旧"},
                   {"role": "assistant", "content": "旧答"}]
        buf = io.StringIO()
        with redirect_stdout(buf):
            answer, out_history = entry.run_turn("新问题", None, CFG,
                                                 "turnSess", history, 5)
        out = buf.getvalue()
        assert answer == "最终回答"
        assert out_history is history, "history 应原样（或压缩版）返回"
        assert out_history == history, "QA 对不该由 run_turn 追加"
        assert "[router] mode=react" in out and "Agent: 最终回答" in out, out
        assert memory.session_message_count("turnSess") == 2, "骨架应落库"
        assert lineedit._current_watcher is None, "watcher 应对称收停"
    finally:
        _restore_kernels(saved)


def test_run_turn_failures_return_none_without_logging():
    """三类失败（断连/超窗/取消）都返回 (None, history)、不落库——
    F15 纪律：失败不伪装成回答进存档；F11/F18 纪律：取消只是本轮。"""
    _fresh_db()

    def _raise(exc):
        def _fn(*a, **k):
            raise exc
        return _fn

    cases = [
        (LLMUnavailableError("断连"), "本轮失败"),
        (ContextWindowExceededError("超窗"), "本轮失败"),
        (KeyboardInterrupt(), "已取消"),
    ]
    for exc, marker in cases:
        saved = _patch_kernels({
            "route": lambda text, c, g: SimpleNamespace(mode="react",
                                                        reason="测试"),
            "run_react": _raise(exc),
            "compact_history": lambda c, g, h: h,
        })
        try:
            _log_qa("failSess")     # 预置 2 条，失败后应仍是 2 条
            buf = io.StringIO()
            with redirect_stdout(buf):
                answer, _ = entry.run_turn("问题", None, CFG,
                                           "failSess", [], 5)
            assert answer is None, (exc, buf.getvalue())
            assert marker in buf.getvalue(), (exc, buf.getvalue())
            assert memory.session_message_count("failSess") == 2, \
                "失败轮不得落库"
        finally:
            _restore_kernels(saved)
            conn = sqlite3.connect(memory.db_path())
            conn.execute("DELETE FROM messages WHERE session_id='failSess'")
            conn.commit()
            conn.close()


def test_build_parser_flags():
    """argparse：question positional / --resume / --archive 可组合。"""
    p = entry.build_parser()
    a = p.parse_args([])
    assert a.question is None and not a.archive and a.resume is None
    a = p.parse_args(["列出目录"])
    assert a.question == "列出目录" and not a.archive
    a = p.parse_args(["--resume", "abc", "--archive", "接着来"])
    assert a.resume == "abc" and a.archive and a.question == "接着来"


# ══ ③ 终端感知确认门 ═════════════════════════════════════════════════════

def test_repl_confirm_defaults_and_eof_rejects():
    """_repl_confirm：y/yes 允许，其余拒绝（默认 N——安全侧失配）；
    EOF 视为拒绝。watcher 不在时 suspended() 是 no-op，input() 照走。"""
    buf = io.StringIO()
    with redirect_stdout(buf), redirect_stdin(io.StringIO("y\n")):
        assert entry._repl_confirm("bash(echo hi)") is True
    with redirect_stdout(buf), redirect_stdin(io.StringIO("nope\n")):
        assert entry._repl_confirm("bash(echo hi)") is False
    with redirect_stdout(buf), redirect_stdin(io.StringIO("")):
        assert entry._repl_confirm("bash(echo hi)") is False   # EOF → 拒
    assert "bash(echo hi)" in buf.getvalue()                    # 描述上屏


def test_interactive_confirm_hook_priority():
    """execute_tool 确认回调优先级：显式 confirm 参数 > 注册的终端感知
    实现 > _default_confirm——单测假回调不被钩子顶掉（I9 路径不变）。
    用注册的假 write 级工具（read 级不走确认门，测不了优先级）。"""
    seen = []
    saved = tools._interactive_confirm
    saved_tables = (list(tools.TOOL_SCHEMA), dict(tools.TOOL_FUNCTIONS),
                    dict(tools.TOOL_PERMISSION),
                    dict(tools._TOOL_ORIGIN))   # 快照先于注册！
    schema = {"type": "function", "function": {
        "name": "v12_probe", "description": "测试工具",
        "parameters": {"type": "object", "properties": {}}}}
    # register_tool 住 extensions（I17 三表原子注册的正式家）
    extensions.ExtensionAPI("v12test").register_tool(
        schema, lambda: "ok", permission="write")

    def _probe(desc, name="", arguments=None):
        seen.append(desc)
        return True

    try:
        tools.set_interactive_confirm(lambda d, name, args: seen.append("hook") or True)
        tools.execute_tool("v12_probe", {}, confirm=_probe)
        assert seen == ["v12_probe()"], seen          # 显式参数优先
        seen.clear()
        tools.execute_tool("v12_probe", {})
        assert seen == ["hook"], seen                # 无显式参数走钩子
    finally:
        tools.set_interactive_confirm(saved)
        # 注册进三表的探针工具也要还原（v0.13 教训：全局表泄漏会毒化
        # 同进程后续用例的工具数契约断言）
        tools.TOOL_SCHEMA[:] = saved_tables[0]
        tools.TOOL_FUNCTIONS.clear()
        tools.TOOL_FUNCTIONS.update(saved_tables[1])
        tools.TOOL_PERMISSION.clear()
        tools.TOOL_PERMISSION.update(saved_tables[2])
        tools._TOOL_ORIGIN.clear()
        tools._TOOL_ORIGIN.update(saved_tables[3])


# ══ ④ lineedit：语义层 / 双击判定 / 宽度 ═════════════════════════════════

def _C(s):
    """字符串 → char 事件序列（测试喂事件的糖）。"""
    return [(K_CHAR, c) for c in s]


def test_lineedit_insert_and_edit_keys():
    """编辑状态机：插入 / 退格 / 光标移动中插字 / Home 行首插。"""
    e = LineEditor(use_edit=True,
                   reader=iter(_C("ac") + [(K_LEFT, None), (K_CHAR, "b"),
                                            (K_ENTER, None)]))
    buf = io.StringIO()
    with redirect_stdout(buf):
        assert e.read("你: ") == "abc"
    e = LineEditor(use_edit=True,
                   reader=iter(_C("ab") + [(K_BACKSPACE, None), (K_HOME, None),
                                            (K_CHAR, "X"), (K_ENTER, None)]))
    buf = io.StringIO()
    with redirect_stdout(buf):
        assert e.read("你: ") == "Xa"


def test_lineedit_history_navigation_with_draft():
    """历史浏览：↑ 取上一条、↓ 回草稿（自由编辑态暂存）；历史尽头
    ↑ 停在第一条不越界。"""
    e = LineEditor(history=["ls -la", "pwd"],
                   use_edit=True,
                   reader=iter([(K_UP, None), (K_UP, None),      # pwd → ls -la
                                (K_DOWN, None),                   # → pwd
                                (K_DOWN, None), (K_CHAR, "h"),    # → 草稿+h
                                (K_ENTER, None)]))
    buf = io.StringIO()
    with redirect_stdout(buf):
        assert e.read("> ") == "h"


def test_lineedit_push_dedupes_consecutive():
    """push 历史：非空追加 + 连续重复去重（shell 惯例）。"""
    e = LineEditor()
    e.push("a")
    e.push("a")            # 连续重复：不追加
    e.push("")
    e.push("b")
    assert e._history == ["a", "b"], e._history


def test_double_esc_window_judgement():
    """双击判定纯函数：窗口内命中、窗口外不命中、无前次不命中。
    时间戳取 0.25 的整数倍——0.4 这类十进制数在浮点下不精确
    （10.4-10.0 == 0.4000000000000004），恰边界断言会假阴性。"""
    assert is_double_esc(10.0, 10.25) is True         # 0.25s 内
    assert is_double_esc(10.0, 10.5) is False         # 0.5s 超窗
    assert is_double_esc(0.0, 10.25) is False         # 没有未配对的前次


def test_display_width_cjk():
    """显示宽度：全角 2 列、半角 1 列——光标回移量的换算地基。"""
    assert display_width("你a") == 3
    assert display_width("") == 0
    assert display_width("ab") == 2


def test_watcher_start_stop_symmetry():
    """watcher 启停对称：stop 后模块级引用清空、线程收敛（无终端
    环境走惰性路径——不抛异常即正确）。"""
    w = lineedit.InterruptWatcher()
    w.start()
    try:
        assert lineedit._current_watcher is w
    finally:
        w.stop()
    assert lineedit._current_watcher is None
    w.stop()               # 幂等：重复 stop 不炸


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

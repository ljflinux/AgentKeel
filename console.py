"""跨平台终端 UTF-8 输出工具。

解决 Windows CMD/PowerShell 默认 GBK 编码下中文乱码的问题。

使用：
    from console import setup_utf8_console
    setup_utf8_console()
    print("中文")  # 不再乱码

策略：
1. 设置 PYTHONIOENCODING / PYTHONUTF8 环境变量（影响子进程）
2. Windows 下通过 ctypes 将控制台代码页切到 65001 (UTF-8)
3. 把 stdout/stderr 重新配置为 UTF-8，无法重新配置时用 errors='replace' 兜底
"""
import os
import sys
import threading
import time


def setup_utf8_console() -> None:
    """把当前进程的终端输出切到 UTF-8，跨平台静默生效。"""
    # 影响后续子进程的 Python 编码
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    os.environ.setdefault("PYTHONUTF8", "1")

    # Windows: 把控制台代码页切到 65001 (UTF-8)
    if sys.platform == "win32":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleOutputCP(65001)
            kernel32.SetConsoleCP(65001)
        except Exception:
            # 旧版 Windows / 无控制台场景下静默失败
            pass

    # 重新配置 stdout/stderr 为 UTF-8
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            # 重定向/捕获场景下不可配置，忽略即可
            pass


def safe_print(*args, **kwargs) -> None:
    """print 的兜底版本，永远不因编码错误崩溃。"""
    try:
        print(*args, **kwargs)
    except UnicodeEncodeError:
        # 把不可编码字符替换成 ? 再输出
        encoded_args = [
            str(a).encode(sys.stdout.encoding or "utf-8", errors="replace").decode(
                sys.stdout.encoding or "utf-8", errors="replace"
            )
            for a in args
        ]
        print(*encoded_args, **kwargs)


# ════════════════════════════════════════════════════════════════════════
# 输出详细度开关（v0.11）——安静模式 /quiet 的状态位。
#
# 为什么放 console（环境工程层）：详细度是纯粹的 UI 关注点，provider/react
# 只问"现在该多吵"而不关心开关从哪来——与 tools._approve_override 同款
# 模块级标志模式（简单、可测、测试里手工 save/restore）。
#
# 默认值从 AGENT_QUIET 环境变量取（.env 可配）：默认详细——教学项目的
# 立身之本是观测行（[iter]/[llm]/工具行），安静模式是日常使用的选项而
# 不是默认值。值语义：1/true/on（大小写不敏感）= 安静，其余（含未设置）
# = 详细——偏好类配置不做告警回退（错配的代价只是"没切成功"，无安全
# 影响，不值得一条警告）。
# ════════════════════════════════════════════════════════════════════════
_QUIET_VALUES = {"1", "true", "on", "yes"}

_verbose: bool = os.getenv("AGENT_QUIET", "").strip().lower() not in _QUIET_VALUES


def set_verbose(value: bool) -> None:
    """切换输出详细度（/quiet 命令与测试的入口）。"""
    global _verbose
    _verbose = bool(value)


def is_verbose() -> bool:
    """当前是否详细模式——各打印点用一行 if 查询。"""
    return _verbose


# 模块级开关（v0.18）：web 模式下服务端终端不该出现行内动画（worker 线程
# 与 uvicorn 日志共用 stdout）。Spinner 是 UI 关注点，开关住 console——与
# _verbose 同款模块级标志模式。
_spinner_enabled: bool = True


def set_spinner_enabled(value: bool) -> None:
    """Spinner 总开关（webserver 启动时关；测试用完必须还原 True）。"""
    global _spinner_enabled
    _spinner_enabled = bool(value)


# ════════════════════════════════════════════════════════════════════════
# Spinner（v0.11）——行内动态等待指示器。
#
# 解决的问题：LLM 调用与工具执行动辄几十秒，静态一行"调用中…"之后
# 终端毫无动静，用户不知道程序是活着还是死了（F1 修复时加过进度行，
# 但那只是一次性的静态文本）。Spinner 在等待期间让**一行持续动起来**
# （帧轮换 + 已耗时秒数），像 Claude Code 的 "✻ Thinking…"。
#
# 实现机制（教学点）：
# - create() 是阻塞调用，动画只能放**后台 daemon 线程**——daemon 的
#   意义是主线程退出时它自动死掉，不会卡住进程退出
# - threading.Event.wait(0.1) 同时承担"帧间隔睡眠"与"停止信号"——
#   比 time.sleep + 轮询标志少一次竞态
# - 行内刷新用 \r（回车不换行）：每帧重写同一行，末尾补空格覆盖残影；
#   不依赖 ANSI 转义序列，Windows 传统控制台也能用
# - **非 TTY 自动退化为静态一行**（isatty() 判定）：输出重定向到管道/
#   文件/测试捕获时，\r 帧动画会变成一屏乱码——此时启动时打印一次
#   静态文本（日志里保留"调用发生在何时"的记录），动画整个跳过。
#   测试因此可以只断言一次性的行，不用担心线程时序
# ════════════════════════════════════════════════════════════════════════


class Spinner:
    """上下文管理器形态的等待指示器：with Spinner("思考中…"): do_slow_thing()。

    TTY 终端：后台线程每 0.1s 重写一行「帧符 + 文本 + (Ns)」；
    非 TTY：进入时打印一次静态行，退出无输出（重定向/测试安全）。
    禁用（set_spinner_enabled(False)，web 模式）：零打印零线程。
    """

    # braille 转轮帧（utf-8 终端）/ ASCII 兜底帧（GBK 等旧编码控制台——
    # braille 字符编码不了会直接 UnicodeEncodeError，帧集要随编码换）
    _FRAMES_UTF = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    _FRAMES_ASCII = "|/-\\"

    def __init__(self, text: str):
        self._text = text
        self._stop = None            # threading.Event，enter 时创建
        self._thread = None

    def __enter__(self):
        self._started = time.monotonic()
        if not _spinner_enabled:
            return self           # 总闸关：零打印零线程（__exit__ 走 _stop None 分支）
        if not sys.stdout.isatty():
            # 非 TTY（管道/文件/测试捕获）：静态一行，零线程零动画
            print(f"  {self._text}…")
            return self
        enc = (sys.stdout.encoding or "").lower()
        frames = self._FRAMES_UTF if "utf" in enc else self._FRAMES_ASCII
        self._stop = threading.Event()

        def _spin():
            i = 0
            while not self._stop.wait(0.1):
                elapsed = int(time.monotonic() - self._started)
                line = f"  {frames[i % len(frames)]} {self._text}… ({elapsed}s)"
                # \r 回到行首重写；行尾补空格清掉上一帧的残影
                sys.stdout.write("\r" + line + "  \r" + line)
                sys.stdout.flush()
                i += 1

        self._thread = threading.Thread(target=_spin, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        if self._stop is None:
            return                    # 非 TTY：没有线程要收
        self._stop.set()
        self._thread.join()
        # 清掉动画行（写满行空格再回行首），把光标留给调用方的完成行
        sys.stdout.write("\r" + " " * 79 + "\r")
        sys.stdout.flush()
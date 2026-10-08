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
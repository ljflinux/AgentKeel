"""终端行编辑 + 按键监听（v0.12）——"终端输入工程"模块。

解决两个体验问题：
1. 对话输入没有历史与编辑——上下键翻历史、左右键移动光标、Home/End/
   Backspace/Delete，像 shell 一样改行（input() 在 POSIX 上裸奔，
   Windows 上也只有控制台自带的最小编辑）
2. 任务执行中没有"放弃"的按键——双击 ESC 触发与 Ctrl+C 等价的中断，
   长任务不再只能干等（KeyboardInterrupt 走同一条取消纪律：F11/F18
   的"取消本轮不崩 REPL"零改动）

架构（教学点：平台差异最深的角落要用"薄平台层 + 纯语义层"切）：
- **语义层**（平台无关）：按键事件（K_CHAR/K_LEFT/…）驱动编辑循环的
  状态机（buffer + cursor + 历史索引）——单测直接喂事件序列，不碰终端
- **Windows 平台层**：msvcrt.getwch() 宽字符直读（中文一键一字符），
  方向键是 '\\xe0' 前缀 + 码；渲染用 VT 序列（\\x1b[K 等，需开
  ENABLE_VIRTUAL_TERMINAL_PROCESSING，Win10+ 可用）
- **POSIX 平台层**：termios 只关 ICANON|ECHO、**保留 ISIG**（Ctrl+C
  仍由终端层转成信号，不会被读成字节）；os.read 原始字节 + UTF-8
  增量解码（中文是多字节，不能按字节切）+ 转义序列解析（\\x1b[A…）
- **自动降级**：stdin/stdout 非 TTY、无 msvcrt/termios、VT 开启失败
  → 退回 input()（与 Spinner 非 TTY 退化的同一纪律：识别不了的
  环境不硬撑，功能少一档好过一 crash）

双击 ESC 的中断机制：监听线程检测到两次 ESC 间隔 ≤0.4s，调
_thread.interrupt_main()——向主线程注入 KeyboardInterrupt，与真实
Ctrl+C 走完全相同的 pending-signal 路径。不选 os.kill 自发信号：
Windows 上 os.kill(pid, 非 CTRL_*) 是无条件的 TerminateProcess（自杀），
CTRL_C_EVENT 则会波及同控制台的全部进程——interrupt_main 是唯一干净路。

诚实边界：
- 多行粘贴会按换行逐行提交（未实现 bracketed paste）
- 任务执行期间敲的其他按键被监听线程消费丢弃（从终端缓冲里"消失"）
- Windows Ctrl+Z 不作为 EOF 处理（退出请用 /q）
"""
import codecs
import contextlib
import os
import re
import sys
import threading
import time

# ── 按键事件语义（平台无关）───────────────────────────────────────────
K_CHAR = "char"            # payload=可打印字符（含中文宽字符）
K_ENTER = "enter"
K_BACKSPACE = "backspace"
K_DELETE = "delete"
K_LEFT = "left"
K_RIGHT = "right"
K_UP = "up"
K_DOWN = "down"
K_HOME = "home"
K_END = "end"
K_CTRL_C = "ctrl-c"
K_EOF = "eof"              # POSIX Ctrl+D
K_ESC = "esc"              # 孤立 ESC（监听线程的双击判定原料）
K_IGNORE = "ignore"        # 读了但不用（F1-F12、Tab、粘贴控制符…）

# 双击 ESC 的判定窗口（秒）：两次 ESC 间隔小于此值 = 中断意图
DOUBLE_ESC_WINDOW = 0.4


def display_width(s: str) -> int:
    """字符串的终端显示列数：CJK 全角字符占 2 列，其余占 1 列。

    光标定位的换算全部建立在"字符索引 ≠ 显示列"这个事实上——不做
    宽度换算，中文输入时光标会错位。unicodedata.east_asian_width
    返回 W/F 的按 2 列算，是最常用的保守口径（emoji 等复杂字形
    仍可能偏差——教学项目不做完美终端模拟）。"""
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1
               for c in s)


def is_double_esc(prev_ts: float, now: float,
                  window: float = DOUBLE_ESC_WINDOW) -> bool:
    """双击判定（纯函数，可单测）：prev_ts 是上一次孤立 ESC 的时刻，
    0 表示此前没有未配对的 ESC。命中后调用方把 prev_ts 归零重计。"""
    return prev_ts > 0 and (now - prev_ts) <= window


# ── Windows 平台层 ────────────────────────────────────────────────────

# msvcrt.getwch 的方向键/功能键是 '\xe0'（或 '\x00'）前缀 + 单码。
# getch 层没有 ANSI 转义序列（那是终端模拟器层的），所以 ESC 键
# 就是干净的 '\x1b'——双击判定在 Windows 上反而最简单。
_WIN_SPECIAL = {
    "H": K_UP, "P": K_DOWN, "K": K_LEFT, "M": K_RIGHT,
    "G": K_HOME, "O": K_END, "S": K_DELETE,
}


def _win_read_key():
    """读取一个按键 → (kind, payload)。仅在 Windows console 下可用。"""
    import msvcrt
    ch = msvcrt.getwch()
    if ch in ("\x00", "\xe0"):
        code = msvcrt.getwch()              # 前缀后的功能码
        return (_WIN_SPECIAL.get(code, K_IGNORE), None)
    if ch == "\r":
        return (K_ENTER, None)
    if ch == "\x08":
        return (K_BACKSPACE, None)
    if ch == "\x03":                        # Ctrl+C（未被信号层截获时）
        return (K_CTRL_C, None)
    if ch == "\x1b":
        return (K_ESC, None)
    if ch < " " or ch == "\x7f":
        return (K_IGNORE, None)             # 其余控制键（Ctrl+Z/Tab…）
    return (K_CHAR, ch)


def _enable_windows_vt() -> bool:
    """给 stdout 开启 VT 处理（\\x1b 序列生效）。失败 = 老终端 → 降级。"""
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        h = kernel32.GetStdHandle(-11)      # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(h, ctypes.byref(mode)):
            return False
        # 0x0004 = ENABLE_VIRTUAL_TERMINAL_PROCESSING
        return bool(kernel32.SetConsoleMode(h, mode.value | 0x0004))
    except Exception:
        return False


# ── POSIX 平台层 ──────────────────────────────────────────────────────

def _posix_term_raw(fd: int, blocking: bool):
    """进入 cbreak 模式，返回可还原的旧属性。

    只关 ICANON（行缓冲）与 ECHO（回显），**保留 ISIG**——Ctrl+C 由
    终端层转 SIGINT 送达主线程，不会作为 0x03 字节混进输入流。
    blocking=True（编辑器）：VMIN=1 阻塞读；False（监听线程轮询）：
    VMIN=0 立即返回，配合 select 节流。"""
    import termios
    old = termios.tcgetattr(fd)
    new = [list(x) if isinstance(x, list) else x for x in old]
    new[3] &= ~(termios.ICANON | termios.ECHO)          # c_lflag
    new[6][termios.VMIN] = 1 if blocking else 0          # c_cc
    new[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, new)
    return old


def _posix_term_restore(fd: int, old) -> None:
    """还原终端属性并清空输入缓冲——执行期残留的按键一并丢弃。"""
    import termios
    termios.tcsetattr(fd, termios.TCSANOW, old)
    termios.tcflush(fd, termios.TCIFLUSH)


# CSI / SS3 转义序列：方向键 \x1b[A、Home/End \x1b[H / \x1b[F、
# Delete \x1b[3~……一次 os.read 可能带来半个序列（快速按键/粘贴），
# 不完整的孤立 ESC 留到下一批拼装（pending 机制）。
_CSI_RE = re.compile(r"\x1b(?:\[([0-9;]*)([A-Za-z~])|O([A-Za-z]))")
_CSI_MAP = {
    ("", "A"): K_UP, ("", "B"): K_DOWN, ("", "C"): K_RIGHT, ("", "D"): K_LEFT,
    ("", "H"): K_HOME, ("", "F"): K_END,
    ("3", "~"): K_DELETE,
}


def _decode_events(chars: str):
    """把一批已解码字符翻译成按键事件列表（POSIX）。"""
    events = []
    i = 0
    while i < len(chars):
        ch = chars[i]
        if ch == "\x1b":
            m = _CSI_RE.match(chars, i)
            if m:
                params, final, ss3 = m.group(1) or "", m.group(2), m.group(3)
                if ss3:                     # \x1bO…（应用小键盘模式）
                    events.append((K_IGNORE, None))
                else:
                    events.append((_CSI_MAP.get((params, final), K_IGNORE), None))
                i = m.end()
                continue
            if i == len(chars) - 1:         # 孤立 ESC 且是最后一个字符：
                events.append((K_ESC, None))  # 没有序列跟随 → 真 ESC 键
                i += 1
                continue
            events.append((K_IGNORE, None))  # 序列头但没匹配上：丢弃
            i += 1
            continue
        if ch in ("\r", "\n"):
            events.append((K_ENTER, None))
        elif ch == "\x7f" or ch == "\x08":
            events.append((K_BACKSPACE, None))
        elif ch == "\x03":
            events.append((K_CTRL_C, None))
        elif ch == "\x04":
            events.append((K_EOF, None))
        elif ch < " ":
            events.append((K_IGNORE, None))
        else:
            events.append((K_CHAR, ch))
        i += 1
    return events


def _posix_reader(stream):
    """编辑器的阻塞读生成器：os.read 原始字节 → UTF-8 增量解码 → 事件。

    增量解码的必要性：中文一个字 3 字节，按字节切会解出残字；
    decoder.decode 会自动攒齐多字节序列再吐字符。"""
    fd = stream.fileno()
    decoder = codecs.getincrementaldecoder("utf-8")()
    pending = ""                            # 上一批结尾的孤立 ESC
    while True:
        data = os.read(fd, 512)
        if not data:
            yield (K_EOF, None)
            return
        chars = pending + decoder.decode(data)
        pending = ""
        events = _decode_events(chars)
        # 结尾孤立 ESC 说明序列可能在下一批——留到下一批拼装
        if events and events[-1][0] == K_ESC and chars.endswith("\x1b"):
            pending = "\x1b"
            events = events[:-1]
        yield from events


# ── 编辑器 ────────────────────────────────────────────────────────────

class LineEditor:
    """单行编辑器：像 shell 一样的历史浏览与光标编辑。

    reader 参数（测试注入点）：产出 (kind, payload) 事件的迭代器；
    默认按平台选择。use_edit=False 强制降级 input()（降级判定通常
    让构造函数自动做）。"""

    def __init__(self, history=None, reader=None, use_edit=None):
        self._history = list(history or [])
        self._reader_factory = reader
        if use_edit is None:
            use_edit = self._detect_editing()
        self._editing = bool(use_edit)

    @staticmethod
    def _detect_editing() -> bool:
        """探测当前环境能不能做行编辑——任何一环缺失就降级 input()。"""
        try:
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                return False
            if os.name == "nt":
                import msvcrt  # noqa: F401
                return _enable_windows_vt()
            import termios  # noqa: F401
            return True
        except Exception:
            return False

    def read(self, prompt: str = "") -> str:
        """读一行：编辑模式逐键处理；降级模式语义与 input() 完全一致
        （空输入 EOFError / Ctrl+C KeyboardInterrupt 由调用方区分）。"""
        if not self._editing:
            return input(prompt)
        fd = None
        saved = None
        if os.name != "nt":
            fd = sys.stdin.fileno()
            saved = _posix_term_raw(fd, blocking=True)
        try:
            line = self._edit_loop(prompt)
        finally:
            if fd is not None:
                _posix_term_restore(fd, saved)
        return line

    def push(self, line: str) -> None:
        """提交一行进历史（REPL 在收到非空输入后调用）——↑ 键可回取。
        与紧邻的上一条去重（shell 惯例：连敲回车不刷历史）。"""
        if line and line != (self._history[-1] if self._history else None):
            self._history.append(line)

    def _edit_loop(self, prompt: str) -> str:
        """编辑循环状态机：buffer + cursor + 历史索引三件套。

        每个事件处理完都整行重画（\\r 回行首 + \\x1b[K 清右侧 + 光标
        回移）——行编辑的渲染比 Spinner 只多"光标回移"一步，后者依赖
        display_width 的宽字符换算。"""
        out = sys.stdout
        buf, cursor = "", 0
        hist_idx = len(self._history)       # == 最新一条之后（自由编辑态）
        draft = ""                          # 翻历史时暂存的半成品
        out.write(prompt)
        out.flush()
        # reader 兼容两种形态：工厂函数（生产：平台读键生成器）或
        # 直接给迭代器（测试注入事件序列）
        factory = self._reader_factory or self._default_reader
        events = factory() if callable(factory) else factory
        for kind, payload in events:
            if kind == K_ENTER:
                out.write("\r" + prompt + buf + "\x1b[K\n")
                out.flush()
                return buf
            elif kind == K_CHAR:
                buf = buf[:cursor] + payload + buf[cursor:]
                cursor += 1
            elif kind == K_BACKSPACE:
                if cursor:
                    buf = buf[:cursor - 1] + buf[cursor:]
                    cursor -= 1
            elif kind == K_DELETE:
                buf = buf[:cursor] + buf[cursor + 1:]
            elif kind == K_LEFT:
                cursor = max(0, cursor - 1)
            elif kind == K_RIGHT:
                cursor = min(len(buf), cursor + 1)
            elif kind == K_HOME:
                cursor = 0
            elif kind == K_END:
                cursor = len(buf)
            elif kind == K_UP:
                if not self._history or hist_idx == 0:
                    continue
                if hist_idx == len(self._history):
                    draft = buf             # 离开自由编辑态，存草稿
                hist_idx -= 1
                buf = self._history[hist_idx]
                cursor = len(buf)
            elif kind == K_DOWN:
                if hist_idx >= len(self._history):
                    continue                # 已在自由编辑态
                hist_idx += 1
                buf = (self._history[hist_idx] if hist_idx < len(self._history)
                       else draft)
                cursor = len(buf)
            elif kind == K_CTRL_C:
                out.write("\n")
                raise KeyboardInterrupt
            elif kind == K_EOF:
                out.write("\n")
                raise EOFError
            elif kind == K_IGNORE or kind == K_ESC:
                continue                    # ESC 在编辑中无绑定
            else:
                continue
            self._render(prompt, buf, cursor)
        return buf                          # 事件流耗尽（防御，正常到不了）

    def _render(self, prompt: str, buf: str, cursor: int) -> None:
        out = sys.stdout
        out.write("\r" + prompt + buf + "\x1b[K")
        # 光标回移：行尾光标在 prompt+buf 之后，往左挪"光标右侧的
        # 显示宽度"列——必须用显示宽度算，字符数在中文下会多挪
        back = display_width(buf) - display_width(buf[:cursor])
        if back > 0:
            out.write(f"\x1b[{back}D")
        out.flush()

    @staticmethod
    def _default_reader():
        if os.name == "nt":
            return _win_reader()
        return _posix_reader(sys.stdin)


# ── 执行期按键监听（双击 ESC 中断）────────────────────────────────────

_current_watcher = None     # 当前活跃的 watcher——确认门经 suspended() 让路


class InterruptWatcher:
    """任务执行期的后台按键监听：双击 ESC（或 Ctrl+C 字节）→ 中断本轮。

    生命周期 = 一轮任务的执行窗口（run_turn start/finally stop）：
    - 执行期间没有别的 stdin 读者，监听线程独占是安全的
    - Windows：msvcrt.kbhit/getwch 轮询（不改终端模式，无需还原）
    - POSIX：cbreak(非阻塞) + select 轮询；stop 时还原属性 + 清缓冲
    - 检测到中断意图调 _thread.interrupt_main()——主线程在下个检查点
      抛 KeyboardInterrupt，与真实 Ctrl+C 同路径（不用 os.kill：
      Windows 上那是 TerminateProcess 自杀或波及同控制台进程组）
    """

    def __init__(self):
        self._stop = None
        self._thread = None
        self._saved = None                  # POSIX 终端旧属性
        self._fd = None

    def start(self) -> None:
        self._stop = threading.Event()
        if os.name != "nt":
            try:
                self._fd = sys.stdin.fileno()
                self._saved = _posix_term_raw(self._fd, blocking=False)
            except Exception:
                # 非终端 stdin（管道/测试捕获）：没有原始模式可占，监听
                # 转惰性——此场景主线程也不阻塞在终端读上，无双击可判
                self._fd = None
                self._saved = None
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        global _current_watcher
        _current_watcher = self

    def stop(self) -> None:
        if self._stop is None:
            return
        self._stop.set()
        self._thread.join()
        self._stop = None
        if self._fd is not None:
            _posix_term_restore(self._fd, self._saved)
            self._fd = None
            self._saved = None
        else:
            self._drain_windows()
        global _current_watcher
        if _current_watcher is self:
            _current_watcher = None

    def _drain_windows(self) -> None:
        """Windows 收尾：清掉监听期残留的控制台按键，防止串进下一轮。"""
        try:
            import msvcrt
            while msvcrt.kbhit():
                msvcrt.getwch()
        except Exception:
            pass

    def _on_esc(self, last_esc: float) -> float:
        """孤立 ESC 的双击判定。返回更新后的 last_esc（命中后归零）。"""
        now = time.monotonic()
        if is_double_esc(last_esc, now):
            _thread_interrupt_main()
            return 0.0
        return now

    def _loop(self) -> None:
        last_esc = 0.0
        if os.name == "nt":
            import msvcrt
            while not self._stop.wait(0.02):
                try:
                    while msvcrt.kbhit():
                        ch = msvcrt.getwch()
                        if ch in ("\x00", "\xe0"):
                            msvcrt.getwch()     # 功能键码：消费即丢弃
                        elif ch == "\x03":
                            _thread_interrupt_main()
                        elif ch == "\x1b":
                            last_esc = self._on_esc(last_esc)
                except OSError:
                    return      # 无控制台（测试/CI）：监听惰性，线程自收
        else:
            if self._fd is None:
                return          # start 时判定非终端 stdin：惰性（见 start）
            import select
            decoder = codecs.getincrementaldecoder("utf-8")()
            while not self._stop.wait(0.02):
                r, _, _ = select.select([self._fd], [], [], 0.05)
                if not r:
                    continue
                data = os.read(self._fd, 512)
                if not data:
                    continue
                chars = decoder.decode(data)
                # 转义序列（方向键等）：整体丢弃——执行期没有编辑语义
                if _CSI_RE.search(chars):
                    continue
                for ch in chars:
                    if ch == "\x03":
                        _thread_interrupt_main()
                    elif ch == "\x1b":
                        last_esc = self._on_esc(last_esc)


def _win_reader():
    """Windows 编辑读键循环：getwch 阻塞读，一次一个事件。"""
    while True:
        yield _win_read_key()


def _thread_interrupt_main() -> None:
    """向主线程注入 KeyboardInterrupt（pending-signal 机制，跨平台）。"""
    import _thread
    _thread.interrupt_main()


@contextlib.contextmanager
def suspended():
    """临时暂停监听 + 还原终端——确认门等"执行期内交互"的让路原语。

    有活跃 watcher：stop（POSIX 还原行缓冲/回显，Windows 停止抢键）
    → yield → restart；没有（降级/单发）则是纯 no-op。tools 的交互
    确认实现（main 注册的 _repl_confirm）在 input() 前进入本上下文，
    否则用户敲的 y/Enter 会被监听线程吞掉。"""
    w = _current_watcher
    if w is None:
        yield
        return
    w.stop()
    try:
        yield
    finally:
        w.start()

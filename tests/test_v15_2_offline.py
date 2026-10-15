"""v0.15.2 离线单测——启动 LOGO（ANSI Shadow "AGENTKEEL"）。

对应 v0.15.2 三件事：
- commands.STARTUP_LOGO：纯常量（76 列 × 6 行），GBK 可编码已实验证实
  并用回归测试钉住——防未来改字混入不可编码字符（编码安全性是常量的
  声明，测试让它 stays true，而不是靠 review 眼睛）
- main._print_startup：LOGO 先、面板后——LOGO 是启动仪式（一次性），
  面板是状态投影（/banner 随时重看）
- /banner 不带 LOGO：startup_panel 不感知 LOGO，重看为了查状态不是
  重演仪式，76 列大字重打是刷屏

测试纪律（v15_1 同款）：本套件动的模块状态只有 console._verbose，统一
保存并无条件还原；面板会调 memory.session_alias/db_path——每条面板
用例自包 _memdb，standalone 运行不走 conftest 兜底夹具，裸跑不许摸
真实 data/agentkeel.db。

运行：python tests/test_v15_2_offline.py（全部通过打印 ALL PASS）
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import commands
import console
import main
import memory

_CFG = SimpleNamespace(provider="test", model="fake",
                       context_window=1000, timeout=None)


@contextlib.contextmanager
def _memdb(init: bool = True):
    """AGENT_MEMORY_DB 指到临时目录（memory 每次现场读环境变量，改了
    立即生效）。默认顺手 init_db()——空文件没有表。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v152_db_")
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


@contextlib.contextmanager
def _capture(fn, *args):
    """跑一个打印函数 → 捕获 stdout → console._verbose 无条件还原。"""
    saved = console._verbose
    try:
        buf = io.StringIO()
        with redirect_stdout(buf):
            fn(*args)
        yield buf.getvalue()
    finally:
        console._verbose = saved


# ── ① LOGO 常量契约 ──────────────────────────────────────────────────

def test_logo_shape_and_gbk_contract():
    """常量契约三钉：6 行、最大宽 76（80 列标准终端放得下，升版改字
    幅面变化必须看见）、全串 GBK 可编码（制表符全在 GB2312 09 区——
    注释里的编码安全声明靠本条断言守着，不靠自觉）。"""
    lines = commands.STARTUP_LOGO.splitlines()
    assert len(lines) == 6, len(lines)
    assert max(len(l) for l in lines) == 76, [len(l) for l in lines]
    commands.STARTUP_LOGO.encode("gbk")   # 不可编码会抛 UnicodeEncodeError


# ── ② 启动顺序：LOGO 先、面板后 ──────────────────────────────────────

def test_startup_prints_logo_before_panel():
    """_print_startup 输出以 LOGO 开头，横幅行在其后——LOGO 是仪式、
    面板是投影，分流在薄壳：panel 函数本身不感知 LOGO（③ 钉反面）。"""
    with _memdb():
        with _capture(main._print_startup, _CFG, "ab12cd34", 20) as out:
            assert out.startswith(commands.STARTUP_LOGO + "\n"), out[:200]
            banner_pos = out.find("[AgentKeel ")
            logo_pos = out.find(commands.STARTUP_LOGO)
            assert 0 <= logo_pos < banner_pos, (logo_pos, banner_pos)


# ── ③ /banner 轻量契约：不重打 LOGO ─────────────────────────────────

def test_banner_has_no_logo():
    """/banner 输出不含大字块（"████" 连排只存在于 LOGO）——重看面板
    是查状态不是重演仪式；startup_panel 不感知 LOGO，改 LOGO 不波及
    /banner 输出。"""
    with _memdb():
        with _capture(commands._run_banner, None, _CFG, [], "") as out:
            assert "████" not in out, out
            assert "[switches]" in out, out          # 面板本体照常在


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

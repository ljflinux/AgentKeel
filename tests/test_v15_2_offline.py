"""v0.15.2 离线单测——启动 LOGO（ANSI Shadow "AGENTKEEL"）。

对应 v0.15.2 三件事（含同版修订：LOGO 打印点前移 + 底边横线）+ 两项
复审加固（退出清理健壮性、版本双源一致性）：
- commands.STARTUP_LOGO：纯常量（6 行大字 + 76 列底边横线），GBK 可编码
  已实验证实并用回归测试钉住——防未来改字混入不可编码字符（编码安全
  性是常量的声明，测试让它 stays true，而不是靠 review 眼睛）
- main._print_logo：幕布打印点在 main() 入口（install-skill 短路后）
  ——别名/extensions/mcp 等启动信息全部落在幕布之下而非之上（用户
  实测反馈：信息行混在大字上方很乱）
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
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import commands
import console
import main
import mcp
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
    """常量契约四钉：7 行（6 行大字 + 1 行底边横线）、最大宽 76（80 列
    标准终端放得下，升版改字幅面变化必须看见）、底边横线与大字等宽
    （"─"*76——幕布收边，把大字与信息区分开）、全串 GBK 可编码
    （复审更正：─ 在 GB2312 09 区，其余 7 字符在 GBK A8 扩展区、
    不在 strict GB2312——编码安全声明是"GBK 可编码"，靠本条断言守着，
    不靠自觉）。"""
    lines = commands.STARTUP_LOGO.splitlines()
    assert len(lines) == 7, len(lines)
    assert max(len(l) for l in lines) == 76, [len(l) for l in lines]
    assert lines[-1] == "─" * 76, repr(lines[-1])
    commands.STARTUP_LOGO.encode("gbk")   # 不可编码会抛 UnicodeEncodeError


# ── ② 幕布打印点：main._print_logo ──────────────────────────────────

def test_print_logo_emits_cloth():
    """_print_logo 输出 == 常量本身 + 终止符——幕布一个整体（大字 +
    底线），启动信息（别名/extensions/mcp）都落在它之下而非之上
    （v0.15.2 修订：打印点从 _print_startup 前移到 main() 入口）。"""
    with _capture(main._print_logo) as out:
        assert out == commands.STARTUP_LOGO + "\n", out


# ── ③ /banner 轻量契约：不重打 LOGO ─────────────────────────────────

def test_banner_has_no_logo():
    """/banner 输出不含大字块（"████" 连排只存在于 LOGO）——重看面板
    是查状态不是重演仪式；startup_panel 不感知 LOGO，改 LOGO 不波及
    /banner 输出。"""
    with _memdb():
        with _capture(commands._run_banner, None, _CFG, [], "") as out:
            assert "████" not in out, out
            assert "[switches]" in out, out          # 面板本体照常在


# ── ④ 复审加固：退出清理健壮性（v0.15.2 复审 Important #1）────────────

def test_shutdown_survives_cleanup_failure():
    """单 server 清理失败不拦其他 server、不拦退出（"单 server 失败不
    拦启动"的对称命题）。红态实证：taskkill 系超时从 stop() 穿出时，
    旧 manager.shutdown() 半途中断，sessions/_routes 永不清空。修复后：
    失败被收集进返回值（main 负责打印），状态照样清空（幂等）。"""
    class _Boom:
        def stop(self):
            raise RuntimeError("taskkill 挂死")

    mcp.manager.sessions["boom"] = _Boom()
    mcp.manager._routes["mcp__boom__t"] = "boom"
    try:
        failed = mcp.shutdown()                 # 不抛
        assert mcp.manager.sessions == {}       # 幂等：状态照样清空
        assert mcp.manager._routes == {}
        assert len(failed) == 1 and "boom" in failed[0], failed
    finally:
        mcp.manager.sessions.clear()
        mcp.manager._routes.clear()


def test_stop_taskkill_timeout_falls_back_to_kill():
    """taskkill 子进程自身挂死（杀软扫描/系统负载）时超时——此前裸
    TimeoutExpired 穿出 stop()。修复：捕超时回退 p.kill() 直杀，与
    POSIX 分支 terminate→kill 的兜底对称（加字段/加调用先看邻居）。"""
    killed = []
    fake = SimpleNamespace(
        pid=424242,
        poll=lambda: None,                      # 还活着 → 走杀分支
        kill=lambda: killed.append(1),
        wait=lambda timeout=0: None,
        stdin=None,
    )
    sess = mcp._Session.__new__(mcp._Session)   # 绕过 __init__，不真拉进程
    sess._proc = fake

    saved_run = subprocess.run
    saved_platform = sys.platform

    def _hang(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="taskkill", timeout=5)

    subprocess.run = _hang
    sys.platform = "win32"
    try:
        sess.stop()                             # 不抛
    finally:
        subprocess.run = saved_run
        sys.platform = saved_platform
    assert killed == [1], killed                # 超时后回退直杀


# ── ⑤ 版本双源一致性（复审观察项转正）────────────────────────────────

def test_version_dual_source_pinned():
    """commands.VERSION（/banner 面板）与 mcp.CLIENT_INFO（MCP
    initialize 握手）必须同版。此前只靠注释约束，升版漏改一边没有
    任何闸门。semver 关系钉死：带 v 前缀 vs 不带。"""
    assert mcp.CLIENT_INFO["version"] == commands.VERSION.lstrip("v")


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

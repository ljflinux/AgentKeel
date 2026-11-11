"""v0.16 离线单测——/route 路由手动挡。

对应 v0.16 三件事：
- router 手动挡事实源：模块级 _override（手动）> ROUTE_MODE 环境变量
  （环境）> react（默认档，v0.17 patch 改——原 auto），收拢为
  effective_route_mode() (模式, 来源, 坏值警告) 三元组——route() 开头
  查生效模式，非 auto 直接返回 Decision 跳过 M0/M1 判别（强制 react
  不付 M1 判别往返，强制 plan 不付启发式犹豫）。main.run_turn 零改动：
  [router] 行照打
- /route 命令（/model 同款交互）：无参查看、auto|react|plan 三档、
  非法值列出合法项；会话级，重启回 ROUTE_MODE/react
- 面板第 9 项 路由=：自动 / plan(手动) / plan(环境)——投影哲学照旧，
  现场读事实源；hint 尾行随模式动态化；坏值警告走沙箱警告同款槽位

测试纪律（v15_2 同款）：动的模块状态 = console._verbose + router._override
+ ROUTE_MODE 环境变量，各自保存并无条件还原；面板用例自包 _memdb，
standalone 不走 conftest，裸跑不许摸真实 data/agentkeel.db。

运行：python tests/test_v16_offline.py（全部通过打印 ALL PASS）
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
import router

_CFG = SimpleNamespace(provider="test", model="fake",
                       context_window=1000, timeout=None)


class _NoLLM:
    """哨兵 client：手动挡若升级 M1 判别就会摸到它——摸到即 fail。"""
    def __getattribute__(self, name):
        raise AssertionError(f"手动挡不得触碰 client（摸到了 {name}）")


@contextlib.contextmanager
def _memdb(init: bool = True):
    """AGENT_MEMORY_DB 指到临时目录。默认顺手 init_db()——空文件没有表。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v16_db_")
    saved = os.environ.get("AGENT_MEMORY_DB")
    os.environ["AGENT_MEMORY_DB"] = str(Path(d) / "test.db")
    if init:
        import memory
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
def _env(name: str, value: str | None):
    """临时设/摘一个环境变量（value None = 摘掉；无条件还原）。"""
    saved = os.environ.get(name)
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value
    try:
        yield
    finally:
        if saved is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = saved


@contextlib.contextmanager
def _override(mode: str | None):
    """临时设 router._override 并无条件还原（None = 清掉手动挡）。"""
    saved = router._override
    router._override = mode
    try:
        yield
    finally:
        router._override = saved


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


# ── ① 手动挡契约：route() 尊重生效模式，跳过判别 ──────────────────────

def test_override_forces_kernel_without_client():
    """强制挡直达内核：mode 照 Decision 契约返回，reason 标注手动来源，
    全程不触 client（M1 判别往返是 auto 模式的钱，手动挡一分不付）。"""
    for mode in ("plan", "react"):
        with _override(mode):
            d = router.route("写一份对比报告，先调研再总结", _NoLLM(), _CFG)
            assert d.mode == mode, (mode, d)
            assert "手动" in d.reason, (mode, d.reason)


def test_default_react_direct():
    """v0.17 patch（三跑对照决策）：默认档 react——不设 override、不设
    ROUTE_MODE 时直达 react 内核，reason 标注默认来源、零判别开销
    （M0/M1 都不跑；三跑对照证明 M1 判词对多数简单任务是纯损耗）。"""
    with _override(None), _env("ROUTE_MODE", None):
        d = router.route("今天天气不错")
        assert d.mode == "react", d
        assert "默认" in d.reason, d.reason


def test_auto_mode_explicit_env():
    """auto 档仍可用但降为显式选择（ROUTE_MODE=auto / /route auto）：
    选了 auto 后 M0 行为与 v0.15 完全一致——短输入零信号走 M0 直达
    react，reason 仍是 M0 格式（M0/M1 机器一点没拆，只是不再默认上电）。"""
    with _override(None), _env("ROUTE_MODE", "auto"):
        d = router.route("今天天气不错")
        assert d.mode == "react", d
        assert d.reason.startswith("M0"), d.reason


# ── ② 生效模式三元组：优先级与坏值告警 ────────────────────────────────

def test_effective_route_mode_priority_and_warn():
    """(模式, 来源, 警告) 契约：默认 react（v0.17 patch）；auto/plan 可
    环境变量显式指定；手动挡压过环境变量；坏值告警回退 react（F37/F39
    同款，不静默放行）。"""
    with _override(None), _env("ROUTE_MODE", None):
        assert router.effective_route_mode() == ("react", "默认", None)
    with _override(None), _env("ROUTE_MODE", "auto"):
        assert router.effective_route_mode() == ("auto", "环境", None)
    with _override(None), _env("ROUTE_MODE", "plan"):
        assert router.effective_route_mode() == ("plan", "环境", None)
    with _override(None), _env("ROUTE_MODE", "react"):
        assert router.effective_route_mode() == ("react", "环境", None)
    with _override(None), _env("ROUTE_MODE", "PLAN "):   # 大小写空白宽容
        assert router.effective_route_mode() == ("plan", "环境", None)
    with _override(None), _env("ROUTE_MODE", "smart"):
        mode, source, warn = router.effective_route_mode()
        assert (mode, source) == ("react", "默认"), (mode, source)
        assert warn and "smart" in warn and "ROUTE_MODE" in warn, warn
    with _override("react"), _env("ROUTE_MODE", "plan"):  # 手动 > 环境
        assert router.effective_route_mode() == ("react", "手动", None)


def test_set_mode_strict():
    """set_mode 只认 react/plan/None；'auto' 由处理器映射为 None（清挡），
    其余值 ValueError——程序化误用当场炸，不静默吞。"""
    saved = router._override
    try:
        router.set_mode("plan")
        assert router._override == "plan"
        router.set_mode(None)
        assert router._override is None
        for bad in ("auto", "PLAN", "smart", ""):
            try:
                router.set_mode(bad)
            except ValueError:
                pass
            else:
                raise AssertionError(f"set_mode({bad!r}) 应 ValueError")
    finally:
        router._override = saved


# ── ③ /route 命令：查看 / 设置 / 非法值 ───────────────────────────────

def test_route_registered():
    """/route 入注册表：名字、说明、处理器三件套齐（/help 遍历本表）。"""
    assert "/route" in commands.COMMANDS
    desc, handler = commands.COMMANDS["/route"]
    assert "路由" in desc or "范式" in desc, desc
    assert callable(handler)


def test_route_command_view_set_invalid():
    """无参 = 查看（模式+来源+提示）；带参 = 设置（生效立即查询得到）；
    非法值 = 列出三个合法档、状态不被破坏。"""
    with _memdb(), _override(None), _env("ROUTE_MODE", None):
        with _capture(commands._run_route, None, _CFG, [], "") as out:
            # v0.17 patch：默认档 react——无参查看显示 react（默认）
            assert "react" in out and "默认" in out, out
            assert "auto|react|plan" in out, out
        with _capture(commands._run_route, None, _CFG, [], "plan") as out:
            assert "plan" in out and "固定" in out and "/route auto" in out, out
        assert router._override == "plan"            # 生效（不是只打印）
        assert router.effective_route_mode()[0] == "plan"
        with _capture(commands._run_route, None, _CFG, [], "smart") as out:
            assert "smart" in out and "react" in out and "plan" in out, out
        assert router._override == "plan"            # 非法值不破坏现状态
        with _capture(commands._run_route, None, _CFG, [], "auto") as out:
            assert "自动" in out, out
        assert router._override is None              # auto = 清挡
        # v0.17 patch：清挡后不回 auto——回落默认档 react（auto 已是
        # 显式选择，ROUTE_MODE 未设时生效档是 react（默认））
        assert router.effective_route_mode() == ("react", "默认", None)


# ── ④ 面板第 9 项与 hint 尾行动态化 ───────────────────────────────────

def test_panel_switch_and_dynamic_hint():
    """[switches] 第 9 项路由=：默认档显示 react(默认)；auto 显示"自动"；
    手动挡显示 plan(手动)；hint 尾行随模式换文案（投影哲学：现场读事实
    源，不是启动快照）。"""
    with _memdb(), _override(None), _env("ROUTE_MODE", None):
        panel = commands.startup_panel(_CFG, "ab12cd34", 20)
        # v0.17 patch：默认档 react——label 与 hint 尾行同步
        assert "路由=react(默认)" in panel, panel
        assert "范式已固定为 react" in panel and "/route auto" in panel, panel
    with _memdb(), _override(None), _env("ROUTE_MODE", "auto"):
        panel = commands.startup_panel(_CFG, "ab12cd34", 20)
        assert "路由=自动" in panel, panel
        assert "范式由 Router 自动选择" in panel, panel
    with _memdb(), _override("plan"), _env("ROUTE_MODE", None):
        panel = commands.startup_panel(_CFG, "ab12cd34", 20)
        assert "路由=plan(手动)" in panel, panel
        assert "已固定为 plan" in panel and "/route auto" in panel, panel
    with _memdb(), _override(None), _env("ROUTE_MODE", "react"):
        panel = commands.startup_panel(_CFG, "ab12cd34", 20, hint=False)
        assert "路由=react(环境)" in panel, panel


def test_panel_warns_on_bad_env():
    """ROUTE_MODE 坏值：面板照常渲染（回退默认档 react）+ 警告行走沙箱
    警告同款槽位——坏配置得到的是人话，不是静默。"""
    with _memdb(), _override(None), _env("ROUTE_MODE", "smart"):
        panel = commands.startup_panel(_CFG, "ab12cd34", 20, hint=False)
        assert "路由=react(默认)" in panel, panel
        assert "smart" in panel and "ROUTE_MODE" in panel, panel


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

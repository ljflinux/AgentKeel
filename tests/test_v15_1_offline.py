"""v0.15.1 离线单测——/banner 随时重看启动面板。

对应 v0.15.1 三件事：
- commands.startup_panel：横幅 + [switches] 八项 + 沙箱警告收拢为共享
  渲染器——main._print_startup 变薄壳，/banner 与启动同一事实源投影；
  hint=False 省开机引导尾行（尾行是"输入任务开始"的首次引导，重看时
  是噪音）
- commands.effective_max_iterations：MAX_ITERATIONS 解析收拢为
  (值, 坏值警告|None) 二元组——启动与 /banner 两个消费点同一事实源，
  警告文案全项目只此一份
- /banner 注册进 COMMANDS（注册表契约事件，v08 pin 随版本改）

测试纪律（v13_3 同款）：本套件动的模块状态只有 console._verbose，统一
经 _capture 设状态并无条件还原；面板会调 memory.session_alias/db_path
——每条面板用例自包 _memdb，standalone 运行不走 conftest 兜底夹具，
裸跑不许摸真实 data/agentkeel.db；MAX_ITERATIONS 相关断言先摘/设环境
变量——不依赖开发者机器 .env 的现状，断言才能在任何环境确定性成立。

运行：python tests/test_v15_1_offline.py（全部通过打印 ALL PASS）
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
    d = tempfile.mkdtemp(prefix="agentkeel_v151_db_")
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
def _unset_env(name: str):
    """临时摘掉一个环境变量（无条件还原）。"""
    saved = os.environ.get(name)
    os.environ.pop(name, None)
    try:
        yield
    finally:
        if saved is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = saved


@contextlib.contextmanager
def _set_env(name: str, value: str):
    """临时设一个环境变量（无条件还原原值）。"""
    saved = os.environ.get(name)
    os.environ[name] = value
    try:
        yield
    finally:
        if saved is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = saved


@contextlib.contextmanager
def _capture(**state):
    """设模块状态 → 跑 /banner 处理器 → 捕获 stdout → 无条件还原。

    本套件唯一动的全局是 console._verbose（其余面板事实源——沙箱/
    审批/技能/扩展——断言不钉具体值，开发者机器现状不影响确定性）。
    （复审：删掉从未被函数体使用的 session/max_iter 形参死参数。）"""
    saved = console._verbose
    try:
        if "verbose" in state:
            console._verbose = state["verbose"]
        buf = io.StringIO()
        with redirect_stdout(buf):
            commands._run_banner(None, _CFG, [], "")
        yield buf.getvalue()
    finally:
        console._verbose = saved


# ── ① 注册与渲染 ─────────────────────────────────────────────────────

def test_banner_registered():
    """/banner 入注册表：名字、说明、处理器三件套齐——/help 遍历本表
    生成帮助文本，缺说明就是缺行。"""
    assert "/banner" in commands.COMMANDS
    desc, handler = commands.COMMANDS["/banner"]
    assert "横幅" in desc, desc
    assert callable(handler)


def test_banner_renders_panel_without_onboarding_hint():
    """/banner 输出 = 横幅行 + [switches] 行（版本来自 commands.VERSION
    ——版本 pin 在这里是显式事件，升版必须看见：v0.15.2 起 LOGO 随版
    升版一并动），且不带开机引导尾行；MAX_ITERATIONS 摘掉后迭代显示
    默认 20（与启动同一份解析）。"""
    with _memdb(), _unset_env("MAX_ITERATIONS"), _capture(verbose=True) as out:
        assert "[AgentKeel v0.17 — Prompts]" in out, out
        assert "model=fake" in out, out           # 横幅参数行
        assert "memdb=" in out, out
        assert "[switches]" in out, out
        assert "迭代=20轮" in out, out
        assert "输入任务开始" not in out, out      # 引导尾行省略（hint=False）


def test_banner_reflects_live_output_switch():
    """投影不是快照：翻 console._verbose 后 /banner 立即反映——/quiet
    换档之后再重看，看到的是"安静"不是启动那刻的"详细"。"""
    with _memdb(), _unset_env("MAX_ITERATIONS"):
        with _capture(verbose=True) as out:
            assert "输出=详细" in out, out
        with _capture(verbose=False) as out:
            assert "输出=安静" in out, out


# ── ② 解析收拢契约 ───────────────────────────────────────────────────

def test_effective_max_iterations_ok_and_bad():
    """(值, 警告) 二元组契约：缺省 → (20, None)；合法值原样通过；坏值 →
    (20, 警告带原始输入)——警告文案与启动打印的是同一份（同源纪律）。
    （复审加固：非正整数与坏字符串同待遇——旧实现 '-20'/'0' 静默放行，
    run_react range 空转、零 LLM 调用还报"达到 -20 轮上限"假回答。）"""
    with _unset_env("MAX_ITERATIONS"):
        assert commands.effective_max_iterations() == (20, None)
    with _set_env("MAX_ITERATIONS", "7"):
        assert commands.effective_max_iterations() == (7, None)
    with _set_env("MAX_ITERATIONS", "abc"):
        val, warn = commands.effective_max_iterations()
        assert val == 20
        assert warn is not None and "abc" in warn and "不是数字" in warn, warn
    for bad in ("-20", "0"):
        with _set_env("MAX_ITERATIONS", bad):
            val, warn = commands.effective_max_iterations()
            assert val == 20, (bad, val)
            assert warn is not None and bad in warn and "不是正整数" in warn, (bad, warn)


# ── ③ 薄壳化零漂移 ───────────────────────────────────────────────────

def test_startup_thin_shell_equivalent():
    """main._print_startup 的输出 == print(startup_panel(..., hint=True))
    ——薄壳只做打印这一件事，不加任何整形（首版实现真的在这里多出一个
    空行：panel 自带终止符 + print 再补一个）。panel 本身不含末行终止
    符，print 补的那个 "\n" 就是等式右侧的 +1；末尾 "。\n\n"（空行分隔）
    的启动版式由此钉死。（v0.15.2 修订：LOGO 打印点前移到 main._print_logo
    ——幕布之下才是启动信息，本壳回到 v0.15.1 的纯面板形状。）两条路径
    读同一时刻的同一批事实源，任何环境现状下等式都成立。"""
    with _memdb():
        buf = io.StringIO()
        with redirect_stdout(buf):
            main._print_startup(_CFG, "ab12cd34", 20)
        panel = commands.startup_panel(_CFG, "ab12cd34", 20, hint=True)
        assert buf.getvalue() == panel + "\n", (buf.getvalue(), panel)
        # 末尾钉的是版式（hint 尾句句号 + 空行分隔）；hint 文案本身随
        # 默认档变（v0.17 patch 起默认 react，尾句不再是"自动选择"）
        assert buf.getvalue().endswith("。\n\n"), repr(buf.getvalue()[-20:])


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

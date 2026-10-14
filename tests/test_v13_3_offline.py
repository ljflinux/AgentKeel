"""v0.13.3 离线单测——启动开关状态面板：七项变量开关启动一次看清。

对应 v0.13.3 三件事：
- compaction.threshold() 转正为公开函数（_threshold 私有名退役；
  maybe_compact 的同名参数改名 ratio——参数遮蔽函数后 None() 直接
  TypeError，这是转正时最险的暗礁）
- tools.approve_state()：(档位, 来源) 结构化二元组，与给人读的
  get_auto_approve 长句分工——面板自己决定"档位(来源)"怎么拼
- main._print_startup：横幅（带会话别名）+ [switches] 七项 + 沙箱
  警告收拢为一个可单测的展示单元（面板是投影不是缓存，常量不进面板）

测试纪律（v0.13.2 事故的延续）：
- _print_startup 读五个模块级状态（tools.WORKSPACE_ROOT /
  _approve_override / AUTO_APPROVE、console._verbose、skills.SKILLS_DIR、
  extensions._loaded）——统一经 _capture_startup 改状态并无条件还原，
  任何用例不许裸改全局状态
- 每条面板用例自包 _memdb：面板会调 memory.session_alias/db_path，
  standalone 运行不走 conftest 兜底夹具，裸跑就会摸真实
  data/agentkeel.db（写脏真实库的事故不许重演）
- 面板用例全部显式传五个状态——不依赖开发者机器 .env 的现状，
  断言才能在任何环境确定性成立；第六项"压缩"走 env（threshold()
  现场读 COMPACTION_THRESHOLD），用 _unset_env 摘掉——.env 里若
  配了该键，tools 导入时的 load_dotenv 会把它带进 os.environ

运行：python tests/test_v13_3_offline.py（全部通过打印 ALL PASS）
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

import compaction
import console
import extensions
import main
import memory
import skills
import tools

_CFG = SimpleNamespace(provider="test", model="fake",
                       context_window=1000, timeout=None)


@contextlib.contextmanager
def _memdb(init: bool = True):
    """AGENT_MEMORY_DB 指到临时目录（memory 每次现场读环境变量，
    改了立即生效）。默认顺手 init_db()——空文件没有表。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v133_db_")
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
    """临时摘掉一个环境变量（无条件还原）——面板断言写死默认值的
    前提是该键不存在，用户机器配了该键也不能红。"""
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
def _capture_startup(session: str = "ab12cd34", max_iter: int = 20,
                     **state):
    """设模块状态 → 渲染启动面板 → 捕获 stdout → 无条件还原。

    state 键：workspace / approve_override / auto_approve / verbose /
    skills_dir / loaded。会话别名属 DB 状态不在这里——用例在 _memdb
    内先 set_alias 再进来。"""
    saved = (tools.WORKSPACE_ROOT, tools._approve_override,
             tools.AUTO_APPROVE, console._verbose, skills.SKILLS_DIR,
             list(extensions._loaded))
    try:
        if "workspace" in state:
            tools.WORKSPACE_ROOT = state["workspace"]
        if "approve_override" in state:
            tools._approve_override = state["approve_override"]
        if "auto_approve" in state:
            tools.AUTO_APPROVE = state["auto_approve"]
        if "verbose" in state:
            console._verbose = state["verbose"]
        if "skills_dir" in state:
            skills.SKILLS_DIR = state["skills_dir"]
        if "loaded" in state:
            extensions._loaded[:] = state["loaded"]
        buf = io.StringIO()
        with redirect_stdout(buf):
            main._print_startup(_CFG, session, max_iter)
        yield buf.getvalue()
    finally:
        (tools.WORKSPACE_ROOT, tools._approve_override,
         tools.AUTO_APPROVE, console._verbose, skills.SKILLS_DIR,
         loaded_snapshot) = saved
        extensions._loaded[:] = loaded_snapshot   # 原地还原，不动 list 身份


def _switches_line(out: str) -> str:
    return next(l for l in out.splitlines() if l.startswith("[switches]"))


def _skill_dir(n: int) -> tempfile.TemporaryDirectory:
    """造 n 个技能的临时 SKILLS_DIR（安装态 = 文件系统，I21）。"""
    d = tempfile.TemporaryDirectory(prefix="agentkeel_v133_sk_")
    for i in range(n):
        p = Path(d.name) / f"demo{i}"
        p.mkdir()
        (p / "SKILL.md").write_text(
            f"---\nname: demo{i}\ndescription: 演示技能{i}\n---\n正文",
            encoding="utf-8")
    return d


# ── ① 面板七项开关 ────────────────────────────────────────────────────

def test_panel_seven_switches_rendered():
    """五项事实源全显式给定 → 七个字段全部按预期渲染，横幅无别名
    括号、无沙箱警告。这是面板的主契约：每项开关可一眼核对。
    压缩=0.9 断言的是默认值——COMPACTION_THRESHOLD 必须先摘掉。"""
    with _memdb(), _unset_env("COMPACTION_THRESHOLD"), _skill_dir(1) as sd:
        with _capture_startup(
                workspace=r"D:\box", approve_override=None,
                auto_approve=set(), verbose=True,
                skills_dir=Path(sd), loaded=["guard"]) as out:
            line = _switches_line(out)
            assert r"沙箱=D:\box" in line, line
            assert "审批=off(.env)" in line, line
            assert "输出=详细" in line, line
            assert "迭代=20轮" in line, line
            assert "压缩=0.9" in line, line
            assert "技能=1" in line, line
            assert "扩展=1" in line, line
            # 横幅：未命名会话就是裸 id（不带括号）
            assert "session=ab12cd34 | memdb=" in out, out
            # 沙箱已设 → 警告不该出现
            assert "警告" not in out, out
            # 引导行原样保留
            assert "/help 查看命令" in out, out


def test_panel_sandbox_unset_marks_and_warns():
    """沙箱未设：面板标 '未设!'（一眼可查的坏状态）+ 警告行解释后果
    与补救——仪表盘与说明书并存，职责不同不互替。"""
    with _memdb():
        with _capture_startup(workspace=None) as out:
            assert "沙箱=未设!" in _switches_line(out), out
            assert "未设置 AGENT_WORKSPACE" in out, out
            assert ".env.example" in out, out


def test_panel_approve_sources_env_and_override():
    """审批档位的两种来源：.env 白名单（多级别排序 + 号拼接）/
    会话覆盖（/approve 设置，启动时理论上是 None——档位不落盘，
    这里直改状态模拟覆盖生效的渲染）。"""
    with _memdb():
        with _capture_startup(workspace=r"D:\box",
                              auto_approve={"write", "execute"}) as out:
            # sorted 后 execute < write，"+" 连接——面板值必须与
            # approve_state 的结构化输出一致，不许面板自己再拼一遍
            assert "审批=execute+write(.env)" in _switches_line(out), out
        with _capture_startup(workspace=r"D:\box",
                              approve_override="all") as out:
            assert "审批=all(会话)" in _switches_line(out), out
        # 迭代上限是入参不是全局：面板如实显示传入值
        with _capture_startup(workspace=r"D:\box", max_iter=7,
                              verbose=False) as out:
            assert "迭代=7轮" in _switches_line(out), out
            assert "输出=安静" in _switches_line(out), out


def test_panel_alias_on_banner():
    """有别名的会话：横幅显示 id(别名)——id 是事实、别名是给人看的
    句柄，两者都保留。匿名会话不带空括号。"""
    with _memdb():
        memory.log_message("ab12cd34", "lead", "user", "你好")
        ret = memory.set_alias("ab12cd34", "书单项目")
        assert "已把会话" in ret, ret   # 返回值必须断言（v0.13.2 教训）
        with _capture_startup(workspace=r"D:\box") as out:
            assert "session=ab12cd34(书单项目) | memdb=" in out, out
        # 换个匿名会话：裸 id，无括号
        with _capture_startup(session="deadbeef",
                              workspace=r"D:\box") as out:
            assert "session=deadbeef | memdb=" in out, out
            assert "()" not in out and "(None)" not in out, out


def test_panel_empty_skills_dir_counts_zero():
    """空技能目录 → 技能=0——面板如实显示 0 而不是藏起这一项，
    零也是状态（"你还没装任何技能"是可核对的事实）。"""
    with _memdb(), tempfile.TemporaryDirectory() as d:
        with _capture_startup(workspace=r"D:\box",
                              skills_dir=Path(d)) as out:
            assert "技能=0" in _switches_line(out), out


# ── ② approve_state 结构化二元组 ──────────────────────────────────────

def test_approve_state_unit():
    """(档位, 来源) 契约：会话覆盖 → (档位名, '会话')；否则 .env
    白名单现状（空 = 'off'）。纯函数式读状态，无打印无副作用。"""
    saved_ov, saved_aa = tools._approve_override, tools.AUTO_APPROVE
    try:
        tools._approve_override = "write"
        assert tools.approve_state() == ("write", "会话")
        tools._approve_override = None
        tools.AUTO_APPROVE = set()
        assert tools.approve_state() == ("off", ".env")
        tools.AUTO_APPROVE = {"bash", "write"}
        assert tools.approve_state() == ("bash+write", ".env")
    finally:
        tools._approve_override, tools.AUTO_APPROVE = saved_ov, saved_aa


# ── ③ threshold 转正 ─────────────────────────────────────────────────

def test_threshold_accessor_is_public():
    """threshold() 必须以公开名存在、_threshold 私有名必须退役——
    面板取值走公开访问器是这次的纪律（跨模块翻 _ 前缀是破契约）。"""
    assert callable(compaction.threshold)
    assert not hasattr(compaction, "_threshold")
    # maybe_compact 的触发比例参数已改名 ratio：与公开函数同名会遮蔽
    # （函数体内 threshold 指 None 参数，None() 直接 TypeError）
    import inspect
    assert "ratio" in inspect.signature(compaction.maybe_compact).parameters
    assert "threshold" not in inspect.signature(compaction.maybe_compact).parameters
    # 面板用 :g 渲染——0.9 的字符串形状就是面板上看到的 "0.9"
    saved = os.environ.get("COMPACTION_THRESHOLD")
    try:
        os.environ["COMPACTION_THRESHOLD"] = "0.5"
        assert f"{compaction.threshold():g}" == "0.5"
    finally:
        if saved is None:
            os.environ.pop("COMPACTION_THRESHOLD", None)
        else:
            os.environ["COMPACTION_THRESHOLD"] = saved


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

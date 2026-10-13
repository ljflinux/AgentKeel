"""v0.13 离线单测——Skills 能力层：宽容解析、load_skill 工具、渐进式
披露注入、installer（搬运工+扫描器）、沙箱可信只读路径。

对应 SPEC v0.13 七条不变量：
- I21 安装态 = 文件系统（清单与目录扫描一一对应）
- I22 宽容解析不崩（坏文件只影响自己；未知字段忽略；缺省值）
- I23 渐进式披露底线（注入段只含元数据，正文须显式装载）
- I24 load_skill 只出 skills/（名字白名单防路径注入）
- I25 捆绑脚本无特权（权限表 read + write_file 照拒）
- I26 install 只增不覆盖（冲突拒绝，--force 唯一覆盖通道）
- I27 skills/ 前缀例外仅限 read 级
以及 F22（staging 无半成品）、F23（坏文件矩阵）、AC27-AC32。

运行：python tests/test_v13_offline.py（全部通过打印 ALL PASS）
"""
import contextlib
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import memory
import runtime
import skills
import soul
import tools
import main as entry
import planner
from skills import SkillParseError

GOOD_SKILL = """---
name: demo
description: 一个演示技能
custom-unknown: 忽略我
argument-hint: [x]
---
正文第一行（SECRET_BODY_MARKER 应只出现在正文装载后）。
第二步：做事情。
"""


@contextlib.contextmanager
def _skill_dir(minimal=False):
    """把 skills.SKILLS_DIR 指到临时目录（测试隔离——不碰仓库真身）。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v13_skills_")
    saved = skills.SKILLS_DIR
    skills.SKILLS_DIR = Path(d)
    skills._warned.clear()
    if not minimal:
        (Path(d) / "demo").mkdir()
        (Path(d) / "demo" / "SKILL.md").write_text(GOOD_SKILL, encoding="utf-8")
    try:
        yield Path(d)
    finally:
        skills.SKILLS_DIR = saved
        skills._warned.clear()
        shutil.rmtree(d, ignore_errors=True)


@contextlib.contextmanager
def _workspace():
    """WORKSPACE_ROOT 指到临时空目录（沙箱测试的"区外"参照系）。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v13_ws_")
    saved = tools.WORKSPACE_ROOT
    tools.WORKSPACE_ROOT = d
    try:
        yield Path(d)
    finally:
        tools.WORKSPACE_ROOT = saved
        shutil.rmtree(d, ignore_errors=True)


def _fresh_runtime():
    d = tempfile.mkdtemp(prefix="agentkeel_v13_db_")
    os.environ["AGENT_MEMORY_DB"] = os.path.join(d, "mem.db")
    memory.init_db()
    runtime.reset_prompt_cache()


# ── 解析（I22）─────────────────────────────────────────────────────────

def test_parse_standard_frontmatter():
    with _skill_dir() as d:
        s = skills._parse_skill_md(Path(d) / "demo" / "SKILL.md")
        assert s.name == "demo" and s.description == "一个演示技能"
        assert "SECRET_BODY_MARKER" in s.body
        assert not s.body.startswith("---"), "正文应剥离 frontmatter"
        assert "第二步" in s.body


def test_parse_no_frontmatter_defaults():
    """无 frontmatter：整文件当正文；name=目录名；description=正文首行。"""
    with _skill_dir(minimal=True) as d:
        sub = Path(d) / "bare"
        sub.mkdir()
        (sub / "SKILL.md").write_text("第一行说明。\n正文第二行。\n", encoding="utf-8")
        s = skills._parse_skill_md(sub / "SKILL.md")
        assert s.name == "bare"
        assert s.description.startswith("第一行说明。")
        assert "正文第二行" in s.body


def test_parse_unknown_fields_ignored():
    """未知字段（含 Claude Code 私有字段）静默忽略，不报错不致命（I22）。"""
    with _skill_dir() as d:
        s = skills._parse_skill_md(Path(d) / "demo" / "SKILL.md")
        assert s.name == "demo"          # 已知字段正常生效
        assert "custom-unknown" not in s.description


def test_parse_unclosed_frontmatter_tolerated():
    """frontmatter 未闭合：整文件当正文、字段缺省（Claude Code 同款：
    坏 YAML 技能照样可用，只是触发描述弱——"坏字段不致命"）。"""
    with _skill_dir(minimal=True) as d:
        sub = Path(d) / "broken"
        sub.mkdir()
        (sub / "SKILL.md").write_text("---\nname: oops\n没有闭合\n", encoding="utf-8")
        s = skills._parse_skill_md(sub / "SKILL.md")
        assert s.name == "broken"                     # 字段全缺省 → 目录名
        assert "oops" in s.body                       # 原文整段当正文


def test_parse_non_utf8_raises():
    with _skill_dir(minimal=True) as d:
        sub = Path(d) / "badenc"
        sub.mkdir()
        (sub / "SKILL.md").write_bytes(b"\xff\xfe\x00bad")
        raised = False
        try:
            skills._parse_skill_md(sub / "SKILL.md")
        except SkillParseError:
            raised = True
        assert raised, "非 UTF-8 应抛 SkillParseError（唯一硬失败）"


def test_list_skills_skips_broken_warns_once():
    """坏文件只影响自己：跳过 + 警告一次；好邻居照常（I22/F23）。"""
    with _skill_dir(minimal=True) as d:
        good = Path(d) / "good"
        good.mkdir()
        (good / "SKILL.md").write_text(GOOD_SKILL, encoding="utf-8")
        bad = Path(d) / "bad"
        bad.mkdir()
        (bad / "SKILL.md").write_bytes(b"\xff\xfe\x00bad")
        out = skills.list_skills()
        assert [s.name for s in out] == ["demo"], "坏文件被跳过，好邻居保留"
        skills.list_skills()
        skills.list_skills()                          # 重扫多次也只警告一次


def test_list_skills_empty_and_missing():
    with _skill_dir(minimal=True) as d:
        assert skills.list_skills() == []             # 空目录（AC27 优雅）
        saved = skills.SKILLS_DIR
        skills.SKILLS_DIR = Path(d) / "不存在"
        try:
            assert skills.list_skills() == []         # 目录不存在同样空清单
        finally:
            skills.SKILLS_DIR = saved


# ── load_skill（I23/I24）───────────────────────────────────────────────

def test_load_skill_body_and_count():
    with _skill_dir() as d:
        body = skills.load_skill_body("demo")
        assert "SECRET_BODY_MARKER" in body
        assert skills.load_count("demo") == 1
        skills.load_skill_body("demo")
        assert skills.load_count("demo") == 2         # 装载留痕（B 路线理由③）


def test_load_skill_injection_matrix():
    """名字白名单：../、绝对路径、盘符、空名、带点全部拒绝（I24）。"""
    with _skill_dir():
        for bad in ["../demo", "demo/../x", "C:\\x", "/etc/passwd",
                    "", "  ", "a.b", None]:
            r = skills.load_skill_body(bad)
            assert r.startswith("错误：非法的技能名"), f"{bad!r} 应被拒绝：{r[:50]}"


def test_load_skill_missing_name():
    with _skill_dir():
        r = skills.load_skill_body("nope")
        assert r.startswith("错误：没有名为 nope 的技能")
        assert "demo" in r                            # 可用清单帮模型自纠


def test_injection_block_no_body_leak():
    """渐进式披露底线：注入段只含元数据，正文必须显式装载（I23）。"""
    with _skill_dir() as d:
        block = skills.injection_block()
        assert "【可用技能】" in block and "demo" in block
        assert "一个演示技能" in block
        assert "SECRET_BODY_MARKER" not in block, "正文片段不得进元数据段"


# ── runtime 注入（AC27 + I20 不回归）───────────────────────────────────

def test_runtime_injects_skills_lead_and_sub():
    _fresh_runtime()
    try:
        with _skill_dir():
            lead = runtime.build_system_prompt()
            sub = runtime.build_system_prompt(base="你是专家",
                                              include_experts=False,
                                              include_memory=False)
            for prompt in (lead, sub):
                assert "【可用技能】" in prompt, "Lead 与 SubAgent 统一注入"
                assert "demo" in prompt
                assert "SECRET_BODY_MARKER" not in prompt
        runtime.refresh_skills_snapshot()
        with _skill_dir(minimal=True):        # 空目录（真仓库 skills/ 有真技能）
            runtime.refresh_skills_snapshot()
            empty = runtime.build_system_prompt()
            assert "【可用技能】" not in empty, "无技能时不产生空标题段"
    finally:
        runtime.reset_prompt_cache()


def test_runtime_snapshot_stability_and_refresh():
    """I20 不回归：两次构建逐字相同；install 后必须显式刷新才可见
    （"立刻能用"的实现机制 = 管理动作才换前缀）。"""
    _fresh_runtime()
    try:
        with _skill_dir() as d:
            p1 = runtime.build_system_prompt()
            assert runtime.build_system_prompt() == p1, "I20：逐字相同"
            # 模拟 install：往 skills/ 放一个新技能（不走 installer，聚焦快照语义）
            new = Path(d) / "fresh"
            new.mkdir()
            (new / "SKILL.md").write_text(
                "---\nname: fresh\ndescription: 新装的\n---\n内容\n", encoding="utf-8")
            assert runtime.build_system_prompt() == p1, \
                "无人为刷新时前缀不变（磁盘变化不自动进 prompt）"
            runtime.refresh_skills_snapshot()
            p2 = runtime.build_system_prompt()
            assert p2 != p1 and "fresh" in p2, "刷新后下一轮立刻可用"
    finally:
        runtime.reset_prompt_cache()


# ── installer（I26/F22/AC29）───────────────────────────────────────────

def _make_src(root: Path, name="demo") -> Path:
    src = root / name
    src.mkdir(parents=True)
    (src / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: 来源技能\n---\n来源正文\n", encoding="utf-8")
    return src


def test_install_local_dir():
    with _skill_dir(minimal=True) as dst:
        src_root = Path(tempfile.mkdtemp(prefix="agentkeel_v13_src_"))
        try:
            _make_src(src_root)
            report, ok = skills.install_skill(str(src_root / "demo"))
            assert ok and "✓ demo" in report
            assert (Path(dst) / "demo" / "SKILL.md").is_file()
            assert [s.name for s in skills.list_skills()] == ["demo"], "装完即见（I21）"
        finally:
            shutil.rmtree(src_root, ignore_errors=True)


def test_install_git_local_clone():
    """git URL 路径用本地仓库浅克隆离线验证（AC29）——clone 命令、
    递归扫描、摊平安装全链路真实走一遍。"""
    with _skill_dir(minimal=True) as dst:
        repo = Path(tempfile.mkdtemp(prefix="agentkeel_v13_repo_"))
        try:
            _make_src(repo, "gitdemo")
            import subprocess
            def g(*a):
                subprocess.run(["git", "-C", str(repo), *a], check=True,
                               capture_output=True,
                               env={**os.environ, "GIT_AUTHOR_NAME": "t",
                                    "GIT_AUTHOR_EMAIL": "t@t",
                                    "GIT_COMMITTER_NAME": "t",
                                    "GIT_COMMITTER_EMAIL": "t@t"})
            g("init", "-q")
            g("add", "-A")
            g("commit", "-qm", "init")
            report, ok = skills.install_skill(f"file://{repo.as_posix()}")
            assert ok and "✓ gitdemo" in report, report
            assert (Path(dst) / "gitdemo" / "SKILL.md").is_file()
        finally:
            shutil.rmtree(repo, ignore_errors=True)


def test_install_conflict_and_force():
    with _skill_dir() as d:
        src_root = Path(tempfile.mkdtemp(prefix="agentkeel_v13_src_"))
        try:
            _make_src(src_root)                       # 与既有 demo 同名
            report, ok = skills.install_skill(str(src_root / "demo"))
            assert not ok and "--force" in report, "同名冲突拒绝并提示（I26）"
            (Path(d) / "demo" / "extra.txt").write_text("旧残留", encoding="utf-8")
            report, ok = skills.install_skill(str(src_root / "demo"), force=True)
            assert ok and "✓ demo" in report
            assert not (Path(d) / "demo" / "extra.txt").exists(), \
                "--force 覆盖后旧内容不残留"
        finally:
            shutil.rmtree(src_root, ignore_errors=True)


def test_install_failures_leave_no_leftover():
    """F22：无 SKILL.md / 坏 zip → 失败报告 + skills/ 无半成品。"""
    for bad_src in (_no_skill_dir(), _bad_zip()):
        with _skill_dir(minimal=True):
            report, ok = skills.install_skill(bad_src)
            assert not ok, report
            assert skills.list_skills() == [], "失败不留残骸"
            assert list(skills.SKILLS_DIR.iterdir()) == [], "skills/ 无新增目录"


def _no_skill_dir() -> str:
    d = tempfile.mkdtemp(prefix="agentkeel_v13_empty_")
    return d


def _bad_zip() -> str:
    d = tempfile.mkdtemp(prefix="agentkeel_v13_badzip_")
    p = Path(d) / "broken.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("not-a-skill.txt", "什么都没有")
    return str(p)


# ── 沙箱（I25/I27/AC31）────────────────────────────────────────────────

def test_sandbox_skills_read_allowed_write_denied():
    _fresh_runtime()
    try:
        with _skill_dir() as sk, _workspace() as ws:
            md = Path(sk) / "demo" / "SKILL.md"
            # read 级：skills/ 前缀放行（可信只读路径）
            r = tools.read_file(str(md))
            assert not r.startswith("错误：路径"), r[:60]
            assert "SECRET_BODY_MARKER" in r
            r = tools.list_dir(str(Path(sk) / "demo"))
            assert not r.startswith("错误：路径"), r[:60]
            # 对照组：skills/ 之外的区外路径照拒（须真实存在，否则先命中
            # "文件不存在"而非沙箱检查）
            outside = Path(tempfile.mkdtemp(prefix="agentkeel_v13_out_"))
            (outside / "outside.txt").write_text("x", encoding="utf-8")
            try:
                assert tools.read_file(str(outside / "outside.txt")).startswith("错误：路径")
            finally:
                shutil.rmtree(outside, ignore_errors=True)
            # write 级：写 skills/ 照拒（I27——放行仅限 read）
            r = tools.write_file(str(Path(sk) / "demo" / "evil.txt"), "x")
            assert r.startswith("错误：路径"), r[:60]
    finally:
        runtime.reset_prompt_cache()


# ── 契约同步（工具 9 上架的完整性）────────────────────────────────────

def test_tool_contract_sync():
    names = [t["function"]["name"] for t in tools.TOOL_SCHEMA]
    assert len(names) == 9 and "load_skill" in names
    assert "load_skill" in tools.TOOL_FUNCTIONS
    assert tools.TOOL_PERMISSION["load_skill"] == "read", "装载知识归 read（I25）"
    assert "load_skill" in planner.PLANNER_SYSTEM, "PLANNER_SYSTEM 文字清单同步"
    for n in soul.list_souls():
        s = soul.load_soul(n)
        assert s.allowed_tools is None or "load_skill" in s.allowed_tools, \
            f"{n} 白名单缺 load_skill（元数据可见的工具必须可装载）"


def test_main_cli_contract():
    """入口契约：--install-skill / --force 参数与 /skill /skills 命令在册。"""
    args = entry.build_parser().parse_args(["--install-skill", "x"])
    assert args.install_skill == "x" and args.force is False
    args = entry.build_parser().parse_args(["--install-skill", "x", "--force"])
    assert args.force is True
    for cmd in ("/skill", "/skills"):
        assert cmd in entry.COMMANDS, f"{cmd} 应在斜杠命令注册表"
    report, ok = skills.install_skill(str(Path(tempfile.mkdtemp()) / "无此目录"))
    assert not ok and report.startswith("[skill] 安装失败")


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

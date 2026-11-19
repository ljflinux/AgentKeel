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

审计轮补充（v0.13 patch）：F24 绝对路径 `..` 沙箱逃逸（读写双向 +
skills 前缀变体 + 检查顺序防存在性探针）、F25 不可读 SKILL.md（同名
目录/BOM/空文件）、F26 installer 裸异常通道与 --force 回滚、可用清单 =
可装载清单、/skill install 参数解析契约。

运行：python tests/test_v13_offline.py（全部通过打印 ALL PASS）
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import commands as commands_mod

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


class _Rec:
    """确认回调记录器：allow=False 一律拒绝，calls 留痕供断言。"""

    def __init__(self, allow=False):
        self.calls = []
        self.allow = allow

    def __call__(self, description, name="", arguments=None):
        self.calls.append(description)
        return self.allow


@contextlib.contextmanager
def _skill_dir(minimal=False):
    """把 skills.SKILLS_DIR 指到临时目录（测试隔离——不碰仓库真身）。"""
    d = tempfile.mkdtemp(prefix="agentkeel_v13_skills_")
    saved = skills.SKILLS_DIR
    skills.SKILLS_DIR = Path(d)
    skills._warned.clear()
    skills._load_counts.clear()
    if not minimal:
        (Path(d) / "demo").mkdir()
        (Path(d) / "demo" / "SKILL.md").write_text(GOOD_SKILL, encoding="utf-8")
    try:
        yield Path(d)
    finally:
        skills.SKILLS_DIR = saved
        skills._warned.clear()
        skills._load_counts.clear()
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


def test_parse_unreadable_md_raises():
    """F25（审计轮）：SKILL.md 是同名目录（或权限不可读）→ IO 层失败也归
    SkillParseError，list_skills 跳过而不是带崩启动。"""
    with _skill_dir(minimal=True) as d:
        sub = Path(d) / "dirish"
        (sub / "SKILL.md").mkdir(parents=True)        # 目录冒充 SKILL.md
        raised = False
        try:
            skills._parse_skill_md(sub / "SKILL.md")
        except SkillParseError:
            raised = True
        assert raised, "不可读的 SKILL.md 应抛 SkillParseError 而非裸 OSError"


def test_parse_bom_tolerated():
    """审计轮：Windows 记事本默认写 BOM——utf-8-sig 解码后 frontmatter
    照常识别，正文不含 BOM 残留。"""
    with _skill_dir(minimal=True) as d:
        sub = Path(d) / "bommy"
        sub.mkdir()
        (sub / "SKILL.md").write_bytes(
            b"\xef\xbb\xbf" + GOOD_SKILL.encode("utf-8"))
        s = skills._parse_skill_md(sub / "SKILL.md")
        assert s.name == "demo" and s.description == "一个演示技能"
        assert "SECRET_BODY_MARKER" in s.body


def test_parse_empty_file():
    """0 字节 SKILL.md：合法的极端形态——名字取目录名，正文/描述为空。"""
    with _skill_dir(minimal=True) as d:
        sub = Path(d) / "voidish"
        sub.mkdir()
        (sub / "SKILL.md").write_bytes(b"")
        s = skills._parse_skill_md(sub / "SKILL.md")
        assert s.name == "voidish" and s.body == "" and s.description == ""


def test_parse_description_capped():
    """审计轮：frontmatter description 设 1024 上限——它是唯一常驻
    system prompt 的内容，超长就是吃预算。"""
    with _skill_dir(minimal=True) as d:
        sub = Path(d) / "windbag"
        sub.mkdir()
        (sub / "SKILL.md").write_text(
            "---\nname: windbag\ndescription: " + "长" * 2000 + "\n---\n正文\n",
            encoding="utf-8")
        s = skills._parse_skill_md(sub / "SKILL.md")
        assert len(s.description) <= 1024


def test_list_skills_skips_broken_warns_once():
    """坏文件只影响自己：跳过 + 警告一次；好邻居照常（I22/F23）。
    审计轮把警告断言做实：重扫三次，stdout 里恰好一条警告。"""
    with _skill_dir(minimal=True) as d:
        good = Path(d) / "good"
        good.mkdir()
        (good / "SKILL.md").write_text(GOOD_SKILL, encoding="utf-8")
        bad = Path(d) / "bad"
        bad.mkdir()
        (bad / "SKILL.md").write_bytes(b"\xff\xfe\x00bad")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            out = skills.list_skills()
            skills.list_skills()
            skills.list_skills()                      # 重扫多次也只警告一次
        assert [s.name for s in out] == ["demo"], "坏文件被跳过，好邻居保留"
        warns = [ln for ln in buf.getvalue().splitlines() if "跳过损坏" in ln]
        assert len(warns) == 1, f"警告应恰好一次，实得 {len(warns)} 条"


def test_list_skills_skips_unloadable_names():
    """可用清单 = 可装载清单（审计轮）：手工拷进来的目录名含空格或超
    64 字符 → 不进清单（否则模型按清单装载会被白名单拒绝）。"""
    with _skill_dir(minimal=True) as d:
        for name in ("bad name", "a" * 65):
            sub = Path(d) / name
            sub.mkdir()
            (sub / "SKILL.md").write_text("正文\n", encoding="utf-8")
        good = Path(d) / "goodone"
        good.mkdir()
        (good / "SKILL.md").write_text(GOOD_SKILL, encoding="utf-8")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            out = skills.list_skills()
        # goodone 的 frontmatter name 是 demo（frontmatter 优先，I22）
        assert [s.name for s in out] == ["demo"], "装不上的名字不进清单"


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


def test_load_via_execute_tool_no_confirm():
    """AC28（审计轮）：走 execute_tool 真实收口装载——read 级直通，
    确认回调一次都不被触达；计数照常留痕。"""
    with _skill_dir() as sk:
        rec = _Rec(allow=False)
        r = tools.execute_tool("load_skill", {"name": "demo"}, confirm=rec)
        assert "SECRET_BODY_MARKER" in r, r[:80]
        assert skills.load_count("demo") == 1
        assert rec.calls == [], "read 级装载不得触发确认门"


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


def test_install_zip_success():
    """zip 通道成功路径（审计轮补）：压缩包里的技能文件夹摊平落位。"""
    with _skill_dir(minimal=True) as dst:
        src_root = Path(tempfile.mkdtemp(prefix="agentkeel_v13_zip_"))
        try:
            zpath = src_root / "pack.zip"
            with zipfile.ZipFile(zpath, "w") as z:
                z.writestr("zskill/SKILL.md",
                           "---\nname: zskill\ndescription: 压缩包技能\n---\n正文\n")
            report, ok = skills.install_skill(str(zpath))
            assert ok and "✓ zskill" in report, report
            assert (Path(dst) / "zskill" / "SKILL.md").is_file()
        finally:
            shutil.rmtree(src_root, ignore_errors=True)


def test_install_multi_skill_repo():
    """一个仓库 N 个技能全装（审计轮补）：递归扫描 + 各自落位。"""
    with _skill_dir(minimal=True) as dst:
        src_root = Path(tempfile.mkdtemp(prefix="agentkeel_v13_multi_"))
        try:
            _make_src(src_root, "alpha")
            _make_src(src_root, "beta")
            (src_root / "stray.txt").write_text("非技能文件", encoding="utf-8")
            report, ok = skills.install_skill(str(src_root))
            assert ok, report
            assert "✓ alpha" in report and "✓ beta" in report
            assert (Path(dst) / "alpha" / "SKILL.md").is_file()
            assert (Path(dst) / "beta" / "SKILL.md").is_file()
        finally:
            shutil.rmtree(src_root, ignore_errors=True)


def test_install_repo_root_excludes_git():
    """F26（审计轮）：仓库根目录即技能的安装源会把 .git/ 一起带进来——
    落位时剥掉，版本库不进技能目录。"""
    with _skill_dir(minimal=True) as dst:
        src_root = Path(tempfile.mkdtemp(prefix="agentkeel_v13_root_"))
        try:
            (src_root / "SKILL.md").write_text(
                "---\nname: rooted\ndescription: 根目录即技能\n---\n正文\n",
                encoding="utf-8")
            gitdir = src_root / ".git"
            gitdir.mkdir()
            (gitdir / "HEAD").write_text("ref: refs/heads/main", encoding="utf-8")
            report, ok = skills.install_skill(str(src_root))
            assert ok and "✓ rooted" in report, report
            installed = Path(dst) / "rooted"
            assert (installed / "SKILL.md").is_file()
            assert not (installed / ".git").exists(), ".git 不应随技能落位"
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
            assert not (Path(dst) / "gitdemo" / ".git").exists(), \
                "克隆来的版本库元数据不随技能落位"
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


def test_install_force_failure_restores_old():
    """I26 收紧（审计轮 F26）：--force 落位在最后一步失败 → 旧内容从
    staging 搬回，覆盖通道失败不丢旧；失败以 ✗ 记入报告而非裸异常。"""
    with _skill_dir() as d:
        (Path(d) / "demo" / "extra.txt").write_text("旧内容", encoding="utf-8")
        src_root = Path(tempfile.mkdtemp(prefix="agentkeel_v13_src_"))
        try:
            _make_src(src_root)                       # 新内容没有 extra.txt
            real_move = shutil.move

            def boom(src, dst, *a, **k):
                if str(src).endswith(".part"):        # 只在最后归位一步失败
                    raise OSError("模拟归位失败")
                return real_move(src, dst, *a, **k)

            skills.shutil.move = boom                 # shutil 是全局模块，测完恢复
            try:
                report, ok = skills.install_skill(str(src_root / "demo"), force=True)
            finally:
                shutil.move = real_move
            assert not ok and "✗ 拷贝 demo 失败" in report, report
            assert (Path(d) / "demo" / "extra.txt").exists(), "旧内容应被搬回"
            assert [p.name for p in Path(d).iterdir()] == ["demo"], \
                "skills/ 不留 .part 残骸"
        finally:
            shutil.rmtree(src_root, ignore_errors=True)


def test_install_failures_leave_no_leftover():
    """F22：无 SKILL.md / 坏 zip → 失败报告 + skills/ 无半成品。"""
    root = Path(tempfile.mkdtemp(prefix="agentkeel_v13_badsrc_"))
    try:
        empty = root / "empty"
        empty.mkdir()
        badzip = root / "broken.zip"
        with zipfile.ZipFile(badzip, "w") as z:
            z.writestr("not-a-skill.txt", "什么都没有")
        for bad_src in (str(empty), str(badzip)):
            with _skill_dir(minimal=True):
                report, ok = skills.install_skill(bad_src)
                assert not ok, report
                assert skills.list_skills() == [], "失败不留残骸"
                assert list(skills.SKILLS_DIR.iterdir()) == [], "skills/ 无新增目录"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_install_bad_source_txt():
    """审计轮补：.txt 这类既非目录也非 zip 的源 → 明确报错指向用法。"""
    root = Path(tempfile.mkdtemp(prefix="agentkeel_v13_txt_"))
    try:
        txt = root / "notes.txt"
        txt.write_text("不是技能", encoding="utf-8")
        with _skill_dir(minimal=True):
            report, ok = skills.install_skill(str(txt))
            assert not ok and "不是目录也不是 .zip" in report, report
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_install_empty_source():
    """审计轮补：空源（CLI 传了空串等）→ 友好用法提示，而非含混报错。"""
    with _skill_dir(minimal=True):
        report, ok = skills.install_skill("   ")
        assert not ok and "安装源为空" in report, report


def test_install_long_name_skipped():
    """审计轮：65 字符合法字符的名字 → 安装器拒装（与 list_skills 同一
    标准——装得上的必须也是将来装得出来的，I21）。"""
    src_root = Path(tempfile.mkdtemp(prefix="agentkeel_v13_long_"))
    try:
        name = "a" * 65
        (src_root / name).mkdir(parents=True)
        (src_root / name / "SKILL.md").write_text("正文无frontmatter\n",
                                                  encoding="utf-8")
        with _skill_dir(minimal=True):
            report, ok = skills.install_skill(str(src_root / name))
            assert not ok and "非法或超 64 字符" in report, report
            assert skills.list_skills() == []
    finally:
        shutil.rmtree(src_root, ignore_errors=True)


def test_install_git_failure_hint():
    """clone 失败 → 报告含失败原因 + 镜像/本地兜底提示（F5 哲学）。"""
    saved_run = skills.subprocess.run

    class _R:
        returncode = 1
        stderr = "fatal: unable to access 'https://example.com/x.git/'"
        stdout = ""

    def fake_run(*a, **k):
        return _R()

    skills.subprocess.run = fake_run
    try:
        with _skill_dir(minimal=True):
            report, ok = skills.install_skill("https://github.com/x/y")
            assert not ok, report
            assert "git clone 失败" in report, report
            assert "gitee" in report, "应给出镜像兜底提示"
    finally:
        skills.subprocess.run = saved_run


def test_install_git_missing_binary():
    """git 未安装（FileNotFoundError）→ 指路装 git / 换本地通道，不裸崩。"""
    saved_run = skills.subprocess.run

    def fake_run(*a, **k):
        raise FileNotFoundError("[WinError 2] 系统找不到指定的文件。")

    skills.subprocess.run = fake_run
    try:
        with _skill_dir(minimal=True):
            report, ok = skills.install_skill("https://github.com/x/y")
            assert not ok and "找不到 git 命令" in report, report
    finally:
        skills.subprocess.run = saved_run


def test_install_ssh_and_git_protocol_routed():
    """审计轮补：ssh://、git://、git@ 三种写法都归 git 通道（此前
    ssh:// 会被误当本地目录，报"找不到安装源"）。"""
    saved_run = skills.subprocess.run

    class _R:
        returncode = 1
        stderr = "fake: routed-test"
        stdout = ""

    skills.subprocess.run = lambda *a, **k: _R()
    try:
        with _skill_dir(minimal=True):
            for src in ("git@github.com:x/y.git", "ssh://git@host/x/y",
                        "git://host/x/y"):
                report, ok = skills.install_skill(src)
                assert "git clone 失败" in report, f"{src} 应走 git 通道：{report}"
    finally:
        skills.subprocess.run = saved_run


# ── 沙箱（I25/I27/AC31 + F24 审计轮）──────────────────────────────────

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


def test_sandbox_dots_escape_absolute():
    """F24（审计轮）：绝对路径内嵌 `..` ——Path 构造不折叠、relative_to
    是纯词法匹配，修复前能骗过校验、OS 层 open 时才解析。读、写双向 +
    skills 前缀变体全部必须被拦。"""
    with _workspace() as ws:
        outside = Path(tempfile.mkdtemp(prefix="agentkeel_v13_out_"))
        secret = outside / "secret.txt"
        secret.write_text("TOP_SECRET", encoding="utf-8")
        try:
            # 词法上落在 ws 前缀内（ws\sub\..\.. ），实际解析到区外
            trick = str(ws / "sub" / ".." / ".." / outside.name / "secret.txt")
            r = tools.read_file(trick)
            assert r.startswith("错误：路径"), f"`..` 逃逸读应被拦：{r[:60]}"
            assert secret.read_text(encoding="utf-8") == "TOP_SECRET", \
                "区外文件不得被读改动"
            r = tools.write_file(trick, "evil")
            assert r.startswith("错误：路径"), f"`..` 逃逸写应被拦：{r[:60]}"
            assert secret.read_text(encoding="utf-8") == "TOP_SECRET", \
                "区外文件不得被写入"
        finally:
            shutil.rmtree(outside, ignore_errors=True)
    # skills 前缀变体：allow_skills 的放行分支同样只认 resolve 后的真身
    with _workspace() as ws:
        container = Path(tempfile.mkdtemp(prefix="agentkeel_v13_ctr_"))
        sk = container / "skills"
        (sk / "demo").mkdir(parents=True)
        (sk / "demo" / "SKILL.md").write_text(GOOD_SKILL, encoding="utf-8")
        (container / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")
        saved = skills.SKILLS_DIR
        skills.SKILLS_DIR = sk
        try:
            trick = str(sk / "demo" / ".." / ".." / "secret.txt")
            r = tools.read_file(trick)
            assert r.startswith("错误：路径"), f"skills 前缀 `..` 逃逸应被拦：{r[:60]}"
            assert (container / "secret.txt").read_text(encoding="utf-8") == "TOP_SECRET"
        finally:
            skills.SKILLS_DIR = saved
            shutil.rmtree(container, ignore_errors=True)


def test_sandbox_check_before_existence():
    """审计轮：沙箱校验先于存在性检查——区外不存在的路径报"越界"而非
    "不存在"，否则两种报错差异会变成区外文件布局的探针。"""
    with _workspace() as _:
        outside = Path(tempfile.mkdtemp(prefix="agentkeel_v13_out_"))
        try:
            ghost_file = str(outside / "no_such.txt")
            ghost_dir = str(outside / "no_such_dir")
            r = tools.read_file(ghost_file)
            assert r.startswith("错误：路径") and "不存在" not in r, \
                f"应报越界而非存在性：{r[:60]}"
            r = tools.list_dir(ghost_dir)
            assert r.startswith("错误：路径") and "不存在" not in r, \
                f"应报越界而非存在性：{r[:60]}"
            r = tools.write_file(str(outside / "x.txt"), "v")
            assert r.startswith("错误：路径"), r[:60]
        finally:
            shutil.rmtree(outside, ignore_errors=True)


def test_bash_gate_still_fires():
    """I25（审计轮做实）：技能上下文里的 bash 不因 load_skill 的 read
    放行而越权——危险命令被内核层拦（确认回调根本不被触达），普通命令
    照样过确认门。"""
    with _skill_dir() as sk:
        script = Path(sk) / "demo" / "scripts" / "run.py"
        script.parent.mkdir(parents=True)
        script.write_text("print('hi')", encoding="utf-8")
        # 危险命令：内核安全层直接拒，任何确认级别都不可绕过
        rec = _Rec(allow=True)                        # 就算愿意批准也拦
        r = tools.execute_tool("bash", {"command": "rm -rf /"}, confirm=rec)
        assert "安全拦截" in r, r[:80]
        assert rec.calls == [], "危险命令在确认门之前拦截，回调不得被触达"
        # 普通命令（引用捆绑脚本）：照常过确认门，拒绝则不执行
        rec2 = _Rec(allow=False)
        r = tools.execute_tool("bash", {"command": f"python {script}"},
                               confirm=rec2)
        assert "用户拒绝了本次 bash 操作" in r, r[:80]
        assert len(rec2.calls) == 1, "普通 bash 必须经确认门"


# ── 入口契约（工具 9 上架 + /skill install 参数解析）───────────────────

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


def test_planner_prompt_merges_overlapping_steps():
    """v0.17 patch（素材库 5.10.8 复跑）：PLANNER_SYSTEM 必须教粒度收紧
    ——同主题多问合并为一步。实测拆 5 步里"查询+核验""酒店+报价"两两
    重叠，4 个冷启动各自重新下载/重新解析，22m48s 里纯冷启动重复劳动
    估 8-10 分钟。红态：对旧文案证 FAIL。"""
    assert "合并" in planner.PLANNER_SYSTEM, "缺同主题多问合并指引"
    assert "冷启动" in planner.PLANNER_SYSTEM, "缺拆细代价的说明"


def test_main_cli_contract():
    """入口契约：--install-skill / --force 参数与 /skill /skills 命令在册。"""
    args = entry.build_parser().parse_args(["--install-skill", "x"])
    assert args.install_skill == "x" and args.force is False
    args = entry.build_parser().parse_args(["--install-skill", "x", "--force"])
    assert args.force is True
    for cmd in ("/skill", "/skills"):
        assert cmd in commands_mod.COMMANDS, f"{cmd} 应在斜杠命令注册表"
    ghost = str(Path(tempfile.gettempdir()) / "agentkeel_v13_no_such_src")
    report, ok = skills.install_skill(ghost)
    assert not ok and report.startswith("[skill] 安装失败")


def test_parse_skill_install_arg():
    """审计轮：/skill install 参数解析契约——--force 按整词识别（修复
    str.replace 子串误伤），空源/坏用法给可读错误。"""
    P = commands_mod._parse_skill_install_arg
    assert P("install ./x") == ("./x", False, "")
    assert P("install ./x --force") == ("./x", True, "")
    assert P("install --force ./x") == ("./x", True, ""), "--force 位置无关"
    # 子串误伤回归：路径恰好含 "--force" 前缀时不该被篡改
    assert P(r"install D:\tmp\--forced") == (r"D:\tmp\--forced", False, "")
    src, force, err = P("install --force")
    assert err and "为空" in err and not src, "只有旗标没有源 → 空源错误"
    for bad in ("install", "remove x", ""):
        src, force, err = P(bad)
        assert err and "用法" in err, f"{bad!r} 应报用法错误"


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  PASS  {name}")
            except Exception as e:            # 审计轮：非断言失败也要数出来
                failed += 1
                print(f"  FAIL  {name}: {type(e).__name__}: {e}")
    print("ALL PASS" if not failed else f"{failed} FAILED")
    sys.exit(1 if failed else 0)

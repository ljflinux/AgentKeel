"""Skills 能力层（v0.13）——Anthropic 开放标准的"知识胶囊"。

生态定位（对照 souls/ 与 extensions，图书叙事的三件套分工）：
- souls/     回答"你是谁"——角色 system prompt，启动即全量注入（静态知识）
- skills/    回答"这类事怎么做"——SOP 知识包，元数据常驻、正文按需（动态知识）
- extensions 宿主进程跑代码（注册新能力/保护秘密）；skill 由模型经工具
  按需装载知识——一句话分工：**Extension 是动词，Skill 是菜谱**

三个机制（SPEC §4-16/17，2026-10 调研三家后定稿）：

1. 渐进式披露三级：元数据（name+description，几十字/个）常驻 system
   prompt → load_skill 载正文（几千字按需）→ 捆绑资源按需读/跑。与 5.2
   预算管理同一哲学：上下文是最贵的资源。
2. 安装态 = 文件系统：skills/<name>/SKILL.md 存在即安装，删文件夹即
   卸载——无注册表、无隐藏状态（I21）。生态流通的"标准货币"就是一个
   含 SKILL.md 的文件夹，接住它即兼容官方市场 / skills.sh / 手动拷贝
   全部产物。
3. 宽容解析：只认开放标准 6 字段，未知字段静默忽略；name 缺省 = 目录名、
   description 缺省 = 正文首行；单个坏文件跳过 + 警告不拖垮启动（I22）。
   与 soul.py 相反的容错哲学：**Soul 是自己人 fail-fast，Skill 是外人
   宽容收**——社区 skill 的格式参差是常态不是异常。

目录布局：skills/<name>/SKILL.md（平铺一层，Claude Code 个人级同款约束；
installer 从仓库装时会递归扫描并把每个 skill 摊平到这一层）。
"""
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

SKILLS_DIR = Path(__file__).parent / "skills"

# 开放标准（agentskills.io）认可的字段为 name/description/license/
# compatibility/metadata/allowed-tools；Claude Code 的私有扩展字段
# （argument-hint/disable-model-invocation 等）不在其列。审计轮移除了
# 无人引用的 STANDARD_FIELDS 常量——"未知字段一律忽略"（I22）不需要
# 白名单，留注释留档即可。

# 安装名/装载名的合法字符（对齐 soul.load_soul 的路径注入防护）：
# 只允许字母数字、连字符、下划线——杜绝 ../、绝对路径、盘符等一切越狱
_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class SkillParseError(Exception):
    """单个 SKILL.md 无法解析（编码坏等）。宽容哲学：调用方跳过即可，
    不允许它影响其余 skill 与主流程（I22）。"""


@dataclass
class Skill:
    """一个技能的元数据 + 正文。dir 是落盘位置（安装态事实源）。"""
    name: str          # 身份名：frontmatter name 优先，缺省 = 目录名
    description: str   # 一句话说明：注入 system prompt 的全部内容
    dir: Path          # 技能目录（SKILL.md 所在处）
    body: str          # SKILL.md 正文（剥掉 frontmatter）——load_skill 的返回


def _parse_skill_md(md_path: Path) -> Skill:
    """解析一个 SKILL.md（宽容模式，永不抛除 SkillParseError 以外的异常）。

    frontmatter 规则（对齐 Claude Code 实测行为）：
    - 首行是 --- 且有闭合 --- → 提取 key: value 单行字段；未知字段忽略
    - frontmatter 未闭合 / 行内缺冒号等坏格式 → 整个文件当正文、字段全缺省
      （技能照样可用，只是触发描述弱——"能装尽装，坏字段不致命"）
    - 非 UTF-8 / IO 层不可读（权限、SKILL.md 是同名目录等）→ SkillParseError
      （唯一硬失败类；审计轮 F25：此前只接 UnicodeDecodeError，一个名为
      SKILL.md 的目录就够让 list_skills 带崩启动）
    """
    try:
        # utf-8-sig：剥掉 Windows 记事本默认写入的 BOM——否则首行是
        # "﻿---"，frontmatter 检测直接失手（审计轮）
        text = md_path.read_bytes().decode("utf-8-sig")
    except OSError as e:
        raise SkillParseError(f"文件不可读：{e}")
    except UnicodeDecodeError as e:
        raise SkillParseError(f"非 UTF-8 编码：{e}")

    meta: dict[str, str] = {}
    body = text.strip()
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":          # 闭合 → 提取字段
                for ln in lines[1:i]:
                    ln = ln.strip()
                    if ln and not ln.startswith("#") and ":" in ln:
                        k, _, v = ln.partition(":")
                        meta[k.strip().lower()] = v.strip()
                body = "\n".join(lines[i + 1:]).strip()
                break
        # 循环走完没找到闭合 → 不 break，body 保持全文（字段全缺省）

    # name：frontmatter 优先、目录名兜底；非法字符时回退目录名
    #（目录名由安装器保证合法，恒可用）
    name = meta.get("name", "").strip()
    if not _NAME_RE.match(name):
        name = md_path.parent.name
    # description：frontmatter 优先、正文首个非空行兜底（截 100 字）。
    # frontmatter 侧也设上限（1024，对齐官方建议）：description 是唯一
    # 常驻 system prompt 的内容，超长就是吃预算（审计轮补的防线）
    description = meta.get("description", "").strip()[:1024]
    if not description:
        for ln in body.splitlines():
            if ln.strip():
                description = ln.strip()[:100] + ("…" if len(ln.strip()) > 100 else "")
                break
    return Skill(name=name, description=description,
                 dir=md_path.parent, body=body)


# 损坏文件警告的去重集合（按路径）——list_skills 每次 load_skill 都会
# 重扫（磁盘是事实源），警告只报一次，不刷屏
_warned: set[Path] = set()

# load_skill 装载计数（进程内）——/skills 报表用。"装载知识值得留痕"
# 的最小实现：专用工具的调用天然可观测，这正是 B 路线的第三个理由
_load_counts: dict[str, int] = {}


def list_skills() -> list[Skill]:
    """扫描 skills/ 目录，返回全部可用技能（按名字排序）。

    坏文件跳过 + 警告一次（I22/F23）：一个损坏的 SKILL.md 只影响自己，
    其余技能与启动主流程照常。目录不存在 = 空清单，不报错（AC27）。
    """
    if not SKILLS_DIR.is_dir():
        return []
    out: list[Skill] = []
    for md in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        try:
            s = _parse_skill_md(md)
        except SkillParseError as e:
            if md not in _warned:
                _warned.add(md)
                print(f"[skills] 警告：跳过损坏的技能文件 {md}（{e}）")
            continue
        # 可用清单 = 可装载清单（审计轮）：手工拷进来的目录名可能含非法
        # 字符或超长（开放标准上限 64）。装不上的就不进元数据清单，免得
        # 模型按清单 load_skill 却被字符白名单拒之门外
        if not _NAME_RE.match(s.name) or len(s.name) > 64:
            if md not in _warned:
                _warned.add(md)
                print(f"[skills] 警告：跳过技能名非法或超 64 字符的目录 "
                      f"{md.parent.name!r}")
            continue
        out.append(s)
    return sorted(out, key=lambda s: s.name)


def load_skill_body(name: str) -> str:
    """load_skill 工具的本体：按名字装载技能正文（渐进式披露第二级）。

    name 走与 soul.load_soul 同款的字符白名单（I24）——路径注入在进门
    处就被拒绝，不存在"拼出 skills/ 之外的路径"的可能。查找基于
    list_skills 的扫描结果而非直接拼路径：frontmatter name 与目录名
    不一致时以 frontmatter 为准（身份名），目录位置由扫描结果给出。
    返回文案给模型（F5 哲学：错误是信息不是异常）。
    """
    name = (name or "").strip()
    if not name or not _NAME_RE.match(name):
        return f"错误：非法的技能名 {name!r}（只允许字母数字、连字符、下划线）"
    for s in list_skills():
        if s.name == name:
            _load_counts[name] = _load_counts.get(name, 0) + 1
            return f"【技能说明书：{name}】\n\n{s.body}"
    avail = ", ".join(s.name for s in list_skills()) or "（无）"
    return f"错误：没有名为 {name} 的技能（可用：{avail}）"


def load_count(name: str) -> int:
    """本进程内某技能被装载的次数（/skills 报表用）。"""
    return _load_counts.get(name, 0)


def injection_block() -> str:
    """渐进式披露第一级：元数据段，由 runtime 注入 system prompt。

    Lead 与 SubAgent 统一全量注入（v0.13 设计决策：元数据几十字/个，
    全量注入即预算管理；不做按 soul 过滤）。目录为空返回空串——环境块
    相应少一节，不产生空标题。

    生产做法注释留档：Claude Code 给技能列表设"上下文窗口 1%"的字符
    预算，溢出时按 LRU 逐出描述（skillListingBudgetFraction）；技能
    数量大的部署应照此裁剪，教学项目不做。
    """
    items = list_skills()
    if not items:
        return ""
    lines = ["【可用技能】（以下是技能目录的元数据；完整说明书按需装载）"]
    for s in items:
        lines.append(f"- {s.name}: {s.description}")
    lines.append("任务与某技能相关时，先调 load_skill(技能名) 读取完整说明书"
                 "再动手；说明书里提到的捆绑文件用 read_file 读取、捆绑脚本"
                 "用 bash 运行。")
    return "\n".join(lines)


# ════════════════════════════════════════════════════════════════════════
# installer（v0.13）：搬运工 + 扫描器
#
# 定位：不自建市场——市场（官方 plugin 市场 / skills.sh）只是发现与分发
# 渠道，三条安装路径殊途同归到"文件夹落盘"。本安装器接住所有渠道产物：
# 本地目录 / 本地 zip / git URL（浅克隆），递归扫 SKILL.md（一个仓库拖
# N 个技能就全装），摊平到 skills/<name>/ 一层。
#
# 半成品防护（F22）：一切先装进临时 staging，扫描确认有货、逐个拷贝
# 成功后才碰 skills/；任何失败清理 staging 不留残骸。同名冲突拒绝
# （I26），--force 是唯一覆盖通道且旧内容在新内容就绪后才删除。
# ════════════════════════════════════════════════════════════════════════

class InstallError(Exception):
    """安装源不可达/损坏——错误信息直接面向用户（含下一步提示）。"""


def _fetch(source: str, staging: Path) -> str:
    """把安装源取到 staging/src（或 staging/repo），返回来源描述。

    三种输入自动识别：本地 .zip / git URL（浅克隆）/ 本地目录。
    git clone 走外部命令——任何 git host 都能用（GitHub 慢可换 gitee
    镜像，对国内网络友好）；clone 失败的提示里写明这两条兜底路。
    """
    s = source.strip()
    if not s:
        raise InstallError("安装源为空——用法：/skill install <目录 | .zip | git URL>")
    if s.lower().endswith(".zip"):
        p = Path(s).expanduser()
        if not p.is_file():
            raise InstallError(f"找不到 zip 文件：{p}")
        try:
            with zipfile.ZipFile(p) as z:
                z.extractall(staging / "src")
            # zipfile.extract 自带路径净化（剥绝对路径、丢弃 .. 成员），
            # 恶意 zip 的逃逸风险由标准库兜住——教学项目不再加第二道
        except zipfile.BadZipFile as e:
            raise InstallError(f"zip 文件损坏：{e}")
        except OSError as e:            # 磁盘满/只读/路径过长等 IO 层失败（F26）
            raise InstallError(f"zip 解压失败：{e}")
        return f"zip:{p}"
    # ssh://（git@host:path 形式之外的标准写法）与 git:// 协议也归 git 通道
    if re.match(r"^(https?://|file://|ssh://|git://|git@)", s) or s.endswith(".git"):
        repo = staging / "repo"
        try:
            # errors="replace"：clone 的 stderr 混着进度符与任意编码字节，
            # 替换解码保证错误提示永远拼得出来（F5：错误是信息不是异常）
            r = subprocess.run(["git", "clone", "--depth", "1", s, str(repo)],
                               capture_output=True, text=True, errors="replace",
                               timeout=300)
        except FileNotFoundError:
            raise InstallError("找不到 git 命令——请先安装 git 并加入 PATH，"
                               "或改用本地目录 / zip 安装。")
        if r.returncode != 0:
            raise InstallError(
                "git clone 失败：" + (r.stderr.strip().splitlines() or [""])[-1][:300]
                + "\n提示：网络不通时可换镜像地址（如 gitee），"
                  "或先 clone 到本地再用目录路径安装。")
        return f"git:{s}"
    p = Path(s).expanduser()
    if p.is_dir():
        try:
            # 保留源目录名落进 staging（审计轮修）：无 frontmatter 的技能
            # 名兜底取"SKILL.md 所在目录名"，若摊平成 staging/src，直接
            # 指着技能文件夹装就会全部变成叫 "src"
            shutil.copytree(p, staging / "src" / p.name,
                            ignore=shutil.ignore_patterns(".git"))
        except OSError as e:
            raise InstallError(f"复制源目录失败：{e}")
        return f"dir:{p}"
    if p.exists():
        raise InstallError(f"{p} 不是目录也不是 .zip（git 源请给完整 URL）")
    raise InstallError(f"找不到安装源：{s}\n"
                       "提示：支持本地目录、本地 .zip、git URL 三种形式")


def install_skill(source: str, force: bool = False) -> tuple[str, bool]:
    """安装技能：取源 → 递归扫 SKILL.md → 摊平拷进 skills/。

    返回 (报告文本, 是否全部成功)。单个技能冲突/损坏只跳过自己并记入
    报告，不连累其余技能（宽容哲学贯穿安装侧）。任何时刻的失败都不在
    skills/ 留半成品（staging 先行，F22）。
    """
    staging = Path(tempfile.mkdtemp(prefix="agentkeel-skill-"))
    try:
        try:
            src_label = _fetch(source, staging)
        except InstallError as e:
            return f"[skill] 安装失败：{e}", False
        except subprocess.TimeoutExpired:
            return "[skill] 安装失败：git clone 超时（300s）——可换镜像或用本地 zip 兜底。", False

        found = [p for p in staging.rglob("SKILL.md") if ".git" not in p.parts]
        if not found:
            return (f"[skill] 安装失败：{src_label} 里没有找到任何 SKILL.md"
                    "（技能的标准形态是一个含 SKILL.md 的文件夹）。"), False

        lines = [f"[skill] 安装来源 {src_label}，发现 {len(found)} 个技能："]
        ok = True
        for md in sorted(found):
            try:
                s = _parse_skill_md(md)
            except SkillParseError as e:
                lines.append(f"  ✗ 跳过 {md.parent.name}：{e}")
                ok = False
                continue
            if not _NAME_RE.match(s.name) or len(s.name) > 64:
                # 与 list_skills 的可用清单门同一标准（审计轮）：装得上的
                # 必须也是将来装得出来的，超长名装了也进不了清单（I21）
                lines.append(f"  ✗ 跳过 {md.parent.name}："
                             f"技能名 {s.name!r} 非法或超 64 字符")
                ok = False
                continue
            target = SKILLS_DIR / s.name
            if target.exists() and not force:
                lines.append(f"  ✗ {s.name} 已安装（同名冲突；加 --force 覆盖）")
                ok = False
                continue
            try:
                SKILLS_DIR.mkdir(exist_ok=True)
                # 两步落位（F26 审计轮）：新内容先完整拷进 staging 的 .part
                # （ignore 剥掉 .git——"仓库根目录即技能"的 clone 会把整个
                # 版本库一起带进来），就绪后才动 skills/ 里的旧内容。".part
                # 放在 staging 而非 skills/ 旁"是刻意的：任何失败 skills/
                # 都保持原状，残骸由 finally 统一清扫。
                part = staging / (s.name + ".part")
                shutil.copytree(md.parent, part,
                                ignore=shutil.ignore_patterns(".git"))
                trash = staging / (s.name + ".old")
                if target.exists():      # --force：旧内容挪进 staging（此刻
                    shutil.move(str(target), str(trash))   # 新内容已就绪）
                try:
                    shutil.move(str(part), str(target))
                except Exception:
                    if trash.exists():   # 归位失败→旧内容搬回（I26：覆盖
                        shutil.move(str(trash), str(target))  # 通道不丢旧）
                    raise
            except Exception as e:       # 兜底：落位任何意外只记 ✗ 不带崩安装
                lines.append(f"  ✗ 拷贝 {s.name} 失败：{e}")
                ok = False
                continue
            lines.append(f"  ✓ {s.name} — {s.description}")
        lines.append("[skill] ⚠ 技能是指令+代码：首次使用前建议先读一遍 "
                     "skills/<名字>/ 的内容（尤其 scripts/），确认来源可信。")
        return "\n".join(lines), ok
    finally:
        shutil.rmtree(staging, ignore_errors=True)

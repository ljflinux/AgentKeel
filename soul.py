"""Soul——角色配置的加载与工具过滤（v0.6）。

核心公式（素材库 5.4）：Agent = Soul + Shared Runtime。
runtime（react.py 的循环）是通用的"身体"；Soul 是可替换的"大脑"——
一份 markdown 就定义一个专家，不需要写任何新代码（配置即角色，
7.4 Prompt 资产化的落地形态）。

Soul 文件格式（souls/<name>.md，name = 文件名，单一事实源防不同步）：

    ---
    description: 一句话说明（Lead 选人时看的"简历"）
    tools: [bash, read_file]      # 工具白名单；缺省 = 全部工具
    ---
    正文 = 该角色的 system prompt 主体（角色设定/职责/输出要求）

设计要点：
- frontmatter 只用 YAML 的一个极小子集（单行 key: value + [a, b] 列表），
  手写解析不引 pyyaml——SPEC §9 依赖最小化，且解析器本身是教学素材
- tools 白名单在**两处**强制生效（纵深防御）：
  1. tools_for_soul 裁剪 TOOL_SCHEMA——模型根本看不到未授权工具
  2. execute_tool 的 allowed_tools 硬校验——即使模型幻觉出未授权调用也被拒
"""
import os
from dataclasses import dataclass
from pathlib import Path

from tools import TOOL_FUNCTIONS, TOOL_SCHEMA

SOULS_DIR = Path(__file__).parent / "souls"


@dataclass
class Soul:
    """一个专家角色的全部配置——从一份 markdown 加载，零代码。"""
    name: str                       # 角色名（= 文件名），delegate 的定位依据
    description: str                # 一句话简历：Lead 靠它决定"派谁"
    system: str                     # 角色设定正文：注入 system prompt
    allowed_tools: list[str] | None # 工具白名单；None = 不限（仍会剔除 delegate）


def load_soul(name: str) -> Soul:
    """按名字加载 Soul；文件不存在或格式非法时抛 ValueError。

    name 做了路径注入防护：只允许文件名字符，杜绝 souls/ 之外的读取。
    """
    if not name or any(c in name for c in "/\\:."):
        raise ValueError(f"非法的 Soul 名字：{name!r}")
    path = SOULS_DIR / f"{name}.md"
    if not path.is_file():
        raise ValueError(f"不存在名为 {name} 的 Soul（可用：{list_souls()}）")
    return _parse_soul_file(name, path.read_text(encoding="utf-8"))


def _parse_soul_file(name: str, text: str) -> Soul:
    """解析 markdown：--- 包围的 frontmatter（description/tools）+ 正文。

    格式非法（缺 frontmatter / 缺 description）直接报错——description 是
    Lead 选人的依据，缺失等于"简历空白"，宁可 fail-fast 也不静默降级。
    """
    text = text.strip()
    if not text.startswith("---"):
        raise ValueError(f"Soul 文件 {name}.md 缺少 frontmatter（应以 --- 开头）")
    end = text.find("\n---", 3)
    if end == -1:
        raise ValueError(f"Soul 文件 {name}.md 的 frontmatter 未闭合（缺第二个 ---）")

    header, body = text[3:end].strip(), text[end + 4:].strip()
    description, tools = None, None
    for line in header.splitlines():
        line = line.strip()
        if line.startswith("description:"):
            description = line[len("description:"):].strip()
        elif line.startswith("tools:"):
            raw = line[len("tools:"):].strip().strip("[]")
            tools = [t.strip() for t in raw.split(",") if t.strip()]

    if not description:
        raise ValueError(f"Soul 文件 {name}.md 缺少 description 字段")
    return Soul(name=name, description=description,
                system=body, allowed_tools=tools)


def list_souls() -> list[str]:
    """扫描 souls/ 目录，返回全部角色名（按文件名排序）。"""
    if not SOULS_DIR.is_dir():
        return []
    return sorted(p.stem for p in SOULS_DIR.glob("*.md"))


# ────────────────────────────────────────────────────────────────────────
# 递归深度（v0.9 重开 v0.6 的 open question）：v0.6 硬性 1（SubAgent 不能
# 再派生），v0.9 改为可配深度上限——Lead→PM→专家的分层团队由此成为可能。
# 防失控不需要额外的环检测：pm 派 pm 也会一层层撞到深度上限停下，
# 派生树天然有界（SPEC I12 深度公式）。
# ────────────────────────────────────────────────────────────────────────
DEFAULT_MAX_DEPTH = 2


def max_subagent_depth() -> int:
    """解析 MAX_SUBAGENT_DEPTH（默认 2，最小钳到 1）。

    每次现场读环境变量不缓存——单测 monkeypatch 后立即生效。设 1 即
    完全回到 v0.6 行为（回归测试钉死）。非法值显式告警后回退默认——
    静默回退会让人以为配置生效了（与 MAX_ITERATIONS 同一纪律）。
    """
    raw = os.getenv("MAX_SUBAGENT_DEPTH", "").strip()
    if not raw:
        return DEFAULT_MAX_DEPTH
    try:
        return max(1, int(raw))
    except ValueError:
        print(f"[警告] MAX_SUBAGENT_DEPTH='{raw}' 不是数字，"
              f"用默认 {DEFAULT_MAX_DEPTH}。")
        return DEFAULT_MAX_DEPTH


def tools_for_soul(soul: Soul, depth: int) -> tuple[list, dict]:
    """按 Soul 的白名单裁剪工具双注册表，返回 (schema, functions)。

    depth 是必填参数（不给默认值——深度是运行时事实，静默猜一个容易
    把"该有 delegate 的中层"裁成哑巴、或把"到顶的专家"放成派生者）。
    delegate 保留条件 = I12 深度公式：depth < MAX_SUBAGENT_DEPTH。
    注意对 allowed_tools=None（不限工具）与白名单显式写了 delegate 的
    情形同样生效——到顶就裁，没有例外。
    """
    # v0.15：无白名单 soul 剥离 mcp__*（SubAgent 默认拒绝 MCP——外部
    # server 的工具面不可预知，放权必须显式）；白名单写了 mcp__ 名才放开
    names = set(soul.allowed_tools) if soul.allowed_tools is not None \
        else {n for n in TOOL_FUNCTIONS if not n.startswith("mcp__")}
    if depth >= max_subagent_depth():
        names.discard("delegate")   # 深度到顶：白名单里写了也不给
    schema = [t for t in TOOL_SCHEMA if t["function"]["name"] in names]
    functions = {n: f for n, f in TOOL_FUNCTIONS.items() if n in names}
    return schema, functions

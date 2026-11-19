"""工具集合。

每个工具需要提供：
- 函数本体（实际执行逻辑）
- TOOL_SCHEMA（OpenAI 兼容的 JSON Schema，供 LLM 决定何时调用）
- TOOL_PERMISSION 权限分级（v0.5：read 自动放行 / write、execute 要确认）

新增工具时：
1. 写函数本体
2. 在 TOOL_SCHEMA 加 schema
3. 在 TOOL_FUNCTIONS 注册
4. 在 TOOL_PERMISSION 标注权限级别（新工具默认按最严的 "execute" 对待）
"""
import difflib
import json
import os
import re
import subprocess
from pathlib import Path

import httpx
from dotenv import load_dotenv

import memory   # v0.7：remember/recall 的存储层（纯 sqlite3，无环）
import skills   # v0.13：load_skill 工具本体与 SKILLS_DIR（无环：skills 不反向依赖）

load_dotenv()

# ────────────────────────────────────────────────────────────────────────
# 安全配置：限制 Agent 能访问的根目录
# 留 None 表示不限制（不推荐生产用）
# ────────────────────────────────────────────────────────────────────────
WORKSPACE_ROOT = os.getenv("AGENT_WORKSPACE")  # 例如 D:\VibeCoding\AgentKeel

# L1 源头截断的全局兜底预算（v0.7）：单条工具结果的最大字符数。
# bash 有自己更严的本地预算（2000）；其余工具（如 tavily 理论上可控、
# 但未来工具未必自律）由 execute_tool 收口处统一保证不超过此值
MAX_TOOL_RESULT_CHARS = 4000

# v0.4 移除 get_current_time：日期属于"进程内已知且零成本"的环境事实，
# 改由 runtime.build_system_prompt 在启动时注入 system prompt（SPEC §4-9）。
# 工具应留给进程外的世界事实（网页/天气/文件系统）。


# ────────────────────────────────────────────────────────────────────────
# 工具 1：Tavily 搜索
# ────────────────────────────────────────────────────────────────────────
def tavily_search(query: str, max_results: int = 5) -> str:
    """用 Tavily 搜索 query，返回前 max_results 条结果的标题/URL/摘要。"""
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        return "错误：未配置 TAVILY_API_KEY"

    try:
        resp = httpx.post(
            "https://api.tavily.com/search",
            json={
                "api_key": api_key,
                "query": query,
                "max_results": min(max_results, 10),
                "search_depth": "basic",
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        results = data.get("results", [])
        if not results:
            return f"未找到关于 '{query}' 的搜索结果"

        lines = [f"搜索 '{query}' 的结果（共 {len(results)} 条）：\n"]
        for i, r in enumerate(results, 1):
            lines.append(f"{i}. {r.get('title', '无标题')}")
            lines.append(f"   URL: {r.get('url', '')}")
            content = r.get("content", "")[:300]
            lines.append(f"   摘要: {content}")
            lines.append("")
        return "\n".join(lines)
    except Exception as e:
        return f"Tavily 搜索失败：{e}"


# ────────────────────────────────────────────────────────────────────────
# 工具 2：和风天气（QWeather）当前天气
# ────────────────────────────────────────────────────────────────────────
def _qweather_geo_lookup(city: str, api_key: str, host: str) -> tuple[str, str] | None:
    """把城市名解析为 LocationID，返回 (LocationID, 标准城市名)；失败返回 None。"""
    resp = httpx.get(
        f"https://{host}/geo/v2/city/lookup",
        params={"location": city, "key": api_key, "number": 1, "lang": "zh"},
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") != "200" or not data.get("location"):
        return None
    loc = data["location"][0]
    return loc["id"], loc["name"]


def qweather_now(location: str) -> str:
    """查询 location（城市名，如 '北京'/'上海'）的当前天气。"""
    api_key = os.getenv("QWEATHER_API_KEY")
    host = os.getenv("QWEATHER_API_HOST")
    if not api_key or not host:
        return "错误：未配置 QWEATHER_API_KEY 或 QWEATHER_API_HOST"

    try:
        # 第一步：GeoAPI 把城市名转成 LocationID
        geo = _qweather_geo_lookup(location, api_key, host)
        if geo is None:
            return f"未找到城市 '{location}'"
        loc_id, loc_name = geo

        # 第二步：查询实时天气
        resp = httpx.get(
            f"https://{host}/v7/weather/now",
            params={"location": loc_id, "key": api_key, "lang": "zh"},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != "200":
            return f"和风天气接口返回错误：{data.get('code')}"

        now = data.get("now", {})
        return (
            f"{loc_name} 当前天气：\n"
            f"  温度：{now.get('temp', '?')}°C（体感 {now.get('feelsLike', '?')}°C）\n"
            f"  天气：{now.get('text', '?')}\n"
            f"  风向/风力：{now.get('windDir', '?')} {now.get('windScale', '?')} 级\n"
            f"  湿度：{now.get('humidity', '?')}%\n"
            f"  数据更新时间：{now.get('obsTime', '?')}"
        )
    except Exception as e:
        return f"和风天气查询失败：{e}"


# ────────────────────────────────────────────────────────────────────────
# 工具 3：Windows 列目录（跨平台实现）
# ────────────────────────────────────────────────────────────────────────
def _resolve_path(path: str) -> Path:
    """解析路径：相对路径基于 WORKSPACE_ROOT（若设置），否则基于 cwd。

    审计轮（v0.13 patch）修复 F24：绝对路径也必须 .resolve()。Path 构造
    不折叠 `..`，而下游的沙箱校验（relative_to 前缀匹配）是纯词法的——
    `D:\\ws\\deep\\..\\..\\secret` 能骗过校验，OS 层 open 时才真正解析
    `..`，形成读写越界。resolve() 对不存在的路径同样安全（非严格模式，
    纯词法折叠 + 符号链接展开）。
    """
    p = Path(path).expanduser()
    if not p.is_absolute():
        base = Path(WORKSPACE_ROOT) if WORKSPACE_ROOT else Path.cwd()
        p = base / p
    return p.resolve()


def _ensure_in_workspace(p: Path, allow_skills: bool = False) -> str | None:
    """沙箱校验：p 不在工作区内则返回错误文案，否则返回 None。

    v0.5 从 list_dir/read_file 中提取——write_file 加入后三个文件工具
    共用同一道边界检查，避免三份手抄校验各自漂移（prompt 漂移的教训）。

    v0.13 可信只读路径（I27）：skills/ 目录对 **read 级调用方**（传
    allow_skills=True 的 list_dir/read_file）放行——安装即信任声明，
    捆绑的 reference/资源模型要能读；write_file 不传该参数，写 skills/
    照样拒绝（"安装放行知识，不放行修改"）。例外只此一条前缀，不构成
    第二个工作区。
    """
    if not WORKSPACE_ROOT:
        return None
    try:
        p.relative_to(Path(WORKSPACE_ROOT).resolve())
    except ValueError:
        if allow_skills:
            try:
                p.relative_to(skills.SKILLS_DIR.resolve())
                return None
            except ValueError:
                pass
        return f"错误：路径 {p} 不在工作区 {WORKSPACE_ROOT} 内"
    return None


def list_dir(path: str = ".") -> str:
    """列出 path 下的文件和子目录（不递归）。"""
    try:
        p = _resolve_path(path)
        # 沙箱校验先于存在性检查（F24 审计轮）：顺序反了会让模型按
        # "不存在 vs 越界"两种报错差异枚举区外文件布局
        if err := _ensure_in_workspace(p, allow_skills=True):
            return err
        if not p.exists():
            return f"错误：路径不存在 {p}"
        if not p.is_dir():
            return f"错误：不是目录 {p}"

        entries = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
        if not entries:
            return f"{p} 目录为空"

        lines = [f"{p} 目录内容（共 {len(entries)} 项）：\n"]
        for e in entries:
            if e.is_dir():
                lines.append(f"  📁 <DIR>  {e.name}")
            else:
                try:
                    size = e.stat().st_size
                    lines.append(f"  📄 {size:>10,} B  {e.name}")
                except OSError:
                    lines.append(f"  📄        ?  {e.name}")
        return "\n".join(lines)
    except Exception as e:
        return f"列目录失败：{e}"


# ────────────────────────────────────────────────────────────────────────
# 工具 4：读文件（只读，带行数上限）
# ────────────────────────────────────────────────────────────────────────
# v0.13.1 写前冲突检测：read_file 留下的文件状态快照（resolved path →
# (mtime_ns, size)）。write_file 写前对账，命中"读后被外部改过"就拒绝，
# 逼模型重新读取——观察反馈系统的自动纠错（对照 Claude Code 源码同款
# 机制：记录工具调用前文件系统状态，仅对写操作生效）。用 mtime+size 而
# 非内容哈希：零额外读取成本，教学项目够用。已知边界：bash 改文件追踪
# 不到（快照不更新反而会让下一次 write_file 正确拒绝，安全侧失配）
_READ_SNAPSHOT: dict[str, tuple[int, int]] = {}

# v0.13.1 连续拒绝熔断（软熔断）：确认门拒绝 / 危险命令内核拦截连续计数，
# 任何一次放行的执行即清零。到阈值后拒绝文案升级为"停止重试、向用户求助"
# ——只加重话术不硬断循环：硬熔断要跳过确认门，改变交互语义，暂不做
_CONSECUTIVE_DENIALS = 0
_DENIAL_ESCALATE_AT = 3


def read_file(path: str, max_lines: int = 400, start_line: int = 0) -> str:
    """读取文本文件，默认最多 400 行（防误读大文件，技能说明书一屏读全）。"""
    if max_lines > 500:
        max_lines = 500
    if max_lines < 1:
        max_lines = 1
    if start_line < 0:
        start_line = 0

    try:
        p = _resolve_path(path)
        # 沙箱校验先于存在性检查（F24 审计轮，理由同 list_dir）
        if err := _ensure_in_workspace(p, allow_skills=True):
            return err
        if not p.exists():
            return f"错误：文件不存在 {p}"
        if not p.is_file():
            return f"错误：不是文件 {p}"

        # 二进制文件直接拒绝
        with open(p, "rb") as f:
            raw = f.read(8192)
        if b"\x00" in raw:
            return f"错误：{p.name} 看起来是二进制文件，不支持读取"

        # 按行切片读取
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            all_lines = f.readlines()
        total = len(all_lines)
        start = min(start_line, total)
        end = min(start + max_lines, total)
        chunk = all_lines[start:end]

        # v0.13.1 冲突检测：记录本次读取时刻的文件状态，write_file 写前对账
        st = p.stat()
        _READ_SNAPSHOT[str(p)] = (st.st_mtime_ns, st.st_size)

        header = f"{p}（第 {start+1}-{end} 行 / 共 {total} 行）\n"
        if end < total:
            header += f"提示：还有 {total - end} 行未读取，请增大 start_line 或调小 max_lines。\n"
        return header + "".join(f"{start+i+1:>4}  {line}" for i, line in enumerate(chunk))
    except Exception as e:
        return f"读取文件失败：{e}"


# ────────────────────────────────────────────────────────────────────────
# 工具 5：写文件（v0.5 新增——项目第一个"写"权限工具）
# ────────────────────────────────────────────────────────────────────────
def write_file(path: str, content: str) -> str:
    """把 content 覆盖写入 path（工作区内）。

    设计说明：
    - 只做"覆盖写"，不做 diff 编辑——编辑 = LLM 自己的 read_file → 改 →
      write_file 循环。教学点：编辑能力是模型行为，不是工具复杂度
    - 路径强制走沙箱校验（不变量 I8）：越界路径直接拒绝，不产生部分写入
    - 这是第一个能改变世界状态的工具，所以权限级别是 "write"——
      默认要过确认门（见 execute_tool），.env 配 AGENT_AUTO_APPROVE=write 可免
    """
    try:
        p = _resolve_path(path)
        if err := _ensure_in_workspace(p):
            return err
        # 覆盖写前先确认目标合法：不能写目录、父目录必须已存在
        #（不做 mkdir 递归——工具保持"最小惊喜"，目录创建交给 bash 或用户）
        if p.is_dir():
            return f"错误：{p} 是目录，不能作为写入目标"
        if not p.parent.exists():
            return f"错误：父目录不存在 {p.parent}"

        # v0.13.1 写前冲突检测：读过之后被外部改过/删过的文件不允许盲写
        #（只在有读取快照时生效——从没读过的新文件直接写，不设门槛）。
        # 拒绝文案给恢复路径（F5/F18 同款哲学：错误要教模型怎么继续）
        key = str(p)
        if key in _READ_SNAPSHOT:
            try:
                st = p.stat()
                changed = (st.st_mtime_ns, st.st_size) != _READ_SNAPSHOT[key]
            except OSError:
                changed = True   # 文件没了也算"外部变动"——安全侧失配
            if changed:
                return (f"错误：{p} 在最近一次 read_file 之后已被外部修改或删除，"
                        f"为避免覆盖他人改动，本次写入被拒绝。"
                        f"请先重新 read_file 获取最新内容，合并你的修改后再写入。")

        with open(p, "w", encoding="utf-8") as f:
            f.write(content)
        # 写入成功即刷新快照：紧接着的第二次写同一文件不该误报冲突
        st = p.stat()
        _READ_SNAPSHOT[str(p)] = (st.st_mtime_ns, st.st_size)
        return f"已写入 {p}（{len(content)} 字符）"
    except Exception as e:
        return f"写入文件失败：{e}"


# ────────────────────────────────────────────────────────────────────────
# 工具 6：bash 执行 shell 命令（v0.5 新增——项目第一个"执行"权限工具）
# ────────────────────────────────────────────────────────────────────────
BASH_TIMEOUT = 30        # 秒；命令超时杀进程
BASH_OUTPUT_LIMIT = 2000  # 字符；stdout/stderr 各自的本地预算（比全局 4000 更严）


def clamp_result(text: str, limit: int) -> str:
    """超长文本截断并注明原长——上下文预算的 L1 源头截断（素材库 5.2）。

    v0.7 起成为全项目唯一的截断实现：bash 的 2000 和 execute_tool 收口处
    的 4000 调的是同一个函数，只是预算不同——工具可以设更严的本地预算
    （bash 输出最容易爆炸），收口处再兜一道全局底。两层都是"让溢出在
    数学上不可能"的一部分。
    """
    if len(text) <= limit:
        return text
    return (text[:limit]
            + f"\n…[输出已截断，原长 {len(text)} 字符，仅显示前 {limit} 字符]")


def bash(command: str) -> str:
    """在工作区目录执行 shell 命令，返回合并的 stdout/stderr。

    设计说明：
    - 这是全项目最危险的工具（任意命令执行），权限级别 "execute"：
      默认每次人工确认；唯一豁免路是会话内的 /approve all（显式命令 +
      醒目警告 + 仅本会话有效），.env 白名单对它无效（不变量 I9 的
      v0.10 精确化：execute 不可被**静默**免确认）。危险命令清单
      （check_dangerous）在确认门之前生效，任何档位都拦
    - cwd 固定在工作区：命令的相对路径语义与文件工具一致
    - 超时（BASH_TIMEOUT）与非零退出码都作为错误信息返回给模型，
      让它自己决定重试、换命令还是放弃（对照 F5：错误回给模型而非崩掉循环）
    - Windows 下 shell=True 走 cmd.exe；输出按 utf-8 → gbk 依次尝试解码
    """
    cwd = Path(WORKSPACE_ROOT) if WORKSPACE_ROOT else Path.cwd()
    try:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=str(cwd),
            capture_output=True,
            timeout=BASH_TIMEOUT,
        )

        def _decode(raw: bytes) -> str:
            for enc in ("utf-8", "gbk"):
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", errors="replace")

        stdout = clamp_result(_decode(proc.stdout), BASH_OUTPUT_LIMIT)
        stderr = clamp_result(_decode(proc.stderr), BASH_OUTPUT_LIMIT)

        parts = [f"exit_code={proc.returncode}"]
        if stdout.strip():
            parts.append(f"stdout:\n{stdout}")
        if stderr.strip():
            parts.append(f"stderr:\n{stderr}")
        if proc.returncode != 0:
            parts.append("（命令非零退出——请检查命令本身或输出中的错误信息）")
        elif not stdout.strip() and not stderr.strip():
            # v0.13.1 观察反馈：成功但零输出。真实场景（live 冒烟 iter9）：
            # Windows cmd 吞掉多行 python -c 与嵌套引号参数，模型只看到
            # exit 0 + 空输出，无从判断哪错了。不替模型下结论（mkdir/cp
            # 成功本来就静默），只给"若你期望有输出"时的可靠替代路径
            # ——工具反馈要教恢复方式（F5 同款哲学）
            parts.append("（提示：命令成功但没有任何输出。若你期望有输出："
                         "Windows cmd 常会吞掉多行 python -c 与嵌套引号参数，"
                         "改用 write_file 写脚本文件再执行更可靠。）")
        return "\n".join(parts)
    except subprocess.TimeoutExpired:
        return f"错误：命令超过 {BASH_TIMEOUT} 秒未完成，已终止：{command}"
    except Exception as e:
        return f"命令执行失败：{e}"


# ────────────────────────────────────────────────────────────────────────
# 工具 7/8：长期记忆 remember / recall（v0.7 新增——M2"记忆即工具"）
# ────────────────────────────────────────────────────────────────────────
# 当前记录者（author）：默认 lead；SubAgent 干活期间由 subagent.delegate
# 挂上 soul 名、结束还原——工具函数本身不知道调用者是谁，author 作为
# "谁在说话"的会话级上下文住在模块级（与 subagent.set_context 同款模式）。
# 单线程 REPL 下可接受；并发化时它就是 5.4 Selective Parallelism
# 要解决的状态隔离问题。
_CURRENT_AUTHOR = "lead"


def remember(content: str, category: str = "fact") -> str:
    """把一条事实/偏好写进长期记忆（SQLite），作者记为当前角色。
    类别建议：fact（事实）/ preference（用户偏好，会进启动注入）/ project。"""
    return memory.save_memory(content, category=category,
                              author=_CURRENT_AUTHOR)


def recall(query: str, top_k: int = 3) -> str:
    """按关键词检索长期记忆，返回带来源（author）与日期的条目——
    来源让 Lead 能掂量"analyst 记的"与"sre 记的"可信度。"""
    return memory.recall_memories(query, top_k=top_k)


# ────────────────────────────────────────────────────────────────────────
# 工具 9：装载技能说明书 load_skill（v0.13 新增——渐进式披露第二级）
# ────────────────────────────────────────────────────────────────────────
def load_skill(name: str) -> str:
    """装载一个技能的完整说明书（SKILL.md 正文）。

    为什么是专用工具而不是让模型用 read_file 裸读（v0.13 设计定稿②，
    三家调研后拍板 B 路线）：① skills/ 在工作区外，工具内部自定位免开
    沙箱洞 ② 走三表注册，extensions 钩子天然覆盖 ③ 调用天然留痕
    （skills._load_counts 计数，/skills 报表可见）——"读知识不用确认，
    但装载知识值得留痕"。权限归 read：装载知识不改动世界状态。
    返回正文超长时由 execute_tool 出口的 clamp_result 统一封顶（L1）。
    """
    return skills.load_skill_body(name)


# ────────────────────────────────────────────────────────────────────────
# 注册：TOOL_SCHEMA 喂给 LLM，TOOL_FUNCTIONS 给执行器用
# ────────────────────────────────────────────────────────────────────────
TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "tavily_search",
            "description": "使用 Tavily 搜索引擎查询信息。适合获取最新资讯、事实、新闻等。返回多个结果的标题、URL 和摘要。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "搜索查询词，例如 'Python 3.14 新特性' 或 '2026年欧冠冠军'",
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "返回结果数量，默认 5，最大 10",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "qweather_now",
            "description": "查询指定城市的当前天气。支持中文城市名（如 '北京'、'上海'）。会返回温度、天气、风力、湿度等。",
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {
                        "type": "string",
                        "description": "城市名称，例如 '北京'、'上海'",
                    },
                },
                "required": ["location"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "列出指定目录下的文件和子目录（不递归）。Windows 下相当于 dir，Linux/Mac 下相当于 ls。可以使用相对路径（如 '.'）或绝对路径。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "目录路径，相对路径或绝对路径。默认 '.' 表示当前工作目录。",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "读取文本文件的内容（只读，不能写）。默认最多返回 400 行，避免误读超大文件。可以指定 start_line 从某行开始读。编辑文件前必先用本工具读取最新内容——write_file 有写前冲突检测，凭记忆直接写会被拒绝。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "文件路径，相对或绝对。",
                    },
                    "max_lines": {
                        "type": "integer",
                        "description": "最多读取的行数，默认 400，最大 500。",
                    },
                    "start_line": {
                        "type": "integer",
                        "description": "从第几行开始（0 表示第一行），默认 0。",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "把文本内容写入指定文件（覆盖写）。只能写工作区内的文件；父目录必须已存在。编辑现有文件时请先用 read_file 读取，再整体写回；若文件在你上次读取后被外部修改，写入会被拒绝，需重新读取后再写。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "目标文件路径（相对工作区或绝对路径）。",
                    },
                    "content": {
                        "type": "string",
                        "description": "要写入的完整文本内容（覆盖原文件）。",
                    },
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "执行一条 shell 命令并返回输出。在工作区目录内执行，超过 30 秒会被终止。适合运行程序、安装依赖、文件批处理等。执行前通常需要用户确认（会话内可用 /approve 调整确认档位）；危险命令（如删除根目录、格式化磁盘）任何情况都会被拦截。多行脚本（尤其跨行的 python -c）在某些 shell（如 Windows cmd）下会被静默吞掉且退出码为 0——多行脚本请先用 write_file 写成脚本文件再执行。",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "要执行的 shell 命令，例如 'python --version'。",
                    },
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember",
            "description": "把一条重要事实或用户偏好存入长期记忆（跨会话可查）。只记结论性事实（如'用户服务器是 Ubuntu 24.04'），不要记中间过程。category 建议值：fact（事实）/ preference（用户偏好，会随启动自动注入）/ project（项目背景）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {
                        "type": "string",
                        "description": "要记住的内容，一句话说清。",
                    },
                    "category": {
                        "type": "string",
                        "enum": ["fact", "preference", "project"],
                        "description": "记忆类别。preference 会随启动自动注入"
                                       " Lead 的 system prompt——只放真正的用户偏好。",
                    },
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recall",
            "description": "按关键词检索长期记忆与历史会话摘要（跨会话），返回带来源标签的条目：【记忆】带记录者与日期，【会话摘要】带会话 id 与日期。开始任务前如果怀疑有相关历史记忆（用户偏好、服务器环境、项目背景、以前聊过的事），先 recall 一下。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "检索关键词，用记忆原文中出现的字串（字面匹配，"
                                       "不同义词查不到）；多个词用空格分隔（取交集）。"
                                       "每个词至少 3 个字符。",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "最多返回几条，默认 3。",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "load_skill",
            "description": "装载一个技能的完整说明书（SKILL.md 正文）。【可用技能】目录里的技能，确认与当前任务相关时先调本工具读取说明书再动手——说明书就是该任务的 SOP，按其中步骤执行；其中提到的捆绑文件用 read_file 读取、捆绑脚本用 bash 运行。",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "技能名（【可用技能】目录中列出的名字）",
                    },
                },
                "required": ["name"],
            },
        },
    },
]


TOOL_FUNCTIONS = {
    "tavily_search": tavily_search,
    "qweather_now": qweather_now,
    "list_dir": list_dir,
    "read_file": read_file,
    "write_file": write_file,
    "bash": bash,
    "remember": remember,
    "recall": recall,
    "load_skill": load_skill,
}

# ────────────────────────────────────────────────────────────────────────
# 权限分级（7.2 最小安全门，v0.5；v0.10 随 /approve 精确化）：
#   read    只读工具——自动放行
#   write   改变世界状态——默认要确认，.env 配 AGENT_AUTO_APPROVE=write 可免
#   execute 任意命令执行——默认要确认；.env 白名单对它无效，唯一豁免路
#           是会话内显式的 /approve all（I9 v0.10 精确化：execute 不可被
#           **静默**免确认）；危险命令清单在确认门之前、任何档位都拦
# 未登记的新工具按 "execute" 对待（默认最严，安全侧失配好过事故）
#
# v0.7 注：remember 虽然写 SQLite，仍归 read 级（自动放行）——
# 记忆库是沙箱内 Agent 的私有笔记，不触及外部世界；且"记住 X"是用户
# 显式指令，再弹确认纯属摩擦。写入质量风险（乱记垃圾）由三道缓解兜住：
# soul prompt 的"只记结论性事实"约束 + author 列可溯源 + recall 可审计
# （多角色记忆协调设计，素材库 5.3 末节）。
# ────────────────────────────────────────────────────────────────────────
TOOL_PERMISSION = {
    "tavily_search": "read",
    "qweather_now": "read",
    "list_dir": "read",
    "read_file": "read",
    "write_file": "write",
    "bash": "execute",
    "remember": "read",
    "recall": "read",
    # v0.13 load_skill 归 read：装载知识不改动世界状态；正文返回超长
    # 由 clamp_result 统一封顶。捆绑脚本的执行走 bash，照受 execute 级
    # 确认门与危险命令清单约束——安装不授予任何执行豁免（I25）
    "load_skill": "read",
}

# 免确认白名单：AGENT_AUTO_APPROVE=write（逗号分隔多个级别）
AUTO_APPROVE = {s.strip() for s in os.getenv("AGENT_AUTO_APPROVE", "").split(",") if s.strip()}

# ────────────────────────────────────────────────────────────────────────
# 危险命令清单（v0.10）：正则 + 一句话理由，check_dangerous 逐条匹配。
# 这是内核级安全层——在 execute_tool 的确认门**之前**生效，任何确认
# 档位（包括 /approve all）都拦。为什么放内核而不只留在 guard 扩展：
# 扩展是可卸载的（删掉 extensions/guard.py 就没了），而"免确认档位下
# 危险命令仍要被过滤"是项目级需求——安全底线必须长在不依赖可选件的
# 地方。guard 扩展保留（演示钩子机制 + 确认门前的更早反馈），与本层
# 共用同一份清单——两层防御，一个事实源。
# 口径：正则带词边界与目标约束，宁可少拦不可误伤——"rm -rf /tmp/build"
# 是合法的清理命令，不能被 "rm -rf /" 的直觉子串匹配误杀。
# 诚实边界：正则挡不住变形（引号拼接/变量间接/编码混淆），它是一道
# "防手滑"的闸，不是安全边界本身——沙箱（AGENT_WORKSPACE）与确认门
# 才是。生产级防护应做成可配置规则库。
# ────────────────────────────────────────────────────────────────────────
DANGEROUS_RULES: list[tuple[str, str]] = [
    # 文件系统/块设备直写（rm 不在此列——flag 形态太多，见 _check_rm 特判）
    (r"\bmkfs", "格式化文件系统"),
    (r"\bdd\b[^;&|]*\bof=/dev/(?:sd|nvme|hd|vd)", "dd 直写块设备"),
    (r">\s*/dev/(?:sd|nvme|hd|vd)", "重定向覆盖块设备"),
    # Windows（cmd / PowerShell）
    (r"\bformat\s+[a-zA-Z]:", "格式化磁盘"),
    (r"\b(?:rd|rmdir)\b[^;&|]*/[sq][^;&|]*/[sq]\s+[a-zA-Z]:\\(?:\s|$)",
     "递归静默删除盘根"),
    (r"\bdel\b[^;&|]*/[sqf][^;&|]*/[sqf][^;&|]*/[sqf]\s+[a-zA-Z]:\\(?:\s|$)",
     "递归静默删除盘根"),
    (r"Remove-Item\b[^;&|]*-Recurse\b[^;&|]*-Force\b[^;&|]*\s+[A-Za-z]:\\\s*$",
     "PowerShell 递归强制删除盘根"),
    (r"\bdiskpart\b", "磁盘分区工具"),
]

# 灾难级删除目标：rm 递归删到这些目标上才拦（目标校验防误伤——
# "rm -rf /tmp/build" 的目标是 /tmp/build，不在名单里，合法放行）
_DEADLY_TARGETS = {"/", "//", "~", "~/", "/*", "~/*", "*", ".", "./"}


def _check_rm(command: str) -> str | None:
    """rm 特判：flag 可拆分（"rm -r -f /"）、可长写（"--recursive
    --force"）、可带路径前缀（"/usr/bin/rm"），单一正则难以两全——
    改为定位 rm 之后逐 token 解析：收集 flag 字母与目标，组合判定。

    - 递归+强制（-r 与 -f，可分散在多个 token）删灾难目标 → 拦
    - 仅递归（无 -f）删根目录 → 同样拦（不带 f 也是灾难）
    - 目标不在灾难名单 → 放行（交给确认门/沙箱）
    """
    m = re.search(r"\brm\s+(.+)", command, re.DOTALL)
    if not m:
        return None
    flags: set[str] = set()
    targets: list[str] = []
    for tok in m.group(1).split():
        if tok.startswith("-") and len(tok) > 1:
            # "--recursive" 展开成字母集合——长选项顺带被覆盖
            flags.update(tok.lstrip("-"))
        else:
            targets.append(tok)
    if targets and "r" in flags:
        if "f" in flags and any(t in _DEADLY_TARGETS for t in targets):
            return "递归强制删除根目录/家目录/全局通配"
        if any(t in {"/", "//"} for t in targets):
            return "递归删除根目录"
    return None


def check_dangerous(command: str) -> str | None:
    """危险命令检查（内核级，确认门之前）：命中返回理由，None = 放行。

    实现为"分形状的检查"而不是一个巨型正则——rm 特判（_check_rm）+
    每条规则对应一类明确灾难的正则清单，可读、可单独测试、拦截理由
    直接取自命中的规则（I18：拦截反馈要能被模型和用户理解）。"""
    if not command:
        return None
    if reason := _check_rm(command):
        return reason
    for pattern, reason in DANGEROUS_RULES:
        if re.search(pattern, command, re.IGNORECASE):
            return reason
    return None


# 会话级免确认档位（v0.10 /approve）：None = 跟随 .env 的 AUTO_APPROVE；
# "off"   = 本会话全确认（write/execute 都问，比 .env 白名单更严）；
# "write" = write 级免确认，execute 仍确认；
# "all"   = 全免（含 execute）。I9（v0.10 精确化）：execute 不可被
# **静默**免确认——豁免的三要件是显式命令（/approve all）+ 醒目警告 +
# 仅本会话有效；.env 白名单永远豁免不了 execute。
# 档位只活在内存里，重启回到 .env 默认——危险档位不落盘。
_approve_override: str | None = None

_APPROVE_LEVELS = ("off", "write", "all")


def set_auto_approve(level: str | None) -> None:
    """设置会话级免确认档位（main 的 /approve 调用；None = 清除覆盖，
    回到 .env 默认）。未知档位抛 ValueError——调用方（命令处理器）把
    它当输入校验。"""
    global _approve_override
    if level is not None and level not in _APPROVE_LEVELS:
        raise ValueError(f"未知档位 {level!r}（可用：{'/'.join(_APPROVE_LEVELS)}）")
    _approve_override = level


def get_auto_approve() -> str:
    """/approve 展示用：当前实际生效的档位（会话覆盖生效时显示档位名，
    否则显示 .env 白名单现状）。"""
    if _approve_override is not None:
        return _approve_override
    return ".env 默认（AGENT_AUTO_APPROVE=" + (
        ",".join(sorted(AUTO_APPROVE)) or "未设置") + "）"


def approve_state() -> tuple[str, str]:
    """启动开关面板（main._print_startup）用：(档位, 来源) 二元组。

    与 get_auto_approve 的分工：那边给人读的长句，这边给面板的结构化
    值——面板自己决定"档位(来源)"怎么拼。override 生效时来源是"会话"
    （但启动时 override 必为 None——档位不落盘，重启即清），.env 有
    白名单时列出级别，否则空档位 + ".env" 来源。
    """
    if _approve_override is not None:
        return _approve_override, "会话"
    return "+".join(sorted(AUTO_APPROVE)) or "off", ".env"

# 工具来源表（v0.10 /status 的投影源）：工具名 → 注册者。
# 内置八件套标 "core"；subagent.register() 经 extensions.builtin 注册标
# "builtin"；扩展注册的标扩展名（extensions.register_tool 落笔）。
# 只在注册时写入、幂等重注册不覆盖——/status 是投影，这里不重复记账。
_TOOL_ORIGIN: dict[str, str] = {name: "core" for name in TOOL_FUNCTIONS}


def _default_confirm(description: str, name: str = "", arguments: dict | None = None) -> bool:
    """REPL 交互确认门：打印待执行操作，等用户 y/N（默认 N——安全侧失配）。
    name/arguments 是 v0.18 缝加宽带进来的，M1 CLI 不消费——富化挂账 M2。"""
    print(f"\n[confirm] Agent 请求执行：{description}")
    answer = input("           允许吗? (y/N) ").strip().lower()
    return answer in {"y", "yes"}


# 交互确认的可替换实现（v0.12）——与 _approve_override 同款模块级注入。
# 为什么需要：v0.12 起任务执行期有按键监听线程占着终端（双击 ESC 中断
# 的基建），确认门是执行期唯一的交互时刻——裸 input() 会被监听线程
# 吞掉按键（Windows getch 轮询抢控制台缓冲）、或在原始模式下丢失回显
# 与行缓冲（POSIX cbreak）。main 入口注册一个"终端感知"版本：读输入前
# 通知监听让路。只换"读输入的姿势"，确认语义不变（默认拒绝 y/N 由
# 实现方保持——I9 确认门不受影响）；单测的假 confirm 回调走 execute_tool
# 的 confirm 参数，与此钩子互不相干。
_interactive_confirm = None


def set_interactive_confirm(fn) -> None:
    """注册/清除（None = 回 _default_confirm）终端感知的交互确认实现。"""
    global _interactive_confirm
    _interactive_confirm = fn


def _register_denial() -> None:
    """v0.13.1 熔断计数：确认门拒绝与危险命令内核拦截都算一次拒绝。"""
    global _CONSECUTIVE_DENIALS
    _CONSECUTIVE_DENIALS += 1


def _denial_escalation() -> str:
    """连续被拒达到阈值时的升级文案——软熔断（v0.13.1）。

    为什么只加重话术不硬断：花叔《源码解析》第 5 章的熔断是为了"优雅
    降级而不是卡死"，但硬熔断要跳过确认门、改变交互语义（被拒后连问
    都不问），教学项目先守住"每次拒绝用户都在场"的 HITL 底线。升级
    文案把"别再原样重试"说得更重，给模型一条明确的退出路径。"""
    if _CONSECUTIVE_DENIALS < _DENIAL_ESCALATE_AT:
        return ""
    return (f"（熔断提示：已连续 {_CONSECUTIVE_DENIALS} 次操作被拒绝。"
            f"请停止重试同类操作，直接向用户说明你的目的并询问如何继续。）")


def parse_tool_arguments(raw) -> tuple[dict, str | None]:
    """解析模型给出的 arguments JSON 字符串 → (参数字典, None) 或 (None, 错误文案)。

    为什么必须有这道防护：模型可能生成畸形或**被截断**的 JSON——
    finish_reason='length'（输出撞上 max_tokens）时 arguments 写到一半被掐断
    是高发场景（长 content 的 write_file 调用尤其如此）。解析失败必须以
    tool 消息反馈给模型让它重试，而不是让 JSONDecodeError 崩穿整个 REPL
    （与 F5 同一哲学：错误给模型，不给异常）。
    """
    try:
        args = json.loads(raw or "{}")
    except json.JSONDecodeError as e:
        return None, (f"错误：工具参数不是合法 JSON（{e}）。"
                      f"请重新调用，确保 arguments 是完整未截断的 JSON。")
    if not isinstance(args, dict):
        return None, (f"错误：工具参数应是 JSON 对象，实际是 {type(args).__name__}。"
                      f"请重新调用。")
    return args, None


def approval_preview(name: str, arguments: dict) -> str:
    """审批面板的预览文本（v0.18 spec §5.2）：write_file 产出 unified
    diff（旧内容现场读；盘上无文件才算新文件——diff 为空但文件在是
    原样重写/仅行尾差异，如实说，不许谎称新文件），bash 产出命令原文，
    其余工具产出参数 JSON。M1 只由 web 模态消费；CLI 接入挂账 M2。"""
    if name == "write_file":
        path = str(arguments.get("path", ""))
        new = str(arguments.get("content", ""))
        p = _resolve_path(path)
        exists = p.exists()
        old = ""
        try:
            old = p.read_text(encoding="utf-8", errors="replace") if exists else ""
        except OSError:
            old = ""
        diff = "\n".join(difflib.unified_diff(
            old.splitlines(), new.splitlines(),
            fromfile=f"{path}（现内容）", tofile=f"{path}（将写入）",
            lineterm=""))
        if diff.strip():
            return diff
        if not exists:
            # 真·新文件：盘上无此文件（OSError 兜底也算读不到 → 按新文件）
            return f"{path}（新文件，{len(new)} 字符）"
        # diff 为空但文件存在：原样重写或仅行尾差异——如实说，别谎称新文件
        return f"{path}（覆盖现有文件，内容无变化或仅行尾差异）"
    if name == "bash":
        return str(arguments.get("command", ""))
    return json.dumps(arguments, ensure_ascii=False, indent=2)


def execute_tool(name: str, arguments: dict, confirm=None,
                 allowed_tools=None) -> str:
    """根据工具名执行对应函数；write/execute 权限先过确认门。

    confirm 参数：确认回调 (description, name, arguments) -> bool（v0.18
    加宽为三参位置调用；自带实现带默认值所以函数声明兼容，但外部旧单参
    回调会 TypeError——须补默认参数或 *args）。生产入口不传即走 REPL
    交互（_default_confirm）；单测传入假回调即可覆盖允许/拒绝两条
    路径。"唯一收口 + 回调注入"也是 7.6 Extensions approval 钩子的原型位。

    allowed_tools（v0.6）：当前角色可用的工具集合；None = 不限（主 Agent）。
    这是 Soul 工具白名单的第二道防线——schema 已让模型看不到未授权工具，
    这里再挡一次幻觉调用（纵深防御，两道防线都在同一处收口）。
    """
    if name not in TOOL_FUNCTIONS:
        return f"错误：未知工具 {name}"
    if allowed_tools is not None and name not in allowed_tools:
        return f"错误：当前角色无权使用工具 {name}（已按角色权限裁剪）"

    # v0.10 危险命令层（内核级）：确认门**之前**、任何档位都拦——
    # 免确认（/approve all）不能关掉它（这是 /approve all 的设计前提，
    # 不是附带效果）。命中直接以文案回模型（F5：错误给模型不给异常），
    # confirm 回调根本不会被触达
    if name == "bash":
        reason = check_dangerous(str(arguments.get("command", "")))
        if reason:
            _register_denial()
            return (f"[安全拦截] 危险命令（{reason}）已被内核安全层拒绝，"
                    f"任何确认级别都不可绕过：{arguments.get('command', '')}"
                    + _denial_escalation())

    level = TOOL_PERMISSION.get(name, "execute")
    # 四态判定（v0.10）：会话级档位优先，None 才看 .env 白名单。
    # read 无条件放行；execute 只有一条豁免路（/approve all：显式 +
    # 警告 + 仅会话，I9 精确化）；write 在 off/默认档需要确认。
    # （首版 bug：read 也被要求确认——白名单为空时连 list_dir 都要按 y，
    # 线上冒烟暴露；单测补 read 直通用例防回归）
    if _approve_override == "all":
        needs_confirm = False
    elif _approve_override == "write":
        needs_confirm = level == "execute"
    elif _approve_override == "off":
        needs_confirm = level != "read"
    else:
        needs_confirm = level != "read" and (
            level == "execute" or level not in AUTO_APPROVE)
    if needs_confirm:
        args_preview = ", ".join(f"{k}={str(v)[:60]!r}" for k, v in arguments.items())
        # 优先级：显式参数（单测假回调）> 终端感知实现（v0.12 注册）> 默认
        checker = confirm or _interactive_confirm or _default_confirm
        if not checker(f"{name}({args_preview})", name, arguments):
            # 拒绝不抛异常、也要返回给模型：让它知道被拒并调整方案
            _register_denial()
            return (f"用户拒绝了本次 {name} 操作。请勿原样重试，"
                    f"请调整方案或直接向用户确认意图。" + _denial_escalation())

    # v0.13.1：任何一次放行的执行都清零拒绝计数——熔断只针对"连续被拒"
    # 的死循环，中间穿插的正常操作说明模型已换方案，历史清账
    global _CONSECUTIVE_DENIALS
    _CONSECUTIVE_DENIALS = 0

    try:
        result = TOOL_FUNCTIONS[name](**arguments)
        # L1 全局兜底截断（v0.7）：不管工具内部有没有自己的预算，
        # 收口处统一保证单条工具结果不超过 MAX_TOOL_RESULT_CHARS——
        # 10 轮循环的体积上界由此可计算，溢出在数学上不可能（素材库 5.2）
        return clamp_result(str(result), MAX_TOOL_RESULT_CHARS)
    except Exception as e:
        return f"工具 {name} 执行失败：{e}"
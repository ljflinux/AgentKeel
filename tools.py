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
import json
import os
import subprocess
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv()

# ────────────────────────────────────────────────────────────────────────
# 安全配置：限制 Agent 能访问的根目录
# 留 None 表示不限制（不推荐生产用）
# ────────────────────────────────────────────────────────────────────────
WORKSPACE_ROOT = os.getenv("AGENT_WORKSPACE")  # 例如 D:\VibeCoding\AgentClaw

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
    """解析路径：相对路径基于 WORKSPACE_ROOT（若设置），否则基于 cwd。"""
    p = Path(path).expanduser()
    if not p.is_absolute():
        base = Path(WORKSPACE_ROOT) if WORKSPACE_ROOT else Path.cwd()
        p = (base / p).resolve()
    return p


def _ensure_in_workspace(p: Path) -> str | None:
    """沙箱校验：p 不在工作区内则返回错误文案，否则返回 None。

    v0.5 从 list_dir/read_file 中提取——write_file 加入后三个文件工具
    共用同一道边界检查，避免三份手抄校验各自漂移（prompt 漂移的教训）。
    """
    if not WORKSPACE_ROOT:
        return None
    try:
        p.relative_to(Path(WORKSPACE_ROOT).resolve())
    except ValueError:
        return f"错误：路径 {p} 不在工作区 {WORKSPACE_ROOT} 内"
    return None


def list_dir(path: str = ".") -> str:
    """列出 path 下的文件和子目录（不递归）。"""
    try:
        p = _resolve_path(path)
        if not p.exists():
            return f"错误：路径不存在 {p}"
        if not p.is_dir():
            return f"错误：不是目录 {p}"
        if err := _ensure_in_workspace(p):
            return err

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
def read_file(path: str, max_lines: int = 100, start_line: int = 0) -> str:
    """读取文本文件，默认最多 100 行（防误读大文件）。"""
    if max_lines > 500:
        max_lines = 500
    if max_lines < 1:
        max_lines = 1
    if start_line < 0:
        start_line = 0

    try:
        p = _resolve_path(path)
        if not p.exists():
            return f"错误：文件不存在 {p}"
        if not p.is_file():
            return f"错误：不是文件 {p}"
        if err := _ensure_in_workspace(p):
            return err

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

        with open(p, "w", encoding="utf-8") as f:
            f.write(content)
        return f"已写入 {p}（{len(content)} 字符）"
    except Exception as e:
        return f"写入文件失败：{e}"


# ────────────────────────────────────────────────────────────────────────
# 工具 6：bash 执行 shell 命令（v0.5 新增——项目第一个"执行"权限工具）
# ────────────────────────────────────────────────────────────────────────
BASH_TIMEOUT = 30        # 秒；命令超时杀进程
BASH_OUTPUT_LIMIT = 2000  # 字符；超出截断——工具结果无长度预算会烧穿上下文窗口


def _truncate_output(text: str, limit: int = BASH_OUTPUT_LIMIT) -> str:
    """超长输出截断并注明——防工具结果撑爆上下文窗口（L2 预算的工具侧前哨）。"""
    if len(text) <= limit:
        return text
    return (text[:limit]
            + f"\n…[输出已截断，原长 {len(text)} 字符，仅显示前 {limit} 字符]")


def bash(command: str) -> str:
    """在工作区目录执行 shell 命令，返回合并的 stdout/stderr。

    设计说明：
    - 这是全项目最危险的工具（任意命令执行），因此权限级别 "execute"
      **永远**需要人工确认，AGENT_AUTO_APPROVE 对它无效（不变量 I9）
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

        stdout = _truncate_output(_decode(proc.stdout))
        stderr = _truncate_output(_decode(proc.stderr))

        parts = [f"exit_code={proc.returncode}"]
        if stdout.strip():
            parts.append(f"stdout:\n{stdout}")
        if stderr.strip():
            parts.append(f"stderr:\n{stderr}")
        if proc.returncode != 0:
            parts.append("（命令非零退出——请检查命令本身或输出中的错误信息）")
        return "\n".join(parts)
    except subprocess.TimeoutExpired:
        return f"错误：命令超过 {BASH_TIMEOUT} 秒未完成，已终止：{command}"
    except Exception as e:
        return f"命令执行失败：{e}"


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
            "description": "读取文本文件的内容（只读，不能写）。默认最多返回 100 行，避免误读超大文件。可以指定 start_line 从某行开始读。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "文件路径，相对或绝对。",
                    },
                    "max_lines": {
                        "type": "integer",
                        "description": "最多读取的行数，默认 100，最大 500。",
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
            "description": "把文本内容写入指定文件（覆盖写）。只能写工作区内的文件；父目录必须已存在。编辑现有文件时请先用 read_file 读取，再整体写回。",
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
            "description": "执行一条 shell 命令并返回输出。在工作区目录内执行，超过 30 秒会被终止。适合运行程序、安装依赖、文件批处理等。每条命令执行前需要用户确认。",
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
]


TOOL_FUNCTIONS = {
    "tavily_search": tavily_search,
    "qweather_now": qweather_now,
    "list_dir": list_dir,
    "read_file": read_file,
    "write_file": write_file,
    "bash": bash,
}

# ────────────────────────────────────────────────────────────────────────
# 权限分级（7.2 最小安全门，v0.5）：
#   read    只读工具——自动放行
#   write   改变世界状态——默认要确认，.env 配 AGENT_AUTO_APPROVE=write 可免
#   execute 任意命令执行——**永远**要确认，AUTO_APPROVE 对它无效（不变量 I9）
# 未登记的新工具按 "execute" 对待（默认最严，安全侧失配好过事故）
# ────────────────────────────────────────────────────────────────────────
TOOL_PERMISSION = {
    "tavily_search": "read",
    "qweather_now": "read",
    "list_dir": "read",
    "read_file": "read",
    "write_file": "write",
    "bash": "execute",
}

# 免确认白名单：AGENT_AUTO_APPROVE=write（逗号分隔多个级别）
AUTO_APPROVE = {s.strip() for s in os.getenv("AGENT_AUTO_APPROVE", "").split(",") if s.strip()}


def _default_confirm(description: str) -> bool:
    """REPL 交互确认门：打印待执行操作，等用户 y/N（默认 N——安全侧失配）。"""
    print(f"\n[confirm] Agent 请求执行：{description}")
    answer = input("           允许吗? (y/N) ").strip().lower()
    return answer in {"y", "yes"}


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


def execute_tool(name: str, arguments: dict, confirm=None,
                 allowed_tools=None) -> str:
    """根据工具名执行对应函数；write/execute 权限先过确认门。

    confirm 参数：确认回调 (description) -> bool。生产入口不传即走 REPL
    交互（_default_confirm）；单测传入假回调即可覆盖允许/拒绝两条路径。
    "唯一收口 + 回调注入"也是 7.6 Extensions approval 钩子的原型位。

    allowed_tools（v0.6）：当前角色可用的工具集合；None = 不限（主 Agent）。
    这是 Soul 工具白名单的第二道防线——schema 已让模型看不到未授权工具，
    这里再挡一次幻觉调用（纵深防御，两道防线都在同一处收口）。
    """
    if name not in TOOL_FUNCTIONS:
        return f"错误：未知工具 {name}"
    if allowed_tools is not None and name not in allowed_tools:
        return f"错误：当前角色无权使用工具 {name}（已按角色权限裁剪）"

    level = TOOL_PERMISSION.get(name, "execute")
    # 三级判定：read 无条件放行；execute 恒需确认（I9，白名单对它无效）；
    # write 默认确认、AUTO_APPROVE 白名单可免。
    # （首版 bug：read 也被要求确认——白名单为空时连 list_dir 都要按 y，
    # 线上冒烟暴露；单测补 read 直通用例防回归）
    needs_confirm = level != "read" and (
        level == "execute" or level not in AUTO_APPROVE)
    if needs_confirm:
        args_preview = ", ".join(f"{k}={str(v)[:60]!r}" for k, v in arguments.items())
        checker = confirm or _default_confirm
        if not checker(f"{name}({args_preview})"):
            # 拒绝不抛异常、也要返回给模型：让它知道被拒并调整方案
            return f"用户拒绝了本次 {name} 操作。请勿原样重试，请调整方案或直接向用户确认意图。"

    try:
        result = TOOL_FUNCTIONS[name](**arguments)
        return str(result)
    except Exception as e:
        return f"工具 {name} 执行失败：{e}"
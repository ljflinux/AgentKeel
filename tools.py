"""工具集合。

每个工具需要提供：
- 函数本体（实际执行逻辑）
- TOOL_SCHEMA（OpenAI 兼容的 JSON Schema，供 LLM 决定何时调用）

新增工具时：
1. 写函数本体
2. 在 TOOL_SCHEMA 加 schema
3. 在 TOOL_FUNCTIONS 注册
"""
import os
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv()

# ────────────────────────────────────────────────────────────────────────
# 安全配置：限制 Agent 能访问的根目录
# 留 None 表示不限制（不推荐生产用）
# ────────────────────────────────────────────────────────────────────────
WORKSPACE_ROOT = os.getenv("AGENT_WORKSPACE")  # 例如 D:\VibeCoding\AgentClaw


# ────────────────────────────────────────────────────────────────────────
# 工具 1：获取当前时间
# ────────────────────────────────────────────────────────────────────────
def get_current_time() -> str:
    """返回当前时间字符串。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ────────────────────────────────────────────────────────────────────────
# 工具 2：Tavily 搜索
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
# 工具 3：和风天气（QWeather）当前天气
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
# 工具 4：Windows 列目录（跨平台实现）
# ────────────────────────────────────────────────────────────────────────
def _resolve_path(path: str) -> Path:
    """解析路径：相对路径基于 WORKSPACE_ROOT（若设置），否则基于 cwd。"""
    p = Path(path).expanduser()
    if not p.is_absolute():
        base = Path(WORKSPACE_ROOT) if WORKSPACE_ROOT else Path.cwd()
        p = (base / p).resolve()
    return p


def list_dir(path: str = ".") -> str:
    """列出 path 下的文件和子目录（不递归）。"""
    try:
        p = _resolve_path(path)
        if not p.exists():
            return f"错误：路径不存在 {p}"
        if not p.is_dir():
            return f"错误：不是目录 {p}"
        if WORKSPACE_ROOT:
            try:
                p.relative_to(Path(WORKSPACE_ROOT).resolve())
            except ValueError:
                return f"错误：路径 {p} 不在工作区 {WORKSPACE_ROOT} 内"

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
# 工具 5：读文件（只读，带行数上限）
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
        if WORKSPACE_ROOT:
            try:
                p.relative_to(Path(WORKSPACE_ROOT).resolve())
            except ValueError:
                return f"错误：文件 {p} 不在工作区 {WORKSPACE_ROOT} 内"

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
# 注册：TOOL_SCHEMA 喂给 LLM，TOOL_FUNCTIONS 给执行器用
# ────────────────────────────────────────────────────────────────────────
TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "get_current_time",
            "description": "获取当前时间，格式为 YYYY-MM-DD HH:MM:SS。",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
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
]


TOOL_FUNCTIONS = {
    "get_current_time": get_current_time,
    "tavily_search": tavily_search,
    "qweather_now": qweather_now,
    "list_dir": list_dir,
    "read_file": read_file,
}


def execute_tool(name: str, arguments: dict) -> str:
    """根据工具名执行对应函数。"""
    if name not in TOOL_FUNCTIONS:
        return f"错误：未知工具 {name}"
    try:
        result = TOOL_FUNCTIONS[name](**arguments)
        return str(result)
    except Exception as e:
        return f"工具 {name} 执行失败：{e}"
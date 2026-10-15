"""MCP 客户端（v0.15）——手写最小双代 stdio 客户端。

设计文档：docs/superpowers/specs/2026-10-15-mcp-client-design.md
教材定位：协议时代协商（2026-07-28 无状态化 vs 2025-06-18 有状态）、
探测-回退（probe-and-fallback）、信任边界（hints 不是保证）。

分层（tests/test_structure_offline.py LAYERS）：本模块属组装层 L2——
load_tools 内部经 extensions.register_tool 三表原子注册（与 subagent
同款：内置功能走扩展通道），commands → mcp 为 L2 层内互依。

模块结构（自上而下，按任务逐段填充）：
    常量与异常 → 配置解析 → _Session（stdio 会话+双代握手）→ MCPManager
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
from collections import deque
from pathlib import Path

import extensions
import tools

# ── 常量 ─────────────────────────────────────────────────────────
ROOT = Path(__file__).parent
CONFIG_PATH = ROOT / ".mcp.json"

LEGACY_VERSION = "2025-06-18"    # 有状态代最后一版（initialize 握手）
MODERN_VERSION = "2026-07-28"    # 无状态现行版（server/discover）
CLIENT_INFO = {"name": "agentkeel", "version": "0.15.0"}

DISCOVER_TIMEOUT = 3.0    # 探测超时：沉默的 legacy server 靠它回退（spec §6）
INIT_TIMEOUT = 10.0       # legacy initialize 比探测宽（server 启动可能慢）
CALL_TIMEOUT = 120.0      # 工具调用超时（fetch 类工具可能慢）
MAX_LINE_BYTES = 10 * 1024 * 1024   # 响应行上限：失控 server 的止损线

# modern 代每请求 _meta 盖章的字段名（2026-07-28 learn/architecture；
# Task 7 附核实步骤）
_META_PV = "io.modelcontextprotocol/protocolVersion"
_META_SERVER = "io.modelcontextprotocol/serverInfo"
_META_CLIENT_INFO = "io.modelcontextprotocol/clientInfo"
_META_CLIENT_CAPS = "io.modelcontextprotocol/clientCapabilities"


# ── 异常体系 ─────────────────────────────────────────────────────
class McpError(Exception):
    """MCP 故障基类。全部故障（配置/超时/协议/进程）都以文本形态被上层
    消费（F5：工具失败以错误字符串给模型），从不断言崩循环。"""


class McpConfigError(McpError):
    """配置不可用（.mcp.json 畸形 / 条目缺字段）。"""


class McpTimeout(McpError):
    """等待响应超时——双代协商里它是合法信号（沉默 = 回退 legacy）。"""


class McpProtocolError(McpError):
    """JSON-RPC 错误响应 / 畸形响应 / 进程意外退出。"""


# ── 配置解析 ─────────────────────────────────────────────────────
def load_config(path: Path = CONFIG_PATH) -> dict[str, dict]:
    """读 .mcp.json → {server名: 规范化配置}。

    文件不存在 = {}（MCP 整体关闭，零开销——等价 v0.14 行为）；
    畸形/缺字段 = McpConfigError，由 MCPManager.load_tools 统一翻译成
    一行警告（MCP 关闭但不崩主程序，spec §9）。
    """
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        raise McpConfigError(f"{path.name} 无法解析：{e}") from e
    if not isinstance(raw, dict):
        raise McpConfigError(".mcp.json 根必须是对象")     # 防合法 JSON 但根为列表等
    servers = raw.get("mcpServers")
    if not isinstance(servers, dict):
        raise McpConfigError('.mcp.json 缺少 "mcpServers" 对象')
    out: dict[str, dict] = {}
    for name, entry in servers.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("command"), str):
            raise McpConfigError(f"server {name!r}：缺少 command 字符串字段")
        env = entry.get("env") or {}
        if not isinstance(env, dict):
            raise McpConfigError(f"server {name!r}：env 必须是对象")
        args = entry.get("args", [])
        if not isinstance(args, list):
            raise McpConfigError(f"server {name!r}：args 必须是数组")
        out[str(name)] = {
            "command": entry["command"],
            "args": [str(a) for a in args],
            "env": {str(k): str(v) for k, v in env.items()},
            "cwd": entry.get("cwd"),
        }
    return out

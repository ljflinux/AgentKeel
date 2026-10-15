# AgentKeel v0.15：MCP 双代 stdio 客户端 实现计划

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** AgentKeel 成为一个手写的双代 MCP stdio 客户端——从 `.mcp.json` 启动 server 子进程，自动探测协议时代（探 `server/discover`，非 modern 结果回退 `initialize`），把 server 工具经 `extensions.register_tool` 并入 ReAct 管道与三级安全门，`/mcp` 命令管理。

**Architecture:** 单模块 `mcp.py`（L2 组装层）内聚：配置解析 → stdio JSON-RPC 会话（读线程+队列按 id 配对）→ 双代握手状态机 → 工具发现与三表注册。两个 Python 夹具 server（legacy/modern 代）支撑离线端到端测试（真 spawn、真管道、零网络零 Node）。设计文档：`docs/superpowers/specs/2026-10-15-mcp-client-design.md`。

**Tech Stack:** 纯标准库（json / subprocess / threading / queue / shutil / tempfile / contextlib）；无第三方依赖；pytest + standalone 双跑。

---

## 工程惯例（每个任务都适用，不再重复）

- 所有 Python 命令前缀 `PYTHONUTF8=1`（Windows 编码不变量）
- commit message 英文，结尾 `Co-Authored-By: Claude <noreply@anthropic.com>`
- **显式 `git add <文件路径>`**，禁止 `git add -A`；不碰 `data/`（记忆库）
- 测试双跑：pytest 套件 + `python tests/test_xxx.py` standalone（新测试文件必须两种跑法都绿）
- 测试写成普通函数（不用 pytest 专属 fixture/tmp_path/capsys），standalone 才能直接跑
- 工作目录一律 `D:\VibeCoding\AgentKeel`（git 仓库根是其父目录，commit 从 AgentKeel 内发起即可）

## 文件结构（本计划的全部落点）

| 文件 | 动作 | 职责 |
|---|---|---|
| `mcp.py` | 新建（~330 行） | 唯一新模块：常量与异常 → 配置解析 → `_Session`（stdio 会话+双代握手）→ `MCPManager`（会话持有+工具注册路由）→ 模块级门面 |
| `tests/fixtures/mcp_legacy_server.py` | 新建 | legacy 代（2025-06-18）最小夹具 server：initialize 握手、echo/boom 工具、`--silence` 沉默模式 |
| `tests/fixtures/mcp_modern_server.py` | 新建 | modern 代（2026-07-28）最小夹具 server：server/discover、_meta 盖章回显 |
| `tests/test_mcp_offline.py` | 新建 | v0.15 离线单测（真 spawn 夹具 server） |
| `soul.py:126-127` | 修改 | `allowed_tools=None` 时剥离 `mcp__*`（SubAgent 默认拒绝 MCP，spec §7） |
| `commands.py` | 修改 | `/mcp` 命令处理器 + COMMANDS 注册 |
| `main.py` | 修改 | 接线：`extensions.load_all` 后调 `mcp.load_tools()`；三个退出路径调 `mcp.shutdown()` |
| `tests/test_structure_offline.py:53` | 修改 | LAYERS 登记 `"mcp": 2` |
| `.gitignore` | 修改 | 加 `.mcp.json`（env 里可能写 key） |
| `docs/agentkeel-spec.md` | 修改 | v0.15 特性节 + 新不变量 I28（管理面不静默） |
| `docs/agent-design-notes.md` | 修改 | 7.3 挂账五问逐问落答 + v0.15 教材点 |
| `README.md` | 修改 | MCP 一节：.mcp.json 示例 + 不入库提示 |

`mcp.py` 的分层依据（spec §4，2026-10-15 修订）：**L2**——load_tools 内部要调 `extensions.register_tool`，extensions 是 L2，L1 禁依赖 L2；与 subagent 同款先例（内置功能经扩展通道注册）。commands → mcp 为 L2 层内互依，合法。

## Chunk 1: 传输核（结构登记、配置、夹具、stdio 会话、legacy 握手）

### Task 1: 结构登记与 .gitignore

**Files:**
- Create: `mcp.py`（占位骨架，后续任务填充）
- Modify: `tests/test_structure_offline.py:53`
- Modify: `.gitignore`

- [ ] **Step 1: 创建 mcp.py 占位骨架**

```python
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
```

- [ ] **Step 2: LAYERS 登记（tests/test_structure_offline.py:53）**

把这一行：

```python
    "runtime": 2, "extensions": 2, "commands": 2, "react": 2,
```

改为：

```python
    "runtime": 2, "extensions": 2, "commands": 2, "react": 2, "mcp": 2,
```

- [ ] **Step 3: .gitignore 追加**

在 `# 编辑器` 段之前加：

```
# MCP server 配置（v0.15）——env 字段里可能写 key，同 .env 不入库
.mcp.json
```

- [ ] **Step 4: 跑结构测试确认绿**

Run: `PYTHONUTF8=1 python -m pytest tests/test_structure_offline.py -q`
Expected: 全部通过（mcp.py 已存在且已登记）

- [ ] **Step 5: Commit**

```bash
git add mcp.py tests/test_structure_offline.py .gitignore
git commit -m "feat(v0.15): scaffold mcp module - L2 layer registration, gitignore .mcp.json

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 2: 常量、异常体系、配置解析

**Files:**
- Modify: `mcp.py`
- Create: `tests/test_mcp_offline.py`

- [ ] **Step 1: 写失败测试（tests/test_mcp_offline.py 新建）**

```python
"""v0.15 MCP 客户端离线单测——夹具 server 真 spawn、真 stdio 管道。

双跑惯例：pytest tests/test_mcp_offline.py -q
         或 PYTHONUTF8=1 python tests/test_mcp_offline.py
（__main__ 块逐个跑全部 test_ 函数，PASS/FAIL 汇总，非零退出码表失败。
因此本文件刻意不用 pytest 专属设施——fixture/tmp_path/capsys 一概不用，
隔离用显式调用 mcp._reset_for_test()，临时目录用 tempfile。
顶部的 commands/extensions/soul/tools import 与 FIXTURES/LEGACY_SERVER/
SILENT_SERVER/MODERN_SERVER/GARBAGE_SERVER/FLOOD_SERVER/BAD_ERROR_SERVER
常量为 Task 3+（夹具 server 与会话联测）预留，Task 2 阶段未用到，勿当死
代码清理。）
"""
import contextlib
import io
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))   # standalone 双跑的 import 路径

import commands
import extensions
import mcp
import soul
import tools

FIXTURES = Path(__file__).parent / "fixtures"
LEGACY_SERVER = [sys.executable, str(FIXTURES / "mcp_legacy_server.py")]
SILENT_SERVER = [sys.executable, str(FIXTURES / "mcp_legacy_server.py"), "--silence"]
GARBAGE_SERVER = [sys.executable, str(FIXTURES / "mcp_legacy_server.py"), "--garbage"]
FLOOD_SERVER = [sys.executable, str(FIXTURES / "mcp_legacy_server.py"), "--flood"]
BAD_ERROR_SERVER = [sys.executable, str(FIXTURES / "mcp_legacy_server.py"), "--bad-error"]
MODERN_SERVER = [sys.executable, str(FIXTURES / "mcp_modern_server.py")]


def _write_config(servers: dict) -> Path:
    """写一个临时 .mcp.json 返回路径（测试间互不污染）。"""
    td = tempfile.mkdtemp(prefix="mcp_test_")
    p = Path(td) / ".mcp.json"
    p.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    return p


# ── 配置解析（Task 2）──────────────────────────────────────────

def test_load_config_missing():
    # 不存在的路径 = MCP 整体关闭（零开销语义，spec §5）
    assert mcp.load_config(Path("Z:/definitely/not/here/.mcp.json")) == {}


def test_load_config_ok():
    p = _write_config({"fetch": {"command": "uvx", "args": ["mcp-server-fetch"],
                                 "env": {"K": "V"}}})
    cfg = mcp.load_config(p)
    assert cfg["fetch"]["command"] == "uvx"
    assert cfg["fetch"]["args"] == ["mcp-server-fetch"]
    assert cfg["fetch"]["env"] == {"K": "V"}
    assert cfg["fetch"]["cwd"] is None


def test_load_config_malformed_json():
    td = tempfile.mkdtemp(prefix="mcp_test_")
    p = Path(td) / ".mcp.json"
    p.write_text("{oops", encoding="utf-8")
    try:
        mcp.load_config(p)
        assert False, "畸形 JSON 必须抛 McpConfigError"
    except mcp.McpConfigError:
        pass


def test_load_config_entry_without_command():
    p = _write_config({"x": {"args": []}})
    try:
        mcp.load_config(p)
        assert False, "缺 command 必须抛 McpConfigError"
    except mcp.McpConfigError:
        pass


def test_load_config_args_not_list():
    # 手写配置忘加方括号：args 是字符串。若不设防会被迭代成单字符列表，
    # 错误推迟到 spawn 阶段才费解爆出（评审实测复现）。
    p = _write_config({"x": {"command": "uvx", "args": "mcp-server-fetch"}})
    try:
        mcp.load_config(p)
        assert False, "args 为字符串必须抛 McpConfigError"
    except mcp.McpConfigError:
        pass


def test_load_config_args_null():
    # "args": null 若不设防会裸抛 TypeError 逃出 load_config，
    # 绕过 McpConfigError→警告 翻译路径，崩主程序。
    p = _write_config({"x": {"command": "uvx", "args": None}})
    try:
        mcp.load_config(p)
        assert False, "args 为 null 必须抛 McpConfigError"
    except mcp.McpConfigError:
        pass


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:
                failed += 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
```

（`__main__` 块是本文件固定尾部，后续任务往中间插测试函数，不再重复展示。）

- [ ] **Step 2: 跑测试确认失败**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 6 个 FAIL（`AttributeError: module 'mcp' has no attribute 'load_config'`）

- [ ] **Step 3: 实现常量、异常、load_config（mcp.py）**

在 docstring 之后加：

```python
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 6 个 PASS，退出码 0
Run: `PYTHONUTF8=1 python -m pytest tests/test_mcp_offline.py -q`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add mcp.py tests/test_mcp_offline.py
git commit -m "feat(v0.15): mcp config parsing with strict validation

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 3: legacy 代夹具 server

**Files:**
- Create: `tests/fixtures/mcp_legacy_server.py`

- [ ] **Step 1: 写夹具 server**

```python
"""最小 legacy 代 MCP server（2025-06-18 形状）——离线测试夹具。

手工冒烟（不经测试框架，直接喂一行 JSON）：
  echo '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' | python tests/fixtures/mcp_legacy_server.py
预期输出一行 initialize 响应 JSON。

--silence 开关：对 server/discover 探测保持沉默——模拟不规范的旧 server
（不回 -32601 也不响应），逼 client 走超时回退路径（spec §6 分支③）。
--bad-result 开关：对 initialize 回字符串 result——逼 client 的 request 以 McpProtocolError 拒收（M4 的靶子）。
"""
import json
import sys
import threading
import time

# 钉死管道编码：中文 Windows 裸跑（无 PYTHONUTF8）时管道默认 GBK，
# 不钉死的话中文会两头乱码（stdout 出去的是 GBK 字节，进来的 UTF-8
# 被当 GBK 解）——两个方向都要钉
sys.stdout.reconfigure(encoding="utf-8")
sys.stdin.reconfigure(encoding="utf-8")

SERVER_INFO = {"name": "legacy-fixture", "version": "1.0.0"}

TOOLS = [
    {
        "name": "echo",
        "description": "原样返回输入文本（readOnly 工具）",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "要回显的文本"}},
            "required": ["text"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "boom",
        "description": "恒以 isError 返回（工具级失败路径）",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "probe_client",
        "description": "向 client 发一个请求原语，回显 client 的回绝码",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _send(msg_id, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id,
                                 "result": result}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _send_error(msg_id, code, message):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id,
                                 "error": {"code": code, "message": message}},
                                ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    silence = "--silence" in sys.argv
    flood = "--flood" in sys.argv
    garbage = "--garbage" in sys.argv
    bad_error = "--bad-error" in sys.argv
    bad_result = "--bad-result" in sys.argv
    garbage_done = False
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(msg, dict):
            continue                  # 非 object 行跳过（str 的 in 是子串匹配，会误判）
        if "method" not in msg:
            continue                      # 响应不会出现在 server 侧
        if msg.get("id") is None:
            continue                      # notification：默默消化
        method = msg["method"]
        msg_id = msg["id"]
        if flood:
            def _flood() -> None:
                # 灌 3s notification（0.05s × 60 条）后闭嘴——client 的
                # 超时窗口若被非匹配项反复重置就永远等不到头（I1 的靶子）
                for _ in range(60):
                    sys.stdout.write(json.dumps(
                        {"jsonrpc": "2.0", "method": "notifications/flood"}) + "\n")
                    sys.stdout.flush()
                    time.sleep(0.05)
            threading.Thread(target=_flood, daemon=True).start()
            continue                      # 请求本身永不回答
        if garbage and not garbage_done:
            # 首个请求先吐一行非 JSON——client 读线程坏行分类的钉子（M3）
            sys.stdout.write("this line is not json\n")
            sys.stdout.flush()
            garbage_done = True
        if method == "initialize":
            if bad_result:
                # M4 的靶子：result 是字符串不是对象——client 的 request
                # 必须以 McpProtocolError 收场而非把裸 str 传给调用方
                sys.stdout.write(json.dumps(
                    {"jsonrpc": "2.0", "id": msg_id, "result": "boom-string"}) + "\n")
                sys.stdout.flush()
                continue
            if bad_error:
                # M2 的靶子：error 是字符串不是对象——client 必须以
                # McpProtocolError 收场而非裸 AttributeError
                sys.stdout.write(json.dumps(
                    {"jsonrpc": "2.0", "id": msg_id, "error": "boom-string"}) + "\n")
                sys.stdout.flush()
                continue
            _send(msg_id, {"protocolVersion": "2025-06-18",
                           "capabilities": {"tools": {}},
                           "serverInfo": SERVER_INFO})
        elif method == "tools/list":
            # 故意先推一条 notification 再回响应——测 client 的 id 配对与
            # notification 跳过（规范允许 server 在响应前任意插通知）
            sys.stdout.write(json.dumps(
                {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}) + "\n")
            sys.stdout.flush()
            _send(msg_id, {"tools": TOOLS})
        elif method == "tools/call":
            params = msg.get("params") or {}
            if params.get("name") == "probe_client":
                # 先向 client 发一个请求（client 原语——按 spec §9 应被
                # -32601 回绝），收回绝后把回绝码回显进工具结果
                sys.stdout.write(json.dumps(
                    {"jsonrpc": "2.0", "id": 77,
                     "method": "sampling/createMessage", "params": {}}) + "\n")
                sys.stdout.flush()
                reply = json.loads(sys.stdin.readline())
                code = (reply.get("error") or {}).get("code")
                _send(msg_id, {"content": [{"type": "text",
                                            "text": f"probe={code}"}],
                               "isError": False})
            elif params.get("name") == "boom":
                _send(msg_id, {"content": [{"type": "text", "text": "boom 炸了"}],
                               "isError": True})
            else:
                text = (params.get("arguments") or {}).get("text", "")
                _send(msg_id, {"content": [{"type": "text", "text": text}],
                               "isError": False})
        elif method == "server/discover":
            if silence:
                continue                  # 沉默：超时回退路径的靶子
            _send_error(msg_id, -32601, "Method not found")
        else:
            _send_error(msg_id, -32601, "Method not found")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: 手工冒烟夹具**

Run: `echo '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' | PYTHONUTF8=1 python tests/fixtures/mcp_legacy_server.py`
Expected: 一行 JSON，`"serverInfo":{"name":"legacy-fixture"...}`

Run: `echo '{"jsonrpc":"2.0","id":1,"method":"server/discover","params":{}}' | PYTHONUTF8=1 python tests/fixtures/mcp_legacy_server.py`
Expected: 一行 JSON，`"error":{"code":-32601,...}`（规范的旧 server 对未知方法回错——这正是探测分支②的靶子）

- [ ] **Step 3: Commit**

```bash
git add tests/fixtures/mcp_legacy_server.py
git commit -m "test(v0.15): legacy-era MCP fixture server with silence mode

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 4: stdio 会话（传输层）

**Files:**
- Modify: `mcp.py`
- Modify: `tests/test_mcp_offline.py`

- [ ] **Step 1: 写失败测试（插在 `__main__` 块之前）**

```python
# ── stdio 会话（Task 4）────────────────────────────────────────

def _session(cmd: list, **kw) -> "mcp._Session":
    """起一个指向夹具 server 的会话（cfg 用 load_config 的规范化形状）。"""
    s = mcp._Session("t", {"command": cmd[0], "args": cmd[1:],
                           "env": {}, "cwd": None}, **kw)
    s.start()
    return s


def test_transport_roundtrip_and_notification_skip():
    s = _session(LEGACY_SERVER)
    try:
        result = s.request("initialize", {"protocolVersion": "2025-06-18",
                                          "capabilities": {},
                                          "clientInfo": {"name": "x", "version": "1"}},
                           timeout=5.0)
        assert result["serverInfo"]["name"] == "legacy-fixture"
        # tools/list 故意先插一条 notification——id 配对必须跳过它不炸
        t = s.request("tools/list", timeout=5.0)
        assert any(x["name"] == "echo" for x in t["tools"])
    finally:
        s.stop()


def test_timeout_on_silence():
    # 注意打的是 server/discover——夹具只在 discover 分支沉默（这是
    # spec §6 分支③的靶子）；tools/list 在沉默模式照常响应
    s = _session(SILENT_SERVER)
    try:
        try:
            s.request("server/discover", timeout=0.5)
            assert False, "沉默 server 必须超时"
        except mcp.McpTimeout:
            pass
    finally:
        s.stop()


def test_jsonrpc_error_raises_protocol_error():
    s = _session(LEGACY_SERVER)
    try:
        try:
            s.request("no_such_method", timeout=5.0)
            assert False, "-32601 必须抛 McpProtocolError"
        except mcp.McpProtocolError as e:
            assert "-32601" in str(e)
    finally:
        s.stop()


def test_process_death_raises_protocol_error():
    s = _session(LEGACY_SERVER)
    s._proc.kill()
    s._proc.wait(timeout=3)
    try:
        s.request("initialize", {}, timeout=5.0)
        assert False, "进程已死必须抛 McpProtocolError 而非傻等超时"
    except mcp.McpProtocolError:
        pass
    finally:
        s.stop()


def test_notification_flood_cannot_starve_timeout():
    # I1 的靶子：queue.get 超时是单次调用级，非匹配项 continue 重置整窗——
    # 修前 --flood 连灌 3s，1.0s 预算被反复重置（探针实测可无限饥饿）；
    # 修后单调 deadline，1s 必须超时。夹具灌 3s 后闭嘴，红态也能自然收敛。
    s = _session(FLOOD_SERVER)
    try:
        t0 = time.monotonic()
        try:
            s.request("tools/list", timeout=1.0)
            assert False, "灌 notification 的 server 必须超时"
        except mcp.McpTimeout:
            pass
        assert time.monotonic() - t0 < 2.0, "超时窗口被 notification 重置了"
    finally:
        s.stop()


def test_bad_line_raises_protocol_error():
    # --garbage：首条响应前先吐一行非 JSON——读线程按坏行入队，request()
    # 必须以 McpProtocolError 收场（读线程分类学的钉子；现行代码已具备，
    # 本条是特征测试，红态预期 PASS）
    s = _session(GARBAGE_SERVER)
    try:
        try:
            s.request("initialize", {"protocolVersion": "2025-06-18",
                                     "capabilities": {},
                                     "clientInfo": {"name": "x", "version": "1"}},
                      timeout=5.0)
            assert False, "坏行必须抛 McpProtocolError"
        except mcp.McpProtocolError as e:
            assert ("非法" in str(e)) or ("非 JSON" in str(e)), \
                f"必须经坏行路径收场，实际消息：{e}"
    finally:
        s.stop()


def test_malformed_error_payload_raises_protocol_error():
    # --bad-error：error 载荷是字符串——修前 err.get 裸 AttributeError 逃逸
    s = _session(BAD_ERROR_SERVER)
    try:
        try:
            s.request("initialize", {"protocolVersion": "2025-06-18",
                                     "capabilities": {},
                                     "clientInfo": {"name": "x", "version": "1"}},
                      timeout=5.0)
            assert False, "畸形 error 载荷必须抛 McpProtocolError"
        except mcp.McpProtocolError as e:
            assert "boom-string" in str(e)
    finally:
        s.stop()


def test_request_after_stop_raises_protocol_error():
    # M1：stop() 置空 _proc 后再 request——修前裸 AttributeError 逃逸 F5
    s = _session(LEGACY_SERVER)
    s.stop()
    try:
        s.request("initialize", {}, timeout=1.0)
        assert False, "会话已关闭必须抛 McpProtocolError"
    except mcp.McpProtocolError:
        pass


def test_stop_with_shim_tree_returns_promptly():
    # C1 的钉子：npx/uvx 是 .cmd shim，进程树三层——修前 terminate 只杀
    # shim 层，孙进程活着持写端，读线程堵在 ReadFile，本线程 close(p.stdout)
    # 等同一把锁 → stop() 挂到孙进程退场（实测 >60s）。修后树杀秒回。
    # 孙进程睡 20s：红态本用例 ~17-20s 后 FAIL，绿态 <2s。
    td = tempfile.mkdtemp(prefix="mcp_shim_")
    shim = Path(td) / "shim.cmd"
    shim.write_text(f'@"{sys.executable}" -c "import time; time.sleep(20)"\r\n',
                    encoding="utf-8")
    s = _session([str(shim)])
    time.sleep(0.5)   # 让树长出来：terminate 必须输掉与 cmd.exe 拉起孙进程的
                      # 赛跑，否则旧 stop() 侥幸秒回，钉子咬不住缺陷（红态实测
                      # 探针：spawn 后 sleep 0.5s 再 terminate，close 阻塞 17.8s）
    try:
        t0 = time.monotonic()
        s.stop()
        elapsed = time.monotonic() - t0
        assert elapsed < 10.0, f"stop() 耗时 {elapsed:.1f}s——树杀未生效"
    finally:
        s.stop()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 新 9 个 FAIL（`mcp._Session` 不存在）

- [ ] **Step 3: 实现 _Session（mcp.py，加在 load_config 之后）**

```python
# ── stdio 会话：传输 + 双代握手 ─────────────────────────────────
class _Session:
    """一个 MCP server 的子进程会话：spawn、JSON-RPC 读写、双代握手。

    并发模型：读线程把 stdout 每行塞进队列，请求方带超时取队列并按 id
    配对——Windows 管道没有 select，线程+队列是同步阻塞式的唯一跨平台
    解。请求严格串行（ReAct 串行调工具），不做并发会话——最简实现是
    诚实实现。无 id 的行是 notification：跳过（v0.15 不订阅任何通知）。
    id 不匹配的陈旧响应同样跳过——探测超时后迟到的那份 discover 响应
    就这样被天然丢弃，不需要额外的对账代码。
    """

    def __init__(self, name: str, cfg: dict,
                 discover_timeout: float = DISCOVER_TIMEOUT,
                 init_timeout: float = INIT_TIMEOUT,
                 call_timeout: float = CALL_TIMEOUT):
        self.name = name
        self.cfg = cfg
        self.discover_timeout = discover_timeout
        self.init_timeout = init_timeout
        self.call_timeout = call_timeout
        self.era: str | None = None          # "modern" / "legacy" / None=未握手
        self.protocol_version: str | None = None
        self.server_info: dict = {}
        self.capabilities: dict = {}
        self.error: str | None = None        # failed 状态的原因（/mcp 投影）
        self._proc: subprocess.Popen | None = None
        self._inbox: queue.Queue = queue.Queue()
        self._stderr: deque[str] = deque(maxlen=200)   # 环形缓冲，/mcp 详情可见
        self._next_id = 0
        self._wlock = threading.Lock()   # 读线程回 -32601 与请求线程并发写

    # ── 进程生命周期 ──
    def start(self) -> None:
        """spawn server 子进程并起读线程。

        Windows 注意：npx/uvx 是 .cmd shim，必须 shutil.which 解析全路径
        再入参数列表（CreateProcess 不解析 shim）。stdin/stdout 显式
        UTF-8（Windows 默认编码不可信，PYTHONUTF8 同款教训）；解码
        errors="replace"（server 侧输出不可控）。
        """
        exe = shutil.which(self.cfg["command"]) or self.cfg["command"]
        env = {**os.environ, **self.cfg["env"]}
        try:
            self._proc = subprocess.Popen(
                [exe, *self.cfg["args"]],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env, cwd=self.cfg["cwd"],
                encoding="utf-8", errors="replace",
            )
        except OSError as e:
            raise McpError(f"无法启动 {self.cfg['command']!r}：{e}") from e
        threading.Thread(target=self._read_loop, daemon=True).start()
        threading.Thread(target=self._stderr_loop, daemon=True).start()

    def stop(self) -> None:
        """树杀（含 shim 孙进程）→ 收尸 → 只关 stdin。

        Windows 现实：uvx/npx 是 .cmd shim，进程树是 client→cmd.exe→真
        server 三层，p.terminate() 只杀中间层——真 server 存活持着 stdout
        写端，读线程就永远堵在 ReadFile，此刻在本线程 close(p.stdout) 又
        会等同一把 io 锁，stop() 整体挂死（实测 shim 场景 >60s 不返回）。
        所以：① taskkill /T /F 树杀（POSIX 退回 terminate/kill）；
        ② stdout/stderr 不在本线程关——树死后读线程自然 EOF 收场（在
        自己的 finally），stdin 是唯一要本线程关的（解释器退出时 flush
        噪音只来自写端）。幂等，可重复调用。"""
        p, self._proc = self._proc, None
        if p is None:
            return
        if p.poll() is None:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                               capture_output=True, timeout=5)
            else:
                p.terminate()
                try:
                    p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    p.kill()
        try:
            p.wait(timeout=3)                     # 收尸，防 ResourceWarning
        except subprocess.TimeoutExpired:
            pass
        try:
            if p.stdin:
                p.stdin.close()
        except OSError:
            pass

    # ── 读线程 ──
    def _read_loop(self) -> None:
        """读线程：stdout 每行 → 队列。EOF/异常 → None 哨兵（请求方据此
        报进程退出而不是傻等到超时）。行长超上限按坏行入队。"""
        try:
            for raw in self._proc.stdout:
                if len(raw.encode("utf-8", "replace")) > MAX_LINE_BYTES:
                    self._inbox.put({"__bad_line__": True})
                    continue
                try:
                    item = json.loads(raw)
                except json.JSONDecodeError:
                    self._inbox.put({"__bad_line__": True})
                    continue
                if not isinstance(item, dict):
                    self._inbox.put({"__bad_line__": True})
                    continue          # 合法 JSON 但非对象（如裸 123）：按坏行处理
                # server→client 的请求（sampling/roots/elicitation 等 client
                # 原语——spec §11 边界）：一律 -32601 回绝（spec §9 承诺），
                # 绝不入队冒充响应
                if "method" in item and "id" in item:
                    try:
                        self._write({"jsonrpc": "2.0", "id": item["id"],
                                     "error": {"code": -32601,
                                               "message": "agentkeel: no client primitives"}})
                    except Exception:
                        pass          # stop() 已撤管道：回绝赶不上退场，静默即可
                    continue
                self._inbox.put(item)
        finally:
            self._inbox.put(None)

    def _stderr_loop(self) -> None:
        """server 的 stderr 是它的日志出口（规范明文），环形缓冲留底，
        /mcp 详情可看——不刷屏（F38 时代的刷屏教训）。"""
        try:
            for raw in self._proc.stderr:
                self._stderr.append(raw.rstrip("\n"))
        except Exception:
            pass                            # 进程退出时 stderr 关闭是常态

    # ── JSON-RPC 收发 ──
    def _modern_meta(self) -> dict:
        """modern 代每请求的 _meta 盖章（2026-07-28 无状态化：请求自带
        协议版本+客户端能力+客户端身份，server 不靠连接记忆任何东西）。"""
        return {_META_PV: MODERN_VERSION,
                _META_CLIENT_CAPS: {},
                _META_CLIENT_INFO: CLIENT_INFO}

    def _write(self, payload: dict) -> None:
        p = self._proc
        if p is None:
            raise McpProtocolError(f"{self.name}: server 会话已关闭")
        with self._wlock:                     # 管道写非原子，双线程收口于此
            p.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            p.stdin.flush()

    def request(self, method: str, params: dict | None = None,
                timeout: float | None = None, *, modern_stamp: bool = False) -> dict:
        """发请求 → 阻塞等匹配 id 的响应。

        超时抛 McpTimeout；JSON-RPC error 响应 / 坏行 / 进程退出抛
        McpProtocolError。modern_stamp=True 按 modern 规格盖章（探测期
        era 还没定，显式传）；era 定为 modern 后自动盖章。
        """
        self._next_id += 1
        rid = self._next_id
        p = dict(params or {})
        if modern_stamp or self.era == "modern":
            p["_meta"] = self._modern_meta()
        try:
            self._write({"jsonrpc": "2.0", "id": rid, "method": method,
                         "params": p})
        except OSError as e:
            tail = " | ".join(list(self._stderr)[-3:]) or "（空）"
            raise McpProtocolError(
                f"{self.name}: server 进程已退出（写入失败：{e}）；"
                f"stderr 尾部：{tail}") from e
        limit = timeout if timeout is not None else self.call_timeout
        deadline = time.monotonic() + limit
        while True:
            try:
                item = self._inbox.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                raise McpTimeout(
                    f"{self.name}: {method} 在 {limit}s 内无响应") from None
            if item is None:
                tail = " | ".join(list(self._stderr)[-3:]) or "（空）"
                raise McpProtocolError(
                    f"{self.name}: server 进程已退出；stderr 尾部：{tail}")
            if item.get("__bad_line__"):
                raise McpProtocolError(f"{self.name}: 响应行非法（超长或非 JSON）")
            if item.get("id") != rid:
                continue                  # notification / 陈旧响应：跳过
            if "error" in item:
                err = item["error"]
                if not isinstance(err, dict):
                    raise McpProtocolError(
                        f"{self.name}: {method} 被拒（畸形 error 载荷：{err!r}）")
                data = f" {err['data']}" if "data" in err else ""
                raise McpProtocolError(
                    f"{self.name}: {method} 被拒（{err.get('code')} "
                    f"{err.get('message', '')}{data}）")
            result = item.get("result") or {}
            if not isinstance(result, dict):
                raise McpProtocolError(
                    f"{self.name}: {method} 响应 result 非对象（{result!r}）")
            return result

    def notify(self, method: str, params: dict | None = None) -> None:
        """发 notification（不期待响应）。modern 代同样盖章。"""
        p = dict(params or {})
        if self.era == "modern":
            p["_meta"] = self._modern_meta()
        self._write({"jsonrpc": "2.0", "method": method, "params": p})
```

注意：stop() 树杀后子进程死亡 → 管道 EOF，读线程的 `for raw in self._proc.stdout` 自然退出并在 finally 放哨兵——daemon 线程不做 join。直连子进程与 shim 树都成立：树根死绝则所有写端关闭，EOF 是唯一真相。（旧表述「管道关闭收场」不成立：本线程 close(p.stdout) 会等读线程手里的 io 锁——shim 场景就是 stop() 挂死，树杀是唯一正解。）

- [ ] **Step 4: 跑测试确认通过**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 15 个 PASS
Run: `PYTHONUTF8=1 python -m pytest tests/test_mcp_offline.py -q`
Expected: 15 passed

- [ ] **Step 5: Commit**

```bash
git add mcp.py tests/test_mcp_offline.py
git commit -m "feat(v0.15): stdio JSON-RPC session - reader thread, id pairing, timeouts

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 5: legacy 握手（先只做回退路径，探测分支在 Chunk 2）

**Files:**
- Modify: `mcp.py`
- Modify: `tests/test_mcp_offline.py`

- [ ] **Step 1: 写失败测试（插在 `__main__` 块之前）**

```python
# ── legacy 握手（Task 5）──────────────────────────────────────

def test_legacy_handshake_shape():
    s = _session(LEGACY_SERVER)
    try:
        s._legacy_handshake()
        assert s.era == "legacy"
        assert s.protocol_version == "2025-06-18"
        assert s.server_info["name"] == "legacy-fixture"
    finally:
        s.stop()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 新 1 个 FAIL（`_legacy_handshake` 不存在）

- [ ] **Step 3: 实现 _legacy_handshake（mcp.py，加在 _Session.notify 之后）**

```python
    # ── 双代握手（spec §6 状态机）──
    def _legacy_handshake(self) -> None:
        """经典三步：initialize → 收 serverInfo/capabilities →
        notifications/initialized。server 回的 protocolVersion 可能与
        我们报的不同（旧如 2025-03-26）——收下并记录，我们只用两代
        通用的方法面（tools/list + tools/call），版本差异不影响 v0.15。"""
        result = self.request("initialize", {
            "protocolVersion": LEGACY_VERSION,
            "capabilities": {},
            "clientInfo": CLIENT_INFO,
        }, timeout=self.init_timeout)
        self.era = "legacy"
        self.protocol_version = result.get("protocolVersion", LEGACY_VERSION)
        self.server_info = result.get("serverInfo", {})
        self.capabilities = result.get("capabilities", {})
        self.notify("notifications/initialized")
```

- [ ] **Step 4: 跑测试确认通过 + 全套件回归**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 16 个 PASS
Run: `PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: 全绿（原 211 + 新 16 = 227）

- [ ] **Step 5: Commit**

```bash
git add mcp.py tests/test_mcp_offline.py
git commit -m "feat(v0.15): legacy initialize handshake

Co-Authored-By: Claude <noreply@anthropic.com>"
```

## Chunk 2: 双代状态机与工具并入（modern 夹具、探测回退、发现注册、执行、soul 剥离）

### Task 6: modern 代夹具 server

**Files:**
- Create: `tests/fixtures/mcp_modern_server.py`

- [ ] **Step 1: 写夹具 server**

```python
"""最小 modern 代 MCP server（2026-07-28 形状）——离线测试夹具。

server/discover 响应形状对照 spec §2.2：supportedVersions / capabilities /
ttlMs / _meta 里的 serverInfo。tools/call 会把请求 _meta 里的
protocolVersion 戳回显进结果文本——client 是否每请求盖章，一测便知。

手工冒烟（不经测试框架，直接喂一行 JSON）：
  echo '{"jsonrpc":"2.0","id":1,"method":"server/discover","params":{}}' | python tests/fixtures/mcp_modern_server.py
  echo '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"echo","arguments":{"text":"你好"},"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28"}}}' | python tests/fixtures/mcp_modern_server.py
预期：前者回一行 discover 响应（supportedVersions/_meta.serverInfo）；后者文本带 [meta.pv=2026-07-28] 戳。
"""
import json
import sys

# 钉死管道编码（理由同 legacy 夹具）：不钉死中文两头乱码——
# stdout 出去的编码、stdin 进来的解码，两个方向都要钉
sys.stdout.reconfigure(encoding="utf-8")
sys.stdin.reconfigure(encoding="utf-8")

SERVER_INFO = {"name": "modern-fixture", "version": "1.0.0"}
PV = "io.modelcontextprotocol/protocolVersion"

TOOLS = [
    {
        "name": "echo",
        "description": "回显文本并附请求 _meta 的 protocolVersion 戳",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
        "annotations": {"readOnlyHint": True},
    },
]


def _send(msg_id, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id,
                                 "result": result}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(msg, dict):
            continue                  # 非 object 行跳过（str 的 in 是子串匹配，会误判）
        if "method" not in msg or msg.get("id") is None:
            continue                  # 无 id 的是 notification，无 method 的是响应（server 侧不处理）——静默消化
        method = msg["method"]
        msg_id = msg["id"]
        params = msg.get("params") or {}
        meta = params.get("_meta") or {}
        if method == "server/discover":
            _send(msg_id, {"supportedVersions": ["2026-07-28"],
                           "capabilities": {"tools": {"listChanged": False}},
                           "ttlMs": 300000,
                           "cacheScope": "process",
                           "_meta": {"io.modelcontextprotocol/serverInfo": SERVER_INFO}})
        elif method == "tools/list":
            _send(msg_id, {"tools": TOOLS})
        elif method == "tools/call":
            args = params.get("arguments") or {}
            text = args.get("text", "") + f" [meta.pv={meta.get(PV)}]"
            _send(msg_id, {"content": [{"type": "text", "text": text}],
                           "isError": False})
        else:
            sys.stdout.write(json.dumps(
                {"jsonrpc": "2.0", "id": msg_id,
                 "error": {"code": -32601, "message": "Method not found"}},
                ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: 手工冒烟夹具**

Run: `echo '{"jsonrpc":"2.0","id":1,"method":"server/discover","params":{}}' | PYTHONUTF8=1 python tests/fixtures/mcp_modern_server.py`
Expected: 一行 JSON，`"supportedVersions":["2026-07-28"]` 且 `_meta` 含 serverInfo

- [ ] **Step 3: Commit**

```bash
git add tests/fixtures/mcp_modern_server.py
git commit -m "test(v0.15): modern-era MCP fixture server with meta stamping

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 7: 双代握手状态机（探测三分支）

**Files:**
- Modify: `mcp.py`
- Modify: `tests/test_mcp_offline.py`

- [ ] **Step 1: 核实 modern _meta 字段名（写代码前的事实核查——本项目铁律：引用第三方协议先查文档）**

Run: `curl -sSL --max-time 25 "https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture.md" | grep -n "clientInfo\|clientCapabilities\|protocolVersion\|serverInfo" | head -20`

Expected: 出现 `_meta` 内字段名的原文。对照 mcp.py 顶部四个 `_META_*` 常量：
- `io.modelcontextprotocol/protocolVersion` 已在 spec 核实过，不用动；serverInfo 在
  spec 里没有点分键形态——`_META_SERVER` 是否该写成点分键**以本次 curl 原文为准**，
  夹具与断言里若有出入一并改（常量与夹具字面量必须同源）
- 只需对照 `io.modelcontextprotocol/clientInfo` 与 `io.modelcontextprotocol/clientCapabilities` 这两个常量：若官方措辞不同，**以官方为准**只改 mcp.py 的这两个 `_META_*` 常量（夹具与 Task 9 断言用的都是 protocolVersion，不受影响）

- [ ] **Step 2: 写失败测试（插在 `__main__` 块之前）**

```python
# ── 双代握手状态机（Task 7）────────────────────────────────────

def test_handshake_modern_direct():
    s = _session(MODERN_SERVER)
    try:
        s.handshake()
        assert s.era == "modern"
        assert s.protocol_version == mcp.MODERN_VERSION
        assert s.server_info["name"] == "modern-fixture"
        assert s.capabilities["tools"] == {"listChanged": False}
    finally:
        s.stop()


def test_handshake_error_falls_back_to_legacy():
    # 规范的 legacy server 对 discover 回 -32601 → 立即回退，不等超时
    s = _session(LEGACY_SERVER, discover_timeout=2.0)
    t0 = time.monotonic()
    try:
        s.handshake()
        assert time.monotonic() - t0 < 1.0    # 即败回退：若退化成等满 2s 超时必越线
        assert s.era == "legacy"
        assert s.protocol_version == "2025-06-18"
    finally:
        s.stop()


def test_handshake_silence_falls_back_to_legacy():
    # 沉默的旧 server：discover 超时（0.6s 控测试时长）→ initialize 成功
    s = _session(SILENT_SERVER, discover_timeout=0.6)
    try:
        s.handshake()
        assert s.era == "legacy"
    finally:
        s.stop()
```

- [ ] **Step 3: 跑测试确认失败**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 新 3 个 FAIL（`handshake` 不存在）

- [ ] **Step 4: 实现 handshake（mcp.py，加在 `_legacy_handshake` 之前）**

```python
    def handshake(self) -> None:
        """双代 auto（Inspector 同款，spec §6）：探 server/discover
        （modern 盖章，短超时）→ ①正常响应 = modern；②JSON-RPC 错误
        （规范旧 server 的 -32601）= 回退 legacy；③超时（沉默的旧
        server）= 回退 legacy。回退路径上迟到的那份 discover 响应由
        request 的 id 配对天然丢弃，无需对账。

        已知取舍：若 modern server 响应 discover 慢过探测超时，会被
        误判为 legacy——initialize 对它必败，最终标 failed，/mcp 可见。
        stdio 本地 spawn 下 3s 已极宽裕，此取舍记入素材库。
        """
        try:
            result = self.request("server/discover",
                                  timeout=self.discover_timeout,
                                  modern_stamp=True)
            self.era = "modern"
            self.protocol_version = MODERN_VERSION
            self.server_info = (result.get("_meta") or {}).get(_META_SERVER, {})
            self.capabilities = result.get("capabilities", {})
            return
        except (McpTimeout, McpProtocolError):
            pass                     # 两种非 modern 结果殊途同归：回退
        self._legacy_handshake()
```

- [ ] **Step 5: 跑测试确认通过**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 19 个 PASS

- [ ] **Step 6: Commit**

```bash
git add mcp.py tests/test_mcp_offline.py
git commit -m "feat(v0.15): dual-era handshake - discover probe with fallback

Co-Authored-By: Claude <noreply@anthropic.com>"
```

**T7 终审加固（quality 裁决，两 commit 落地）**

- A1：`test_handshake_modern_direct` 补 `assert s.protocol_version == mcp.MODERN_VERSION`——era 字符串不是协议版本的证明（Step 2 块已同步）。
- A2：`test_handshake_error_falls_back_to_legacy` 钉 `time.monotonic() - t0 < 1.0`——「即败回退」从一次性手工计时升级为常驻断言（Step 2 块已同步）。
- B1-B3：`request()` 对非 dict result 抛 `McpProtocolError`（文案锁「非对象」，防裸 AttributeError 逃出 T8 的 `except McpError`；Task 3/4 块已同步）；夹具加 `--bad-result` 第五模式；新钉子（mutation 已验证：去守卫必红）：

```python
def test_request_rejects_non_dict_result():
    s = _session(BAD_RESULT_SERVER)
    try:
        try:
            s.request("initialize", timeout=5.0)
            assert False, "非 dict result 必须抛 McpProtocolError"
        except mcp.McpProtocolError as e:
            assert "非对象" in str(e)          # 锁路径专属文案
    finally:
        s.stop()
```

### Task 8: 工具发现与三表注册

**Files:**
- Modify: `mcp.py`
- Modify: `tests/test_mcp_offline.py`

- [ ] **Step 1: 写失败测试（插在 `__main__` 块之前）**

```python
# ── 工具发现与三表注册（Task 8）────────────────────────────────

def test_adapt_tool_levels():
    # readOnlyHint → read
    schema, level = mcp._adapt_tool("s", {"name": "a",
                                          "annotations": {"readOnlyHint": True}})
    assert level == "read"
    assert schema["function"]["name"] == "mcp__s__a"
    assert schema["type"] == "function"          # OpenAI 格式适配
    assert schema["function"]["parameters"]["type"] == "object"
    # 矛盾标注（readOnly + destructive 同时 true）→ 从严 execute
    _, lvl = mcp._adapt_tool("s", {"name": "b",
                                   "annotations": {"readOnlyHint": True,
                                                   "destructiveHint": True}})
    assert lvl == "execute"
    # 无标注 → write（从严需确认档，spec D5）
    _, lvl = mcp._adapt_tool("s", {"name": "c"})
    assert lvl == "write"


def test_adapt_tool_non_dict_annotations_tolerated():
    # 畸形 server 把 annotations 发成字符串——按无标注从严 write，不炸整表
    schema, level = mcp._adapt_tool("s", {"name": "x", "annotations": "oops"})
    assert level == "write"
    assert schema["function"]["name"] == "mcp__s__x"


def test_manager_loads_legacy_tools():
    p = _write_config({"t": {"command": sys.executable,
                             "args": [str(FIXTURES / "mcp_legacy_server.py")]}})
    registered = mcp.manager.load_tools(path=p)
    try:
        assert [x["function"]["name"] for x in registered] == \
            ["mcp__t__echo", "mcp__t__boom", "mcp__t__probe_client"]
        # 三表与来源全部就位（I17 原子注册的投影）
        assert "mcp__t__echo" in tools.TOOL_FUNCTIONS
        assert tools.TOOL_PERMISSION["mcp__t__echo"] == "read"    # readOnlyHint
        assert tools.TOOL_PERMISSION["mcp__t__boom"] == "write"   # 无标注从严
        assert tools._TOOL_ORIGIN["mcp__t__echo"] == "mcp"
        assert mcp.manager._routes["mcp__t__echo"] == ("t", "echo")   # 路由表：T9 call_tool 的命脉
        sess = mcp.manager.sessions["t"]
        assert sess.era == "legacy" and sess.error is None
    finally:
        mcp._reset_for_test()


def test_manager_failed_server_visible_not_fatal():
    p = _write_config({"nope": {"command": "definitely-not-a-real-cmd-xyz",
                                "args": []}})
    registered = mcp.manager.load_tools(path=p)
    try:
        assert registered == []
        s = mcp.manager.sessions["nope"]
        assert s.error                       # 失败原因可见（管理面不静默）
        assert s.era is None
    finally:
        mcp._reset_for_test()


def test_manager_config_error_disables_mcp():
    td = tempfile.mkdtemp(prefix="mcp_test_")
    p = Path(td) / ".mcp.json"
    p.write_text("{oops", encoding="utf-8")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        registered = mcp.manager.load_tools(path=p)
    assert registered == []
    assert "警告" in buf.getvalue()          # 一行警告，不崩主程序
```

- [ ] **Step 2: 跑测试确认失败**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 新 4 个 FAIL（`_adapt_tool` / `manager` 不存在）

- [ ] **Step 3: 实现 _adapt_tool、_executor、MCPManager（mcp.py，追加在 _Session 类之后）**

```python
# ── 工具发现与三表注册 ─────────────────────────────────────────
def _adapt_tool(server_name: str, tool: dict) -> tuple[dict, str]:
    """MCP tools/list 条目 → (OpenAI schema, AgentKeel 权限级别)。

    命名空间化 mcp__<server>__<tool>（Claude Code 同款）：防撞名 +
    模型从名字知来源。annotations 映射（spec D5）：destructiveHint →
    execute、readOnlyHint → read、其余/无标注 → write（从严需确认档；
    两者同时为真的矛盾标注从严取 execute）。hints 不是保证——映射到的
    只是确认档位，信任边界永远在 Host 的确认门与沙箱。
    """
    name = f"mcp__{server_name}__{tool.get('name', '')}"
    ann = tool.get("annotations")
    if not isinstance(ann, dict):
        ann = {}                 # 畸形 server 的字符串标注：按无标注从严
    if ann.get("destructiveHint") is True:
        level = "execute"
    elif ann.get("readOnlyHint") is True:
        level = "read"
    else:
        level = "write"
    schema = {"type": "function", "function": {
        "name": name,
        "description": tool.get("description") or "",
        "parameters": tool.get("inputSchema")
                      or {"type": "object", "properties": {}},
    }}
    return schema, level


def _executor(mgr: "MCPManager", full_name: str):
    """工具执行器闭包（注册进 TOOL_FUNCTIONS 的那一个）——内核
    execute_tool 零改动（load_skill 同款：表内执行器委托外层）。
    签名 **arguments 对齐内核 dispatch 约定（TOOL_FUNCTIONS[name]
    (**arguments)，delegate/load_skill 均参数名匹配）——T9 首次贯通
    执行路径时发现 dict 单参形式 TypeError，随 T9 修正（计划所有者
    裁决）。"""
    def _call(**arguments) -> str:
        return mgr.call_tool(full_name, arguments)
    return _call


class MCPManager:
    """全部 server 会话与工具路由的持有者（模块级单例 manager）。

    失败语义：单 server 失败只记 error（/mcp 投影可见），不拦其它
    server、不拦 AgentKeel 启动——降级为"没有这个 server"。
    """

    def __init__(self):
        self.sessions: dict[str, _Session] = {}
        self._routes: dict[str, tuple[str, str]] = {}   # 全名 → (server, 原名)

    def load_tools(self, path: Path | None = None) -> list[dict]:
        """读配置 → 逐 server 连接+握手+发现+注册。返回已注册 schema 的
        投影（供启动横幅与测试断言）。重复调用先清会话与路由（核心三表不动
        ——v0.15 无重载路径，改配置需重启）。"""
        self.shutdown()
        try:
            cfg_all = load_config(path or CONFIG_PATH)
        except McpConfigError as e:
            print(f"[mcp] 警告：{e}；MCP 已关闭")
            return []
        registered: list[dict] = []
        for name, cfg in cfg_all.items():
            sess = _Session(name, cfg)
            try:
                sess.start()
                sess.handshake()
                tools_raw = sess.list_tools()
            except McpError as e:
                sess.stop()
                sess.error = str(e)
                self.sessions[name] = sess      # failed 也入册（/mcp 显示原因）
                print(f"[mcp] server {name} 连接失败：{e}")
                continue
            self.sessions[name] = sess
            for raw in tools_raw:
                if not isinstance(raw, dict) or not raw.get("name"):
                    continue                    # 畸形条目跳过，不拖垮整表
                schema, level = _adapt_tool(name, raw)
                full = schema["function"]["name"]
                if full in self._routes:
                    continue                    # 同表重复 / 极端名撞车：先到先得
                ext_api.register_tool(schema, _executor(self, full),
                                      permission=level)
                self._routes[full] = (name, raw["name"])
                registered.append(schema)
        return registered

    def shutdown(self) -> None:
        """杀全部 server 子进程并清路由（退出路径调用；幂等）。"""
        for sess in self.sessions.values():
            sess.stop()
        self.sessions.clear()
        self._routes.clear()

    def _reset_for_test(self) -> None:
        """单测隔离：拆会话 + 把 mcp__* 从全局三表摘除（生产不调用）。"""
        self.shutdown()
        tools.TOOL_SCHEMA[:] = [t for t in tools.TOOL_SCHEMA
                                if not t["function"]["name"].startswith("mcp__")]
        for d in (tools.TOOL_FUNCTIONS, tools.TOOL_PERMISSION,
                  tools._TOOL_ORIGIN):
            for k in [k for k in d if k.startswith("mcp__")]:
                d.pop(k)
```

模块级门面（mcp.py 文件末尾）：

```python
# ── 模块级门面（main 与 commands 只看这一层）──────────────────
ext_api = extensions.ExtensionAPI("mcp")     # 来源标签：/status 显示 mcp
manager = MCPManager()


def load_tools(path: Path | None = None) -> list[dict]:
    return manager.load_tools(path)


def shutdown() -> None:
    manager.shutdown()


def _reset_for_test() -> None:
    manager._reset_for_test()
```

注意：`load_tools` 里调用了 `sess.list_tools()`（Task 9 才实现）。本任务的实现把 `list_tools` 一并加上（`_Session` 类内、`notify` 之后）：

```python
    def list_tools(self) -> list[dict]:
        self.tools = (self.request("tools/list", timeout=self.call_timeout)
                      .get("tools", []))
        return self.tools
```

同时把 `__init__` 里的 `self.tools: list[dict] = []` 补上（Task 4 的字段清单没有它——这是 Task 4 遗漏字段，随本任务补）。

> T8 备忘（T5 终审）：可选加固——legacy 夹具加一道「未收 notifications/initialized
> 前 tools/list 拒答」的门，第三步 notify 即从 live 探针认证升级为套件钉死，
> 现有用例免费受益；不做也不阻塞本任务。

- [ ] **Step 4: 跑测试确认通过 + 全套件回归**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 25 个 PASS
Run: `PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: 全绿

- [ ] **Step 5: Commit**

```bash
git add mcp.py tests/test_mcp_offline.py
git commit -m "feat(v0.15): tool discovery and 3-table registration via extensions

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 9: 工具执行路径（tools/call）

**Files:**
- Modify: `mcp.py`
- Modify: `tests/test_mcp_offline.py`

- [ ] **Step 1: 写失败测试（插在 `__main__` 块之前）**

```python
# ── 工具执行路径（Task 9）──────────────────────────────────────

def _load_legacy_manager():
    """测试公共步：挂 legacy 夹具并断言连上（era=legacy）——连接失败
    在这里就炸，不把错误带到下游断言里变成谜语。"""
    mcp._reset_for_test()
    p = _write_config({"t": {"command": sys.executable,
                             "args": [str(FIXTURES / "mcp_legacy_server.py")]}})
    mcp.manager.load_tools(path=p)
    assert mcp.manager.sessions["t"].era == "legacy"


def test_call_roundtrip_via_execute_tool():
    _load_legacy_manager()
    try:
        # read 级免确认——execute_tool 走既有确认门管道（内核零改动）
        out = tools.execute_tool("mcp__t__echo", {"text": "你好"},
                                 allowed_tools={"mcp__t__echo"})
        assert out == "你好"
    finally:
        mcp._reset_for_test()


def test_call_is_error_returns_text():
    _load_legacy_manager()
    try:
        # boom 无标注 → write 级需确认：显式传 confirm（pytest 无 stdin，
        # 不传会落到 _default_confirm 的 input() 直接 ERROR）
        out = tools.execute_tool("mcp__t__boom", {},
                                 confirm=lambda _d: True,
                                 allowed_tools={"mcp__t__boom"})
        # F5：server 侧工具错误是模型要观察的事实——文本回填，不抛异常
        assert out.startswith("[MCP 工具错误]") and "boom 炸了" in out
    finally:
        mcp._reset_for_test()


def test_call_unknown_tool_returns_text():
    mcp._reset_for_test()
    out = mcp.manager.call_tool("mcp__ghost__x", {})
    assert out.startswith("[MCP 错误]")


def test_call_after_server_death_returns_text():
    _load_legacy_manager()
    try:
        sess = mcp.manager.sessions["t"]
        sess._proc.kill()
        sess._proc.wait(timeout=3)
        out = tools.execute_tool("mcp__t__echo", {"text": "hi"},
                                 allowed_tools={"mcp__t__echo"})
        assert out.startswith("[MCP 错误]") and "已退出" in out
        assert sess.error                       # 死亡回填：/mcp 必须能看到真相
    finally:
        mcp._reset_for_test()


def test_modern_call_stamps_meta():
    mcp._reset_for_test()
    p = _write_config({"m": {"command": sys.executable,
                             "args": [str(FIXTURES / "mcp_modern_server.py")]}})
    mcp.manager.load_tools(path=p)
    try:
        assert mcp.manager.sessions["m"].era == "modern"
        out = tools.execute_tool("mcp__m__echo", {"text": "hi"},
                                 allowed_tools={"mcp__m__echo"})
        # 夹具把请求 _meta 的 protocolVersion 戳回显——每请求盖章的端到端证明
        assert out == "hi [meta.pv=2026-07-28]"
    finally:
        mcp._reset_for_test()


def test_server_request_gets_32601_rejection():
    # server→client 的请求原语（spec §9/§11 边界）：-32601 回绝且会话不受扰
    # （夹具 probe_client 先发 sampling/createMessage 请求，再把收到的回绝码回显）
    _load_legacy_manager()
    try:
        out = tools.execute_tool("mcp__t__probe_client", {},
                                 confirm=lambda d: True,
                                 allowed_tools={"mcp__t__probe_client"})
        assert out == "probe=-32601"
    finally:
        mcp._reset_for_test()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 新 6 个 FAIL（`call_tool` 不存在）

- [ ] **Step 3: 实现 call_tool（MCPManager 内、shutdown 之前）与 _Session.call（_Session 类内、list_tools 之后）**

```python
    # _Session 内：
    def call(self, tool: str, arguments: dict) -> dict:
        return self.request("tools/call",
                            {"name": tool, "arguments": arguments},
                            timeout=self.call_timeout)
```

```python
    # MCPManager 内：
    def call_tool(self, full_name: str, arguments: dict) -> str:
        """执行 mcp__<server>__<tool>：路由 → tools/call → content 拼
        文本。isError 与一切故障都返回文本（F5：工具失败以错误字符串
        给模型）；tool 消息配对由内核保证（I1），本方法从不断言崩循环。"""
        route = self._routes.get(full_name)
        if route is None:
            return f"[MCP 错误] 工具 {full_name} 未注册"
        server, raw_name = route
        sess = self.sessions.get(server)
        if sess is None or sess.error:
            return f"[MCP 错误] server {server} 不可用"
        try:
            result = sess.call(raw_name, arguments)
        except McpError as e:
            p = sess._proc
            if p is not None and p.poll() is not None:
                sess.error = str(e)      # 进程真死才标 failed——超时/协议错不算（活 server 不能被一次坏调用永久锁死）
            return f"[MCP 错误] {e}"
        text = "\n".join(c.get("text", "") for c in (result.get("content") or [])
                         if isinstance(c, dict))
        if result.get("isError"):
            return f"[MCP 工具错误] {text}"
        return text
```

- [ ] **Step 4: 跑测试确认通过**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 31 个 PASS
Run: `PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: 全绿

- [ ] **Step 5: Commit**

```bash
git add mcp.py tests/test_mcp_offline.py
git commit -m "feat(v0.15): tools/call execution - text-first errors, meta stamping

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 10: SubAgent 默认拒绝 MCP（soul 剥离）

**Files:**
- Modify: `soul.py:126-127`
- Modify: `tests/test_mcp_offline.py`

- [ ] **Step 1: 写失败测试（插在 `__main__` 块之前）**

```python
# ── SubAgent 默认拒绝 MCP（Task 10，spec §7）──────────────────

class _NoWhitelist:
    allowed_tools = None            # 无白名单 soul（frontmatter 不写 tools:）


class _Whitelist:
    allowed_tools = ["mcp__t__echo", "read_file"]


def _register_fake_mcp_tool():
    schema = {"type": "function", "function": {
        "name": "mcp__t__echo", "description": "x",
        "parameters": {"type": "object", "properties": {}}}}
    extensions.ExtensionAPI("mcp").register_tool(schema, lambda a: "ok",
                                                 permission="read")


def test_tools_for_soul_default_denies_mcp():
    mcp._reset_for_test()
    try:
        _register_fake_mcp_tool()
        schema_out, funcs_out = soul.tools_for_soul(_NoWhitelist(), depth=0)
        # 现机制对无白名单 soul 返回全量双表——v0.15 起剥离 mcp__*（默认拒绝）
        assert not any(n.startswith("mcp__") for n in funcs_out)
        assert "bash" in funcs_out               # 其余工具照旧全量
    finally:
        mcp._reset_for_test()   # 假工具不过夜——下游套件对三表精确数数


def test_tools_for_soul_whitelist_opts_in_mcp():
    mcp._reset_for_test()
    try:
        _register_fake_mcp_tool()
        _, funcs_out = soul.tools_for_soul(_Whitelist(), depth=1)
        assert "mcp__t__echo" in funcs_out       # 白名单显式写 mcp__ 名 → 放开
    finally:
        mcp._reset_for_test()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 新 1 个 FAIL（default_denies 用例：`assert not any(...)` 失败——修复前
mcp 工具混入全量表；whitelist 用例修复前后都过，它验证的是放行方向）

- [ ] **Step 3: 实现（soul.py:126-127）**

把：

```python
    names = set(soul.allowed_tools) if soul.allowed_tools is not None \
        else set(TOOL_FUNCTIONS)
```

改为：

```python
    # v0.15：无白名单 soul 剥离 mcp__*（SubAgent 默认拒绝 MCP——外部
    # server 的工具面不可预知，放权必须显式）；白名单写了 mcp__ 名才放开
    names = set(soul.allowed_tools) if soul.allowed_tools is not None \
        else {n for n in TOOL_FUNCTIONS if not n.startswith("mcp__")}
```

- [ ] **Step 4: 跑测试确认通过 + 全套件回归**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 34 个 PASS
Run: `PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: 全绿（既有 soul 深度矩阵用例不受影响——现役 5 个 soul 都是白名单型）

- [ ] **Step 5: Commit**

```bash
git add soul.py tests/test_mcp_offline.py
git commit -m "feat(v0.15): subagents default-deny MCP tools, whitelist opt-in

Co-Authored-By: Claude <noreply@anthropic.com>"
```

## Chunk 3: 集成收口（/mcp 命令、main 接线、全量回归、文档、live 冒烟）

### Task 11: `/mcp` 命令（状态投影）

**Files:**
- Modify: `mcp.py`（文件末尾追加 `status_report`）
- Modify: `commands.py`（处理器 + COMMANDS 注册）
- Modify: `tests/test_mcp_offline.py`

- [ ] **Step 1: 写失败测试（插在 `__main__` 块之前）**

```python
# ── /mcp 命令与状态投影（Task 11）──────────────────────────────

def test_mcp_command_registered():
    assert "/mcp" in commands.COMMANDS


def test_status_report_lists_servers_and_tools():
    _load_legacy_manager()
    try:
        out = mcp.status_report()
        assert "legacy" in out and "mcp__t__echo" in out
        assert "read" in out                       # 每工具带安全级别（spec §8）
        detail = mcp.status_report("t")
        assert "legacy-fixture" in detail          # serverInfo 可见
        assert "原样返回" in detail                # 工具 schema 摘要可见（spec §8）
        assert mcp.status_report("ghost").startswith("server ghost")
    finally:
        mcp._reset_for_test()


def test_status_report_empty():
    mcp._reset_for_test()
    assert "无已连接" in mcp.status_report()       # 管理面不静默


def test_mcp_command_handler_prints():
    _load_legacy_manager()
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            commands.COMMANDS["/mcp"][1](None, None, [], "")
        assert "mcp__t__echo" in buf.getvalue()
    finally:
        mcp._reset_for_test()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 新 4 个 FAIL（`status_report` 不存在 / `/mcp` 未注册）

- [ ] **Step 3: 实现 status_report（mcp.py 末尾、模块级门面之后）**

```python
def status_report(detail: str = "") -> str:
    """/mcp 投影：无参 = server 列表 + 工具清单；带名 = 单 server 详情
    （握手结果/能力/stderr 尾部）。管理面不静默——空配置、失败原因、
    未知名称都要有可见输出（本版新增不变量，随版补登 SPEC 不变量表）。"""
    if not manager.sessions:
        return "（无已连接的 MCP server——未配置 .mcp.json 或全部连接失败）"
    if detail:
        s = manager.sessions.get(detail)
        if s is None:
            return f"server {detail} 不存在或未连接"
        lines = [f"{detail} · era={s.era} · "
                 f"protocol={s.protocol_version or MODERN_VERSION}",
                 f"serverInfo: {json.dumps(s.server_info, ensure_ascii=False)}",
                 f"capabilities: {json.dumps(s.capabilities, ensure_ascii=False)}",
                 "工具 schema 摘要："]
        for t in tools.TOOL_SCHEMA:
            fn = t["function"]
            if fn["name"].startswith(f"mcp__{detail}__"):
                lines.append(f"  · {fn['name']} · "
                             f"{tools.TOOL_PERMISSION.get(fn['name'], 'execute')}"
                             f" · {(fn.get('description') or '')[:40]}")
        if s.error:
            lines.append(f"最近错误：{s.error}")
        tail = list(s._stderr)[-5:]
        if tail:
            lines.append("stderr 尾部：")
            lines += [f"  {t}" for t in tail]
        return "\n".join(lines)
    lines = []
    for name, s in manager.sessions.items():
        if s.error:
            lines.append(f"{name} · failed · {s.error}")
            continue
        ntools = sum(1 for full, (srv, _) in manager._routes.items()
                     if srv == name)
        lines.append(f"{name} · {s.era} · {ntools} 个工具")
        for full, (srv, _) in sorted(manager._routes.items()):
            if srv == name:
                lines.append(f"  · {full} · "
                             f"{tools.TOOL_PERMISSION.get(full, 'execute')}")
    return "\n".join(lines)
```

- [ ] **Step 4: commands.py 加处理器与注册**

在 commands.py 处理器区（任一现有 `_run_*` 附近）加：

```python
def _run_mcp(client, cfg, history, arg=""):
    """/mcp [名称]：无参 = server 列表 + 工具清单；带名 = 单 server 详情。"""
    print(mcp.status_report(arg.strip()))
```

commands.py 顶部 import 区加 `import mcp`（L2 层内互依，合法）。

COMMANDS 注册表加一行（键风格与现有一致）：

```python
    "/mcp": ("查看 MCP server 连接状态与工具清单", _run_mcp),
```

- [ ] **Step 5: 跑测试确认通过**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 39 个 PASS
Run: `PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: 全绿

- [ ] **Step 6: Commit**

```bash
git add mcp.py commands.py tests/test_mcp_offline.py
git commit -m "feat(v0.15): /mcp command - server status projection

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 12: main.py 接线（启动 + 三出口）

**Files:**
- Modify: `main.py`

- [ ] **Step 1: 顶部 import**

main.py import 区加 `import mcp`（L3 可依赖任意层）。

- [ ] **Step 2: 启动接入——`extensions.load_all(commands=commands.COMMANDS)`（约 356 行）之后插入**

```python
    # v0.15：MCP server 接入——扩展装载后、启动横幅前；失败 server 不拦
    # 启动（/mcp 可见原因）；无 .mcp.json = 零开销（一行都不打）
    mcp_tools = mcp.load_tools()
    if mcp_tools:
        n_servers = sum(1 for s in mcp.manager.sessions.values() if not s.error)
        print(f"[mcp] 已接入 {n_servers} 个 server，{len(mcp_tools)} 个工具"
              f"并入工具表（/mcp 查看详情）")
```

（真实生态 server 首跑要下载包（uvx/npx 冷缓存数十秒），load_tools 同步连接
会让这行横幅迟迟不出现——冒烟时先预热缓存（Task 15），不是 bug。）

- [ ] **Step 3: 三个出口补 mcp.shutdown()**

（main.py 有三条退出路径，一条都不能漏——shutdown 幂等且不抛，重复调用无害。）

①**单发模式出口**：单发路径的 `finally:` 块（约 392 行）——**块内第一行**、
`extensions.emit("session_end")` 之前加：

```python
            mcp.shutdown()                   # v0.15：MCP 子进程随会话退场
```

（session_end 的 Ctrl+C 纪律保持原样，不动。）

②**REPL 出口**：REPL 循环结束后、`session_end` 钩子（约 471 行）之前加：

```python
    # v0.15：MCP 子进程随会话退场（terminate→kill 兜底，幂等）
    mcp.shutdown()
```

③**空管道早退出口**：单发 pre-flight 判定「管道输入为空」后的直接 `return`
（约 381 行）。**这个出口在 Step 2 的 load_tools 之后、上述两出口之前**——return
前加一行 `mcp.shutdown()`。评审轮抓出的漏网出口：不补的话 `.mcp.json` 存在时
`printf "" | python main.py` 会漏杀 MCP 子进程，靠 OS 关句柄碰运气回收。

- [ ] **Step 4: 验证零开销路径与零崩路径**

Run: `printf "" | PYTHONUTF8=1 python main.py`
Expected: 打印「管道输入为空」后正常退出，全程无 `[mcp]` 行（无 .mcp.json =
零开销），无 traceback，无残留 python 子进程

Run: `PYTHONUTF8=1 python -c "import mcp; print(mcp.status_report())"`
Expected: `（无已连接的 MCP server——未配置 .mcp.json 或全部连接失败）`——管理
命令不静默。注意**不要**用管道喂 "/mcp" 来验证：非 TTY 的 stdin 会被单发
pre-flight 整体当成任务，斜杠命令进不了 REPL（v0.12 既有行为，评审轮核实）

Run: `PYTHONUTF8=1 python -c "import main; print('import ok')"`
Expected: `import ok`

- [ ] **Step 5: Commit**

```bash
git add main.py
git commit -m "feat(v0.15): wire MCP into startup and all three exit paths

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 13: 全量回归

**Files:** 无新改动（回归门）

- [ ] **Step 1: pytest 全套件**

Run: `PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: 全绿（v0.14 收官时 16 套 211 用例 + 本版新增 40 = 251，含终审修复回归 1 项，如有出入查明再继续）

- [ ] **Step 2: 新测试文件 standalone 双跑**

Run: `PYTHONUTF8=1 python tests/test_mcp_offline.py`
Expected: 40 个 PASS，退出码 0

- [ ] **Step 3: 结构闸门 standalone**

Run: `PYTHONUTF8=1 python tests/test_structure_offline.py`
Expected: 全 PASS（mcp.py 在 LAYERS 且依赖方向合法）

- [ ] **Step 4: 如有红，修复后重跑；全绿则无 commit（本任务无新改动）**

### Task 14: 文档收口

**Files:**
- Modify: `docs/agentkeel-spec.md`
- Modify: `docs/agent-design-notes.md`
- Modify: `README.md`
- Modify: `main.py`（仅 VERSION 常量）
- Modify: `ReleaseNotes.md`

- [ ] **Step 1: agentkeel-spec.md——v0.15 特性节 + 新不变量**

先读该文件确认版本节与不变量表（I1-I27）的现行格式，然后：
1. 按既有版本节格式新增 v0.15 节：MCP 双代 stdio 客户端（spec 文档链接、mcp.py L2、
   双代 auto 三分支、annotations 映射 D5、tools-only 边界）
2. 不变量表追加（编号顺延现表）：

   > **I28 管理面不静默**：REPL 管理命令与连接失败必须有可见输出（/mcp 对空配置、
   > failed server、未知名称都返回文案）——循环侧的 I4（终止必产出显式结果）不覆盖
   > 管理面，本版补位。

- [ ] **Step 2: agent-design-notes.md——7.3 挂账五问逐问落答**

读 7.3 节（约行 1693-1711），把五问改写为已答状态并各给一句结论 + 指向
`docs/superpowers/specs/2026-10-15-mcp-client-design.md`：
①最小方法集 → legacy 三步握手 + tools/list + tools/call；modern 换 discover + 每请求 _meta 盖章
②schema 合并 → 命名空间化 `mcp__<server>__<tool>` + 全量并表（固定税如实记边界，瘦身仍挂账）
③容错差异 → 超时三分支、id 配对天然丢陈旧响应、F5 错误文本
④信任边界 → annotations 映射 + 从严默认 + "hints 不是保证"
⑤"从 5 个工具到无限工具" → 与 Skills 的"知识无限"对仗成章

再追加一小节 v0.15 教材点（素材向）：探测-回退模式、超时是协议的一部分、
线程+队列是 Windows 管道阻塞 IO 的唯一跨平台解、npx/uvx 的 .cmd shim 坑、
两代协议并存的生态现实（Inspector protocol eras）。

- [ ] **Step 3: README.md——MCP 一节**

新增小节：`.mcp.json` 示例（fetch + filesystem 两个 server）、字段说明
（command/args/env/cwd）、`.gitignore` 已含 `.mcp.json`（env 可能写 key）、
`/mcp` 命令用法、SubAgent 默认不见 MCP 工具的说明。

- [ ] **Step 4: 版本收口两件套**

1. `main.py` 顶部 `VERSION = "v0.14"` → `"v0.15"`（启动横幅的单一版本源，main.py:68 附近）
2. `ReleaseNotes.md` 置顶新增 v0.15 条目（自 v0.8 起每版一条的惯例）：一句话主题
   （MCP 双代 stdio 客户端——工具无限，与 Skills「知识无限」对仗）+ 要点列表
   （`.mcp.json` 配置、双代 auto 协商、annotations 映射三级安全门、`/mcp` 管理命令、
   SubAgent 默认拒绝 MCP 工具）

- [ ] **Step 5: Commit**

```bash
git add docs/agentkeel-spec.md docs/agent-design-notes.md README.md main.py ReleaseNotes.md
git commit -m "docs(v0.15): spec section, invariant I28, notes 7.3 answers, README, release notes

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 15: live 冒烟（真实生态 server，人工执行）

**Files:**
- Create: `.mcp.json`（真实配置——**不入库**，.gitignore 已挡）
- Modify: `docs/agentkeel-spec.md`（仅当冒烟发现真实故障时，记故障表 F 条目）

- [ ] **Step 1: 预检工具链 + 预热缓存**

Run: `uvx --version && npx --version`
Expected: 两者都有版本号；任一缺失则该路冒烟跳过并记录（不阻塞其余）

**预热**（真实生态 server 首跑要下载包，冷缓存撞上探测超时会被误标 failed——先灌缓存排除伪故障）：

Run: `uvx mcp-server-fetch --help`
Run: `npx -y @modelcontextprotocol/server-filesystem --help`
Expected: fetch 打印帮助后退出；fs server 无 --help 会直接启动，Ctrl+C 结束即可。
两个包进本地缓存后再跑下面的连接冒烟

- [ ] **Step 2: 写真实 .mcp.json（项目根，不入库）**

```json
{
  "mcpServers": {
    "fetch": { "command": "uvx", "args": ["mcp-server-fetch"] },
    "fs":    { "command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "D:/VibeCoding/AgentKeel"] }
  }
}
```

- [ ] **Step 3: 连接与发现冒烟（直连 harness——管道喂 "/mcp" 进不了 REPL）**

Run: `PYTHONUTF8=1 python -c "import mcp; t = mcp.load_tools(); print(len(t), 'tools'); print(mcp.status_report()); mcp.shutdown()"`
Expected: 打印工具数；两行 server（fetch/fs · era（预期 legacy，两生态现行 server
均为 2025 代）· 工具数）与工具清单（命名空间化 `mcp__fetch__*` / `mcp__fs__*`，
每行带安全级别）；若标 failed，先原样重跑一次（冷缓存伪故障）再记 F 条目

- [ ] **Step 4: 横幅、详情与安全门冒烟（真交互——管道进不了 REPL）**

Run: `PYTHONUTF8=1 python main.py`（交互）：
1. 启动横幅有 `[mcp] 已接入 2 个 server…`
2. `/mcp` → 两行 server + 工具清单（每行带安全级别）；`/mcp fetch` →
   serverInfo/capabilities/工具 schema 摘要/stderr 尾部可见
3. 提一个会触发 fetch 工具的任务（如"抓取 https://example.com 的标题"）→
   fetch 工具 readOnlyHint → read 级自动放行，结果回填
4. 提一个触发 fs 写入的任务（如"在 workspace 下建 a.txt 写入 hi"）→
   write 级确认门弹出（默认拒绝路径也要试一次——按 N）
5. `/q` 退出 → `tasklist | findstr /i "node python"` 确认无残留子进程

- [ ] **Step 5: 零开销路径复验**

把 `.mcp.json` 改名 `.mcp.json.bak`，`printf "" | PYTHONUTF8=1 python main.py`
Expected: 打印「管道输入为空」正常退出，无任何 `[mcp]` 行（零开销复验）；改回后恢复。

- [ ] **Step 6: 收尾**

冒烟发现的真实故障按格式记入 agentkeel-spec.md 故障表（新 F 条目）并修复；
无论结果如何，更新记忆文件 `project_agentkeel_status.md`（v0.15 状态行）。
最后：

```bash
git add docs/agentkeel-spec.md   # （以及任何冒烟修复涉及的文件，逐一显式列出）
git commit -m "docs(v0.15): live smoke results recorded

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## 计划外已知取舍（实现者须知，不改代码）

1. **modern server 慢于探测超时会被误判 legacy** → initialize 必败 → failed（/mcp 可见）。
   stdio 本地 spawn 下 3s 极宽裕，接受此取舍（mcp.py handshake docstring 已记）。
2. **行长上限是事后检查**：`for raw in stdout` 先整行读入再验长，单行超大仍会瞬时占内存
   （上限 10MB 是止损线不是硬闸）——诚实边界，不为此引入逐块读取的复杂度。
3. **`tests/fixtures/` 下的夹具 server 不在 LAYERS**（非根级模块，结构闸门不扫描），
   属预期。
4. **mcp.py 模块名与 pip 的 mcp SDK 重名**：本地文件在 sys.path 前列，遮蔽同名第三方包，
   无冲突（本项目不装该 SDK）。
5. **测试累计计数已漂移，绿态以实际输出为准**：T2 评审修复（d048538）给 Task 2 加了
   2 条用例（4→6），下游全部累计 Expected（如 Task 13 的 239/28）整体 +2 偏移，且旧
   基线本身存在内部矛盾——不做批量平移。约定：各 Task 绿态步骤跑出的真实总数与计划
   Expected 不符时，在同一 commit 里顺手把该行计数改对（天然收敛到真实值）。
6. **T4 终审非阻塞建议（挂账，T15 前可加固）**：shim 树杀测试只钉「stop() 快速返回」
   未钉「树真死」（/T 误删时孤儿静默回归而测试仍绿）——T15 live 冒烟的 tasklist 残留
   核查是天然终检；如需提前加固，补 marker 存活断言或以启动 flag 文件替代 0.5s 养树。
   同族可选：taskkill 的 FileNotFoundError/TimeoutExpired 一行封口（Windows 上概率趋零）。


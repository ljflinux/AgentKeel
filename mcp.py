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
CLIENT_INFO = {"name": "agentkeel", "version": "0.17"}    # 版本与 commands.VERSION 双源维护：升版时一并更新（v0.15.1 起 VERSION 在 commands）

DISCOVER_TIMEOUT = 10.0   # 探测超时：沉默的 legacy server 靠它回退（spec §6）。
                          # v0.17 patch 3→10：原 3s 的"stdio 本地 spawn 已极
                          # 宽裕"假设被 uvx 打破（Windows 上温启 2-7s、冷启
                          # 10-30s，live 三连翻车实证）——超时窗口的宽度不
                          # 是协议属性，是启动链属性。加长的代价只落在沉默
                          # legacy 的超时回退路径上（回 -32601 的即败回退不变）
INIT_TIMEOUT = 10.0       # legacy initialize 比探测宽（server 启动可能慢）
CALL_TIMEOUT = 120.0      # 工具调用超时（fetch 类工具可能慢）
MAX_LINE_BYTES = 10 * 1024 * 1024   # 响应行上限：失控 server 的止损线

# modern 代每请求 _meta 盖章的字段名（2026-07-28 learn/architecture；
# Task 7 附核实步骤）
_META_PV = "io.modelcontextprotocol/protocolVersion"
_META_SERVER = "io.modelcontextprotocol/serverInfo"
_META_CLIENT_INFO = "io.modelcontextprotocol/clientInfo"
_META_CLIENT_CAPS = "io.modelcontextprotocol/clientCapabilities"

# modern server 拒绝 legacy initialize 握手的错误码（v0.17 patch，本机
# uvx fetch server live 实证取值——server 亲口报"connection is serving
# the 2026-07-28 protocol; the initialize handshake is not accepted"，
# 附 data{supported,requested}。握手状态机第④转移的判据）。
MODERN_REJECT_CODE = -32022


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


class McpRejected(McpProtocolError):
    """server 以 JSON-RPC error 显式拒绝请求——保留结构化 code，握手
    状态机据此识别 modern server 的 -32022（v0.17 patch 自愈路径的
    判据；字符串嗅探自家错误文案太脆）。"""

    def __init__(self, message: str, code=None):
        super().__init__(message)
        self.code = code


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
        cwd = entry.get("cwd")
        if cwd is not None and not isinstance(cwd, str):
            raise McpConfigError(f"server {name!r}：cwd 必须是字符串")
        out[str(name)] = {
            "command": entry["command"],
            "args": [str(a) for a in args],
            "env": {str(k): str(v) for k, v in env.items()},
            "cwd": cwd,
        }
    return out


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
        self.tools: list[dict] = []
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
                try:
                    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                                   capture_output=True, timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill()      # taskkill 自身挂死（杀软扫描等）：直杀兜底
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
                raise McpRejected(
                    f"{self.name}: {method} 被拒（{err.get('code')} "
                    f"{err.get('message', '')}{data}）", code=err.get("code"))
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

    def list_tools(self) -> list[dict]:
        self.tools = (self.request("tools/list", timeout=self.call_timeout)
                      .get("tools", []))
        return self.tools

    def call(self, tool: str, arguments: dict) -> dict:
        return self.request("tools/call",
                            {"name": tool, "arguments": arguments},
                            timeout=self.call_timeout)

    # ── 双代握手（spec §6 状态机）──
    def _adopt_modern(self, result: dict) -> None:
        """discover 成功后落 modern 状态（handshake 主路径与 v0.17 patch
        自愈路径共用，防两处字段漂移）。"""
        self.era = "modern"
        self.protocol_version = MODERN_VERSION
        self.server_info = (result.get("_meta") or {}).get(_META_SERVER, {})
        self.capabilities = result.get("capabilities", {})

    def handshake(self) -> None:
        """双代 auto（Inspector 同款，spec §6）：探 server/discover
        （modern 盖章，短超时）→ ①正常响应 = modern；②JSON-RPC 错误
        （规范旧 server 的 -32601）= 回退 legacy；③超时（沉默的旧
        server）= 回退 legacy。回退路径上迟到的那份 discover 响应由
        request 的 id 配对天然丢弃，无需对账。

        v0.17 patch（live 实证：uvx fetch 三连翻车，素材库 5.10.8）：
        ④initialize 被拒且 code=-32022 = server 启动慢过探测窗、被误判
        legacy，而它亲口承认自己在服务 modern 协议——此时进程已就绪，
        重发一次 discover（秒回）自愈。非 -32022 的拒绝照常上抛：
        server 没声明自己是 modern，就不许把一切拒绝都当迟到。

        已知取舍（较原版收窄）：modern server 启动慢过探测窗 + initialize
        也超时（uvx 极端冷启动超 discover+init 总窗）仍标 failed——
        DISCOVER_TIMEOUT 3→10 已加宽窗口，触底者重启即愈（uv 缓存随跑
        变热，用户实测第二次/第三次成功即此机制）。"""
        try:
            result = self.request("server/discover",
                                  timeout=self.discover_timeout,
                                  modern_stamp=True)
            self._adopt_modern(result)
            return
        except (McpTimeout, McpProtocolError):
            pass                     # 两种非 modern 结果殊途同归：回退
        try:
            self._legacy_handshake()
        except McpRejected as e:
            if e.code == MODERN_REJECT_CODE:
                # 误判 legacy 的 modern server：此刻已醒，discover 秒回
                result = self.request("server/discover",
                                      timeout=self.discover_timeout,
                                      modern_stamp=True)
                self._adopt_modern(result)
                return
            raise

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

    def shutdown(self) -> list[str]:
        """杀全部 server 子进程并清路由（退出路径调用；幂等）。

        返回清理失败的 ["名字: 原因", ...]——单 server 清理失败不拦其他
        server、不拦退出（与"单 server 启动失败不拦接入"对称）；打印归
        main（本层无 print）。"""
        failed: list[str] = []
        for name, sess in self.sessions.items():
            try:
                sess.stop()
            except Exception as e:            # noqa: BLE001——出口动作不裸崩
                failed.append(f"{name}: {e}")
        self.sessions.clear()
        self._routes.clear()
        return failed

    def _reset_for_test(self) -> None:
        """单测隔离：拆会话 + 把 mcp__* 从全局三表摘除（生产不调用）。"""
        self.shutdown()
        tools.TOOL_SCHEMA[:] = [t for t in tools.TOOL_SCHEMA
                                if not t["function"]["name"].startswith("mcp__")]
        for d in (tools.TOOL_FUNCTIONS, tools.TOOL_PERMISSION,
                  tools._TOOL_ORIGIN):
            for k in [k for k in d if k.startswith("mcp__")]:
                d.pop(k)


# ── 模块级门面（main 与 commands 只看这一层）──────────────────
ext_api = extensions.ExtensionAPI("mcp")     # 来源标签：/status 显示 mcp
manager = MCPManager()


def load_tools(path: Path | None = None) -> list[dict]:
    return manager.load_tools(path)


def shutdown() -> list[str]:
    return manager.shutdown()


def _reset_for_test() -> None:
    manager._reset_for_test()


def status_report(detail: str = "") -> str:
    """/mcp 投影：无参 = server 列表 + 工具清单；带名 = 单 server 详情
    （握手结果/能力/stderr 尾部）。管理面不静默——空配置、失败原因、
    未知名称都要有可见输出（本版新增不变量，随版补登 SPEC 不变量表）。"""
    if not manager.sessions:
        return "（无已连接的 MCP server——未配置 .mcp.json 或配置解析失败，详见启动警告）"
    if detail:
        s = manager.sessions.get(detail)
        if s is None:
            return f"server {detail} 不存在或未连接"
        lines = [f"{detail} · era={s.era} · "
                 f"protocol={s.protocol_version or "未协商"}",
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

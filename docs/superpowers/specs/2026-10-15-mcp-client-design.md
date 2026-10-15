# AgentKeel v0.15：MCP 客户端设计（双代 stdio 最小客户端）

- 日期：2026-10-15
- 状态：已评审通过（brainstorming 产出，待转 implementation plan）
- 前置：v0.13 拍板「只做 Skills（MCP 顺延）」；v0.14 让位于 /model 多档案；本版立项 MCP

---

## 1. 背景与目标

AgentKeel 的工具表至今是硬编码三表（`TOOL_SCHEMA` / `TOOL_FUNCTIONS` / `TOOL_PERMISSION`），
加一个工具就要改一行代码。MCP（Model Context Protocol）是「工具无限」的行业事实标准协议：
server 进程自己声明工具、client 在运行时发现并调用。v0.15 让 AgentKeel 成为 MCP client，
教学定位与 v0.13 Skills 对仗——**Skills 讲知识无限，MCP 讲工具无限**。

目标：手写一个最小 MCP stdio 客户端（不引入官方 SDK），支持接入真实生态 server，
工具并入既有 ReAct 管道与三级安全门。配套产出教材素材：「协议时代协商」——
MCP 规范在 2026-07-28 发生代际更替，野外新旧两代 server 并存，client 必须双代兼容。

## 2. 协议事实基线（2026-10-15 自官方规范核实）

本节是设计的前提事实，全部核实自 modelcontextprotocol.io 官方文档，来源清单见 §12。

### 2.1 版本模型与两代并存

- 规范按**日期版本化**：2024-11-05 / 2025-03-26 / 2025-06-18 / 2025-11-25 / 2026-07-28，
  每个日期是一份独立规范；向后兼容变更不升版本。
- **2026-07-28 是代际分界**（官方称 protocol era）：此版协议改为无状态，`initialize`
  握手被强制的 `server/discover` 取代；此前版本（至 2025-11-25）是经典有状态协议，
  以 `initialize` 握手开局。
- **两代并存是官方承认的生态现实**：官方 Inspector 工具有一等设置 "Protocol Era"
  （`legacy` / `auto` / `modern`），且**默认 legacy**——官方原话：discover 探测对
  沉默的 legacy stdio server 会卡死（"A `server/discover` probe stalls against
  silent legacy stdio servers"）。即野外大多数 server 今天仍说 initialize 这代。
- 废弃注册表（2026-07-28 起 Deprecated，最早 2027-07-28 后才可移除）：Sampling、
  Logging、Roots、Dynamic Client Registration。`initialize` 不在废弃注册表——
  正确理解：2025-06-18 那份规范（含 initialize）整体继续有效，2026-07-28 不再定义它。

### 2.2 与实现直接相关的规范事实

| 事实 | 出处 |
|---|---|
| stdio 传输：client 启动 server 子进程；消息**换行分隔 JSON-RPC**、UTF-8、消息内不得有换行 | 2026-07-28 basic/transports/stdio（与旧版一致，两代通用） |
| server 日志走 `stderr`；client 不应把 stderr 当错误信号 | 同上 |
| stdio **不适用** OAuth 授权框架，凭证从环境取 | 2026-07-28 basic/index.md |
| server 三原语 Tools / Resources / Prompts；发现 `*/list`、执行 `tools/call`——**两代方法名相同** | 两代规范 server 章节 |
| modern 会话：每请求 `_meta` 自带 `io.modelcontextprotocol/protocolVersion` + 客户端能力 + 客户端身份；`server/discover` 响应含 `supportedVersions` / `capabilities` / `ttlMs` / `cacheScope` / `_meta` 里的 `serverInfo` | 2026-07-28 learn/architecture |
| legacy 会话：`initialize`（带 protocolVersion/capabilities/clientInfo）→ 响应（serverInfo/capabilities）→ 客户端发 `notifications/initialized` 通知 → 正常会话 | 2025-06-18 basic/lifecycle |
| 版本不匹配：server 回 `UnsupportedProtocolVersionError` 并列支持版本 | 2026-07-28 learn/versioning |
| tool annotations（2025-06-18 引入）：`readOnlyHint` / `destructiveHint` / `idempotentHint` / `openWorldHint`；规范明说 **hints 不是保证**，client 不得当安全保证依赖 | 2025-06-18 server/tools |
| `tools/call` 结果：`content` 数组（text 项拼文本）+ `isError` 布尔 | 两代规范 server/tools |

## 3. 拍板清单（brainstorming 阶段逐项确认）

| # | 决策 | 理由 |
|---|---|---|
| D1 | **手写最小客户端**，不引入官方 SDK | 教学项目：协议机制要亲手写才讲得清；SDK 作素材对照不进代码 |
| D2 | **双代 auto**：探 `server/discover`，非 modern 结果回退 `initialize`（Inspector auto 同款） | 兼容面最大（野外主流是 legacy），「协议时代协商」本身是教材 |
| D3 | **UX 蓝本 = Claude Code**：`.mcp.json` 配置 + 单命令 `/mcp` 管理 + 工具自动并入工具表 | 与 /model 对标 Claude Code 的既有方法论一致；读者迁移零成本 |
| D4 | **tools-only**：Resources / Prompts 不做 | 知识注入已有 Skills 承担，Resources 与其重叠；克制延续 v0.13 拍板 |
| D5 | **annotations 映射 + 从严默认**：`readOnlyHint:true`→read；`destructiveHint:true`→execute；其余/无标注→write（从严需确认档） | 协议原生信任信号；hints 不是保证——映射到的是「确认档位」不是信任本身，信任边界永远在 Host。无标注按 write 而非未登记工具的缺省 execute：生态工具全不可豁免会废掉白名单语义 |

## 4. 架构：`mcp.py` 单模块

新增一个模块，单文件单职责（tools.py / react.py / provider.py 惯例）。内聚：
配置解析、子进程管理、双代握手状态机、JSON-RPC 编解码、工具注册。

对外只暴露两个入口：

```python
class MCPManager:
    def load_tools(self) -> tuple[list[dict], dict[str, callable]]:
        """读 .mcp.json → 逐 server 连接（双代协商）→ tools/list →
        三表注册在本方法内完成（经 extensions.register_tool）；
        返回值是已注册内容的投影，供调用方日志与测试断言用。
        失败的 server 跳过并记录原因（不阻塞其它 server / 不阻塞启动）。"""

    def call_tool(self, tool_name: str, arguments: dict) -> str:
        """执行已注册的 mcp__<server>__<tool>：路由到对应 server 会话，
        发 tools/call，content 数组拼 text 返回。任何失败返回错误文本（F5）。"""
```

- 超时常量定义在模块顶部：探测 `DISCOVER_TIMEOUT = 3` 秒；工具调用 `CALL_TIMEOUT = 120` 秒。
- 响应行长度上限（如 10 MB）防失控 server 撑爆内存——超限按协议错误处理。
- `shutdown()`：terminate 全部子进程，REPL / CLI 退出路径调用。
- **接线点**：`load_tools()` 在 main.py 启动序列 `extensions.load_all` 之后、REPL
  循环之前调用；`shutdown()` 挂 REPL quit 与 CLI 单发任务两个出口。
- **结构闸门**：`mcp.py` 须在 `tests/test_structure_offline.py` 的 `LAYERS` 登记为
  **L2**（组装层——load_tools 内部要调 `extensions.register_tool`，L1 禁依赖 L2 的
  extensions；与 subagent 同款先例：内置功能经扩展通道注册。commands → mcp 为
  L2 层内互依，合法）——新根级 .py 忘登记当场红。

## 5. 配置面：`.mcp.json`（项目根）

```json
{
  "mcpServers": {
    "fetch": { "command": "uvx", "args": ["mcp-server-fetch"] },
    "fs":    { "command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "D:/somewhere"] }
  }
}
```

- 字段：`command`（必填）/ `args` / `env`（可选，追加环境变量）/ `cwd`（可选）。
  与 Claude Code 配置同构。
- 多 server 是 map，天然支持 N 个。
- **无此文件 = MCP 整体关闭，零开销**（等价 v0.14 行为）。
- `.gitignore` 建议含 `.mcp.json`（`env` 里可能写 key）；README 一句话提示。

## 6. 会话层：双代 auto 状态机

启动时逐 server 连接，每个 server 独立协商，状态与时代记录在 `MCPManager`（`/mcp` 可见）：

```
spawn 子进程（stdio 管道；stderr 捕获进环形缓冲 ~200 行，不刷屏，/mcp 详情可看）
   │
   ├─ 探测: server/discover（_meta.protocolVersion = "2026-07-28"，超时 3s）
   │
   ├─① discover 正常响应            → modern 会话
   │    此后每请求 _meta 携带 protocolVersion + clientCapabilities + clientInfo
   ├─② JSON-RPC 错误（含 -32601）   → legacy 会话
   └─③ 超时（沉默的旧 server）      → 同②走 legacy
        legacy 握手: initialize(protocolVersion="2025-06-18",
                    capabilities={}, clientInfo={name:"agentkeel", version:"0.15.0"})
        → 收 serverInfo/capabilities → 发通知 notifications/initialized
        → 若 initialize 也超时/失败 → 标记 failed，原因进 /mcp（管理面不静默）
```

- **传输层两代一份**：逐行读，跳过 notification 行（无 `id` 的消息），请求-响应按
  `id` 配对；同步阻塞式——ReAct 本就串行调工具，不需要并发会话。
- **编码**：子进程 stdin/stdout 显式 UTF-8（Windows 默认编码不可信，PYTHONUTF8 同款
  教训）；stdout 字节解码 `errors="replace"`（server 侧输出不可控）。
- **Windows spawn 注意**：`npx`/`uvx` 是 .cmd shim，spawn 前用 `shutil.which`
  解析全路径再入参数列表。
- **教材点**：探测-回退模式（probe-and-fallback）、超时是协议协商的一部分、
  -32601 的语义（规范 server 对未知方法必须回错——不规范的沉默 server 靠超时兜底）。

## 7. 工具并入与安全门

- **命名空间化**：工具名进表时改为 `mcp__<server>__<tool>`（Claude Code 同款）——
  防撞名，模型从名字即知来源。
- **annotations → 三级安全门映射**（D5）：

  | annotations | AgentKeel 级别 | 运行时行为 |
  |---|---|---|
  | `readOnlyHint: true` | read | 自动放行 |
  | `destructiveHint: true` | execute | 永远确认 |
  | 其余 / 无标注 | write | 默认确认（AGENT_AUTO_APPROVE 白名单可免） |

  危险命令黑名单针对 bash 命令串，对 MCP 工具不适用（诚实边界）。
- **并入管道**：走 v0.9 `extensions.register_tool`（I17）三表原子注册的现成通道——
  schema 转 OpenAI 格式后进 `TOOL_SCHEMA`、**执行器闭包**（内部委托
  `MCPManager.call_tool`）进 `TOOL_FUNCTIONS`、安全级别进 `TOOL_PERMISSION`；
  来源登记 `ExtensionAPI("mcp")`（`/status` 显示来源为 mcp）。
  **`execute_tool` 内核零改动**（v0.13 load_skill 同款先例：表内执行器委托外层）。
  schema 适配：MCP `tools/list` 返回 `{name, description, inputSchema}`，转
  OpenAI 格式 `{"type":"function","function":{name, description, parameters}}`。
  `tools/call` 结果 `isError: true` 或任何协议错误一律作为**错误文本**回填
  tool 消息（F5：工具失败以错误字符串给模型，I1 配对不断）。
- **SubAgent 可见性**：Lead 默认全量可见；SubAgent 默认**不见** MCP 工具。现机制下
  `tools_for_soul` 对无白名单 soul（`allowed_tools is None`）返回全量双表，因此本版
  需一处配套小改：`allowed_tools is None` 时剥离 `mcp__*` 前缀的工具（默认拒绝
  MCP）；soul 白名单显式写 `mcp__` 名才放开（allowed_tools 硬校验天然兼容，幻觉
  调用照拒）。
- **schema 固定税**：MCP 工具 schema 全量进每轮请求——v0.15 不做瘦身（素材库 5.9
  已记录对策候选，本版只诚实记边界）。

## 8. `/mcp` 命令（commands.py 注册）

- 无参：server 列表——`名称 · 协议时代(modern/legacy) · 状态(connected/failed+原因) ·
  工具数`，每个工具一行 `名字 · 安全级别`。
- `/mcp <name>`：单 server 详情——握手结果、能力、工具 schema 摘要、stderr 环形缓冲尾部。
- 未配置时：提示「未找到 .mcp.json」——管理命令不静默（本版新增不变量，随本版
  补登工程 SPEC 不变量表；现表 I1-I27 无此条，不误引 I4）。
- 断线重连不做（重启会话即可）。

## 9. 错误处理汇总

| 故障 | 行为 |
|---|---|
| 单 server 连接失败（spawn 失败 / 双代握手全败） | 跳过该 server，其余照常；原因在 `/mcp` 可见（管理面不静默） |
| server 主动发来的请求（sampling / roots / elicitation 等 client 原语） | 一律回 -32601 方法不存在错误（本版不实现任何 client 原语） |
| 工具调用时 server 已死 / 超时 / 响应超大 | 错误文本作为 tool 消息回模型（F5），循环不断（I1） |
| `tools/call` 返回 `isError: true` | content text 原样回模型（server 侧工具错误是模型要观察的事实） |
| `.mcp.json` 畸形 / 字段缺失 | 启动警告 + MCP 关闭，不崩主程序 |
| server 发畸形 JSON 行 | 该请求按协议错误返回，会话保留（下一请求仍可试） |

## 10. 测试策略

- **自写最小夹具 server**（Python，随仓库分发，tests/fixtures/ 下 ×2）：
  - legacy 代：initialize 握手 + `notifications/initialized` 消化 + 1-2 个 echo 工具
  - modern 代：`server/discover` 响应 + `_meta` 校验 + echo 工具
  - 测试真 spawn、真 stdio 管道——双代状态机端到端可测，零网络零 Node 依赖
- **纯单测**：配置解析 / 命名空间化 / annotations 映射三分支 / 请求-响应 id 配对 /
  notification 行跳过 / 探测三分支回退 / 超时路径（夹具 server 提供「沉默模式」开关）/
  `tools_for_soul` 的 `mcp__*` 剥离（无白名单 soul 不见 MCP 工具；白名单显式写
  `mcp__` 名可见——本版新增默认拒绝行为的直接用例）
- **live 冒烟清单**（真生态）：`uvx mcp-server-fetch`（Python 生态，legacy 代）与
  `npx @modelcontextprotocol/server-filesystem`（Node 生态）各连一次——实测协商、
  发现、经确认门执行。Windows 下两者皆为 .cmd shim，冒烟脚本同样走 `shutil.which`
  全路径解析。
- 惯例照旧：pytest 套件 + standalone 双跑、`PYTHONUTF8=1`、不动 `data/agentkeel.db`。

## 11. 诚实边界（v0.15 不做，全部记档）

Resources / Prompts 原语；schema 固定税瘦身（5.9 挂账）；HTTP 传输与 OAuth（stdio only）；
`subscriptions/listen` 通知（`tools/list_changed` 不跟，server 工具变更需重启）；
server→client 的全部请求原语（sampling / roots / elicitation 等，一律 -32601 拒绝，
见 §9）；断线重连；per-profile 额外采样参数（M3.1 挂账，另一条线）。

## 12. 官方规范来源（2026-10-15 核实）

- `https://modelcontextprotocol.io/llms.txt`（版本目录）
- `/specification/2026-07-28/basic/transports/stdio`（stdio 帧格式）
- `/specification/2026-07-28/basic/index.md`（无状态化、stdio 不适用授权框架）
- `/specification/2026-07-28/deprecated`（废弃注册表）
- `/docs/2026-07-28/learn/architecture`（server/discover 请求/响应形状）
- `/docs/2026-07-28/learn/versioning`（版本模型）
- `/docs/2026-07-28/tools/inspector/protocol-eras`（两代并存、legacy 默认、auto 探测-回退）
- `/specification/2025-06-18/basic/lifecycle`、`/server/tools`（legacy 握手、annotations）

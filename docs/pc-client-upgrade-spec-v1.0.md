# AgentKeel PC Client 升级改造设计规范 V1.0

> **文档类型**：系统升级改造方案 / SDD 开发设计规格  
> **项目名称**：AgentKeel Desktop Client  
> **版本**：V1.0（设计基线，待按现有代码审查确认）  
> **日期**：2026-11-18  
> **目标平台**：Windows PC（首期）  
> **建议技术路线**：Electron + React + TypeScript + 现有 AgentKeel Runtime  
> **文档定位**：指导现有 AgentKeel 从以 CLI 为主的运行方式升级为独立 PC 客户端产品，同时保持内核可复用。

---

## 1. 执行摘要

**核心决策：保留 AgentKeel 既有 Agent Runtime / Harness，不将其重写为 Electron 或 TypeScript；新增桌面表现层、运行时通信适配层和事件持久化能力。**

采用“**独立 Runtime + 多入口客户端**”的演进路线：

- **AgentKeel Core**：继续负责 LLM、Agent Loop、Context、Memory、Skills、MCP、Tools、权限和任务执行。
- **Agent API / Event Layer**：对外提供稳定的任务命令接口与流式事件协议，供 CLI、Desktop、未来 Web / 其他专业 Agent 共享。
- **Electron Main + Preload**：负责桌面生命周期、本地 Runtime 进程管理、安全 IPC、与 Runtime 的通信代理。
- **React Renderer**：负责会话、消息、工具调用、审批、状态和悬停式会话导航器等 UI。
- **SQLite / Workspace**：负责会话元数据、任务状态、关键事件、配置与工作文件的持久化；是否复用现有存储，取决于代码审查结果。

**第一期交付目标**：用户在 Windows 客户端输入任务 → AgentKeel 真实执行 → 事件流推动消息和工具卡片更新 → 可取消、审批 → 历史会话可恢复；包含默认显示刻度、悬停展开的 Conversation Minimap。

**非目标**：第一期不重写 Agent 核心，不搭建复杂的远程多租户平台，不开发完整的 AI SRE 运维控制台，不同时实现桌面、Web 和移动端。

## 2. 现状、前提及改造范围

### 2.1 已知能力

此前讨论中，AgentKeel 已具备基本可运行的 Agent 内核，包括：

- 模型适配、Agent Loop、Context 管理、Runtime；
- Skills、MCP、搜索工具；
- 本地文件读取、编辑、修改等工具能力；
- 能够执行较完整的任务。

这些是本方案的**复用基础**，不代表已经核验代码接口、并发行为、持久化机制或安全实现。

### 2.2 启动前必须完成的代码审查

正式开发前对现有仓库做一次轻量审查，填充下表，不得按本文示意目录直接推断真实代码：

| 审查对象 | 需要确认的事实 | 预期输出 |
|---|---|---|
| 语言与启动入口 | Runtime 实际语言、启动命令、依赖管理 | `RUNTIME-BASELINE.md` |
| Loop | 任务入口、终止机制、并发限制、异常传播 | Loop 适配点 |
| LLM Streaming | 是否支持增量 Token/工具事件回调 | 流式适配方案 |
| 消息模型 | `session/message/run` 是否已区分 | 数据迁移方案 |
| Tools / MCP | 调用参数、结果、异常与权限控制 | 工具事件映射 |
| Memory / Context | 持久化格式、任务恢复边界 | 恢复能力说明 |
| 日志/存储 | SQLite、JSONL 或文件目录现状 | Source of Truth 说明 |
| 安全策略 | Shell、文件操作、审批、敏感信息 | 风险清单 |

### 2.3 范围边界

| 范围 | 本期处理 | 不处理/延后 |
|---|---|---|
| Core | 以适配器方式接入事件/命令 | 重写 Agent Loop |
| Desktop | Windows Electron Client | macOS / Linux 发布 |
| Chat | 流式 Markdown、历史、停止 | 多人实时协作 |
| Tools | 展示执行状态、结果与风险审批 | 可视化工具工作流编排器 |
| Minimap | 刻度、悬停展开、定位同步 | 全量任务图谱 |
| Persistence | 会话、任务状态、关键事件 | 分布式事件总线 |
| Packaging | 独立安装包与 Runtime Sidecar | 云端统一部署平台 |

---

## 3. 设计原则与架构决策

1. **能力所有权清晰**：业务执行与工具权限归 Runtime；界面渲染归 Renderer；窗口和子进程归 Main。
2. **UI 不直接操作敏感资源**：Renderer 不直接接触模型密钥、不执行 Shell、不直接访问任意本地文件。
3. **事件驱动而非终端文本驱动**：不能靠解析 `print()` 或终端颜色推断 Agent 状态。
4. **协议先行**：API Schema、事件类型、错误码、幂等和版本规则先确定，再并行实现前后端。
5. **可恢复、可审计**：任务状态、审批决定、工具结果与关键里程碑可追踪；流式增量可合并持久化。
6. **最小充分实现**：先完成单会话/单任务闭环，再增加多任务、Web 与专业化 Agent。
7. **人定义规格与风险边界，Coding Agent 辅助实施**：关键数据结构、并发和权限不可由生成代码临时决定。

### 3.1 SDD 六问（设计时强制回答）

| 维度 | AgentKeel PC Client 的决定 |
|---|---|
| **Boundary**：能力/数据谁拥有？ | Runtime 拥有 Agent 状态、工具执行及审批强制规则；Main 拥有 OS 进程生命周期；Renderer 只拥有临时 UI 状态。 |
| **Time**：同步还是异步？ | 创建会话、查询历史使用请求/响应；长任务启动立即返回 `runId`；输出通过 SSE 异步传输。 |
| **State**：状态在哪里？ | Runtime 会话/任务存储为权威来源；Renderer Store 是可重建投影，不能作为任务真相来源。 |
| **Consistency**：允许多长不一致？ | UI 允许短暂的流式显示延迟；审批结果、终态和文件执行结果必须以 Runtime 确认值为准。 |
| **Failure**：失败、超时、重复执行？ | 命令幂等键、事件序号、重连补拉、终态校验；取消为请求语义而非即时完成承诺。 |
| **Scale**：扩容与隔离？ | V1 单机单用户、每个 Runtime 限定并发；未来按会话/任务队列扩展，不在首期引入微服务。 |

---

## 4. 目标技术架构

```mermaid
flowchart TB
    subgraph PC[Windows PC / Electron Application]
      UI[React Renderer\nChat / Minimap / Tools / Approval]
      PRE[Preload / contextBridge\n白名单 API]
      MAIN[Electron Main\nIPC 校验 / Runtime Manager / SSE 代理]
      UI <--> PRE
      PRE <--> MAIN
    end
    subgraph R[AgentKeel Runtime Sidecar]
      API[HTTP API / SSE Gateway]
      BUS[Event Layer / Event Store]
      CORE[Agent Loop / LLM / Context / Memory]
      CAPS[Tools / Skills / MCP / Policy]
      API --> BUS
      API --> CORE
      CORE --> BUS
      CORE <--> CAPS
    end
    MAIN <-->|127.0.0.1 + 本地认证| API
    BUS --> DB[(SQLite / 现有持久化)]
    CAPS <--> FS[(Workspace / 外部工具 / MCP Servers)]
    CORE <--> MODEL[(LLM API)]
```

### 4.1 技术选型

| 层次 | 推荐 | 理由 / 替代方案 |
|---|---|---|
| 桌面壳 | Electron | Chromium UI、桌面集成、Windows 安装包 |
| UI | React + TypeScript | 易于组件化、状态管理和扩展 |
| 构建 | electron-vite | 组织 Main / Preload / Renderer 构建 |
| 样式 | CSS/Tailwind CSS | Minimap 采用独立 CSS；避免引入重型 UI 框架 |
| 状态 | Zustand 或现有 Store | 客户端状态轻量、事件消费清晰 |
| 内容 | react-markdown + 安全过滤 + 代码高亮 | 防止不可信 HTML / 链接注入 |
| API | Python 项目优先 FastAPI（以现有技术栈为准） | 与 Runtime 融合，自动生成 OpenAPI |
| 流式 | HTTP + SSE | 一次任务以服务端向客户端输出为主 |
| 存储 | SQLite + Workspace | 单机单用户适用；优先复用已有数据库 |
| 进程管理 | Electron Main `child_process.spawn()` | 适合启动独立 Python/打包后的可执行 Sidecar |
| Windows 发布 | electron-builder / Forge + Runtime 打包 | 选择一种发行链，避免重复维护 |

**备注**：将来若需要服务端双向实时协作，可局部扩展 WebSocket。首期不必同时维护两种实时协议。

### 4.2 进程职责

| 进程 | 应做 | 不应做 |
|---|---|---|
| Renderer | 组件渲染、输入校验、导航、状态投影 | Shell、密钥管理、直接开放 Node.js |
| Preload | 暴露精简、可审计的 `window.agentKeel` 接口 | 暴露通用 `ipcRenderer`/文件系统原语 |
| Main | 创建窗口、IPC 参数验证、Runtime 启停、HTTP/SSE 代理 | Agent 推理和业务决策 |
| Runtime | Loop、Tools、审批强制、任务状态与持久化 | Electron / React 界面 |

---

## 5. 领域模型与状态所有权

### 5.1 核心实体

| 实体 | 关键字段 | 说明 |
|---|---|---|
| `Session` | `sessionId`, `title`, `workspaceId`, `createdAt` | 一组连续对话上下文 |
| `Message` | `messageId`, `sessionId`, `role`, `content`, `createdAt` | 用户/Assistant/系统消息，内容可包含分段 |
| `Run` | `runId`, `sessionId`, `status`, `startedAt`, `endedAt` | 一次独立的 Agent 任务执行 |
| `ToolCall` | `toolCallId`, `runId`, `name`, `status`, `argsRef`, `resultRef` | 工具执行记录，敏感字段需要脱敏 |
| `Approval` | `approvalId`, `runId`, `toolCallId`, `decision`, `status` | 需要人工决策的执行闸门 |
| `AgentEvent` | `eventId`, `runId`, `seq`, `type`, `payload`, `timestamp` | 执行事件，供 UI 恢复/回放 |

### 5.2 Run 状态机

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    running --> waiting_approval
    waiting_approval --> running: approved
    waiting_approval --> failed: rejected / policy
    queued --> cancelling: cancel request
    running --> cancelling: cancel request
    waiting_approval --> cancelling: cancel request
    cancelling --> cancelled
    running --> completed
    running --> failed
    cancelling --> failed: stop failure
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

约束：

- `completed`、`failed`、`cancelled` 是终态；同一个 `runId` 只能进入一个终态。
- `cancel` 是**请求**，API 返回成功不等于任务已经结束；必须收到 `run.cancelled` 或其他终态确认。
- `approval` 必须由 Runtime 在工具实际执行前强制校验，UI 审批按钮不是安全边界。
- 进程崩溃恢复后的 `running` 状态必须进行核对；不能仅因客户端重启而假定任务继续运行。

---

## 6. Runtime 改造：命令层、事件层与输出适配

### 6.1 保留 Core，增加适配器

```text
现有 CLI -> AgentKeel Core -> 终端输出
                       |
                       +-> Event Sink -> Event Store -> API / SSE -> Desktop
```

改造重点：

1. 为任务执行提供标准化入口（开始、取消、审批、查询状态）。
2. 在 Loop 的关键节点发布结构化事件；保留原 CLI 输出作为另一个消费者。
3. 区分**模型流式文本**、**工具调用事件**、**任务状态**和**系统诊断日志**。
4. 所有客户端使用同一份 `Session/Run` 标识，不通过解析终端文字判断任务进度。

### 6.2 事件类型（V1）

| 事件类型 | 必须字段（除通用信封外） | UI 行为 |
|---|---|---|
| `run.started` | `status` | 显示运行中 |
| `message.delta` | `messageId`, `delta` | 追加增量文本 |
| `message.completed` | `messageId`, `content` | 固化最终消息 |
| `tool.started` | `toolCallId`, `name` | 新增执行卡片 |
| `tool.completed` | `toolCallId`, `status`, `durationMs` | 更新结果/耗时 |
| `approval.requested` | `approvalId`, `toolCallId`, `riskLevel` | 展示人工审批 |
| `approval.resolved` | `approvalId`, `decision` | 关闭审批 UI |
| `context.updated` | `usage` | 更新上下文用量 |
| `run.completed` | `status` | 标记成功完成 |
| `run.failed` | `errorCode`, `message` | 显示失败 |
| `run.cancelled` | `status` | 标记取消 |

> 如现有内核还有 `tool.failed`、计划步骤、文件变更等事件，可在 V1.1 扩充；V1 优先保持最小闭环。

### 6.3 统一事件结构

```json
{
  "eventId": "evt_01J...",
  "schemaVersion": 1,
  "sessionId": "ses_123",
  "runId": "run_456",
  "seq": 128,
  "timestamp": "2026-11-18T06:00:00Z",
  "type": "tool.started",
  "payload": {
    "toolCallId": "tool_789",
    "name": "read_file"
  }
}
```

规则：

- `eventId` 全局唯一；`seq` 在**同一 run 内单调递增**。用 `(runId, seq)` 去重和检测缺口。
- `schemaVersion` 指向事件协议版本；新增可选字段应向后兼容，破坏性变更须升级版本。
- 事件为已发生的事实；`run.cancelled` 不得用于表达“取消请求已提交”。
- 工具结果大文本采用 `resultRef` 分离加载，避免将巨型日志全部放入事件流。
- 关键事件先落库再发布；高频 `message.delta` 可批量缓存并按适当间隔写入，结束时确保最终消息可靠持久化。

### 6.4 端点契约（建议）

| 方法 | 路径 | 用途 | 关键约束 |
|---|---|---|---|
| `POST` | `/v1/sessions` | 创建会话 | 返回 `sessionId` |
| `GET` | `/v1/sessions` | 会话列表 | 分页、按更新时间排序 |
| `GET` | `/v1/sessions/{id}/messages` | 历史消息 | 分页/游标 |
| `POST` | `/v1/sessions/{id}/runs` | 提交任务 | 返回 `202 Accepted` + `runId`；支持幂等键 |
| `GET` | `/v1/runs/{id}` | 查询任务状态 | Runtime 终态权威来源 |
| `GET` | `/v1/runs/{id}/events` | SSE 事件订阅 | 支持 `Last-Event-ID` / `afterSeq` 续传 |
| `POST` | `/v1/runs/{id}/cancel` | 请求取消 | 幂等；响应表示已受理 |
| `POST` | `/v1/approvals/{id}/decision` | 审批决定 | 仅一次有效决定；需鉴权和审计 |
| `GET` | `/health` | 运行状态 | 含版本与就绪情况，避免泄露凭据 |

**建议命令行为**：

- 提交 Run 必须带客户端生成的 `idempotencyKey`；网络重试不应重复启动同一项任务。
- SSE 先发送历史未消费事件再订阅实时流，断线时按序号补拉；如果日志被清理，应返回明确的“需要快照重建”语义。
- 断线重连后前端应重新查询 `GET /v1/runs/{id}` 核对终态。
- Main 代理请求时设置超时；长任务只保持事件流，不将一次 HTTP 请求阻塞至执行完成。

### 6.5 SSE 示例

```text
id: 128
event: tool.started
data: {"runId":"run_456","seq":128,"type":"tool.started","payload":{"toolCallId":"tool_789","name":"read_file"}}

```

在多 Run 同时执行时，上面的 `id` 仅对该 Run 流有效，不得混用为全局游标。

---

## 7. Electron Sidecar 与安全通信

### 7.1 运行流程

1. Electron Main 启动，创建应用数据目录，检查已有 Runtime 实例。
2. 生成一次性会话认证令牌，选择可用的 loopback 端口。
3. 使用 `spawn()` 启动 AgentKeel Sidecar，将必要启动参数安全传递给子进程。
4. 等待 `/health` 就绪；失败时显示明确错误，允许用户重试。
5. Renderer 通过 `window.agentKeel` 调用 Main 的白名单 IPC。
6. Main 代理 HTTP 命令与 SSE 事件，将**经校验**的事件转发到 Renderer。
7. 退出时按照任务状态和产品策略停止或保留 Runtime（V1 默认明确提示并安全停止）。

### 7.2 Electron 安全基线

- `nodeIntegration: false`、`contextIsolation: true`，按适用情况开启 Renderer sandbox。
- Preload 只暴露业务级方法：`startRun/getSessions/cancelRun/decideApproval/onEvent`。
- Main 对 IPC 来源、参数长度、会话/路径标识、权限进行校验；不暴露通用 Shell 命令通道。
- Sidecar 仅监听 `127.0.0.1`；本地 API 也必须认证。令牌不向不可信页面和日志传播。
- 设置严格的 CSP；禁止导航到不可信远程内容直接持有受信任 Preload API。
- Markdown 默认禁止原始 HTML 执行，并对链接协议、图片/资源引用实施限制。
- 模型密钥和 MCP 凭据由受信任层保存，禁止进入 React Store、SSE 或可见工具日志。
- 外部链接由 Main 审核后调用系统浏览器打开；文件写入、Shell 等仍受 Runtime Policy 控制。

### 7.3 Runtime 进程故障处理

| 场景 | 行为 |
|---|---|
| 启动超时 | 客户端显示错误与诊断日志路径，不进入“已连接”状态 |
| Runtime 崩溃 | 标记连接中断，核对任务状态，避免自动重跑有副作用的操作 |
| SSE 断连 | 指数退避重连，按 `seq` 补拉 |
| Electron 窗口刷新 | 重建 UI Store，从 Runtime 恢复会话和任务 |
| 客户端退出 | V1 明确询问仍在运行的任务，避免静默中断 |
| 多开客户端 | V1 可限制单实例；若支持多窗口，避免重复启动 Sidecar |

**重要边界**：关闭 Electron 后继续后台执行的需求，必须升级为独立守护服务或外部部署 Runtime；不能默认 `spawn()` 的子进程会可靠地持续存活。

---

## 8. Desktop UI 规格

### 8.1 第一版页面与组件

| 模块/组件 | 职责 | 最小验收 |
|---|---|---|
| `AppShell` | 顶栏、导航、布局、全局通知 | 调整窗口尺寸不遮挡主输入区 |
| `SessionSidebar` | 创建、切换、查找会话 | 切换会话显示正确历史 |
| `ChatView` | 用户/助手消息、Markdown | 流式更新无明显闪烁 |
| `ToolCallCard` | 工具运行中、成功、失败与详情 | 工具状态和 Runtime 一致 |
| `ApprovalCard` | 风险说明、允许/拒绝 | 审批前绝不执行待审操作 |
| `Composer` | 任务输入、发送、停止 | 防重复提交、明确停止状态 |
| `StatusBar` | 当前模型、连接、任务状态 | 断线/失败可见 |
| `ConversationMinimap` | 用户指令定位与悬停展开 | 双态、定位、同步正确 |
| `Settings` | 模型、Runtime、Workspace、权限配置 | 设置持久化且敏感信息不泄露 |

### 8.2 Conversation Minimap（重点功能）

**参考交互**：普通情况下只显示竖直排列的短刻度线；鼠标进入后向左展开，显示历史用户指令摘要；离开后收起。当前区域的刻度与对应文字高亮。

#### 组件状态

| 状态 | 外观 | 交互 |
|---|---|---|
| `collapsed` | 约 24–36px 宽，仅显示短横线 | 悬停进入展开 |
| `expanded` | 约 320–440px 宽，右边缘锚定 | 展示摘要、点击定位、面板独立滚动 |
| `keyboard-focused` | 保持展开 | Tab/方向键/Enter 可访问，失焦后恢复 |

#### 实现约束

1. 父容器 `position: relative`；面板 `position: absolute; right: 12px`，保持右锚点固定。
2. 通过 `:hover` 和 `:focus-within` 切换宽度和文字可见性；变化优先使用 CSS transition。
3. Index 默认只收录 `role=user` 的消息，之后可扩展工具异常、审批和检查点。
4. Index 从**统一 Message Store 派生**，不得重复维护一份历史消息。
5. 点击使用稳定 `messageId` 跳转；正常列表用 `scrollIntoView()`，虚拟列表用 `scrollToIndex()`。
6. 用户滚动聊天区时，用 `IntersectionObserver` 或滚动计算更新当前索引；消息高度变化再酌情使用 `ResizeObserver`。
7. 不要每个 Token 触发整个 Minimap 重建；只在用户消息集合变化、视区变化或定位点变化时更新。
8. 折叠态刻度数量较多时必须设定最大高度、独立滚动或按高度映射；不能让全部历史刻度挤出窗口。
9. 动画满足 `prefers-reduced-motion`；支持键盘操作。触屏环境需要显式展开按钮。
10. 索引高亮仅表示当前浏览位置，不能依赖 UI 高亮判断 Runtime 执行阶段。

#### 最小结构

```tsx
function ChatPage() {
  const messages = useAgentStore(s => s.messages);
  const scrollRootRef = useRef<HTMLDivElement>(null);

  return (
    <main className="chat-page">
      <div className="chat-scroll" ref={scrollRootRef}>
        <MessageList messages={messages} />
      </div>
      <ConversationMinimap
        messages={messages}
        scrollRootRef={scrollRootRef}
      />
      <Composer />
    </main>
  );
}
```

> 示例为组件关系说明，`MessageList`、Store 和类型定义需由工程实现补齐。

#### 样式关键点

```css
.conversation-minimap {
  position: absolute;
  right: 12px;
  top: 50%;
  transform: translateY(-50%);
  width: 32px;
  max-height: 75vh;
  overflow: hidden;
  z-index: 20;
  transition: width 180ms ease, background 180ms ease;
}
.conversation-minimap:hover,
.conversation-minimap:focus-within {
  width: min(420px, calc(100vw - 40px));
  background: #252525;
  border-radius: 20px;
}
.conversation-minimap .nav-label { opacity: 0; }
.conversation-minimap:hover .nav-label,
.conversation-minimap:focus-within .nav-label { opacity: 1; }
@media (prefers-reduced-motion: reduce) {
  .conversation-minimap { transition: none; }
}
```

**注意**：真正产品还需要在折叠态保留可悬停命中区域，并解决面板列表区域滚动、文字截断、键盘焦点和小窗口遮挡问题。

---

## 9. 前端状态与事件处理

推荐 Store 分层：

- `sessionStore`：会话列表、当前会话、历史页码。
- `runStore`：当前任务、运行状态、终态、连接状态。
- `messageStore`：消息实体和增量文本缓冲。
- `toolStore`：工具调用、结果、审批关联。
- `uiStore`：侧栏展开、Minimap、面板尺寸、搜索词。

### 9.1 事件规约

```text
收到事件
  -> 校验 schemaVersion + runId
  -> 基于 (runId, seq) 检测重复/缺口
  -> 写入前端规范化 Store
  -> 组件按 selector 局部更新
  -> 如缺口则补拉，必要时重建快照
```

`message.delta` 按 `messageId` 归并、节流更新；`message.completed` 应提供最终文本用以校验拼接结果，避免丢片或重复片段。

### 9.2 性能约束

- 优先实现正确的普通列表，超过阈值再引入虚拟列表。
- 长工具输出折叠、分页或延迟加载。
- 不在每个 Token 生成时更新全部消息组件。
- Markdown 大文本建议按消息完成度局部渲染，避免整个文档频繁重新解析。

---

## 10. 持久化、恢复与一致性

### 10.1 建议存储方案

- **运行时权威数据**：Session、Message、Run、ToolCall、Approval、关键 Event。
- **UI 临时数据**：当前侧栏宽度、Minimap 展开状态、输入框未提交草稿等。
- **Workspace**：用户文件、代码和可审计修改记录；不要把大文件直接塞进事件数据库。

如现有 AgentKeel 已经有持久化实现，应优先**复用或迁移**，而不是并行创建第二个事实源。

### 10.2 恢复流程

```text
客户端重启
 -> 连接 / 启动 Runtime
 -> 读取 Session / Run 快照
 -> 加载消息及工具记录
 -> 对非终态 Run 查询权威状态
 -> 补拉缺失 Event
 -> 更新 UI（区分中断、已完成、可恢复）
```

**会话恢复 ≠ 任务自动续跑**。长任务断点续跑必须依赖 Runtime 的检查点、幂等工具执行和恢复策略；单靠保存聊天内容无法保证副作用安全。

---

## 11. 项目工程目录（建议，不代表现有仓库结构）

```text
AgentKeel/
├── agentkeel/                   # 原有 Core（保留）
│   ├── core/
│   ├── llm/
│   ├── context/
│   ├── memory/
│   ├── tools/
│   ├── skills/
│   ├── mcp/
│   └── runtime/
├── api/                         # 新增 Runtime API / Event Layer
│   ├── app.py
│   ├── routes/
│   ├── events/
│   ├── adapters/
│   └── schemas/
├── desktop/                     # 新增 Electron Client
│   ├── src/
│   │   ├── main/
│   │   │   ├── index.ts
│   │   │   ├── runtime-manager.ts
│   │   │   └── ipc-handlers.ts
│   │   ├── preload/
│   │   │   └── index.ts
│   │   └── renderer/
│   │       ├── pages/
│   │       ├── components/
│   │       │   ├── ChatView/
│   │       │   ├── ConversationMinimap/
│   │       │   ├── ToolCallCard/
│   │       │   └── ApprovalCard/
│   │       ├── stores/
│   │       └── styles/
│   ├── package.json
│   └── electron.vite.config.ts
├── contracts/                   # OpenAPI、事件 Schema、生成的 TS 类型
├── docs/
│   ├── architecture/
│   ├── specs/
│   ├── decisions/
│   └── release-notes/
├── tests/
└── pyproject.toml
```

规范要求：

- 接口 schema 以一处为准，自动生成类型；禁止前后端私自修改字段。
- Prompt、Skills、Tools 定义保留原有归属，不为 UI 移动文件位置。
- 发布包不应包含测试用 API Key、开发 `.env` 或调试凭据。

---

## 12. 分阶段实施计划与任务拆解

### Phase 0：代码审查与方案冻结

**工作**：确认现有 Runtime 生命周期、数据模型、日志、事件回调与权限边界；明确首期运行模式。  
**交付**：`RUNTIME-BASELINE.md`、架构决策 ADR、API/Event 草案。  
**验收**：能够指出具体接入点；无未经确认的“现有接口已经支持”假设。

### Phase 1：Electron UI Mock MVP

**工作**：创建桌面工程，实现 AppShell、Sidebar、Chat、Composer、ToolCallCard、ApprovalCard、ConversationMinimap；使用 Mock 事件。  
**交付**：可运行 Electron Demo、UI 组件测试。  
**验收**：窗口缩放正常；模拟流式输出；Minimap 默认刻度、悬停展开、点击定位、滚动同步有效。

### Phase 2：Runtime API + 真机联调

**工作**：新增命令与事件适配层、FastAPI、SSE、Main IPC 和 Sidecar 启停管理；接入现有 Agent Loop。  
**交付**：真实输入任务到工具执行的闭环、契约测试。  
**验收**：可以用 PC 客户端完成一次真实任务；Tool/LLM/Run 事件展示准确；失败可见。

### Phase 3：持久化、安全与长任务体验

**工作**：Run 状态机、关键事件存储、断连补拉、取消、审批、日志脱敏、会话恢复、Workspace 关联。  
**交付**：SQLite/既有存储迁移脚本、恢复测试、权限测试。  
**验收**：审批前不得执行；重复提交不产生重复 Run；断线恢复后无漏事件；取消有确定终态；异常退出不误报成功。

### Phase 4：Windows 产品化

**工作**：Runtime 打包、Electron 安装包、启动诊断、版本兼容、升级策略、日志收集。  
**交付**：Windows 安装程序、用户操作手册、发布说明、回滚方案。  
**验收**：在未预装 Python/Node.js 的干净 Windows 环境中安装运行，并完成真实任务。

### 12.1 开发优先级

| 优先级 | 功能 | 必要性 |
|---|---|---|
| P0 | Runtime 入口与事件适配 | 所有客户端功能的基础 |
| P0 | HTTP/SSE + 稳定 Session/Run ID | 闭环的前提 |
| P0 | Electron AppShell / Chat / Composer | 用户可操作入口 |
| P0 | Tool 显示、基础错误和停止 | 最小可用性 |
| P0 | Sidecar 启动管理、安全 IPC | 桌面运行基础 |
| P1 | 审批强制、会话历史、事件恢复 | 对真实工作可托付的前提 |
| P1 | Hover Conversation Minimap | 本次明确要求的关键体验 |
| P1 | Windows 安装包 | 可交付产品 |
| P2 | 虚拟滚动、高级搜索、任务时间线 | 长会话优化 |
| P2 | 多 Runtime、Web 客户端、远程连接 | 后续扩展 |

---

## 13. 测试方案与验收矩阵

| ID | 测试场景 | 预期结果 |
|---|---|---|
| T01 | 首次启动，Runtime 可用 | 连接成功、健康状态可见 |
| T02 | Runtime 启动失败/崩溃 | 失败提示清楚，无假成功 |
| T03 | 输入任务并产生流式输出 | 文本按顺序出现，无重复 |
| T04 | 工具调用成功/失败 | 卡片状态与真实结果一致 |
| T05 | 需要审批的文件/Shell 操作 | 决策前不得实际执行；拒绝后禁止执行 |
| T06 | 用户连续点击发送/网络重试 | 使用幂等键，只创建一个 Run |
| T07 | 任务运行中停止 | 显示“取消中”，最终与 Runtime 终态一致 |
| T08 | SSE 断开后重连 | 不丢事件、不重复影响 UI；检测序号缺口 |
| T09 | 切换会话/窗口刷新 | 正确恢复会话和任务状态 |
| T10 | Minimap 默认与悬停 | 刻度/展开文字与截图交互预期一致 |
| T11 | 点击索引并滚动主区 | 双向定位、高亮对应准确 |
| T12 | 千条级历史消息 | 可用性、滚动性能符合目标，无明显卡死 |
| T13 | 恶意 Markdown / 非法外链 | 不执行脚本、不泄露本地资源 |
| T14 | 本地 API 端口访问 | 未认证请求被拒绝；仅 loopback 监听 |
| T15 | 干净 Windows 安装 | 不要求预装 Python/Node.js，基础功能可用 |

### 13.1 质量门禁

- **功能**：P0 测试全部通过；P1 在首个正式用户版本发布前完成。
- **安全**：权限、审批、凭据、渲染隔离检查必须通过；安全高风险缺陷不能带入发布。
- **可维护性**：API 与事件 schema 有版本、有测试、有变更说明。
- **可恢复性**：每种失败路径可复现、有明确状态和日志；禁止不受控自动重放有副作用的工具调用。
- **工程化**：支持 Windows 可重复构建、安装、卸载与版本回退。

---

## 14. 风险与缓解措施

| 风险 | 影响 | 应对 |
|---|---|---|
| 原 Core 只有终端 `print()`，缺少事件抽象 | UI 只能解析脆弱文本 | 加薄适配器/回调层，渐进改造 Loop |
| Python Sidecar 打包复杂 | 部署失败、依赖缺失 | 优先在干净 Windows 虚拟机试打包，固定依赖版本 |
| 任务运行时 Electron 退出 | 任务不完整/误判 | 明确退出策略与任务终态；后续再引入独立服务 |
| 重试引发重复工具执行 | 文件/环境遭重复修改 | 幂等命令、检查点和工具副作用治理 |
| React 频繁渲染流式 Token | 卡顿 | 增量缓冲、节流、按消息局部更新 |
| 历史消息 DOM 被虚拟化卸载 | Minimap 跳转失败 | 虚拟列表 `scrollToIndex` 与索引映射 |
| 本地 API 无鉴权 | 本机其他程序可访问 Agent 能力 | 仅 loopback、随机令牌、白名单代理、权限校验 |
| LLM 输出带恶意 HTML/链接 | XSS、钓鱼或本地信息泄露 | 安全 Markdown 渲染、协议白名单、CSP |
| UI 审批与 Runtime 权限脱节 | 危险工具绕过审批 | 后端策略强制检查、审计和拒绝测试 |

---

## 15. 工程实施约束：适用于 Coding Agent 的 SDD 规则

开发任意模块前，要求形成最小规格：

1. **Problem / Goal**：解决哪个明确问题，谁是用户？
2. **Boundary / Ownership**：模块拥有的状态、接口、能力是什么？
3. **Contract**：输入、输出、错误码、事件和兼容规则是什么？
4. **Mechanism**：关键执行机制、同步/异步、状态机和一致性如何保证？
5. **Failure / Security**：失败、超时、重复、取消、权限和审计如何处理？
6. **Verification**：测试、验收条件和回滚机制是什么？

### 15.1 建议拆分的 SDD 规格文件

```text
docs/specs/
├── SPEC-001-runtime-api-and-event-protocol.md
├── SPEC-002-electron-main-preload-security.md
├── SPEC-003-chat-stream-and-state-store.md
├── SPEC-004-conversation-minimap.md
├── SPEC-005-tool-approval-and-cancellation.md
├── SPEC-006-session-persistence-and-recovery.md
└── SPEC-007-windows-packaging.md
```

每个规格必须包含：边界、数据结构、外部接口、状态机、错误处理、安全要求、验收标准。Coding Agent 不得私自改变公共协议或绕过 Runtime 权限逻辑。

### 15.2 研发工作流

```text
代码基线审查
    ↓
SPEC / API 契约 / ADR
    ↓
测试设计（TDD）
    ↓
Coding Agent 按模块实施
    ↓
单元测试 / 契约测试 / 集成测试
    ↓
安全、质量与规格符合性评审
    ↓
发布及 Release Notes
```

---

## 16. 版本演进路线

| 版本 | 定位 | 核心能力 |
|---|---|---|
| **V0.1** | 技术验证 | Electron UI、Mock 聊天、Hover Minimap |
| **V0.2** | 最小联调 | 真实 Runtime、HTTP/SSE、任务与工具展示 |
| **V0.3** | 可用测试版 | 会话历史、审批、取消、恢复、错误治理 |
| **V1.0** | Windows 首个正式版 | 安全基线、打包、安装、日志、测试与发布流程 |
| **V1.1+** | 体验优化 | 虚拟列表、任务时间线、搜索、执行检查点导航 |
| **V2.0（方向）** | 多入口平台 | Web/远程 Runtime、多 Agent 与专业化扩展 |

---

## 17. 关键待确认决策

下列问题**不能仅根据当前讨论判定**，须在 Phase 0 结合代码和真实运行环境确认：

1. AgentKeel 当前真实的代码目录、Loop 入口和事件钩子在哪里？
2. 是否已有 Session、Message、Run、Task 及历史记录模型？
3. 现有 Python Runtime 的发布方式及依赖（原生扩展、MCP 子进程、Shell 环境）是什么？
4. CLI 与 PC Client 是否需要同时使用同一个 Runtime？
5. Windows 首期是“一窗口单运行”还是允许多会话并行执行？
6. 首个版本关闭窗口时是否必须继续执行任务？本文默认 **不保证后台持续执行**。
7. 原有审批、Shell 安全和文件写入机制是否满足正式桌面产品的安全要求？
8. 是否需要保留原有会话格式兼容，是否提供数据迁移工具？

这些决策影响 API、状态机、打包和测试，应形成 ADR 留痕。

---

## 18. 结论与首个开发里程碑

AgentKeel PC Client 的正确升级路径不是“给 CLI 套一个漂亮 UI”，而是：

> **保留 AgentKeel Core → 标准化 Agent 命令与事件 → 以 Electron 构建安全桌面入口 → 基于权威状态实现可恢复的长任务交互。**

首个里程碑应当验收一条真实完整链路：

```text
用户创建会话并提交任务
    -> Electron Main 接收并校验命令
    -> AgentKeel Runtime 启动 Run
    -> LLM / Tools 发出结构化事件
    -> React 实时渲染消息与工具卡片
    -> 用户按需批准 / 取消
    -> Runtime 持久化终态与消息
    -> 客户端重启后正确恢复历史
```

**实施优先级建议**：先完成 Runtime 事件接口和真实执行链路，再把 Hover Conversation Minimap 与其稳定集成；UI 组件可以与 Runtime 适配开发并行，以 Mock 数据先行验证。

---

### 附录 A：首期交付检查清单

- [ ] 完成现有 AgentKeel 代码基线审查
- [ ] 确定 Runtime / Main / Renderer 状态与权限边界
- [ ] 确定 Session、Run、Message、ToolCall、Approval 数据模型
- [ ] 冻结 V1 API 与事件 Schema
- [ ] 实现 AgentKeel Event Adapter，不破坏原 CLI
- [ ] 实现 Electron Main / Preload 安全通信
- [ ] 实现 Chat、Composer、ToolCallCard、ApprovalCard
- [ ] 实现折叠刻度 / 悬停展开 Minimap
- [ ] 实现取消、审批、事件重连与历史恢复
- [ ] 完成认证、权限、Markdown 安全测试
- [ ] 完成 Windows 干净环境安装与回归测试
- [ ] 输出测试报告、架构图、Release Notes 与回滚方案

### 附录 B：文档维护原则

本文件是 **V1.0 升级改造设计基线**，不是对现有 AgentKeel 仓库的已验证事实报告。实际开发应以代码审查结果和经过评审的 SPEC / ADR 为准；如发现既有系统已实现相同能力，应优先复用而非重复建设。

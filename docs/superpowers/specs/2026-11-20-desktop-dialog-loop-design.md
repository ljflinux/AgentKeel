# AgentKeel Desktop 首批（对话闭环批）设计文档

> 日期：2026-11-20
> 状态：设计已获用户逐组确认，待 spec 评审
> 前置文档：`docs/pc-client-upgrade-spec-v1.0.md`（PC Client V1.0 总体规范）、
> `docs/superpowers/specs/2026-11-11-gui-m1-design.md`（GUI M1，已交付）
> UI 参照：WorkBuddy（用户截图 6 张 + 官方功能文档），Codex 次要参照

---

## 1. 背景与目标

v0.18 GUI M1 已交付完整事件流内核：16 种事件统一信封、SSE 流式、WebConfirm 审批、
协作式取消、`webapp/index.html` 单文件页，CLI 一字未动。浏览器页验证了协议正确性，
但交互形态（单列布局、纯 textarea、无文件附件、无模式/模型切换）距离可日常使用的
桌面工作台还有明显距离。

本批目标：**以 Electron + React + TypeScript 构建桌面壳，交付 WorkBuddy 式
「对话闭环」首版**——单会话、流式对话、工具卡、审批模态、取消，以及用户点名的
输入框三件套（＋添加文件、模式选择、模型选择、发送）。

设计原则（项目既定纪律）：

- **最小闭环**：本批只做对话闭环，多会话/右侧面板/Minimap 全部后置第二批
- **复用优先**：直连 M1 现有 `/api/*`，不新造 v1 契约层（规范附录 B：
  既有系统已实现相同能力时优先复用）
- **CLI 一字不变**：后端增量全部向后兼容，`webapp/index.html` 不动（浏览器
  轻量入口保留）
- **YAGNI**：规范 V1.0 的 748 行里与首批无关的能力全部进「明确不做」清单

## 2. 范围

### 2.1 首批交付

1. Electron 桌面壳（主进程窗口管理 + Python sidecar 生命周期管理）
2. React + TS 渲染进程：WorkBuddy 式对话流（流式气泡、工具卡、计划卡、审批模态）
3. Composer 输入框复合组件：＋添加文件（路径注入）、模式选择（per-turn override）、
   模型选择（per-turn override）、发送/停止
4. 后端最小增量：CORS 白名单、`/api/turn` 可选字段扩展、`/api/state` 增补、
   附件格式化纯函数（详单见 §4，涉 `webserver.py` / `main.py` / `provider.py`
   三个文件）
5. 四层测试（Python 单测 / 渲染进程组件与事件矩阵 / 主进程单测 / E2E 冒烟 1 条）

### 2.2 明确不做（YAGNI 清单，第二批再议）

| 不做项 | 原因 / 归属 |
|---|---|
| 多会话与左侧会话列表 | M1 Runtime 是单会话单 AppState，需要会话管理端点，第二批 |
| 右侧面板（产物/工作空间文件/变更 diff） | 第二批；变更视图数据源 approval_preview 已验证可行 |
| Conversation Minimap | 第二批（用户 demo 交互已定型） |
| v1 契约层（/v1/sessions 等） | 会话管理需求到来时再抽，首批直连 /api/* |
| 令牌认证 | loopback 绑定 + CORS origin 白名单已覆盖单用户本地场景 |
| 文件真上传 | 首批仅路径注入，Agent 用 read_file 自读 |
| 草稿持久化 | 内存态即可 |
| MessageList 虚拟滚动 | 单会话轮次量级小 |
| MCP/技能/连接器管理页 | 第二批以后 |
| electron-builder 打包 | 第二批（§7 同款决策） |
| E2E 全量矩阵 | 首批仅 1 条冒烟 |

## 3. 总体架构

### 3.1 进程模型

```
┌─ Electron 桌面应用 ─────────────────────────┐
│  主进程 (main)                              │
│   ├─ 窗口管理 (BrowserWindow, 安全基线见 3.3)│
│   └─ SidecarManager ──── spawn/健康检查/收尾 │
│         │ spawn                             │
│         ▼                                   │
│  python main.py --web  (127.0.0.1:<空闲端口>) │
│         ▲ HTTP/SSE 直连（不经 IPC 桥）        │
│  渲染进程 (renderer, React+TS)               │
│   └─ fetch + EventSource ──► /api/*         │
└─────────────────────────────────────────────┘
```

渲染进程与 sidecar 的网络请求**直连，不经 IPC 桥转发**——SSE 过桥徒增背压复杂度，
M1 有界队列（订阅队列 1000 + 重放缓冲 2000）的语义保持原样由 EventSource 原生消费。

### 3.2 Sidecar 生命周期（主进程 `sidecar.ts`）

1. **端口**：`net` 模块取本机空闲端口，以 `WEB_PORT=<port>` env spawn
   `python main.py --web`（`windowsHide: true`）
2. **工作区**：spawn env 显式设 `AGENT_WORKSPACE`——默认用户主目录（覆盖从
   桌面/下载目录选附件的常见场景），dev 模式可用启动参数覆盖为项目目录。
   不设它的后果是文件三工具失去沙箱边界（`tools.py` 注释明言 None=不限制、
   不推荐），故必须显式设置。该变量在内核里有**三处效应**，桌面端一并继承：
   ① list_dir/read_file/write_file 的沙箱边界；② bash 命令的 cwd 取自它
   （`tools.py`：有值则 cwd=工作区根，否则进程 CWD）——设为主目录后桌面端
   bash 在 `C:\Users\<user>` 下执行，相对路径语义随之改变；③ system prompt
   的工作目录行注入的正是它（`runtime.py`）。bash 本身**无硬边界**（可经命令
   触达工作区外，与 CLI 同水位）——这正是 dev 模式把它覆盖为项目目录的
   实际意义
3. **就绪探测**：轮询 `GET /api/state`，HTTP 200 即就绪；上限 60s（MCP server
   uvx 冷启动经 v0.17 自愈 patch 后单 server 握手窗已达 10s，多 server 叠加
   可超 30s），超时进壳内错误屏并提供重试按钮
4. **收尾**：app 退出时以 `taskkill /pid <pid> /T /F` 杀整棵进程树。
   不用 `child.kill()`——Windows 下它只杀直接子进程；真正会泄漏的孙进程是
   MCP server 子进程树（`mcp.py` Popen 的 client→cmd.exe→uvx 多层）。
   `/F` 会跳过 python 侧 finally（`mcp.shutdown()`），由 `/T` 兜住子树，
   可接受
5. Python 运行时：首批用系统 PATH 里的 python（spawn 前探测 `python --version`，
   失败进错误屏提示）；PyInstaller 内嵌打包后置
6. 单实例锁：首批不做——多开会起两个 sidecar 各自独立可用，无共享状态冲突；
   取舍记录在案，第二批随会话管理再议

### 3.3 安全基线

| 项 | 决策 |
|---|---|
| Electron 加固 | `contextIsolation: true`、`nodeIntegration: false`、`sandbox: true`；首批用系统窗口边框（`frame` 默认值），应用内 TitleBar 只是徽章区、不自绘窗口控制，preload 因此仅暴露 `pickFiles()` 等极小面 |
| CSP | renderer 加载页注入严格 CSP（脚本/连接源白名单到自身与 loopback sidecar，禁 remote 资源），具体值由实现计划钉死 |
| 外链导航门 | `setWindowOpenHandler` 拒绝新窗口并交 `shell.openExternal`；`will-navigate` 拦截到非本地地址同样交系统浏览器——LLM 回答带 URL 是常态，链接点击不得让窗口导航到远程内容（react-markdown 只解决脚本注入，不解决导航） |
| CORS | sidecar 加 `CORSMiddleware`，白名单仅两个 origin：`null`（生产 file:// 场景 Origin 头即 "null"）与 `http://localhost:5173`（electron-vite dev HMR），并显式 `allow_private_network=True`——Chromium 的 Private Network Access 对 public→local 请求会发带 `Access-Control-Request-Private-Network: true` 的 preflight，默认 400 拒绝，而 file:// 渲染进程 → 127.0.0.1 恰是最严的 public→local 转换；本服务仅绑 127.0.0.1，放行 PNA 安全无损。**不开 `*`**。残余风险如实记录：`Origin: null` 不区分「我们的页面」与用户双击打开的任意本地 HTML（后者 Origin 同为 "null"），单用户本地 + 令牌后置（§2.2）是自洽决策，令牌认证彻底关闭此面 |
| 令牌认证 | 首批不做（见 2.2）；规范 7 的 loopback+令牌整体归第二批 |
| markdown 渲染 | `react-markdown`（默认不产生 raw HTML 注入），依赖全部本地打包，**不依赖 CDN**（webapp 的 marked CDN 降级逻辑桌面端不需要），离线可用 |
| 档案名单 | `/api/state` 增补的 `available_profiles` 仅含档案名，**绝不含 key/base_url**（既有安全纪律：profile listing 不打印 key） |

### 3.4 目录结构

```
AgentKeel/
├── desktop/                    # Electron 工程（新增，独立 package.json）
│   ├── package.json
│   ├── electron.vite.config.ts
│   ├── src/
│   │   ├── main/
│   │   │   ├── index.ts        # 窗口创建 + 应用生命周期
│   │   │   └── sidecar.ts      # SidecarManager
│   │   ├── preload/index.ts    # contextBridge：pickFiles() 等极小面（系统边框，无自绘窗口控制）
│   │   └── renderer/src/
│   │       ├── App.tsx
│   │       ├── stores/         # Zustand：agentStore / uiStore
│   │       ├── components/     # TitleBar / ConversationView / Composer 等
│   │       ├── api/            # fetch 封装 + SSE 连接管理
│   │       └── events/         # applyEvent：16 事件 → store 分发（纯函数）
│   └── tests/
├── webserver.py                # 后端增量 1-4（见 §4）
├── main.py                     # 后端增量 5（run_turn 可选参数，见 §4.2）
├── provider.py                 # 后端增量 6（公开换算函数，见 §4.2）
├── webapp/index.html           # 保留不动，浏览器轻量入口
└── tests/test_v18_desktop_api.py  # 后端增量测试（新文件）
```

Dev 工作流：`cd desktop && pnpm dev` = electron-vite 起 renderer HMR（5173 端口）
+ 自动 spawn sidecar——一条命令真闭环。

## 4. 后端增量（全部向后兼容）

向后兼容的准确表述：**CLI 行为不变**——新增的可选参数/新函数默认值走原路径，
CLI 调用点零改动；webapp 零改动的依据：请求体新字段全部可选，不传即原行为。
被改文件：`webserver.py`、`main.py`、`provider.py`（后两者仅加可选参数与新函数）。

| # | 改动 | 说明 |
|---|---|---|
| 1 | `webserver.py` 加 `CORSMiddleware` | `allow_origins=["null", "http://localhost:5173"]` + `allow_private_network=True`（§3.3 PNA 论证）；origin 匹配与 PNA preflight 行为均以测试断言钉死（§6④） |
| 2 | `POST /api/turn` 请求体扩展 | `{message, attachments?, route_mode?, profile?}`，语义见 §4.2；**非法值 422**：`route_mode ∉ route_modes` 或 `profile ∉ available_profiles` 时 422 拒绝——UI 下拉挡得住，API 不吞垃圾值 |
| 3 | `GET /api/state` 增补 | `available_profiles`（LLM_PROFILES 解析出的档案名列表，复用 `provider.profile_names()`）+ `route_modes`（三档名单）——前端不写死路由器知识，避免漂移 |
| 4 | `format_message_with_attachments(message, attachments)` 纯函数 | 附件路径格式化进模型消息，格式约定（可由实现计划精化）：无附件时原样返回；有附件时在正文后追加 `[用户附加了以下文件路径，可用 read_file 查看内容]` 与逐行路径列表 |
| 5 | `main.run_turn` 新增可选参数 `route_mode_override=None` | `run_turn` 现签名 `(user_input, client, cfg, session_id, history, max_iter, emitter, cancel_check, on_fail)` 无 route/profile 入口——路由在内核内部经 `router.route()` 读全局档位，按名字传不进去。keyword-only 追加 `route_mode_override`，非 None 时本轮采用 override（react/plan 直达、auto 走判别——见 §4.2），None 走原路径（CLI 零感知） |
| 6 | `provider.py` 新增公开函数 `profile_client_cfg(name)` | 返回指定档案的 `(client, cfg)`——直接返回 `_PROFILES` 里启动时建好的**缓存 client，零构造**（与档案切换零构造的设计取舍一致），未知名返回 None。现有 `profile_cfg()` 只给 cfg（/model 列表在用，不动其签名），worker 做 profile override 需要 client 对象，须新增公开换算入口而非触私有 `_PROFILES` |

### 4.2 per-turn override 机制（钉死）

worker 收到带 override 的请求时：

- **profile override**：worker 侧换算——`provider.profile_client_cfg(request.profile)`
  得 `(client, cfg)` 替换本轮调用参数，再调 `kernel.run_turn(...)`；不进内核签名。
  已知边界：历史压缩 housekeeping 在 `build_state` 时绑启动档案的 client，
  override 轮触发的压缩仍走启动档案——首批接受，记录在案
- **route override**：`kernel.run_turn(..., route_mode_override=request.route_mode)`
  进内核（增量 #5）。语义钉死：override ∈ {react, plan} 时本轮直达对应内核
  （跳过判别）；override = "auto" 时**走既有 `route()` 判别**——auto 不是内核名，
  是判别路径，与 v0.17「auto 是显式选择」的语义同构
- **override 日志归因**（验收 #5 的证据机制，否则现有日志形状证不出 override）：
  现有归因行打的是全局档案（`main.py` 收尾行用 `provider.current_profile()`）
  与全局路由（`[router] mode=... | reason`）——override 轮须携带来源标注，
  如归因行 `profile=<name>(override)`、router reason 注明 per-turn override；
  纳入 §6① 测试断言
- 两者都只影响本轮，**不改全局状态**；顶栏全局徽章不动，本轮 UI 显示 override 值
  由前端本地记录
- 已知边界（同类绑定，首批一并接受）：compaction housekeeping 绑启动档案的
  client；**delegate/subagent 的 client/cfg 同样在启动时经 `set_context` 绑定**
  （rebind 只存在于 REPL 轮边界的 change-detection，web worker 不做）——
  override 轮里 delegate 出去的子代理仍跑启动档案

安全论证：attachments 仅是文本提示，真正读取文件仍走既有工具审批分级（read/write
权限语义不变），附件不扩大任何安全面。

## 5. 桌面端 UI

### 5.1 布局（首批无左右栏：顶栏 + 对话流 + 输入框）

```
┌─ TitleBar ──────────────────────────────────┐
│ AgentKeel  [范式 auto] [档案 glm] [tokens] ● │  ← 徽章 + SSE 连接状态点
├─ ConversationView ─────────────────────────┤
│  UserBubble / AssistantBubble（流式+定稿）    │
│  ToolCard（折叠）  PlanCard（◻▶☑）           │
│  ApprovalModal（模态：diff 预览+三按钮）      │
├─ Composer ─────────────────────────────────┤
│ [附件 chips…]                               │
│ ┌ textarea（自适应高度）──────────────────┐  │
│ [＋添加文件] [模式▾] [模型▾]     [发送▶/停止■]│
└────────────────────────────────────────────┘
```

窗口默认 1200×800，最小 900×600；**系统窗口边框**（首批不自绘标题栏与窗口控制，
无边框自绘归第二批）；深色主题延续 M1 webapp 配色；应用名 AgentKeel，图标首批用
占位。

### 5.2 Composer 细节（用户点名的重点）

**＋添加文件（路径注入）**

- 点选：preload 暴露 `pickFiles()` → 主进程 `dialog.showOpenDialog`（多选），
  默认过滤器「文本/代码文件」且可切「全部文件」——`read_file` 是 utf-8 文本读取
  （有行数上限），docx/pdf 等二进制会读出乱码，附件 chip 的 tooltip 如实提示
  「以文本读入」；首批不做内容解析与格式转换
- 拖拽：Electron 新版已移除 `File.path`，取路径用 `webUtils.getPathForFile`，
  与点选行为对齐
- 选中 → 附件 chip 行（文件名 + 绝对路径 tooltip + × 删除；有附件才显示该行）
- **工作区外附件不做事前硬校验**：路径注入后 Agent 调 `read_file` 若被沙箱
  （§3.2 `AGENT_WORKSPACE`）拒绝，工具失败结果照常呈现（ToolCard 失败自动展开
  是 M1 已有行为）——预期行为就是「Agent 如实报告读不了」，首批不在前端复制
  一份沙箱判断
- 发送时进 `POST /api/turn` 的 `attachments` 字段（§4 增量 #4 纯函数格式化），
  不拼正文

**模式选择 / 模型选择（per-turn override）**

- 三档 `auto / react / plan` 直接用 AgentKeel 语义，不硬凑 WorkBuddy 的
  Ask/Plan/Craft 词汇；选项来自 `/api/state.route_modes`
- 模型下拉选项来自 `/api/state.available_profiles`（仅名字）
- 选择器显示「本轮将使用」值，默认跟随全局；本轮执行时顶栏徽章切到 override 值
  （前端本地显示，不改事件协议）
- 本轮实际生效仍以服务端 worker 的 override 逻辑为准（§4.2）

**发送 / 停止**

- busy 态发送键 ⇄ 停止键切换（停止走既有 `POST /api/cancel`）
- **busy 时禁发不禁输**：草稿保留可继续写下一问（WorkBuddy 式体验；M1 webapp 是
  整体 disabled）；`POST /api/turn` 409 语义保留作双保险
- Enter 发送 / Shift+Enter 换行；空文本禁发

### 5.3 Store（Zustand，两切片）

规范 V1.0 §9 的五层 store 在单会话首批属过度分层，精简为：

| 切片 | 持有 |
|---|---|
| `agentStore` | `messages[]`（已定稿）、`streaming`（流式缓冲）、`tools`（call_index→卡片态）、`plan`、`pendingApproval`、`busy`、徽章（route/profile/tokens）、连接状态 |
| `uiStore` | composer 草稿、附件列表、模式/模型选择、跟随底部标志 |

### 5.4 16 事件 → 组件映射（与 M1 webapp 语义零漂移）

| 事件 | store 动作 | 呈现 |
|---|---|---|
| `turn_started` | 开流式槽 | UserBubble + AssistantBubble（含 thinking-hint） |
| `message_delta` | 流式追加，清 hint | AssistantBubble 流式渲染 |
| `message_done` | 流式槽转正式消息（**无流式槽时现开槽再定稿**——plan 档一次性答案、服务端补发路径，M1 webapp 同款防御） | react-markdown 定稿 |
| `turn_done` | busy=false，refreshState | Composer 复位 |
| `turn_error` | 错误定稿 + busy=false | 错误态气泡 |
| `turn_interrupted` | 中断标记 + busy=false + refreshState（与 turn_done 同口径：被取消轮的计划卡/工具卡随重建消失，M1 webapp 同款） | 中断态气泡（有 message_done 先到则跳过补标记，防双气泡——M1 同款） |
| `tool_call_started` | 工具卡 opened | ToolCard「执行中…」（同时清 thinking-hint） |
| `tool_call_finished` | 工具卡定稿 | ToolCard 耗时/失败态，失败自动展开 |
| `phase_started` | 忽略（M1 同款） | — |
| `plan_created` | 计划清单初始化 | PlanCard ◻ 列表（同时清 thinking-hint） |
| `step_started` / `step_finished` | 步骤状态机 | PlanCard ▶ / ☑（不清 hint——与 M1 webapp 对齐：只在 plan_created 与 tool_call_started 清） |
| `budget_update` | 徽章更新 | TitleBar tokens（含「估」标记） |
| `approval_requested` | pendingApproval=payload | ApprovalModal（diff 预览 + 允许/拒绝/本会话全允许） |
| `approval_resolved` | pendingApproval=null | 模态关闭 |
| `resync` | 全清 + refreshState 重建 | 重建路径 |

事件分发层 `events/applyEvent(store, envelope)` 为纯函数（无 DOM、无副作用），
SSE 连接管理（EventSource、Last-Event-ID 自动重连）在 `api/` 层薄封装。

### 5.5 流式渲染策略（直接继承 #164 教训）

- **流式期纯文本渲染 + thinking-hint 呼吸占位**（CSS keyframes），首个 delta /
  工具卡 / 计划卡到达时清除占位——reasoning delta 不进正文流，GLM thinking /
  历史压缩静默期可达数十秒，零内容空气泡会被感知成「卡住」（v0.18 live 调查结论）
- `message_done` 才一次性 react-markdown 定稿——半截 markdown（未闭合代码块）
  流式渲染会闪烁错排，M1 webapp 已验证此策略
- **历史重建继承 M1 已知简化**：工具卡与计划清单不入 history，resync/启动重建后
  消失——首批不解决，属已知限制（第二批随会话管理一起治）

### 5.6 滚动策略

新 delta / 新元素触发自动跟随底部；用户向上滚动距底超阈值时**暂停跟随**，右下角
「↓ 最新」浮标点击回底（WorkBuddy 同款交互）。

## 6. 测试策略（四层）

| 层 | 工具 | 覆盖 |
|---|---|---|
| Python（pytest，现有体系） | 新文件 `tests/test_v18_desktop_api.py` | ① `/api/turn` 三可选字段 per-turn override（**不传=原行为的向后兼容断言**——webapp 零改动的依据）+ override 生效路径（route override ∈ {react,plan} 直达 / = "auto" 走判别、profile 经 `profile_client_cfg` 换算）+ **override 日志归因断言**（§4.2 来源标注）② 非法 `route_mode`/`profile` 值 422 ③ `format_message_with_attachments` 纯函数 ④ `/api/state` 增补字段 + **安全断言：响应绝不含 key/base_url** ⑤ CORS：`null` 与 `http://localhost:5173` 放行、其余 origin 拒绝，**含 PNA preflight 断言**（带 `Access-Control-Request-Private-Network: true` 的 OPTIONS 须 200 而非 400） |
| 渲染进程 | vitest + @testing-library/react | **`applyEvent` 16 事件逐个驱动 store 断言（矩阵主体）**，含边界：`message_done` 无流式槽时到达（现开槽定稿）、`turn_interrupted` 的 refreshState 口径；组件：thinking-hint 占位/清除（plan_created/tool_call_started 清、step_* 不清）、ToolCard 失败自动展开、ApprovalModal 三按钮、Composer 三件套交互、resync 重建、滚动跟随/暂停/浮标 |
| 主进程 | vitest（mock child_process） | sidecar spawn 参数（WEB_PORT env、**AGENT_WORKSPACE env**、windowsHide）、健康检查轮询与超时错误屏、taskkill 进程树收尾 |
| E2E 冒烟 | Playwright Electron，仅 1 条 | 启动 → 假 LLM sidecar → 发问 → 流式 → 定稿。假 LLM 装配沿用 .tmp 复现台纪律（env 显式覆盖、假 key `sk-fake-dummy`、.tmp 库、mcp/extensions no-op）；审批链路由组件测试覆盖 |

既有纪律全部沿用：红态先行（新测试先证 FAIL 再修）、fixture 假 key
`monkeypatch.setenv("LLM_API_KEY", "sk-test-dummy")`、评审员不提供会话历史。

## 7. 落地决策记录

| 决策点 | 结论 |
|---|---|
| UI 主参照 | WorkBuddy（截图 6 张 + 官方文档）；对话流按 M1 事件体系组件化；输入框区域做足细节（用户确认） |
| 架构方案 | 方案 A「薄壳直连」——Electron 壳 + React 渲染进程直连 M1 /api/*；否决 v1 契约先行（后端工作量翻倍、违反最小闭环）与 WebView 纯套壳（无三件套、不满足核心诉求） |
| 附件 | 路径注入（零后端存储），否决真上传（需新端点+存储管理，第二批再议）；工作区外附件不做前端硬校验，Agent read_file 失败如实呈现（§5.2） |
| 模式/模型切换 | per-turn override：profile 在 worker 侧经 `profile_client_cfg` 换算，route 经 `run_turn` 新可选参数进内核（§4.2）；非法值 422 |
| Node 工具链 | 本机已验证：Node v24.12.0 / npm 11.6.2 / pnpm 11.9.0 |
| 脚手架 | electron-vite（Electron + React + TS 官方推荐模板） |
| 打包 | **移出本批**（YAGNI）：dev 模式交付，electron-builder 免安装 exe 归第二批 |
| 窗口边框 | 首批系统边框 + 应用内徽章 TitleBar；无边框自绘归第二批 |
| sidecar 服务形态 | 复用 `python main.py --web`（uvicorn，127.0.0.1 绑定），不新增服务入口；spawn 显式设 `AGENT_WORKSPACE`（默认用户主目录，§3.2） |

## 8. 与 PC Client 规范 V1.0 的关系

规范 V1.0（docs/pc-client-upgrade-spec-v1.0.md）仍是长期基线；本批与其的映射：

- **已被 M1 交付、本批直接复用**：16 事件总线、SSE 重放/resync、审批、协作式取消、
  CLI+web 共用 Runtime（即规范 §6.1 目标架构的当前形态）
- **本批覆盖规范的一部分**：§7 Electron 安全基线的加固项（contextIsolation 沙箱、
  CSP、外链导航门——令牌认证除外）、§8 Desktop UI 中的对话流与输入框组件、
  §13 测试矩阵的子集
- **本批明确后置**：多会话（§5 领域模型 Session）、Run 状态机外化（M1 内核即状态机）、
  v1 契约层（§6.4）、持久化安全（Phase 3）、Windows 产品化（Phase 4）

## 9. 验收标准（首批）

1. `cd desktop && pnpm dev` 一条命令拉起：sidecar 自动 spawn + 桌面窗口呈现对话 UI
2. 发问 → thinking-hint 占位 → 流式打字 → markdown 定稿，全程无「卡住」感知
3. 工具调用出 ToolCard、计划模式出 PlanCard、写文件触发 ApprovalModal 三按钮
4. ＋添加文件后发问，Agent 收到含路径的提示消息并能 read_file 读到内容
   （常见位置如桌面/下载目录均须可读——`AGENT_WORKSPACE` 默认用户主目录的
   覆盖验证）
5. 模式/模型下拉选择后发问，本轮以 override 值执行——服务端日志的归因行
   携带 override 来源标注可自证（§4.2），全局默认不变；非法值经 API 直发被
   422 拒绝
6. 停止按钮中止运行中的 turn；busy 期间可继续输入草稿
7. Python 侧全套测试绿 + 前端 vitest 绿 + E2E 冒烟通过；CLI 行为与 webapp 页面
   与改动前完全一致（回归断言）

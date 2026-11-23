# AgentKeel Desktop M2 批（UI 骨架批）设计文档

> 承接文档：[2026-11-20-desktop-dialog-loop-design.md](2026-11-20-desktop-dialog-loop-design.md)（首批对话闭环，已交付 v0.19，19 任务全链路闭环 + 终审 APPROVED）
> 视觉参照：WorkBuddy（仓库根 WorkBuddy-UI/ 截图 6 张，永不入库）
> 流程注记：经 brainstorming 流程（澄清 4 问 + 布局视觉选项确认 + 三节设计逐节呈现），用户逐节批准后落档

## 1. 背景与目标

首批（v0.19）交付了「对话闭环」功能脊柱：单会话硬编码、无左右栏、单文件功能态样式。用户对照 WorkBuddy 参照界面后明确下一步诉求是**界面完成度**，并共识分两批走：

- **M2 = UI 骨架批**（本批）：多会话 + 左侧列表 + 右侧面板 + 气泡化 + 安全挂账顺车收口
- **M3 = 完成度批**：Minimap、专家/技能/连接器管理页、视觉精装修

目标一句话：**把 WorkBuddy 的三栏骨架立起来，同时把首批遗留的安全挂账收口**。

## 2. 范围

### 2.1 M2 交付

1. 会话管理后端（SessionStore 单通道，§3.1）+ 左侧会话列表 / 切换 / 新建 / 删除
2. 会话落盘持久化——重启后列表与历史完整恢复（§3.2）
3. 右侧面板：文件活动时间线（产物+变更合并）+ 工作空间文件树 + 应用内只读文件预览（§5.4）
4. 对话区气泡化：**用户消息靠右、助手消息靠左**（用户确认，变更 v0.19 单列居中样式）
5. 顺车收口（安全 + 并发正确性）：sidecar 令牌认证（§6.1）、will-navigate file: 收窄
   （§6.2，挂账 52）、`desktop/.gitignore` 增 `test-results/`（挂账 ㊵）、void 双落点
   client 层收口（挂账 ㉗）、WebConfirm 竞态小锁（webserver.py:106 自注「挂账 M2」，§8.2）
6. 既有挂账义务显式处置（§8.2 全表）：⑤ thinking-hint 残留 desktop 侧顺带修、
   首批 §5.5「工具卡不入 history」再挂账 + 时间线内存缓存缓解（§5.2）、
   文档性顺车（㊺-51 落档修正、webserver.py:315 斜杠文案标记更新）
7. 挂账全集 ㊺-52 落档：M2 计划含落档任务（同首批 Task 19 先例）——
   现唯一载体 .tmp/v019_ledger.md 永不入库，清理后销账对象失义
8. 设计基准落档（§10）：tokens 提炼为 M2 首个任务，产出 `tokens.css` + 基准记录，M3 精装以此为据

### 2.2 明确不做（YAGNI，M3 再议）

| 不做项 | 原因 / 归属 |
|---|---|
| 会话改名 / 置顶 / 搜索 | M3（列表管理增强） |
| Conversation Minimap | M3（首批 §2.2 既定后置） |
| 图片 / 二进制内容预览 | M2 只显示名称不预览；M3 |
| 「在系统中打开」按钮 | M3（应用内预览已覆盖主诉求） |
| 专家/技能/连接器管理页 | M3；M2 左栏底部只放占位入口（禁用态） |
| electron-builder 打包 | 维持首批 §2.2 后置；M3 与精装一并评估 |
| 会话并发 turn（多 run 并行） | v1 契约层规模的重构（内核 subagent 上下文、审批确认链、压缩 housekeeping 均为模块级全局），本批以单通道串行为如实约束（§3.1） |
| 草稿落盘 | 草稿仅内存跨会话保留，重启丢失（如实告知） |
| 左下角菜单真实页面 | M2 占位禁用态 |
| 斜杠命令 web 支持 | 首批挂账「M2」顺延：桌面 UI 已有按钮等价物（新建/切换），命令面属 CLI 场景，M3 再议 |

## 3. 总体架构

### 3.1 会话模型：SessionStore 单通道

webserver.py 现有单一 `AppState` 拆为两半：

```
SessionRecord（每会话一份，dict 持有）      TurnChannel（进程级单份）
├─ session_id: str（uuid8，与现值同源）    ├─ busy / busy_lock
├─ title: str                             ├─ cancel_flag
├─ created_at / updated_at（ISO）         ├─ pending_confirm / current_emit
├─ history: [{role, content}]             ├─ bus（单总线，信封带 session_id）
├─ cum_prompt / cum_completion            └─ owner_session_id（当前 turn 归属：
├─ file_activity: [...≤100 条，§5.4]          供 409 文案与列表徽章）
└─ 各字段（含 file_activity）均与落盘 JSON 一致（§3.2）
```

- 对照 PC Client 规范 V1.0 §5.1：`Session`/`Message`（history 即投影）的 M2 子集；
  `Run` 状态机、workspaceId（单 workspace 场景）不做
- **单通道是如实约束不是设计偷懒**：M1 内核的 `subagent.set_context`、
  `tools.set_interactive_confirm`（WebConfirm 注册）、`compaction.set_housekeeping`
  都是模块级全局——并发双 turn 必交叉感染。串行化规避之；并发化归 v1 契约层批
- 并发宽松度与 v0.19 同档：档案引用替换原子（dict 项换引用），不引入新锁面；
  worker 线程写 history、端点线程读投影的现状模式延续

### 3.2 持久化（落盘镜像）

- 路径：`{AGENT_WORKSPACE}/.agentkeel/sessions/{session_id}.json`
- 格式：`{version: 1, session_id, title, created_at, updated_at, history,
  cum_prompt, cum_completion, file_activity}`
- **磁盘是镜像，进程内档案仍是单一事实源**（首批「进程内 history 是单一事实源」
  纪律的表述扩展：扩展到「活跃会话内存档案 + 全会话落盘镜像」）
- 写入时机：turn 收尾（done/error/interrupted）/ 切换 / 新建 / 删除（删档=删文件）
- 原子写（Windows 主场钉死）：**唯一 tmp 名**（同目录 + uuid 后缀）+ **`os.replace`**
  （Windows 上 `os.rename` 目标存在即抛 FileExistsError，必须用 replace）；
  写档并发：turn 收尾（worker 线程）与切换/新建/删除（端点线程）可能同会话交错——
  唯一 tmp 名使双写互不踩档，最后 replace 者胜（整档快照语义，无需文件锁）；
  启动 `load_all()` 顺手清扫残留 `*.tmp`
- 启动加载：目录不存在→建首个空会话；单文件损坏→跳过 + stderr 警告，不炸启动
- 启动恢复后活跃会话 = `updated_at` 最新者

### 3.3 事件信封变更（additive）

- 16 事件信封 data 统一加 `session_id`（webserver emit 闭包注入，与现 `turn_id`
  同法）；M1 事件消费方（webapp）不读该字段，零影响
- `resync` 无会话语义：前端收到即重刷活跃会话全量 + 重新拉会话列表
- SSE 连接保持单流单订阅：切换会话**不重连**，只换前端过滤指针（§5.3）

## 4. 后端增量

### 4.1 端点矩阵

| 端点 | 语义 |
|---|---|
| `GET /api/sessions` | `{sessions: [{session_id, title, created_at, updated_at, busy}], active_id}`（左栏数据源） |
| `POST /api/sessions` | 新建并激活 → 201 `{session_id}`（busy 中放行——激活语义与切换同，不触碰 turn 通道） |
| `POST /api/sessions/{sid}/activate` | 切换活跃；busy 中允许（查看语义）；未知 sid 404 |
| `DELETE /api/sessions/{sid}` | 删档案+删落盘文件；该会话 turn 执行中 → 409；删除活跃会话 → 自动切到 `updated_at` 次新者，无则会话则新建 |
| `GET /api/state?session_id=` | 现九键投影 + `session_id` 字段；缺省=活跃（webapp 兼容） |
| `POST /api/turn` | 请求体增可选 `session_id`（缺省=活跃）；busy 409 文案注明归属会话 |
| `GET /api/workspace/tree?path=` | 只读列目录（相对 workspace、默认根；忽略 `.git`/`node_modules`/`__pycache__`/`.agentkeel`；目录条目上限 200，超出带 `truncated: true`；条目排序目录先、名称字典序；`path` 越界 422） |
| `GET /api/workspace/file?path=` | 只读读文本：256KB 截断（`truncated: true`）；二进制探测（NUL 字节启发）→ 422；越界/穿越 → 422；目标不存在 → 404 |

### 4.2 会话生命周期语义

- **标题**：首条用户消息前 24 字符截断自动生成；空会话显示「新会话」。改名归 M3
- **切换**：仅改活跃指针，不中断运行中 turn（§5.3 后台会话语义）
- **turn 归属**：turn 启动时绑定发起会话（owner_session_id），后续事件全部带该
  session_id——即使 UI 已切走，事件仍流向原会话档案

### 4.3 workspace 只读端点攻击面

- `path` 必须 `Path.resolve()` 后 `is_relative_to(workspace_root)` 校验——`../`
  穿越与指向 workspace 外的符号链接均被 resolve 拒绝
- 两端点纯只读；token 鉴权（§6.1）覆盖之
- 列目录不跟随大小无上限的深层递归：tree 按目录逐层懒拉取（前端点击展开时再拉）

### 4.4 向后兼容断言（回归红线）

- 无 `session_id` 参数的 `/api/state`、`/api/turn` 请求路径与 v0.19 行为一致
- webapp（`webapp/index.html`）零改动，其既有行为全部保持
- CLI 零改动；`python main.py --web` 无 token env 时鉴权完全不启用（§6.1）

## 5. 桌面端 UI

### 5.1 三栏布局（WorkBuddy 同构，用户选定 A 方案）

```
components/
├─ session/SessionList.tsx     左栏 240px：列表（标题+updated_at+busy●/dirty●）
│                              + 新建按钮 + 底部占位入口（禁用态）
├─ chat/                       对话五件迁入：ConversationView（气泡化 §5.5）、
│                              Composer、ApprovalModal、ToolCard、PlanCard
├─ panel/RightPanel.tsx        右栏 300px 容器
│   ├─ FileActivity.tsx        文件活动时间线（§5.4）
│   ├─ WorkspaceTree.tsx       文件树（懒展开）
│   └─ FilePreview.tsx         应用内只读预览（面板内覆盖层，Esc/返回退出）
├─ TitleBar.tsx / SidecarGate.tsx（基本不动；TitleBar 增当前会话标题）
└─ ChatApp.tsx（改三栏布局容器；<1100px 窗宽 CSS media query 自动隐藏右栏）
```

### 5.2 Store 变更（sessions 切片新增）

- 列表、activeId、per-session `{busy, dirty}` 标记
- **草稿 map**（per-session 输入草稿，切会话不丢；仅内存）
- file_activity 档案（随会话）
- busy 两级：全局 busy（Composer 发送键禁用依据）+ 列表项 busy 徽章
- **卡片视图缓存**（per-session）：缓存范围 = timeline + tools 载荷 + plan 整组——
  timeline 条目只携带 callIndex，ToolCard 内容在全局单份 tools map、PlanCard 步骤
  在全局单份 plan，call_index 每 turn 从 1 重计，只缓存 timeline 会使非 dirty 切回
  时渲染其他会话的同名键载荷（串线比丢卡更糟），故整组随会话缓存；非 dirty 切回
  ToolCard 得以保留；dirty 重建丢卡片 = v0.19 同水位（不劣化），治本（工具卡入
  history）挂 M3（§8.2）；缓存不设 LRU 上限——桌面端 human-scale 会话量级，接受

### 5.3 applyEvent 过滤（关键跨会话语义）

- 信封 `session_id` == activeId → 走 v0.19 现路径不动
- 非活跃 → 只更新 sessions 切片标记（busy 徽章；turn_done / turn_error /
  turn_interrupted → dirty=true），不碰时间线
- dirty 会话切回 → 触发 refreshState 全量重建
- **审批模态是进程级全局的**（服务端 WebConfirm 单份）：后台会话触发审批时模态
  照常全局弹出，标题注明来源会话——不决议 turn 就卡着，语义如实呈现
- 409 文案（Composer 禁发之外的兜底）：「会话『{title}』有任务在执行」

### 5.4 右面板数据流

- **文件活动时间线**：从 tool_call 事件推导（name + 路径参数；只记 write/edit；
  审批 deny 也记——「试图变更」也是信息）+ 审批时 `diff_preview` 快照；
  **随会话落盘**（append-only，上限 100 条，超出丢最旧）——重启后变更历史仍在
- 计划期核对点：tool_call 事件由内核 react.py:287/312 发射（非 events.py），载荷
  `{call_index, name, arguments}`（started 为模型原始入参口径）；路径字段名以实际
  arguments 键为准，计划期钉死，不猜（实现者不得自行假设字段名）
- **文件树**：`/api/workspace/tree` 懒展开（点目录再拉子级），展开状态前端持有
- **文件预览**：应用内只读（用户选定）；FileActivity 条目点开看当时 diff 快照

### 5.5 气泡化

用户消息右对齐气泡、助手消息左对齐（markdown 流式渲染不变）；ToolCard/PlanCard
保持卡片形态通栏。样式 token 化（§10）。

## 6. 安全

### 6.1 令牌认证链路（挂账兑现）

```
主进程 spawn 侧                sidecar 侧                    渲染进程侧
crypto.randomBytes(32)    →   读 env AGENTKEEL_TOKEN     →  preload IPC 下发 token
.hex 经 env 注入               存在 → 注册鉴权中间件          fetch 带 Authorization:
                               常量时间比对                   Bearer；sse.ts 拼
                               （hmac.compare_digest）       /api/events?token=
                               失败 401
```

- 鉴权覆盖全部 `/api/*`；SSE 因 EventSource 无法设 header，走 query 参数
- **主进程就绪探测同携 token**：sidecar.ts waitReady 轮询 `GET /api/state` 必须带
  Authorization header——探测请求发自主进程（token 同源生成），漏带会使 electron
  形态启动卡死在就绪探测（sidecar 全量 401，60s deadline 超时）
- `python main.py --web` 手动跑（无 env）→ 鉴权完全不启用，webapp 行为不变
- token 不落盘、不进任何日志行（sidecar 启动打印行不得含 token）；每次启动重新生成
- CORS 配置不动：现 `allow_headers=["*"]`（webserver.py:237）已放行 Authorization，
  真实新增面仅 SSE query token；origin 白名单不变
- **安全效果**：任意本地 HTML（Origin "null"）拿不到 token → 无法与 sidecar 通话
  → 挂账 52 描述的「file: 窗口替换 + Origin null 通话」混淆面被关死

### 6.2 will-navigate file: 收窄（挂账 52）

- `will-navigate` 分支：file: URL 仅当与当前页面 URL 同路径（本应用自身
  index.html）时放行，其余 file: preventDefault 静默丢弃
- `isLocalUrl` 纯函数不动（首批钉死语义 ⑭），改动只在 will-navigate 处加一层比对
- dev 模式（http://localhost:5173）行为不变；http(s) 链接仍外抛系统浏览器

### 6.3 其余

- `web`/`file` 端点路径校验见 §4.3；两端点在 token 鉴权覆盖之内

## 7. 测试策略（沿用四层）

| 层 | M2 增量（预估） |
|---|---|
| pytest（+45 左右） | SessionStore 单元（roundtrip / 损坏容错 / 删 busy 会话 409 / 标题生成）；sessions 端点矩阵；`/api/state`/`/api/turn` 带 session_id 路由；向后兼容回归（无参 = v0.19 行为逐项）；workspace 端点（穿越 / symlink / 截断 / 二进制 422 / 忽略项）；token 鉴权矩阵（无 token 401 / 错 token 401 / 对 token 200 / SSE query 形态 / 无 env 跳过）；信封 session_id 注入；WebConfirm 小锁并发探针（patched wait 同形竞态测试钉住关窗效果） |
| vitest（+28 左右） | applyEvent 过滤矩阵（活跃 / 非活跃 / dirty / 徽章）；SessionList 交互（新建 / 切换 / 删除 / 徽章）；草稿 map；右面板三组件（懒展开 / 时间线 / 截断与二进制态）；A/B 会话切回卡片内容互不串线（缓存范围断言：timeline + tools + plan 整组） |
| 主进程 vitest | token 生成与 env 注入；IPC 下发；waitReady 就绪探测携 token（electron 形态启动链路）；will-navigate 收窄（同路径放行 / 异路径 preventDefault） |
| E2E（1→2 条） | 原冒烟保持 + 新增：新建会话 → 两会话交替发问 → 消息路由到正确会话、互不串线（假 LLM，无需真 key） |

基线红线：pytest ≥385+新增全绿 / vitest ≥80+新增全绿 / e2e 2 条绿；
webapp 与 CLI 行为与改动前一致。

## 8. 与既有文档的关系

### 8.1 首批 spec §2.2 兑现对照

| 首批 §2.2 后置项 | M2 处置 |
|---|---|
| 多会话与左侧会话列表 | **本批交付**（§3.1） |
| 右侧面板（产物/文件/diff） | **本批交付**（§5.4，数据源 approval_preview 判断兑现） |
| Conversation Minimap | M3（维持） |
| v1 契约层（/v1/sessions） | 维持后置——本批 /api/sessions 是过渡形态，v1 契约到来时再抽 |
| 令牌认证 | **翻案进入本批**：首批判「loopback + CORS 白名单已覆盖」，终审 S-1 + 挂账 52 实证 Origin null 混淆面真实存在，随本批安全收口关闭 |
| 斜杠命令 web 支持 | 首批挂账「M2」→ 顺延 M3（桌面 UI 已有按钮等价物，§2.2） |

### 8.2 既有挂账义务处置全表（每条显式处置，无静默丢弃）

| 挂账 | 处置 | 落点 |
|---|---|---|
| 52 will-navigate file: 窗口替换混淆面 | **销账**（§6.2 修复 + §6.1 token 双保险） | §6.2 |
| ㊵ test-results/ 未 gitignore | **销账**（desktop/.gitignore 增行） | §2.1 第 5 项 |
| ㉗ void 双落点 unhandled rejection | **销账**（client 层收口，A/B 同形机制一并修） | §2.1 第 5 项 |
| ⑤ thinking-hint 残留 | desktop 侧销账（渲染层修）；webapp 侧再挂 M3（复现台加 seq 断言收口） | §2.1 第 6 项 |
| WebConfirm 竞态小锁（webserver.py:106 自注「挂账 M2」） | **销账**（小锁包住检查+赋值） | §2.1 第 5 项 |
| 首批 §5.5 工具卡不入 history（dirty 重建丢 ToolCard） | 再挂 M3；本批缓解=时间线内存缓存，非 dirty 切回保卡片 | §5.2 |
| 文档性顺车：㊺-51 台账修正（含 ㊳ 状态错置、标题混用、指针失准等） | **销账**（随 M2 计划落档任务顺车） | §2.1 第 6/7 项 |
| 文档性顺车：webserver.py:315 斜杠文案「挂账 M2」→「M3」 | **销账**（一行注释改） | §2.1 第 6 项 |
| ㊺-52 挂账全集落档入库 | M2 计划含落档任务（现唯一载体 .tmp/v019_ledger.md 永不入库，清理后销账对象失义） | §2.1 第 7 项 |
| 其余 advisory（probeRuntime 超时、崩溃感知、单实例锁等） | 不在本批，维持挂账 | — |

## 9. 验收标准

1. `cd desktop && pnpm dev` 拉起：三栏布局呈现，左列表至少一个会话
2. 新建会话 → A、B 两会话交替发问 → 各自历史正确、互不串线（假 LLM 即可验）
3. 重启客户端：会话列表与历史完整恢复；运行中杀进程再进，无半写档（原子写）
4. A 运行中切到 B：B 可查看（历史只读），发消息 409 文案注明 A；列表 A 项 ● 徽章；
   A 触发审批时模态全局弹出并注明来源会话
5. 右面板：文件树可浏览 workspace（.git/node_modules 等不出现）；Agent 写文件后
   文件活动出现条目、点开见 diff 快照；点文本文件应用内预览（>256KB 截断标记、
   二进制只显名称）
6. 令牌认证：electron 形态请求全带 token；伪造无 token 请求 401；
   手动 `python main.py --web` 无 token 依旧可用（webapp 回归绿）
7. will-navigate：LLM 回答中的 file: 链接点击不再替换窗口（静默忽略），
   http(s) 链接仍外抛系统浏览器
8. 气泡：用户消息右、助手消息左，流式渲染不回归
9. 测试基线达标（§7 红线）；挂账 52 / ㊵ / ㉗ / ⑤(desktop) / WebConfirm 锁销账，
   首批 §5.5 再挂 M3 + 缓解落地，文档性顺车（㊺-51 修正、webserver.py:315 文案）
   与 ㊺-52 台账落档完成

## 10. 设计基准（WorkBuddy → tokens）

- **布局基准（已定）**：三栏 240px / 弹性 / 300px；<1100px 收右栏；气泡用户右助手左
- **tokens 提炼 = M2 首个任务**：从 WorkBuddy-UI/ 六张截图提炼配色 / 字体层级 /
  间距 / 圆角，落 `desktop/src/renderer/src/tokens.css`（CSS 变量）+ 基准记录文档；
  M2 其余 UI 任务与 M3 精装一律消费 tokens，不得散写魔法值
- **保真度口径**：截图是参照非像素复刻——结构对齐、风格借鉴；M3 打磨时按截图
  再对表一轮保真度

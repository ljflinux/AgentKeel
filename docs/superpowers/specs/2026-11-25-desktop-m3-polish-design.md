# AgentKeel Desktop M3 精装批设计

日期:2026-11-25
状态:设计获批(brainstorming 六节逐节过审),spec 评审**通过**(第 3 轮 Approved 全文、第 4 轮 Approved §2.4;两轮 wording 项与 advisories 均已落实,评审明示无需再评)
入口:M2 计划附录台账(`docs/superpowers/plans/2026-11-24-desktop-m2-ui-skeleton.md`)+ live 验收三项(①版本 ③排序 ⑦html 预览)+ 用户反馈「整体界面简陋」+ WorkBuddy-UI/ 六张截图对表

## 0. 背景与范围

用户裁定(2026-11-25 brainstorming 会话):

- **方案一「壳立起来」**:皮肤精装 + 新功能面全静态壳 + 三项 live 行为修正;后端 Python 仅 webserver.py 排序键一处;台账其余 40+ 条(刷新竞态族、测试补强族等)继续挂账。
- **覆盖面「全部补齐」**:三栏精装之外,截图 2(左下角菜单)与截图 5(技能/连接器页)一并建出。
- **「专家」概念退场**:截图 5 原含专家页,用户裁定改为「技能与连接器」(专家 tab 移除,由技能 tab 承接)。
- 导航形态 **A 案中栏替换**:新页面只替换中栏,左右栏保留。
- md 渲染 **A 案**:流式中实时渲染 markdown。
- 验证节奏:批末统一 live 验证(用户原话「最后一起验证」),中途不催复验。

保真度口径沿用 M2 T1 基准(`2026-11-24-desktop-design-baseline.md`):**结构对齐、风格借鉴,非像素复刻**;本批将 design-baseline 十条对表清单全部定档落地(§1,含第 4/5/6/10 条的 token 化收尾)。注意:本批**并非**「styles.css 零改动」——token 换血之外还有少量既有消费点改绑与字面量清理,清单见 §1.2/§1.3。

## 1. 皮肤 token 换血(design-baseline 十条定档)

### 1.1 tokens.css 换血表

| token | 现值 | 新值 | 依据 |
|---|---|---|---|
| `--bg-page` | #101418 | `#0d0e10` | WorkBuddy 近黑中性底(去蓝相) |
| `--bg-raised` | #1a2129 | `#15171a` | 第二层底 |
| `--bg-card` | #232b33 | `#1b1e22` | 卡片/气泡 |
| `--bg-code` | (无,散写 #0c1116) | `#0b0b0d` | 行内码/代码块底(比 page 深一档) |
| `--fg-primary` | #d7dde3 | `#e4e4e8` | 正文提亮 |
| `--fg-secondary` | #7a828a | `#8a8f98` | 次级文本 |
| `--accent` | #4da3ff | `#35c5d4` | teal,只做点缀(链接/激活/焦点/思考条) |
| `--border` | #2b3540 | `#2a2e33` | 分隔线统一 token,调暗调中性 |
| `--radius-bubble` | 12px | `12px` | 维持 |
| `--radius-card` | 8px | `12px` | WorkBuddy 大圆角 |
| `--radius-control` | (无,散写 10px) | `8px` | 控件圆角层(badge/chip/按钮/textarea/select) |
| `--font-size-md` | 14px | `13px` | 正文字号基准(body 改绑本 token,见 §1.2) |
| `--shadow-overlay` | (无) | `0 8px 24px rgba(0,0,0,.5)` | 悬浮层统一:不透明深灰底 + 大模糊软阴影 |
| `--overlay-mask` | (无,散写 rgba(0,0,0,.6)) | `rgba(0,0,0,.6)` | 模态遮罩 |
| `--btn-primary-bg` / `--btn-primary-fg` | (无,散写) | `#f2f3f5` / `#0b0b0d` | 主按钮近白底深字 |

- `--ok`/`--warn`/`--bad`、`--width-*`、间距栅格、字体栈(Segoe UI/system-ui)、`--font-size-lg/sm` 维持不变。
- 右栏 43% 屏宽**不跟**(M2 基准已裁);栏宽 token 维持。

### 1.2 styles.css 既有消费点改绑

| 位置 | 现状 | 改为 | 原因 |
|---|---|---|---|
| `.titlebar` border-bottom(:11)、`.composer` border-top(:64) | `var(--bg-raised)` | `var(--border)` | 两处真分隔线原本借用 raised 色做线色;raised 换血变深后与 page 仅差一档、分隔线视觉消失(评审 BLOCKING ②),必须改绑独立 border token |
| `body` font(:5) | `font:14px/1.6 …` | `font:var(--font-size-md)/1.6 …` | 字号基准 14→13 才真正生效(否则 --font-size-md 是死 token) |
| 主按钮基调(:87-93) | `background:var(--accent); color:#08131f` / danger `color:#fff` / ok `color:#08131f` | primary:`background:var(--btn-primary-bg); color:var(--btn-primary-fg)`;danger/ok 文字色同绑 `var(--btn-primary-fg)`/`var(--btn-primary-bg)` | 近白主按钮基调(基准第 8 条);色值来源见 §1.3。注:danger/ok 文字色复用主按钮 token 是「深字/近白字」语义复用而非色相绑定,styles.css 留一行注释防误读 |

### 1.3 styles.css 字面量清理(红线配套)

散写清单(共 7 处 hex + 1 处 rgba + 字号/圆角字面量),逐处落点:

| 字面量 | 位置 | 去向 |
|---|---|---|
| `#0c1116` ×3 | :31/:32/:58(bubble code/pre、modal pre) | `var(--bg-code)` |
| `#141a20` | :42(details.tool 底) | `var(--bg-raised)` |
| `#08131f` ×2 | :88(primary 文字)、:93(ok 文字) | `var(--btn-primary-fg)` |
| `#fff` | :92(danger 文字) | `var(--btn-primary-bg)`(近白,视觉等价) |
| `rgba(0,0,0,.6)` | :53(模态遮罩) | `var(--overlay-mask)` |
| `font-size:12px` 若干 | badge/chip/fa-item 等 | `var(--font-size-sm)`(值不变,token 化) |
| `font-size:13px` 若干 | tool summary/body、plan-steps | `var(--font-size-md)`(值不变,token 化) |
| `border-radius:10px` 若干 | badge/chip/add/textarea/select | `var(--radius-control)`(10→8) |
| `border-radius:4px`/`8px` 散点 | code 小圆角、tool 卡等 | `4px`/`8px` 维持(小于 control 层的微圆角不设 token,守卫不管 px 圆角) |

**红线**:styles.css 零 hex 字面量、零 `font-size: NNpx` 字面量(px 间距/尺寸/微圆角不在守卫范围)。配套静态守卫测试见 §6.1。

## 2. 形态层:欢迎态 hero + composer 弹层化 + 输入历史

### 2.1 欢迎态 hero(截图 1)

- 触发条件:`viewMode === 'chat'` 且活动会话 timeline 为空 → 中栏渲染 hero;否则渲染现三栏对话流。
- hero 构成:居中问候标题(如「你好,今天要做点什么?」)+ **居中大圆角输入框**(composer hero 变体),＋/模式/模型控件收入输入框底排;发送首条消息后 timeline 非空,自然切对话态。
- composer 为同一组件的 `variant: 'hero' | 'dock'` 两形态,行为(草稿/附件/发送)完全共享。
- 边界:hero 可见时 busy 置位(恢复/重连的异常窗口)→ hero 保持,hero composer 的 busy 禁发语义与 dock 一致,不强制切换布局。

### 2.2 composer 弹层化(截图 3)

- 共用组件 **`Popover`**(新建 `desktop/src/renderer/src/components/Popover.tsx`),接口:props `anchor`(定位参照)/`children`(内容)/`open`/`onClose`;内置行为:点击外部关闭、Esc 关闭、定位跟随 anchor。§2.2 composer 两弹层与 §3.1 左下角菜单同为 `Popover` 消费方。
- 「＋」按钮弹菜单:本批仅「添加文件…」一项,触发现有 `pickFiles` 流程;弹层骨架留后续扩展位。
- 模式/模型从常驻 `<select>` 改 Popover 弹层:选项 = 现有 `selectorLists`(零后端),「跟随全局」= 空串语义不变;busy 时禁改(现 disabled 语义平移)。
- 已选附件 chip 行为不变。
- **发送链路零改动**:202 乐观插入、lastStreamingIndex 锚点、override 徽章置位时序、草稿清空,全部维持。

### 2.3 输入历史翻看(用户 2026-11-25 新增需求)

- 历史源 = 当前会话 timeline 中 `role === 'user'` 定稿消息(零新增存储、零后端)。
- 交互:↑ 在草稿为空或光标位于首行时回溯上一条;↓ 向新方向走;越过最新一条回到实时草稿(回溯期间实时草稿暂存);对 recalled 文本编辑即脱离历史态。
- 多行草稿光标行为:仅当光标在首行(↑)/末行(↓)时才拦截按键,否则保持 textarea 原生移动。

### 2.4 对话流滚动渐隐(用户 2026-11-25 补充)

- WorkBuddy 主对话页形态:composer 固定于中栏底部、不随内容滚动——**现状已成立**(`.chat-col` flex 列 + `.feed` overflow-y:auto,M2 live ② 修复后 composer 恒可见),本批不新增结构。
- **底部渐隐遮罩**:`.feed` 增 `mask-image: linear-gradient(to bottom, black calc(100% - 48px), transparent 100%)`——内容滚近 composer 顶缘时逐渐变暗隐去(过渡带约 48px ≈ 两行气泡高),视觉上内容「沉入」输入框。注意渐变色起点用关键字 `black` 而非 `#000`(本文件 §1.3 hex 红线对 styles.css 全量生效,示例不得自相矛盾)。
- **渐隐带与正文关系**:`.feed` 底部 padding 同步提至 48px——滚到底时渐隐带覆盖的是 padding 空隙而非最新消息正文(否则 follow 态下正在阅读的最新消息恒被半透明);滚动中途路过底部的内容照常渐隐。
- mask 为纯视觉层:滚动跟随/「↓ 最新」浮标(M2 spec §5.6 的 ConversationView 滚动跟随逻辑)不受影响;hero 态 timeline 为空遮罩无可见效果,无需条件化;现代 Chromium 支持无前缀 `mask-image`,不加 -webkit 兜底。
- 自动化口径:jsdom 不做布局,仅断言 `.feed` 的 `mask-image` 声明存在(防误删);真实视觉归批末 live 清单。

## 3. 新功能面:左下角菜单 + 技能与连接器页

### 3.1 左下角菜单(截图 2)

- 会话列表栏底部固定入口「⚓ AgentKeel ▾」→ Popover 弹层:
  - **设置**:置灰占位(disabled,「后续批次」),挂账;
  - **技能与连接器**:进入 §3.3 页面;busy 时置灰;
  - **关于**:弹小卡,显示应用名 AgentKeel + 版本号。
- busy 时菜单入口本身可点,但「技能与连接器」项禁用(idle 才可进新页面)。

### 3.2 版本号注入(live ①)

- electron-vite renderer 配置 `define` 注入 `VITE_APP_VERSION` ← desktop/package.json version;关于卡消费。版本注入本身零 sidecar/主进程改动(本批主进程唯一净增面是 §4.2 preview handler;dev 头 frame-src 属编辑非净增,勿混淆)。
- 版本单一落点 = 关于卡;标题栏不加 badge(YAGNI,用户已认)。

### 3.3 技能与连接器页(截图 5,A 案)

- `uiStore` 增 `viewMode: 'chat' | 'skills'`(默认 chat);skills 态时中栏整区替换为该页面,左右栏保留。
- 页面结构:页头「← 返回对话」+ 标题「技能与连接器」;tab 两个:**技能 Skill** / **连接器**。
- 技能 tab:静态占位卡三张(网页阅读/文档解析/代码检索,硬编码组件内文案);连接器 tab:空态卡「暂无连接器,后续批次接入」。
- 退出:返回按钮 / Esc;`viewMode` 不落盘(重启回 chat);切会话、SSE、审批投影与 viewMode 零耦合。

## 4. 行为修正(live 验收三项)

### 4.1 会话列表稳定排序(live ③)

- webserver.py 会话列表排序键 `updated_at` → `(created_at, sid)` 元组(创建时间倒序;同秒创建以 sid 定序,完全确定性,位置创建后永不漂移);落点 :590-591 一处。
- `touch`/`updated_at` 字段与写盘点(activate、turn 收尾)**保留**(落盘 schema 不动,为将来「最近使用」筛选留数据)。
- 前端零改动。新增回归测试:跑完一轮 turn 后列表顺序不变(见 §6.1)。

### 4.2 html 沙箱渲染预览(live ⑦)

**机制:主进程自定义协议**(评审 BLOCKING ①:srcdoc 文档继承父页 CSP——prod `script-src 'self'` 会静默禁掉预览页内联脚本,dev 因宽松 dev-CSP 却正常,是 dev-works/prod-broken 陷阱;srcdoc 方案作废)。

- **父页 CSP 放行**(评审 round-2 BLOCKING:iframe 能否加载由**父文档** `frame-src`(回退 child-src → default-src)决定,子文档自身 CSP 管不着;prod meta 与 dev 头均为 `default-src 'self'`,'self' 永不匹配异 scheme → 不改则预览 iframe 双向拒载、白屏)。两处编辑:
  1. `desktop/src/renderer/index.html` prod meta CSP 增 `frame-src akeel-preview:;`;
  2. `installDevCsp`(`desktop/src/main/index.ts:93`)dev 响应头字符串同步增同指令。
- **渲染端**:RightPanel 预览态 union 增 `'html'`;openFile 判定扩展名 `.html`/`.htm`(**大小写不敏感**)→ `<iframe sandbox="allow-scripts" src="akeel-preview://p/<url-encoded-path>">`。token 不进 iframe URL;预览链路鉴权在主进程完成(renderer 既有 `auth:token:get` IPC 取 token 面**不变**)。
- **主进程**(净增一个 `protocol.handle('akeel-preview', …)`):
  1. 校验路径(沿用 url-gate 防穿越精神,仅允许当前 workspace 内文件);
  2. 以主进程持有的 sidecar token 经 `net.fetch` 调 `/api/workspace/file`(Bearer 注入),端点返回 `FilePreviewResponse` JSON `{path, content, truncated}`——handler 取 `content` 字段;
  3. 成功 → 响应 `Content-Type: text/html` + **显式 CSP**:`default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:`——预览页可跑内联脚本,但外联网络全禁(不能回连、不能外传);失败/非 html → 404 文本。
  4. `truncated` 语义:html 态沿用现文本预览的截断行为——iframe 内是截断后内容,截断提示沿用现有 `.warn-badge` 渲染在预览头部(iframe 外)。
- **沙箱语义不变**:iframe 无 `allow-same-origin` → opaque origin,无同源存储/cookie、无 Electron/Node 访问面;协议响应自身的 CSP 取代继承,dev/prod 行为一致(协议 handler 在主进程,两态同路径)。
- 局限(明示):opaque origin + `default-src 'none'` → 引用同目录 css/img 的相对路径资源不加载,**单文件 html 保真**。
- 非 html 文件维持现文本预览;返回按钮、reqSeq staleness 守卫沿用;聊天内链接外抛系统浏览器的既有安全门(setWindowOpenHandler/will-navigate/url-gate)**一律不动**。

## 5. 对话流呈现:思考条 + quiet 卡 + md 实时渲染

### 5.1 思考过程条(用户 2026-11-25 需求:默认 quiet、单行、灯光流动)

- busy 且存在流式槽时,timeline 该流式槽位渲染单行 `.activity-strip`:
  - 内容优先级:**最新 tool_use 调用摘要**(工具名 + 参数截断)→ **plan 当前 ▶ 步骤** → 兜底「思考中…」;
  - 单行 ellipsis 截断、不滚动(高度恒定,不参与 timeline 高度抖动);
  - 动画:文字 teal 渐变从左到右明暗扫过(CSS `background-clip: text` + keyframes,~1.5s 循环);`prefers-reduced-motion` 时降级为静态色。
- **槽位归属**:气泡与 strip 同属流式槽;流式文本为空时气泡不渲染,strip 即该 timeline 槽位的唯一渲染物(视觉仍居回答区位置)。
- 移除「（思考中…)」气泡内 hint 连带清理:`StreamingMsgItem.hasHint` 字段与 applyEvent 对应赋值分支、`.thinking-hint`/`@keyframes thinkpulse` 样式——发送链路不受影响,但 applyEvent 有一次小改,计划须预算。

### 5.2 过程卡片 quiet 化

- PlanCard 改 `<details>` 默认收起(现状平铺全展开);ToolCard 维持默认收起。展开仍可见全部步骤/参数/结果,教学价值保留。

### 5.3 md 实时渲染(用户裁定 A 案)

- 流式槽由 `<span class="pre">{text}</span>` 原文直出改为 **ReactMarkdown 实时渲染**(与定稿 DoneMessage 同 `.bubble.md` 管线):全程所见即所得,消除 message_done 瞬间的渲染态跳变。
- 部分语法(未闭合 ``` 等)按可解析前缀渲染,react-markdown 天然健壮;每 delta 重解析在本项目规模可接受。
- 用户气泡维持纯文本。
- 遗留 CSS 清理:`.bubble .pre` 规则随直出移除而废弃,删除。

## 6. 测试与验收

### 6.1 自动化增量

| 改动 | 测试 | 估量 |
|---|---|---|
| styles.css token 化 | 静态守卫:读 styles.css 断言零 hex 字面量 + 零 `font-size: NNpx` 字面量(M-2 复发防护) | +1 |
| 主进程 preview 协议 | 主进程 vitest:200 时响应 text/html + 显式 CSP 头;非 html 路径拒;路径穿越拒。注意:现无主进程用例且唯一 vitest config 为 jsdom 全局——计划须预算 electron 桩(protocol.handle/net.fetch stub)或 per-file node environment override | +3~4 |
| hero / 弹层 / ↑↓ 历史 | vitest:Popover 开合与外部点击/Esc 关闭、busy 禁改、历史回溯/越界回草稿/编辑脱离、hero 条件渲染与切换 | +12~18 |
| 菜单 / 关于卡 / skills 页 | 菜单开合、版本注入值、viewMode 切换与 Esc 返回、busy 置灰 | +8~12 |
| 思考条 / quiet / md | strip 内容优先级三档、PlanCard 收起、流式槽走 md 渲染(断言不再直出源码)、hasHint 清理后 applyEvent 不回归 | +4~6 |
| html 预览路由 | `.html`/`.HTML` 路由到 html 态、iframe `sandbox`/`src` 协议断言、非 html 不回归 | +3~4 |
| 稳定排序 | pytest:排序键改造 + 「turn 收尾后顺序不变」回归 | +2~3 |
| 滚动渐隐 | 断言 `.feed` 的 `mask-image` 声明存在(§2.4 自动化口径:仅防误删) | +1 |
| e2e | 既有 2 条保绿 + 「欢迎态出现→发送后消失」 | +1 |

### 6.2 验收红线

- pytest ≥ 428 + 新增全绿;vitest ≥ 121 + 新增全绿(含主进程用例);e2e 3 条;typecheck 零错。
- **webapp 与 CLI 零改动**;Python 侧仅 webserver.py 排序一处;Electron 侧 = 主进程**净增** preview 协议 handler + dev CSP 头增 `frame-src`(安全相邻代码的编辑)+ renderer index.html prod meta CSP 增 `frame-src`;既有安全门(setWindowOpenHandler/will-navigate/url-gate)零改动。

### 6.3 批末统一 live 验证清单(用户执行)

1. 关于卡版本号正确;2. 欢迎态出现/发送后切对话态;3. 皮肤观感(teal/近黑/圆角/主按钮近白/分隔线可见);4. composer 弹层与 ↑↓ 历史;5. 稳定排序(切会话 + 跑 turn 顺序不漂);6. **打包版** html 文件右栏 iframe 渲染(脚本可跑;重点验 dev-works/prod-broken 已消除);7. 技能与连接器页进出与 busy 置灰;8. 长对话滚动时内容在 composer 边缘渐隐;9. 既有回归(A/B 不串线/审批/后台审批/草稿/持久化/流式顺序/composer 可见)。

## 7. 决策记录

| 决策 | 依据 |
|---|---|
| 方案一「壳立起来」 | 用户 2026-11-25 选型;台账其余继续挂账 |
| 全部补齐新面 | 用户裁定「选择 3 全部补齐」 |
| 专家退场 → 技能与连接器 | 用户:「把专家换成技能Skill,其它OK」 |
| 导航 A 案中栏替换 | 用户:「A」 |
| md 实时渲染 A 案 | 用户:「A」 |
| html 预览走主进程自定义协议 + 显式 CSP | 评审 BLOCKING ①:srcdoc 继承父 CSP 的 dev/prod 陷阱 |
| 父页 CSP 增 `frame-src akeel-preview:`(prod meta + dev 头) | 评审 round-2 BLOCKING:'self' 不匹配异 scheme,父文档不放行则 iframe 拒载 |
| 分隔线改绑 --border | 评审 BLOCKING ②:bg-raised 换血致分隔线消失 |
| 排序 (created_at, sid) / 版本单落点关于卡 | 确定性 tie-breaker + 用户认 YAGNI |
| ↑↓ 历史、思考条单行 shimmer | 用户 2026-11-25 新增需求原文 |
| 对话流底部渐隐 mask(mask-image 纯视觉层) | 用户 2026-11-25 补充:内容滚到对话框边缘变暗隐去 |
| 批末统一 live 验证 | 用户:「最后一起验证」 |

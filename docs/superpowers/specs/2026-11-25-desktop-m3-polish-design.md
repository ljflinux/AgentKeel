# AgentKeel Desktop M3 精装批设计

日期:2026-11-25
状态:设计获批(brainstorming 六节逐节过审),待 spec 评审
入口:M2 计划附录台账(`docs/superpowers/plans/2026-11-24-desktop-m2-ui-skeleton.md`)+ live 验收三项(①版本 ③排序 ⑦html 预览)+ 用户反馈「整体界面简陋」+ WorkBuddy-UI/ 六张截图对表

## 0. 背景与范围

用户裁定(2026-11-25 brainstorming 会话):

- **方案一「壳立起来」**:皮肤精装 + 新功能面全静态壳 + 三项 live 行为修正;后端几乎零改动(仅 webserver.py 排序键一处);台账其余 40+ 条(刷新竞态族、测试补强族等)继续挂账。
- **覆盖面「全部补齐」**:三栏精装之外,截图 2(左下角菜单)与截图 5(技能/连接器页)一并建出。
- **「专家」概念退场**:截图 5 原含专家页,用户裁定改为「技能与连接器」(专家 tab 移除,由技能 tab 承接)。
- 导航形态 **A 案中栏替换**:新页面只替换中栏,左右栏保留。
- md 渲染 **A 案**:流式中实时渲染 markdown。
- 验证节奏:批末统一 live 验证(用户原话「最后一起验证」),中途不催复验。

保真度口径沿用 M2 T1 基准(`2026-11-24-desktop-design-baseline.md`):**结构对齐、风格借鉴,非像素复刻**;但本批将 design-baseline 十条对表清单全部定档落地(见 §1)。

## 1. 皮肤 token 换血(design-baseline 十条定档)

**tokens.css 全量换血**(消费方 styles.css 零改动即生效):

| token | 现值 | 新值 | 依据 |
|---|---|---|---|
| `--bg-page` | #101418 | `#0d0e10` | WorkBuddy 近黑中性底(去蓝相) |
| `--bg-raised` | #1a2129 | `#15171a` | 第二层底 |
| `--bg-card` | #232b33 | `#1b1e22` | 卡片/气泡 |
| `--fg-primary` | #d7dde3 | `#e4e4e8` | 正文提亮 |
| `--fg-secondary` | #7a828a | `#8a8f98` | 次级文本 |
| `--accent` | #4da3ff | `#35c5d4` | teal,只做点缀(链接/激活/焦点/思考条) |
| `--border` | 现 #2a3441 类 | `#2a2e33` | 分隔线独立 token,调暗调中性 |
| `--radius-bubble` | 8px | `12px` | WorkBuddy 大圆角 |
| `--radius-card` | 12px | `12px` | 维持 |
| `--font-size-md` | 14px | `13px` | 正文字号基准 |
| `--shadow-overlay` | (无) | `0 8px 24px rgba(0,0,0,.5)` | 悬浮层统一:不透明深灰底 + 大模糊软阴影 |
| `--btn-primary-bg` / `--btn-primary-fg` | (无,散写) | `#f2f3f5` / `#0b0b0d` | 主按钮近白底深字 |

- `--ok`/`--warn`/`--bad`、`--width-*`、间距栅格、字体栈(Segoe UI/system-ui)维持不变。
- **styles.css 全量消费 token**:清掉全部散写 hex(现状 6 处:#0c1116×3、#141a20、#08131f、#fff;主按钮基调改后 #08131f/#fff 两处自然消失,#0c1116 代码底改 `var(--bg-page)` 深一档的新 token 或 #0b0b0d token 化)。**红线:styles.css 零 hex 字面量**,配套静态守卫测试(见 §6)。
- 右栏 43% 屏宽**不跟**(M2 基准已裁);栏宽 token 维持。

## 2. 形态层:欢迎态 hero + composer 弹层化 + 输入历史

### 2.1 欢迎态 hero(截图 1)

- 触发条件:`viewMode === 'chat'` 且活动会话 timeline 为空且 `!busy` → 中栏渲染 hero;其余状态渲染现三栏对话流。
- hero 构成:居中问候标题(如「你好,今天要做点什么?」)+ **居中大圆角输入框**(composer hero 变体),＋/模式/模型控件收入输入框底排;发送首条消息后永久切对话态(该会话 timeline 非空)。
- composer 为同一组件的 `variant: 'hero' | 'dock'` 两形态,行为(草稿/附件/发送)完全共享。

### 2.2 composer 弹层化(截图 3)

- 「＋」按钮弹菜单:本批仅「添加文件…」一项,触发现有 `pickFiles` 流程;弹层骨架留后续扩展位。
- 模式/模型从常驻 `<select>` 改弹层:选项 = 现有 `selectorLists`(零后端),「跟随全局」= 空串语义不变;点击外部/Esc 关闭;busy 时禁改(现 disabled 语义平移)。
- 已选附件 chip 行为不变。
- **发送链路零改动**:202 乐观插入、lastStreamingIndex 锚点、override 徽章置位时序、草稿清空,全部维持。

### 2.3 输入历史翻看(用户 2026-11-25 新增需求)

- 历史源 = 当前会话 timeline 中 `role === 'user'` 定稿消息(零新增存储、零后端)。
- 交互:↑ 在草稿为空或光标位于首行时回溯上一条;↓ 向新方向走;越过最新一条回到实时草稿(回溯期间实时草稿暂存);对 recalled 文本编辑即脱离历史态。
- 多行草稿光标行为:仅当光标在首行(↑)/末行(↓)时才拦截按键,否则保持 textarea 原生移动。

## 3. 新功能面:左下角菜单 + 技能与连接器页

### 3.1 左下角菜单(截图 2)

- 会话列表栏底部固定入口「⚓ AgentKeel ▾」→ 弹层(复用 §2.2 弹层骨架):
  - **设置**:置灰占位(disabled,「后续批次」),挂账;
  - **技能与连接器**:进入 §3.2 页面;busy 时置灰;
  - **关于**:弹小卡,显示应用名 AgentKeel + 版本号。
- busy 时菜单入口本身可点,但「技能与连接器」项禁用(idle 才可进新页面)。

### 3.2 版本号注入(live ①)

- electron-vite renderer 配置 `define` 注入 `VITE_APP_VERSION` ← desktop/package.json version;关于卡消费。零 sidecar/主进程改动。
- 版本单一落点 = 关于卡;标题栏不加 badge(YAGNI,用户已认)。

### 3.3 技能与连接器页(截图 5,A 案)

- `uiStore` 增 `viewMode: 'chat' | 'skills'`(默认 chat);skills 态时中栏整区替换为该页面,左右栏保留。
- 页面结构:页头「← 返回对话」+ 标题「技能与连接器」;tab 两个:**技能 Skill** / **连接器**。
- 技能 tab:静态占位卡三张(网页阅读/文档解析/代码检索,硬编码组件内文案);连接器 tab:空态卡「暂无连接器,后续批次接入」。
- 退出:返回按钮 / Esc;`viewMode` 不落盘(重启回 chat);切会话、SSE、审批投影与 viewMode 零耦合。

## 4. 行为修正(live 验收三项)

### 4.1 会话列表稳定排序(live ③)

- webserver.py 会话列表排序键 `updated_at` → `created_at`(创建时间倒序,位置创建后永不漂移);落点 :590-591 一处。
- `touch`/`updated_at` 字段与写盘点(activate、turn 收尾)**保留**(落盘 schema 不动,为将来「最近使用」筛选留数据)。
- 前端零改动。新增回归测试:跑完一轮 turn 后列表顺序不变(见 §6)。

### 4.2 html 沙箱渲染预览(live ⑦)

- RightPanel 预览三态 union 增 `'html'` 态:openFile 判定 `.html`/`.htm` 扩展名 → `<iframe sandbox="allow-scripts" srcdoc={content}>`。
- 安全口径:sandbox unique origin——页面脚本可运行,但无 Electron/Node 访问面、无同源存储/cookie;不加载工作区相对路径资源(css/img 骨架可见)→ **单文件 html 保真**,此局限明示于 spec 与 UI。
- 非 html 文件维持现文本预览;返回按钮、reqSeq staleness 守卫沿用;聊天内链接外抛系统浏览器的既有安全设计(setWindowOpenHandler/will-navigate 门)**不变**。

## 5. 对话流呈现:思考条 + quiet 卡 + md 实时渲染

### 5.1 思考过程条(用户 2026-11-25 需求:默认 quiet、单行、灯光流动)

- busy 且存在流式槽时,流式气泡下方渲染单行 `.activity-strip`:
  - 内容优先级:**最新 tool_use 调用摘要**(工具名 + 参数截断)→ **plan 当前 ▶ 步骤** → 兜底「思考中…」;
  - 单行 ellipsis 截断、不滚动(高度恒定,不参与 timeline 高度抖动);
  - 动画:文字 teal 渐变从左到右明暗扫过(CSS `background-clip: text` + keyframes,~1.5s 循环);`prefers-reduced-motion` 时降级为静态色。
- 流式气泡内「（思考中…)」hint **移除**(空文本时气泡可暂不渲染,思考指示由 strip 独立承担,避免双思考元素)。

### 5.2 过程卡片 quiet 化

- PlanCard 改 `<details>` 默认收起(现状平铺全展开);ToolCard 维持默认收起。展开仍可见全部步骤/参数/结果,教学价值保留。

### 5.3 md 实时渲染(用户裁定 A 案)

- 流式槽由 `<span class="pre">{text}>` 原文直出改为 **ReactMarkdown 实时渲染**(与定稿 DoneMessage 同 `.bubble.md` 管线):全程所见即所得,消除 message_done 瞬间的渲染态跳变。
- 部分语法(未闭合 ``` 等)按可解析前缀渲染,react-markdown 天然健壮;每 delta 重解析在本项目规模可接受。
- 用户气泡维持纯文本。

## 6. 测试与验收

### 6.1 自动化增量

| 改动 | 测试 | 估量 |
|---|---|---|
| styles.css token 化 | 静态守卫:读 styles.css 断言零 `#hex` 字面量(M-2 复发防护) | +1 |
| hero / 弹层 / ↑↓ 历史 | vitest:弹层开合与外部点击关闭、busy 禁改、历史回溯/越界回草稿/编辑脱离、hero 条件渲染与切换 | +12~18 |
| 菜单 / 关于卡 / skills 页 | 菜单开合、版本注入值、viewMode 切换与 Esc 返回、busy 置灰 | +8~12 |
| 思考条 / quiet / md | strip 内容优先级、PlanCard 收起、流式槽走 md 渲染(断言不再直出源码) | +4~6 |
| html 沙箱预览 | `.html` 路由到 html 态、iframe `sandbox`/`srcdoc` 属性断言、非 html 不回归 | +3~4 |
| 稳定排序 | pytest:排序键改造 + 「turn 收尾后顺序不变」回归 | +2~3 |
| e2e | 既有 2 条保绿 + 「欢迎态出现→发送后消失」 | +1 |

### 6.2 验收红线

- pytest ≥ 428 + 新增全绿;vitest ≥ 121 + 新增全绿;e2e 3 条;typecheck 零错。
- **webapp 与 CLI 零改动**(Python 侧仅 webserver.py 排序一处;版本注入走 renderer define)。

### 6.3 批末统一 live 验证清单(用户执行)

1. 关于卡版本号正确;2. 欢迎态出现/发送后切对话态;3. 皮肤观感(teal/近黑/圆角/主按钮近白);4. composer 弹层与 ↑↓ 历史;5. 稳定排序(切会话 + 跑 turn 顺序不漂);6. html 文件右栏 iframe 渲染;7. 技能与连接器页进出与 busy 置灰;8. 既有回归(A/B 不串线/审批/后台审批/草稿/持久化/流式顺序/composer 可见)。

## 7. 决策记录

| 决策 | 依据 |
|---|---|
| 方案一「壳立起来」 | 用户 2026-11-25 选型;台账其余继续挂账 |
| 全部补齐新面 | 用户裁定「选择 3 全部补齐」 |
| 专家退场 → 技能与连接器 | 用户:「把专家换成技能Skill,其它OK」 |
| 导航 A 案中栏替换 | 用户:「A」 |
| md 实时渲染 A 案 | 用户:「A」 |
| 排序 created_at / 版本单落点关于卡 | 常规默认 + 用户认 YAGNI |
| ↑↓ 历史、思考条单行 shimmer | 用户 2026-11-25 新增需求原文 |
| 批末统一 live 验证 | 用户:「最后一起验证」 |

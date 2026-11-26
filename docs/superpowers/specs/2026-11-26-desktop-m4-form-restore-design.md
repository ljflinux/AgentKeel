# AgentKeel Desktop M4 产品级形态还原 设计

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 以 WorkBuddy 实测设计规格为基准，把 desktop 的形态层从「线框图」改造为「材质分层」——中性灰五档换血、去线化、composer 悬浮卡片、图标系统换血、窗口 chrome 集成，达到产品级观感。

**Architecture:** 纯 renderer + main 前端批：tokens.css 重写 + styles.css 按域拆分（base/layout/components）+ 组件消费点改绑 + lucide-react 引入 + BrowserWindow 窗口 chrome 配置。无业务逻辑改动、无 IPC 新增、无后端改动。

**Tech Stack:** Electron 45.4.1（titleBarOverlay/WCO）、React 19.3.1、lucide-react（新增）、electron-vite 6、vitest 5 + playwright。

---

## §0 决策记录

| # | 决策 | 状态 |
|---|---|---|
| D1 | 12 条素材一批做完（M3 先例 15 任务/6 chunks），一次 SDD 流水线 | 用户拍板 2026-11-26 |
| D2 | 图标系统：lucide-react 库（树摇、线性风格与 WB 规格吻合），不自绘 sprite | 用户拍板 |
| D3 | 窗口 chrome：`titleBarStyle: 'hidden' + titleBarOverlay`（OS 绘制窗口控制，保留 Win11 snap/Aero），不采用 frame:false 全自绘 | 用户拍板 |
| D4 | 动效带基础档：150~200ms transition token + hover 材质阶梯反馈；精细动效（时长/缓动校准）留待录屏素材批 | 用户拍板 |
| D5 | CSS 按域拆分：tokens.css（已有）+ base.css + layout.css + components.css，main.tsx 按序导入；components 若再膨胀二次拆，M4 不碎拆 | 用户拍板 |
| D6 | **推翻 M2 spec §3.3「系统边框，不自绘窗口控制」决策**（TitleBar.tsx:6-7 注释在案）。理由：①frameless 集成 chrome 是 Electron 产品级标准做法；②WCO 路线窗口控制由 OS 绘制与处理，**零新增 IPC 面**（比 WB 全自绘更小的安全面）；③Electron 安全门四件（url-gate.ts/setWindowOpenHandler/will-navigate/preload）零触碰。本节为显式 supersede 记录。 | 本 spec 提出，用户批设计时确认 |
| D7 | 素材基准：`WorkBuddy-UI/pre-diagnosis.md`（双侧实测）。WB 值在 1535x918 窗口测得；我们默认窗 1200x800，栏宽按比例收敛（见 §1.6），其余规格直采 WB 值 | 本 spec |

素材链（诊断已完成，本批不重测）：WB 6 张截图像素实测（`scratch/measure_wb2.py`/`crop_wb.py`）+ 我们 app Playwright 抓图对测（`scratch/capture_ours.mjs`/`compare_sides.py`，拼图 `scratch/compare_out/`）。

---

## §1 设计 token 体系换血（tokens.css 重写）

### 1.1 表面五档（中性灰，去蓝调；R=G=B）

| token | 旧值 | 新值 | 语义 |
|---|---|---|---|
| `--bg-page` | `#0d0e10` | `#141414` | 主内容区（chat 主区 + skills 页面） |
| `--bg-chrome` | （无） | `#1e1e1e` | **新增**。chrome 面：侧栏/右栏/顶条/卡片面 |
| `--bg-raised` | `#15171a` | `#242424` | 浮起面：弹层/用户气泡/附件 chip/hover 面 |
| `--bg-active` | （无） | `#2c2c2c` | **新增**。激活面：选中条/弹层选中行 |
| `--bg-strong` | （无） | `#383838` | **新增**，预留位（本批不强求消费点）；token 守卫只断言定义存在，**不断言消费点** |
| `--bg-code` | `#0b0b0d` | `#1a1a1a` | 代码块底（配 1px `--border` 描边，全场唯一线之一） |
| `--bg-card` | `#1b1e22` | **退役** | 消费点逐个改绑（§1.3 映射表），不保留别名 |

### 1.2 其余 token

| token | 新值 | 备注 |
|---|---|---|
| `--border` | `#2a2a2a` | 中性化（原 #2a2e33 带蓝）；仅 §2.4 白名单处可用 |
| `--fg-primary` | `#e4e4e4` | 原纯白调低（WB 主文字非纯白） |
| `--fg-secondary` | `#8a8a8a` | |
| `--fg-tertiary` | `#707070` | **新增**。时间戳/分组标题/占位文案 |
| `--accent` | `#35c5d4` 不变 | 与 WB 青绿点缀同族 |
| `--ok/--bad/--warn` | 不变 | |
| `--btn-primary-bg/-fg` | `#f2f2f2` / `#141414` | 白底黑字主按钮（WB 分享钮规格） |
| `--shadow-overlay` | `0 8px 24px rgba(0,0,0,0.4)` | 加深加柔（WB 弹层实测） |
| `--scrollbar-thumb` | `#343434` | **新增**。滚动条胶囊色（§2.5 消费；hex 禁令要求颜色走 token，见 §1.5） |
| `--radius-chip` | `4px` | **新增**。行内代码胶囊 |
| `--radius-control` | `10px` | 原 8 |
| `--radius-card` | `14px` | 原 12（bubble/card 同值合并为本档） |
| `--radius-hero` | `24px` | **新增**。composer 形态签名档 |
| `--radius-bubble` | **退役** | 气泡统一用 `--radius-card` |
| `--font-size-xs/sm/md/lg` | `12/13/14/17`px | md 即 base，body font 14/1.65（原 13/1.6） |
| `--font-size-xl` | `21px` | **新增**。页面级标题档（hero h1、技能页标题） |
| `--space-7` | `48px` | **新增**，大间隔档；space-1~6 不变 |
| `--dur-fast/--dur-base` | `150ms/200ms` | **新增**动效档（D4） |
| `--ease-standard` | `cubic-bezier(0.2, 0, 0, 1)` | **新增** |
| `--width-session-list` | `260px` | 原 240（WB 280@1535 窗按比例收敛，D7） |
| `--width-right-panel` | `320px` | 原 300（WB 360@1535 窗同上）；1100px 隐藏断点不动 |

### 1.3 `--bg-card` 退役改绑映射表（强制逐点决策，禁止留别名）

| 消费点（现 styles.css） | 新绑定 | 理由 |
|---|---|---|
| `.bubble`（AI 气泡底） | `transparent`，r-card | WB：AI 回复无气泡底、与页面融合（§3.3）；`--radius-bubble` 退役后统一 r-card |
| `.msg.user .bubble` | `--bg-raised` | 用户消息亮一档 |
| `.badge` / `.chip` | `--bg-raised`，去 border | |
| `.modal .card` | `--bg-raised` + `--shadow-overlay` | 模态=浮层族 |
| `.composer textarea` | `transparent` | textarea 落在 composer 卡内（§3.1） |
| `.composer .ctl` | `transparent`，hover `--bg-raised` | WB 模型选择=文字+chevron 无 chip 底 |
| `.skill-card` | `--bg-chrome`，r-card | 卡片=chrome 档（WB 实测 #1E1E1E） |
| `.skills-tabs .tab` | `transparent`，active `--bg-raised` | 胶囊选中态 |
| `.preview pre` | `--bg-code` | 预览源码块=代码族；其描边并入 §2.4 白名单第 1 类（styles.css:285-293） |
| `.html-frame` | `--bg-page`，去描边 | iframe 容器兜底底色（iframe 内容自带底色；styles.css:381-384） |

映射表经 grep 核实为全量消费点（原 9 行去 select + 补 `.preview pre`/`.html-frame` = 10 行）；关联落点交叉引用：`.composer.hero-composer`→§3.1、`.popover`→§4.3、`.app-menu-btn`→§4.2。实现轮若发现表外消费点，**先补表再改码**。

### 1.4 动效基础档（D4）

- 交互件统一过渡：hover/active/focus 背景与颜色变化 `transition: background-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard)`。
- 弹层出现/消失：`opacity + 2px 位移`，`var(--dur-fast)`。不做缩放/弹簧。
- 不引入 keyframes 动画（思考条 shimmer 已有，不动）。

### 1.5 静态守卫测试迁移

M3 建立的 token 静态守卫测试：值断言全部更新为 §1.1/§1.2 新档值；文件路径断言更新为拆分后的新 css 文件集（§2.1）。新增守卫见 §2.5/§5.3。

**两条显式 supersede（与 §0 D6 同性质，属规则迁移而非删守卫绕过）：**

- 现 `styles-guard.test.ts:30-33` 断言 `.titlebar` border-bottom 与 `.composer` border-top **必须存在**（「分隔线消费 --border，防复发」）——本批去线化（§2.3/§3.1）**废止这两条断言**，分隔线守卫由 §2.4 border 白名单守卫整体替代。
- hex 禁令守卫（`styles-guard.test.ts:16-23`：css 中 tokens.css 外零 hex）**随迁移保留**——因此 §2.5 滚动条颜色走新增 token `--scrollbar-thumb`，不落字面量。

---

## §2 去线化与材质分层（layout.css 新建 + base.css 新建）

### 2.1 文件拆分（D5）

```
src/renderer/src/
├─ tokens.css       ← §1 全部 token（重写）
├─ base.css         ← reset、body 字色底色、滚动条、focus-visible、::selection
├─ layout.css       ← .app 行结构、.shell3 三栏、.session-list、.right-panel、WindowChrome 顶条、媒体查询
├─ components.css   ← 气泡/composer/卡片/弹层/菜单/badge/chip/modal/技能页/hero/tool/plan-card
└─ main.tsx         ← import 顺序：tokens → base → layout → components
```

### 2.2 三栏去线、落色

- `.chat-col`：删除 `border-left`/`border-right`；`background: var(--bg-page)`。
- `.session-list`：`background: var(--bg-chrome)`。
- `.right-panel`：`background: var(--bg-chrome)`。
- **标记拆分**：现 ChatApp.tsx:245 为单复合 div `<div className="app shell3">`——两套 grid 不能共存一元素，拆两层：外层 `<div className="app">` 两行 grid（`grid-template-rows: 40px minmax(0, 1fr)`），第 1 行 WindowChrome 顶条（§6.3）、第 2 行 `<div className="shell3">`（原三栏 grid 原样保留）。**`.shell3` 的 `height: 100vh`（styles.css:159）随之删除**——外层 `minmax(0, 1fr)` 行 + stretch 接管高度（不改则溢出轨道 40px → 文档滚动、composer 被裁，即 styles.css shell3 注释记载的 M2 live 缺陷类）。
- **挂载点与 SidecarGate**：WindowChrome 由 **App.tsx 在 gate 外层**挂载（App.tsx 现为 gate→ChatApp 包裹，`.gate` 高 100vh——若挂 ChatApp 内则 sidecar 引导期无顶条无拖拽区；挂 App.tsx gate 外则引导期也保有顶条）。`.gate` 高度相应改 `calc(100vh - 40px)`。

### 2.3 标题与分隔的去线化

- `.ra-section h4`：删 `border-bottom`；改 `font-size: var(--font-size-sm); color: var(--fg-tertiary); font-weight: 600`，上间距 `var(--space-4)`。
- `.session-list .new-session`：删虚线框（`border: 1px dashed` 退役）；改通栏 ghost 按钮：transparent、r-control、hover `--bg-active`、内容 = Plus 图标 + 「新会话」。
- `.titlebar`（中栏会话 header）：删 `border-bottom`；brand 移出（§6.4）；bg 透明（落 page 色）。

### 2.4 禁线白名单（红线级规则）

全 renderer CSS 中 `border*` 声明只允许：

1. 代码块：`.modal pre`、markdown `.md pre`/`.md code`、`.preview pre` —— `1px solid var(--border)`；
2. 弹层语义分隔 `.sep` —— `1px solid var(--border)`（工具类，本批可不消费但类要存在）。

其余一律删（chips/tabs/skill-card/plan-card/tool/add/textarea/select 等现有描边全部清除）。**静态守卫测试**：解析四个 css 文件，断言描边类声明行全部命中白名单选择器集。守卫谓词明确：`border-radius` 与 `border: none/0` 复位声明**不算描边**，不参与匹配（naive `/border/` 行匹配会把全站圆角误判为违例）。

### 2.5 滚动条（base.css）

```css
::-webkit-scrollbar { width: 4px; height: 4px; }
::-webkit-scrollbar-thumb { background: var(--scrollbar-thumb); border-radius: 9999px; }
::-webkit-scrollbar-track { background: transparent; }
```

全局生效（含右栏/时间线/弹层）。静态守卫断言此规则存在。

---

## §3 Composer 重构（形态签名）

### 3.1 容器形态

- 圆角 `--radius-hero`（24）、**无描边**、`background: var(--bg-chrome)`（比 page 微亮一档）、无阴影。
- chat dock 态：宽度 `min(760px, calc(100% - var(--space-7)))` 水平居中，底部外距 `var(--space-4)`；删现 `border-top` 与 `padding: 10px 20%` 条带形态。
- hero 态（`.composer.hero-composer`）：同卡片形态，垂直居中于 hero 区（现逻辑保留，只换皮）。
- 内部：`padding: var(--space-4) var(--space-4) var(--space-3)`；上行 textarea 与下行工具栏 gap `var(--space-2)`。

### 3.2 两行结构

- **上行** textarea：transparent、无边框、`font-size: var(--font-size-md)`、placeholder `var(--fg-tertiary)`。占位文案改功能引导句式：`描述你的任务，/ 可调用技能，Shift+Enter 换行`。
- **下行工具栏**（flex、gap `var(--space-2)`、`align-items: center`）：
  - ＋ 附件钮（lucide `Plus`，ghost 图标钮：transparent、hover `--bg-raised`、r-control）；
  - 「模式：…」选择钮：ghost 文字钮 + `ChevronDown`（14）；
  - 「模型：…」选择钮：同上；
  - flex 尾部推右：**发送钮** = 36px 圆形，`background: var(--btn-primary-bg)`、图标 `ArrowUp` 18 深字、disabled 半透明、aria-label「发送」。busy 态停止钮：36px 圆形、`--bad` 底、lucide `Square` 18、aria-label「停止」。
- `.att-row`（附件 chips）：chip 套 `--bg-raised` 无边框 r-chip。

### 3.3 气泡弱化

- AI 消息：`.msg.assistant .bubble` 无底色（transparent）、无边框，markdown 内容直接落 page；max-width 维持 80%。
- 用户消息：`--bg-raised` 底、`--radius-card`（14）、`padding: var(--space-3) var(--space-4)`。

### 3.4 消息操作栏（只做真按钮）

- AI 消息下方 `.msg-actions`：仅「复制」一颗（lucide `Copy` 16，ghost 图标钮），点击 `navigator.clipboard.writeText` 该消息文本内容，成功后图标短暂切 `Check`（`--dur-base` 后还原）。
- 不做赞/踩/朗读/重生成（无行为支撑，YAGNI 不做假按钮）。

---

## §4 组件规格套用（components.css）

### 4.1 会话列表

- `.s-item`：行高 32（`padding: var(--space-1) var(--space-2)`、font sm）；hover `--bg-raised`；**active = 通栏亮条**：`background: var(--bg-active)`、`color: var(--fg-primary)`、`font-weight: 500`、r-control。`.s-title` 省略号维持。
- 时间戳/脏标颜色用 `--fg-tertiary`。

### 4.2 左下角菜单（操作密度 44）

- `.app-menu` 弹层内 menuitem：行高 44（`padding: var(--space-3)`、flex、图标 18 + 文字 + `margin-left:auto` 右辅助信息）。
- 右辅助信息：「关于」行右侧显示版本号（`APP_VERSION`，`--fg-tertiary`、font xs）；「设置」disabled 维持；「技能与连接器」busy 置灰逻辑维持。
- 「⚓ AgentKeel ▾」触发钮：Anchor 图标（accent）+ 文字 + ChevronDown，ghost 样式；aria-anchor 见 §5.4（`AgentKeel 菜单`）。

### 4.3 弹层（双密度）

- `.popover` 容器：`background: var(--bg-raised)`、r-control、**无边框**、`box-shadow: var(--shadow-overlay)`；出现动效 §1.4。
- 选项密度（mode/model 的 `optionList`）：行高 30（`padding: var(--space-1) var(--space-2)`、font sm）；选中行 `--bg-active` + `font-weight: 600`；hover `--bg-active` 半程→直接 `--bg-active`。
- 操作密度（app-menu）：§4.2 的 44。
- about 弹层卡片：`--bg-raised`、r-card、无边框。

### 4.4 技能页

- `.skill-card`：`--bg-chrome`、无边框、r-card、`padding: var(--space-5)`；hover 无位移、`--bg-chrome` → 提亮 `--bg-raised`（过渡 §1.4）。
- **图标砖**：48px 方、`border-radius: var(--radius-control)`、白 24px lucide 图标；底色按分区固定映射：专家=`--accent`、技能=`--ok`、连接器=`--warn`（复用现有彩色语义，不新增色 token）。
- 卡内结构：图标砖 + 标题列（`--font-size-lg` semibold 单行截断 + 描述 sm `--fg-secondary` 单行省略）+ 右上加号钮（36px、`--bg-raised` 底、Plus 18）。统计行不做（静态壳无数据，YAGNI）。
- `.skills-tabs .tab`：ghost 胶囊——active `--bg-raised` + primary 字，inactive transparent + `--fg-tertiary` 字，r-control。
- 页标题档升 `--font-size-xl`。

### 4.5 其余件

- `.badge`/`.chip`：无边框、`--bg-raised`、r-chip。
- `button.primary/.danger/.ok`：r-control、padding 维持、主按钮白底黑字不变；transition §1.4。
- hero h1 升 `--font-size-xl`。
- `.modal`：卡 `--bg-raised` + shadow、r-card；pre 按 §2.4 白名单带线。

---

## §5 图标系统换血（lucide-react）

### 5.1 依赖与用法

- 新增 `lucide-react`（兼容 React 19；按需具名 import，树摇后仅打包用到项）。
- 全局规格：功能图标 `size={18} strokeWidth={1.75}`；工具栏大图标（发送/加号砖内）按处覆盖。统一走 ghost 图标钮样式（transparent、hover `--bg-raised`、r-control）。

### 5.2 替换点清单（emoji 全清零）

| 位置 | 现 | 换为 |
|---|---|---|
| SessionList 新会话 | `＋ 新会话` | `Plus` + 「新会话」 |
| SessionList 触发钮 | `⚓ AgentKeel ▾` | `Anchor`(accent) + 「AgentKeel」 + `ChevronDown` |
| app-menu 设置 | `⚙ 设置` | `Settings` |
| app-menu 技能与连接器 | `🧩 技能与连接器` | `Puzzle` |
| app-menu 关于 | `ℹ 关于` | `Info` |
| Composer 附件 | `＋` | `Plus` |
| Composer 发送 | 现文本/箭头钮 | `ArrowUp` 圆钮（§3.2） |
| Composer 模式/模型 | 纯文字 | 文字 + `ChevronDown` |
| 消息操作栏 | （新组件） | `Copy` / `Check`（§3.4） |
| ApprovalModal 锁定标识 | `🔒` | `Lock`（其 header 的 🔒 文本断言随替换更新） |
| Composer 停止（busy） | 现文本「停止」 | `Square` 圆钮（§3.2） |
| ToolCard / ConversationView 工具名前缀 | `🔧` | `Wrench`（components.test.tsx:206 `'🔧 write_file'` 断言随替换更新） |

实现期任务须先 `grep` 全量盘点 emoji 字面量（含 ApprovalModal/ToolCard/ConversationView/ChatApp），以盘点结果为准补表。

### 5.3 禁 emoji 守卫（静态测试）

断言 renderer 源码（tsx/ts）不包含退役 emoji 黑名单字面量。黑名单下限（实现期按 5.2 grep 全量盘点后**只增不减**）：`['⚓','⚙','🧩','ℹ','＋','🔒','🔧','❌','✅','🚀','💡']`。

**口径界定**：黑名单 = 表情图形类 emoji（Unicode Emoji 区段）当 UI chrome/图标用；排版符号（`● × ↑ ↓ ← ▶ ☑ ◻` 等符号区段文本字形，PlanCard/脏标/跳转浮标在用）**不在本批范围**（守卫不扫、UI 不换）。live 验收第 8 条按此口径 = 「无黑名单 emoji」。

**范围排除**：`applyEvent.ts:144,147` 将 `❌ ${reason}` 写入**时间线消息正文**——属内容层非 UI chrome，本批不动（§0「无业务逻辑改动」架构线保持），applyEvent.test.ts:97 fixture 不变；守卫扫描排除该文件及一切 `*.test.*`（fixture 文件不在扫描范围）。

### 5.4 图标钮无障碍锚点（新增义务）

图标化后可访问名不能再依赖 emoji/文本字面量。全站 icon-only 按钮一律带 aria-label：

| 钮 | aria-label |
|---|---|
| SessionList 新会话 | `新会话` |
| SessionList 左下触发钮 | `AgentKeel 菜单` |
| Composer 发送 | `发送` |
| Composer 停止（busy） | `停止` |
| Composer 添加附件 | `添加附件` |
| 消息复制 | `复制` |
| 技能卡加号 | `添加` |

现有 e2e/单测中以 emoji 文本定位的断言随本节锚点更新（testid 不动，清单见 §7.1）。

---

## §6 窗口 chrome 集成（D3/D6）

### 6.1 BrowserWindow 配置（src/main/index.ts:47）

- **win32**：`titleBarStyle: 'hidden'`、`titleBarOverlay: { color: '#1e1e1e', symbolColor: '#d8d8d8', height: 40 }`（值取自 §1 token 基准；overlay 不支持 CSS 变量，字面量需注释锚定 tokens.css）。
- **darwin**：`titleBarStyle: 'hiddenInset'`（无 overlay，红黄绿由系统画）。
- **linux**：维持默认 frame（无 overlay 机制的兜底，本批不为 linux 做自绘控制）。
- 可测性重构：抽出纯函数 `buildWindowOptions(platform: NodeJS.Platform): Electron.BrowserWindowConstructorOptions`，index.ts 消费；单测断言三平台分支（主进程 vitest 预算内，先例 previewHandler.test）。
- **零新增 IPC**：min/max/close 全由 OS overlay 处理，不写任何窗口控制 ipcMain handler。

### 6.2 菜单与 devtools

- `Menu.setApplicationMenu(null)`：去英文默认菜单（`Menu` 需加入 main/index.ts import）。
- devtools 快捷键随默认菜单消失：`!app.isPackaged` 时在 `win.webContents` 上注册 `before-input-event`（Ctrl+Shift+I / F12 → toggleDevTools）；打包版不注册。

### 6.3 WindowChrome 顶条组件（renderer 新组件）

- 新组件 `WindowChrome.tsx`：高 40px、`background: var(--bg-chrome)`、`-webkit-app-region: drag`；内容左对齐：`Anchor` 16（accent）+ 「AgentKeel」（font sm、`--fg-secondary`）+ 版本号（`APP_VERSION`，font xs、`--fg-tertiary`，与 about-card 同源）；右侧留白给 WCO 控制钮（内容不进入右上 40x~150px 区域）。**品牌唯一落位在顶条**。
- layout（§2.2）：`.app` 两行 grid，WindowChrome 占第 1 行；shell3 占第 2 行。
- 顶条无任何交互控件（拖拽区语义纯粹）；no-drag 仅加在将来可能的交互位（本批无）。

### 6.4 既有头部件拆解

- `.titlebar`（中栏）：删 brand 与 border-bottom；保留 session-title + 三枚 badge + 连接 dot，降为内容级 header（font sm、bg 透明、`padding: var(--space-2) var(--space-4)`）。
- SessionList 顶部**不设品牌区**（避免与顶条双品牌同屏），顶部直接为新会话钮；版本号由顶条承载（§6.3）。
- about-card 保留（弹层形态套 §4.3）。

### 6.5 安全声明（红线级）

- Electron 安全门四件（url-gate.ts、setWindowOpenHandler、will-navigate、preload 暴露面）**零触碰**。
- 无新增 IPC 通道、无新增 preload API；WCO 窗口控制由 Electron/OS 内建处理。
- PREVIEW_CSP、akeel-preview 协议、iframe 链路零触碰。

---

## §7 测试策略

### 7.1 增量预算

- vitest **+10~15**：守卫迁移与新增（emoji 黑名单、border 白名单、滚动条规则、token 档值）、`buildWindowOptions` 三平台断言、WindowChrome 挂载断言、消息复制行为、app-menu 右辅助信息断言。
- pytest **0**；e2e **不加新**；现有 e2e **testid 全不动**，但以 emoji 文本/name 定位的断言按 §5.4 锚点更新（smoke.e2e ~115 `getByRole('button', { name: '＋ 新会话' })`→`{ name: '新会话' }`、:140 `getByText('⚓ AgentKeel ▾')`→`getByRole('button', { name: 'AgentKeel 菜单' })`——勿用裸 `getByText('AgentKeel')`，会与顶条品牌字标双匹配 strict-mode 失败、两处 `{ name: '发送' }` 维持）。
- 组件测试更新点：SessionList（emoji→图标渲染断言）、Composer（工具栏结构/圆形发送钮/「发送」name 维持）、Popover（无边框+双密度 class）、SkillsPage（卡片 class/图标砖）、RightPanel（h4 去线后的标题结构）、ChatApp.test.tsx:665/681（`⚓ AgentKeel ▾` 文本断言）、components.test.tsx:206（`🔧 write_file` 前缀断言）、styles-guard（§1.5 两条 supersede 迁移）、**新增 WindowChrome 挂载断言**（品牌三件套渲染 + 版本号，最小 mount 测试）。

### 7.2 守卫清单（静态测试，全部落 vitest）

1. token 档值断言（迁移 M3 守卫至新值与新文件）；
2. border 白名单（§2.4）；
3. emoji 黑名单（§5.3）；
4. 滚动条规则存在（§2.5）；
5. css 文件集与 main.tsx 导入顺序断言（tokens→base→layout→components）。

### 7.3 live 验收清单（用户执行，批末交）

1. 顶条：深色一体、无系统白条、无英文菜单；拖拽移动窗口；右上三钮（min/max/close）可用、max hover 出 Win11 snap 悬浮；
2. composer：悬浮卡片 r24 无边框、两行结构、圆形发送钮、占位引导句式；
3. 三栏：无竖线、chrome/page 两档材质肉眼可辨（对照 `scratch/compare_out/cmp-main.png`）；
4. 弹层双密度：app-menu 44 / 模型菜单 30、无描边、阴影柔和；
5. 会话选中态：通栏亮条；
6. 技能页：卡片无描边 + 图标砖；
7. 滚动条：4px 胶囊；
8. 图标：全站无黑名单 emoji（口径见 §5.3，排版符号在册不算）；
9. 字号层级：五档跳变肉眼成立（对照 WB 侧栏/标题）;
10. dev 模式 Ctrl+Shift+I 可开 devtools；
11. 顶条品牌区：Anchor + AgentKeel + 版本号，同屏无第二处品牌字标；
12. 消息下方「复制」钮：点击入剪贴板、短暂切 ✓ 还原；
13. 右栏分区标题：无下划线、小号暗色；
14. badge/chip：无描边、亮一档底色；
15. about 卡：新皮（raised 底、r-card、无描边）。

（ApprovalModal 新皮需触发审批流才能目视，busy 停止圆钮需发消息才可见——两件不入固定清单，实现后 dev 手测各抽查一次即可。）

---

## §8 红线

1. `webapp/`、CLI 零改动（纯 desktop 批）。
2. Electron 安全门四件零触碰（§6.5）。
3. 无新增 IPC / preload API；token 不进 iframe URL；PREVIEW_CSP 不动。
4. 现有测试 testid 不动（plus-menu/mode-menu/model-menu/app-menu/about-pop/skills-page/connectors-empty）。
5. 显式 `git add` 文件清单，禁 `git add -A`；commit 英文两段式。
6. subagent 不跑 `pnpm dev`、不 kill 进程；E2E 统一 `cd desktop && pnpm run e2e` 串行跑。
7. emoji 黑名单、border 白名单、token 档值三类守卫测试是**验收门**：实现轮不得为过测试删守卫。

---

## §9 任务切分预估

~13 任务 / 5 chunks：

- Chunk 1（§1 + §2 基座）：tokens 重写 + 拆分文件骨架 + 去线化落色 + 守卫迁移与新增。
- Chunk 2（§3）：composer 重构 + 气泡弱化 + 消息复制栏。
- Chunk 3（§4）：session-list / 菜单 / 弹层双密度 / 技能页 / 其余件套皮。
- Chunk 4（§5）：lucide-react 引入 + 全站替换 + 禁 emoji 守卫。
- Chunk 5（§6 + §7 收口）：窗口 chrome（buildWindowOptions + Menu + WindowChrome + 头部拆解）+ 测试收口 + 台账。

依赖关系：Chunk 1 是全部后续的地基（token/文件结构）；Chunk 4 依赖 2/3 的组件落点；Chunk 5 独立性最强可最后收口。

---

## §10 批末台账（M4 执行收口，2026-11-26）

**执行结果**：13 任务全关账（T1-T12 SDD 双评审 + T13 收口），vitest 24 文件/182 测试、typecheck、e2e 3/3（串行）、三守卫 9/9 全绿；`styles.css` 与退役 token（`--bg-card`/`--radius-bubble`）残留 grep 双零命中。§5.4 表随批补「Composer 添加附件」行（实现 aria 实名锚定）。

**有意分歧两条**（实现保持现状、spec 暂不改文，后续批裁决）：

1. 会话脏标记色保留 `--warn`（本节 §4.1 写 `--fg-tertiary`）——实现侧判定 warn 语义更准确，落色一致保留。
2. `.skill-card` padding 用 `--space-4`（§4.4 写 `--space-5`，token 集无该档）——以 token 集实际档位为准。

**工程备忘（批后候选，本批零改动）**：

- **应用层**：send-during-createSession 竞态守卫（Composer 发送时若会话切换在途，消息按 sidecar 缺省 active_id 落错会话——e2e 已加等待规避，产品侧补守卫待批）；darwin 双缺口（devtools 加速键 Cmd+Opt+I 未注册、`Menu.setApplicationMenu(null)` 移除 Edit 角色致 Cmd+C/V 失效）；MsgActions `setTimeout` 卸载清理。
- **测试层**：idle 态「停止」缺席断言；T4 border 守卫 tokenizer 加固 4 项（选择器续行误判/border-box 值级豁免/自定义属性豁免/sel 跨文件复位）；e2e 选择器加固候选（badge 文案锚 `.session-list` testid）；emoji 守卫 floor-only 局限（黑名单下限集为 spec 认可口径，未来可扩 emoji-range 正则+排版符号 allowlist）。
- **文档层**：计划文档 clipboard mock 惯用法（jsdom 31 `navigator.clipboard` 需 `Object.defineProperty`，`Object.assign` 必抛）；`layout.css:5` 对 overlay 字面量位置的引用已随 T11 迁移过时（index.ts → windowOptions.ts）。

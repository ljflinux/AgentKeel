# AgentKeel Desktop M4 产品级形态还原 Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 以 WorkBuddy 双侧实测规格为基准，把 desktop 形态层从线框图改造成材质分层（中性灰五档/去线化/composer 悬浮卡片/lucide 图标/窗口 chrome 集成）。

**Architecture:** 纯 desktop 前端批。tokens.css 重写 + styles.css 按域拆分为 base/layout/components 三件；组件消费点改绑新 token；lucide-react 替换全站 emoji；主进程 buildWindowOptions 纯函数 + titleBarOverlay 窗口 chrome + renderer WindowChrome 顶条。零业务逻辑改动、零新增 IPC。

**Tech Stack:** Electron 45.4.1（titleBarOverlay/WCO）、React 19.3.1、lucide-react（新增）、electron-vite 6、vitest 5 + playwright。

**Spec:** `docs/superpowers/specs/2026-11-26-desktop-m4-form-restore-design.md`（3 轮评审 Approved）。本计划引用的 §x 均指该 spec。

**红线（每任务自检）：**
1. `webapp/`、CLI 零改动；2. Electron 安全门四件（url-gate.ts/setWindowOpenHandler/will-navigate/preload 暴露面）零触碰；3. 无新增 IPC/preload API；4. testid 冻结（plus-menu/mode-menu/model-menu/app-menu/about-pop/skills-page/connectors-empty）；5. 显式 `git add` 文件清单禁 `-A`；6. subagent 不跑 `pnpm dev`、不 kill 进程；E2E 统一 `cd desktop && pnpm run e2e` 串行跑；7. 三类守卫（token 值/emoji 黑名单/border 白名单）是验收门，不得删守卫过测试。

**File Structure（本批落点地图）：**

```
desktop/src/renderer/src/
├─ tokens.css                 ← 重写（Task 2）
├─ base.css                   ← 新建（Task 3）：reset/body/滚动条/focus/selection
├─ layout.css                 ← 新建（Task 3）：.app grid/.window-chrome/三栏/gate/.titlebar
├─ components.css             ← 新建（Task 3）：全部组件形态（新值终态）
├─ styles.css                 ← 删除（Task 3）
├─ main.tsx                   ← 导入序 tokens→base→layout→components（Task 3）
├─ App.tsx                    ← .app grid 包装 + gate 外层（Task 4/12）
├─ version.ts                 ← 不动（APP_VERSION 链路复用）
├─ components/
│  ├─ ChatApp.tsx             ← 根 div 去 .app 类（Task 4）
│  ├─ TitleBar.tsx            ← 去 brand（Task 4）
│  ├─ WindowChrome.tsx        ← 新建（Task 12）+ 同名测试
│  ├─ Composer.tsx            ← 两行结构/圆形发送钮/aria（Task 5）
│  ├─ ConversationView.tsx    ← MsgActions 复制栏 + stripContent 去 🔧（Task 6/9）
│  ├─ SessionList.tsx         ← 新会话/触发钮/菜单 44 密度/about-card（Task 7）
│  ├─ SkillsPage.tsx          ← 图标砖/加号钮（Task 8）
│  ├─ ApprovalModal.tsx       ← 🔒→Lock（Task 9）
│  └─ ToolCard.tsx            ← 🔧→Wrench（Task 9）
desktop/src/main/
├─ windowOptions.ts           ← 新建纯函数（Task 11）+ 同名测试
├─ index.ts                   ← 消费 buildWindowOptions + Menu null + devtools（Task 11）
desktop/tests/
├─ styles-guard.test.ts       ← 迁移改造（Task 2/4）
├─ css-files.test.ts          ← 新建（Task 3）
├─ emoji-guard.test.ts        ← 新建（Task 9）
└─ e2e/smoke.e2e.spec.ts      ← 3 处文本定位改 aria 定位（Task 10）
```

**测试基线命令（每个任务收尾都用）：** `cd desktop && pnpm test`（vitest 全量）；typecheck：`pnpm run typecheck`；e2e 仅 Task 10/13：`cd desktop && pnpm run e2e`。

---

## Chunk 1: 地基——依赖、token 换血、CSS 拆分、布局标记重构

### Task 1: 安装 lucide-react

**Files:**
- Modify: `desktop/package.json`（dependencies +lucide-react）
- Modify: `desktop/pnpm-lock.yaml`（自动）

- [ ] **Step 1: 安装依赖**

Run: `cd desktop && pnpm add lucide-react`
Expected: package.json dependencies 出现 `"lucide-react": "^1.x"`（当前实装解析到 ^1.79.0；1.x 仍默认产出 `lucide lucide-<name>` 类名，后续 svg 类名断言不受影响），安装无 peer 冲突告警（React 19 兼容）。

- [ ] **Step 2: 冒烟验证现有测试不受影响**

Run: `cd desktop && pnpm test`
Expected: 全绿（本任务不改任何源码）。

- [ ] **Step 3: Commit**

```bash
git add desktop/package.json desktop/pnpm-lock.yaml
git commit -m "build(desktop): add lucide-react dependency" -m "Icon library for M4 form-restore (spec section 5): tree-shakable named imports, stroke style matches WorkBuddy 1.75px linear icons.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 2: tokens.css 重写 + styles-guard 迁移

**Files:**
- Modify: `desktop/src/renderer/src/tokens.css`（全文重写）
- Modify: `desktop/tests/styles-guard.test.ts`（扫描对象从 styles.css 改为消费文件集；分隔线断言本任务先移除——替代守卫 Task 4 落）

- [ ] **Step 1: 先改守卫（TDD 红）**

`desktop/tests/styles-guard.test.ts` 全文替换为：

```ts
// @vitest-environment node
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// css 静态守卫（M4 spec §1.5 由 M3 styles-guard 迁移）：消费文件集
// （base/layout/components）零 hex + 零 font-size px 字面量。tokens.css
// 是字面量合法居所，不扫（但读它做档值锚点断言，spec §7.2 项 1）。
// 守卫是文本层红线：注释命中同算违规。
// supersede 记录（spec §1.5）：M3 的「.titlebar border-bottom / .composer
// border-top 必须存在」分隔线守卫随 M4 去线化废止，由 border 白名单守卫
// 替代（Task 4 落地）；M3 的 feed 渐隐 mask 断言迁到消费文件集保留。
const REN = '../src/renderer/src'
const CONSUMERS = ['base.css', 'layout.css', 'components.css']
const read = (f: string): string =>
  readFileSync(fileURLToPath(new URL(`${REN}/${f}`, import.meta.url)), 'utf8')

const HEX = /#[0-9a-fA-F]{3,8}\b/g
const FS_PX = /font(?:-size)?:\s*[\d.]+\s*px/gi

describe('css 消费文件静态守卫（M4 spec §1.5/§7.2）', () => {
  it('零 hex 字面量——颜色一律走 tokens.css', () => {
    const css = CONSUMERS.map(read).join('\n')
    const hits = css.match(HEX) ?? []
    expect(hits, `发现 hex 字面量：${hits.join(', ')}`).toEqual([])
  })

  it('零 font-size px 字面量——字号一律走 --font-size-*', () => {
    const css = CONSUMERS.map(read).join('\n')
    const hits = css.match(FS_PX) ?? []
    expect(hits, `发现字号字面量：${hits.join(', ')}`).toEqual([])
  })

  it('token 档值锚点（spec §1.1/§1.2/§1.4/§7.2 项 1：五档灰面/字号/圆角/动效/宽度）', () => {
    const t = read('tokens.css')
    expect(t).toContain('--bg-page: #141414')
    expect(t).toContain('--bg-chrome: #1e1e1e')
    expect(t).toContain('--bg-raised: #242424')
    expect(t).toContain('--bg-active: #2c2c2c')
    expect(t).toContain('--bg-strong: #383838')
    expect(t).toContain('--bg-code: #1a1a1a')
    expect(t).toContain('--font-size-md: 14px')
    expect(t).toContain('--radius-card: 14px')
    expect(t).toContain('--radius-hero: 24px')
    expect(t).toContain('--dur-fast: 150ms')
    expect(t).toContain('--dur-base: 200ms')
    expect(t).toContain('--ease-standard: cubic-bezier(0.2, 0, 0, 1)')
    expect(t).toContain('--width-session-list: 260px')
    expect(t).toContain('--width-right-panel: 320px')
  })

  it('feed 底部渐隐 mask 保留（M3 §2.4 沿革，防误删）', () => {
    const css = CONSUMERS.map(read).join('\n')
    expect(css).toMatch(/\.feed\s*\{[^}]*mask-image:\s*linear-gradient/)
  })
})
```

Run: `cd desktop && pnpm vitest run tests/styles-guard.test.ts`
Expected: FAIL（base.css 等文件尚不存在，readFileSync 抛 ENOENT）。

- [ ] **Step 2: 重写 tokens.css**

`desktop/src/renderer/src/tokens.css` 全文替换为：

```css
/* 设计基准 tokens（M4 形态还原 spec §1：中性灰五档；基准来源
   WorkBuddy-UI/pre-diagnosis.md 双侧像素实测）。消费规则不变：拆分后的
   base/layout/components 一律消费本文件，不得散写魔法值；字面量合法
   居所=本文件（styles-guard hex/字号守卫只扫消费文件） */
:root {
  /* 表面五档（纯中性灰 R=G=B，spec §1.1；--bg-card 已退役，消费点改绑） */
  --bg-page: #141414;
  --bg-chrome: #1e1e1e;
  --bg-raised: #242424;
  --bg-active: #2c2c2c;
  /* 预留档：本批无消费点，token 守卫不断言消费（spec §1.1） */
  --bg-strong: #383838;
  --bg-code: #1a1a1a;
  /* 前景三级 */
  --fg-primary: #e4e4e4;
  --fg-secondary: #8a8a8a;
  --fg-tertiary: #707070;
  /* 强调与语义（彩色语义 M3 全保留） */
  --accent: #35c5d4;
  --ok: #57b26a;
  --warn: #e2b93b;
  --bad: #e26d5a;
  /* 描边唯一合法色（仅 border 白名单可用，spec §2.4） */
  --border: #2a2a2a;
  /* 主按钮基调（近白底深字，WB 分享钮规格） */
  --btn-primary-bg: #f2f2f2;
  --btn-primary-fg: #141414;
  /* 悬浮层与滚动条 */
  --shadow-overlay: 0 8px 24px rgba(0, 0, 0, 0.4);
  --overlay-mask: rgba(0, 0, 0, 0.6);
  --scrollbar-thumb: #343434;
  /* 字体五档（md 即 base；body 14/1.65，spec §1.2） */
  --font-size-xs: 12px;
  --font-size-sm: 13px;
  --font-size-md: 14px;
  --font-size-lg: 17px;
  --font-size-xl: 21px;
  /* 间距节奏（WB 8/12/16/24/48；编号沿用现有缺口：无 space-5） */
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-6: 24px;
  --space-7: 48px;
  /* 圆角四级（WB 4/8/14/24；--radius-bubble 退役并入 card，spec §1.2） */
  --radius-chip: 4px;
  --radius-control: 10px;
  --radius-card: 14px;
  --radius-hero: 24px;
  /* 动效基础档（spec §1.4，决策 D4） */
  --dur-fast: 150ms;
  --dur-base: 200ms;
  --ease-standard: cubic-bezier(0.2, 0, 0, 1);
  /* 布局（spec §1.2：WB 280/360@1535 实测窗按 1200 默认窗比例收敛；
     1100px 隐藏断点不动，防 e2e 破坏） */
  --width-session-list: 260px;
  --width-right-panel: 320px;
}
```

- [ ] **Step 3: 守卫转绿**

Run: `cd desktop && pnpm vitest run tests/styles-guard.test.ts`
Expected: 仍 FAIL（消费文件未建——本任务只建 tokens，守卫红到 Task 3 才绿是预期中间态；跑 `pnpm test` 确认**其余**测试不受 tokens 重写影响仍全绿。styles-guard 的红在 Task 3 收口）。

- [ ] **Step 4: Commit**

```bash
git add desktop/src/renderer/src/tokens.css desktop/tests/styles-guard.test.ts
git commit -m "feat(desktop): rewrite tokens.css to neutral-gray five-step palette" -m "M4 spec section 1: retire --bg-card/--radius-bubble (consumers rebind in task 3), add --bg-chrome/--bg-active/--bg-strong, fg-tertiary, scrollbar-thumb, dur/ease motion tokens, radius four-step, font five-step, space-7. Guard migrated to scan consumer css file set (supersedes M3 divider assertion, replacement lands in task 4). Note for bisecting: styles-guard is intentionally red at this commit until task 3 creates the consumer css files - do not treat as a breakage.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 3: CSS 按域拆分落位（终态全文）+ 导入序 + 文件集守卫

**Files:**
- Create: `desktop/src/renderer/src/base.css`
- Create: `desktop/src/renderer/src/layout.css`
- Create: `desktop/src/renderer/src/components.css`
- Delete: `desktop/src/renderer/src/styles.css`
- Modify: `desktop/src/renderer/src/main.tsx`（导入序）
- Create: `desktop/tests/css-files.test.ts`

- [ ] **Step 1: 先写文件集守卫（TDD 红）**

`desktop/tests/css-files.test.ts`：

```ts
// @vitest-environment node
import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// css 文件集与导入序守卫（M4 spec §2.1/§7.2）：按域拆分四件套 +
// main.tsx 按序导入。防「拆完又把规则写回去」的回退。
const REN = '../src/renderer/src'
const dir = (f: string): string =>
  fileURLToPath(new URL(`${REN}/${f}`, import.meta.url))

describe('css 文件集与导入顺序（M4 spec §7.2）', () => {
  it('拆分四件套存在、styles.css 退役', () => {
    for (const f of ['tokens.css', 'base.css', 'layout.css', 'components.css'])
      expect(existsSync(dir(f)), `${f} 应存在`).toBe(true)
    expect(existsSync(dir('styles.css')), 'styles.css 应已退役').toBe(false)
  })

  it('main.tsx 按序导入 tokens→base→layout→components', () => {
    const main = readFileSync(dir('main.tsx'), 'utf8')
    const idx = (name: string): number => main.indexOf(`'./${name}'`)
    expect(idx('tokens.css')).toBeGreaterThan(-1)
    expect(idx('base.css')).toBeGreaterThan(idx('tokens.css'))
    expect(idx('layout.css')).toBeGreaterThan(idx('base.css'))
    expect(idx('components.css')).toBeGreaterThan(idx('layout.css'))
  })
})
```

Run: `cd desktop && pnpm vitest run tests/css-files.test.ts`
Expected: FAIL（三件套不存在）。

- [ ] **Step 2: 写 base.css**

`desktop/src/renderer/src/base.css` 全文：

```css
/* 基础层（M4 spec §2.1 拆分）：reset、全局字色底色、滚动条、focus、选区。
   零 hex 字面量（守卫）——颜色一律消费 tokens.css */
* { box-sizing: border-box; }
html, body, #root { height: 100%; }
body { margin: 0; background: var(--bg-page); color: var(--fg-primary);
       font: var(--font-size-md)/1.65 "Segoe UI", system-ui, sans-serif; }

/* 滚动条（spec §2.5）：4px 胶囊全局生效（含右栏/时间线/弹层）；
   色走 token 遵 hex 禁令迁移（spec §1.5） */
::-webkit-scrollbar { width: 4px; height: 4px; }
::-webkit-scrollbar-thumb { background: var(--scrollbar-thumb);
                            border-radius: 9999px; }
::-webkit-scrollbar-track { background: transparent; }

:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
::selection { background: var(--bg-active); color: var(--fg-primary); }
```

- [ ] **Step 3: 写 layout.css**

`desktop/src/renderer/src/layout.css` 全文：

```css
/* 布局层（M4 spec §2.1/§2.2 拆分）：窗口 chrome 顶条、.app 两行 grid、
   三栏 shell、SidecarGate、中栏 header。零边框线——栏分界全靠色阶差 */
.app {
  display: grid;
  /* 第 1 行 40px = titleBarOverlay height（spec §6.1；与 main/index.ts
     overlay 字面量人工锚定）；第 2 行弹性吸收余高 */
  grid-template-rows: 40px minmax(0, 1fr);
  height: 100vh;
}

/* ── WindowChrome 顶条（spec §6.3）：drag 区 + 品牌锚点 + 版本号；
   右上留白给 WCO 控制钮（内容禁入右上 ~150px）；零交互控件零 IPC ── */
.window-chrome {
  height: 40px;
  background: var(--bg-chrome);
  -webkit-app-region: drag;
  -webkit-user-select: none;
  user-select: none;
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 0 var(--space-4);
}
.window-chrome svg { color: var(--accent); flex-shrink: 0; }
.brand-name { font-size: var(--font-size-sm); color: var(--fg-secondary); }
.brand-version { font-size: var(--font-size-xs); color: var(--fg-tertiary); }

/* ── 三栏（M2 骨架延续）── */
.shell3 {
  display: grid;
  grid-template-columns: var(--width-session-list) 1fr var(--width-right-panel);
  /* 行高纪律（M2 live 缺陷 ② 沿革）：缺 minmax(0,·) 时隐式行按 auto 随
     内容撑高，grid item 默认 min-height:auto 会把 .chat-col 撑破轨道 →
     整页 body 滚动、composer 被推到折叠线以下 */
  grid-template-rows: minmax(0, 1fr);
  min-height: 0;
  /* 原 height:100vh 已删（spec §2.2）：外层 .app 行 minmax(0,1fr)+
     stretch 接管；保留会溢出轨道 40px，复现同款 live 缺陷 */
}

.session-list {
  display: flex;
  flex-direction: column;
  padding: var(--space-2);
  overflow-y: auto;
  min-height: 0; /* grid item 内容下限（同 .chat-col，见 .shell3 注） */
  background: var(--bg-chrome); /* 材质分层：chrome 面（spec §2.2） */
}

.chat-col {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  background: var(--bg-page);
  /* 去线化（spec §2.2）：原 border-left/right 已删，栏分界靠
     chrome/page 色阶差 */
}

.right-panel {
  overflow-y: auto;
  min-height: 0;
  padding: var(--space-3);
  background: var(--bg-chrome);
}

/* 窄窗兜底（M2 §5.1 A 方案：<1100px 右栏自动隐藏；断点不动） */
@media (max-width: 1100px) {
  .shell3 { grid-template-columns: var(--width-session-list) 1fr; }
  .right-panel { display: none; }
}

/* ── SidecarGate（spec §2.2：gate 让出顶条高度）── */
.gate { display: flex; flex-direction: column; gap: 12px;
        height: calc(100vh - 40px);
        align-items: center; justify-content: center;
        color: var(--fg-secondary); }
.gate-error p { color: var(--bad); margin: 0 0 8px; }

/* ── 中栏 header（原 .titlebar 降级：去线去 brand，spec §2.3/§6.4）── */
.titlebar { padding: var(--space-2) var(--space-4);
            display: flex; gap: 12px; align-items: center; }
.session-title { color: var(--fg-secondary); font-size: var(--font-size-sm);
                 min-width: 0; overflow: hidden; text-overflow: ellipsis;
                 white-space: nowrap; }
.dot { width: 10px; height: 10px; border-radius: 50%;
       margin-left: auto; display: inline-block; }
.dot.ok { background: var(--ok); }
.dot.bad { background: var(--bad); }
.dot.busy { background: var(--ok); }
```

- [ ] **Step 4: 写 components.css**

`desktop/src/renderer/src/components.css` 全文：

```css
/* 组件层（M4 spec §2.1/§4 拆分）：全部组件形态新值终态。
   零 hex；描边仅 border 白名单（spec §2.4）：.modal pre / .bubble.md pre /
   .preview pre / .sep 四处 */

/* ── 通用交互过渡（spec §1.4，D4 基础档）── */
button, .chip {
  transition: background-color var(--dur-fast) var(--ease-standard),
              color var(--dur-fast) var(--ease-standard);
}

/* ── 徽章（spec §4.5：无描边、亮一档、r-chip）── */
.badge { background: var(--bg-raised); border-radius: var(--radius-chip);
         padding: 2px 10px; font-size: var(--font-size-sm);
         color: var(--fg-secondary); }

/* ── 对话流 ── */
.conv-wrap { flex: 1; position: relative; display: flex;
             flex-direction: column; min-height: 0; }
/* 底部渐隐（M3 §2.4）：起止色用 black/transparent 关键字（hex 红线） */
.feed { flex: 1; overflow-y: auto;
        padding: var(--space-4) var(--space-6) 48px;
        mask-image: linear-gradient(to bottom, black calc(100% - 48px),
                   transparent 100%); }
@media (max-width: 900px) {
  .feed { padding: var(--space-4) var(--space-4) 48px; }
}
.msg .who { color: var(--fg-secondary); font-size: var(--font-size-sm);
            margin-bottom: 2px; }
/* 气泡弱化（spec §3.3）：AI 透明融页；用户亮一档 r-card */
.bubble { background: transparent; border-radius: var(--radius-card);
          padding: var(--space-2) var(--space-3); white-space: pre-wrap; }
.bubble.md { white-space: normal; }
.bubble.md code { background: var(--bg-code); padding: 1px 5px;
                  border-radius: var(--radius-chip); }
.bubble.md pre { background: var(--bg-code); padding: 10px;
                 border-radius: var(--radius-control);
                 border: 1px solid var(--border); /* 白名单① 代码块 */
                 overflow-x: auto; }
.jump { position: absolute; right: 24px; bottom: 16px;
        background: var(--bg-raised); color: var(--fg-secondary);
        border: none; border-radius: var(--radius-control);
        padding: var(--space-1) var(--space-2); cursor: pointer; }
.jump:hover { color: var(--fg-primary); background: var(--bg-active); }

.msg { display: flex; flex-direction: column;
       margin-bottom: var(--space-2); }
.msg.user { align-items: flex-end; }
.msg.assistant { align-items: flex-start; }
.msg .bubble { max-width: 80%; }
.msg.user .bubble { background: var(--bg-raised);
                    padding: var(--space-3) var(--space-4); }
/* 消息操作栏（spec §3.4）：AI 消息下方唯一真实可用钮（复制） */
.msg-actions { display: flex; gap: var(--space-1); margin-top: 2px; }
.icon-btn { display: inline-flex; align-items: center;
            justify-content: center; background: transparent; border: none;
            cursor: pointer; color: var(--fg-secondary);
            border-radius: var(--radius-control); padding: var(--space-1); }
.icon-btn:hover { background: var(--bg-raised); color: var(--fg-primary); }

/* ── 思考条（M3 §5.1：单行省略 + 扫光；reduced-motion 降级；不动逻辑）── */
.activity-strip {
  align-self: stretch;
  max-width: 80%;
  height: 20px;
  line-height: 20px;
  font-size: var(--font-size-sm);
  color: var(--fg-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  background: linear-gradient(90deg, var(--fg-secondary), var(--accent),
              var(--fg-secondary));
  background-size: 200% 100%;
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
  animation: strip-sweep 1.5s linear infinite;
}
@keyframes strip-sweep { 0% { background-position: 100% 0; }
                         100% { background-position: -100% 0; } }
@media (prefers-reduced-motion: reduce) {
  .activity-strip {
    background: none;
    animation: none;
    -webkit-text-fill-color: currentColor;
    color: var(--fg-secondary);
  }
}

/* ── 工具卡 / 计划卡（去描边 → raised 面，spec §2.4；失败线索走 summary 色）── */
details.tool { border: none; border-radius: var(--radius-control);
               margin: 8px 0; background: var(--bg-raised); }
details.tool summary { padding: 6px 12px; cursor: pointer;
                       color: var(--fg-secondary);
                       font-size: var(--font-size-md);
                       display: flex; align-items: center; gap: 6px; }
details.tool summary svg { flex-shrink: 0; }
details.tool .body { padding: 8px 12px; font-size: var(--font-size-md); }
details.tool .args { color: var(--warn); }
details.tool .res { white-space: pre-wrap; max-height: 220px;
                    overflow-y: auto; }
details.tool.fail summary { color: var(--bad); }
/* 计划卡 quiet 化（M3 §5.2）：details 默认收起 */
details.plan-card { border: none; border-radius: var(--radius-control);
                    margin: 8px 0; background: var(--bg-raised); }
details.plan-card summary { padding: 6px 12px; cursor: pointer;
                            color: var(--fg-secondary);
                            font-size: var(--font-size-md); }
.plan-steps { margin: 0 12px 8px; color: var(--fg-secondary);
              font-size: var(--font-size-md); }
.plan-steps .done { color: var(--ok); }

/* ── 审批模态（spec §4.5：raised 面 + overlay 阴影 + 无描边）── */
.modal { position: fixed; inset: 0; background: var(--overlay-mask);
         display: flex; align-items: center; justify-content: center; }
.modal .card { background: var(--bg-raised);
               border-radius: var(--radius-card);
               box-shadow: var(--shadow-overlay); padding: 18px;
               width: min(680px, 92vw); max-height: 80vh; overflow-y: auto; }
.modal pre { background: var(--bg-code); padding: 10px;
             border-radius: var(--radius-control);
             border: 1px solid var(--border); /* 白名单① 代码块 */
             white-space: pre-wrap; max-height: 300px; overflow-y: auto; }
.modal .row { display: flex; gap: 10px; margin-top: 14px; }
.modal .row button { flex: 1; }

/* ── Composer（spec §3.1 悬浮卡片：r24 无描边 chrome 面、两行结构）── */
.composer { align-self: center;
            width: min(760px, calc(100% - var(--space-7)));
            margin-bottom: var(--space-4);
            background: var(--bg-chrome);
            border-radius: var(--radius-hero);
            padding: var(--space-4) var(--space-4) var(--space-3);
            display: flex; flex-direction: column; gap: var(--space-2); }
.composer textarea { background: transparent; color: var(--fg-primary);
                     border: none; padding: var(--space-1) var(--space-2);
                     resize: none; font: inherit; min-height: 44px; }
.composer textarea::placeholder { color: var(--fg-tertiary); }
.att-row { display: flex; gap: var(--space-2); flex-wrap: wrap;
           align-items: center; }
.chip { background: var(--bg-raised); border-radius: var(--radius-chip);
        padding: 2px 10px; font-size: var(--font-size-sm);
        color: var(--fg-secondary); display: inline-flex; gap: 6px;
        align-items: center; }
.chip-x { background: none; border: 0; color: var(--fg-secondary);
          cursor: pointer; padding: 0 2px;
          font-size: var(--font-size-sm); }
.composer-toolbar { display: flex; gap: var(--space-2); align-items: center; }
.composer-toolbar .spacer { flex: 1; }
.add { display: inline-flex; align-items: center; justify-content: center;
       background: transparent; border: none; cursor: pointer;
       color: var(--fg-secondary); border-radius: var(--radius-control);
       padding: var(--space-1); }
.add:hover { background: var(--bg-raised); color: var(--fg-primary); }
.composer .ctl { display: inline-flex; align-items: center; gap: 4px;
                 background: transparent; color: var(--fg-primary);
                 border: none; border-radius: var(--radius-control);
                 padding: var(--space-1) var(--space-2); font: inherit;
                 font-size: var(--font-size-sm); cursor: pointer;
                 white-space: nowrap; }
.composer .ctl:hover { background: var(--bg-raised); }
.composer .ctl:disabled { opacity: 0.5; cursor: default; }
/* 圆形发送/停止（spec §3.2）：36 圆、白底深字 / bad 底深字 */
.round-btn { width: 36px; height: 36px; border-radius: 50%;
             display: inline-flex; align-items: center;
             justify-content: center; border: none; cursor: pointer;
             flex-shrink: 0; padding: 0; }
.round-btn:disabled { opacity: 0.5; cursor: default; }
.send-btn { background: var(--btn-primary-bg); color: var(--btn-primary-fg); }
.stop-btn { background: var(--bad); color: var(--btn-primary-fg); }
.send-error { color: var(--bad); font-size: var(--font-size-sm); }
.composer.hero-composer { padding: var(--space-4);
                          width: min(680px, 92%); margin-bottom: 0; }

/* ── 按钮基形（M3 语义全保留）── */
button.primary, button.danger, button.ok,
.modal .row button { border: 0; border-radius: var(--radius-control);
                     padding: 10px 18px; cursor: pointer; font-weight: 600; }
/* 主按钮近白基调；modal 默认行按钮随主按钮基调 */
button.primary, .modal .row button { background: var(--btn-primary-bg);
                                     color: var(--btn-primary-fg); }
/* danger/ok 文字色复用主按钮 token 是「深字/近白字」语义复用而非色相
   绑定（M3 §1.2）：danger 深字、ok 近白字 */
button.danger, .modal .row button.danger { background: var(--bad);
                                           color: var(--btn-primary-fg); }
button.ok, .modal .row button.ok { background: var(--ok);
                                   color: var(--btn-primary-bg); }
button:disabled { opacity: .5; cursor: default; }

/* ── 弹层（spec §4.3 双密度）：raised 面、无描边、overlay 阴影；
   出现动效 = §1.4 唯一豁免 keyframe（opacity+2px 位移；
   prefers-reduced-motion 降级为直出）── */
.popover { position: fixed; z-index: 1000; min-width: 140px;
           background: var(--bg-raised);
           border-radius: var(--radius-control);
           box-shadow: var(--shadow-overlay); padding: var(--space-1);
           animation: pop-in var(--dur-fast) var(--ease-standard); }
@keyframes pop-in { from { opacity: 0; transform: translateY(2px); } }
@media (prefers-reduced-motion: reduce) { .popover { animation: none; } }
/* 选项密度（mode/model 弹层）：行高 30 */
.popover button { display: block; width: 100%; text-align: left;
                  padding: var(--space-1) var(--space-2);
                  border: none; background: transparent;
                  color: var(--fg-primary); cursor: pointer;
                  font-size: var(--font-size-sm); }
.popover button:hover { background: var(--bg-active); }
.popover button[aria-checked='true'] { background: var(--bg-active);
                                       font-weight: 600; }
.popover button:disabled { opacity: 0.5; cursor: default; }
/* 操作密度（app-menu）：行高 44（spec §4.2） */
.app-menu .popover button { display: flex; align-items: center;
                            gap: var(--space-2); padding: var(--space-3);
                            font-size: var(--font-size-md); }
.app-menu .popover button svg { flex-shrink: 0; color: var(--fg-secondary); }
.menu-extra { margin-left: auto; color: var(--fg-tertiary);
              font-size: var(--font-size-xs); }
/* about 卡（spec §4.3） */
.about-card { padding: var(--space-2); display: flex;
              flex-direction: column; gap: var(--space-1); }
.about-name { color: var(--fg-primary); font-weight: 600;
              display: flex; align-items: center; gap: var(--space-2); }
.about-name svg { color: var(--accent); }
.about-version { color: var(--fg-secondary); font-size: var(--font-size-sm); }
/* 弹层语义分隔线（白名单②：本批可不消费，类在册备用） */
.sep { border: none; border-top: 1px solid var(--border);
       margin: var(--space-1) 0; }

/* ── 欢迎态 hero（M3 §2.1 延续，h1 升 xl 档）── */
.hero { flex: 1; display: flex; flex-direction: column;
        align-items: center; justify-content: center;
        gap: var(--space-6); min-height: 0; }
.hero h1 { font-size: var(--font-size-xl); font-weight: 600;
           color: var(--fg-primary); margin: 0; }

/* ── 会话列表（spec §4.1：行高 32、通栏亮条选中）── */
.new-session { display: flex; align-items: center; gap: var(--space-2);
               margin-bottom: var(--space-2);
               padding: var(--space-1) var(--space-2);
               border: none; border-radius: var(--radius-control);
               background: transparent; color: var(--fg-secondary);
               cursor: pointer; font-size: var(--font-size-sm); }
.new-session:hover { background: var(--bg-active);
                     color: var(--fg-primary); }
.session-list ul { list-style: none; margin: 0; padding: 0; }
.s-item { display: flex; align-items: center; gap: var(--space-2);
          width: 100%; padding: var(--space-1) var(--space-2);
          border: none; border-radius: var(--radius-control);
          background: transparent; color: var(--fg-secondary);
          cursor: pointer; text-align: left;
          font-size: var(--font-size-sm); }
.s-item:hover { background: var(--bg-raised); }
.s-item.active { background: var(--bg-active); color: var(--fg-primary);
                 font-weight: 500; }
.s-title { flex: 1; overflow: hidden; text-overflow: ellipsis;
           white-space: nowrap; }
.dirty-mark { color: var(--warn); }

/* ── 左下角应用菜单触发钮（spec §4.2）── */
.app-menu { margin-top: auto; position: relative; }
.app-menu-btn { display: flex; align-items: center; gap: var(--space-2);
                width: 100%; padding: var(--space-2);
                background: transparent; border: none;
                border-radius: var(--radius-control);
                color: var(--fg-primary); cursor: pointer;
                font-size: var(--font-size-md); }
.app-menu-btn:hover { background: var(--bg-raised); }
.app-menu-btn svg:first-child { color: var(--accent); }
.app-menu-btn .chev { color: var(--fg-secondary); margin-left: auto; }

/* ── 右面板三区（spec §2.3：分区标题去线化小号暗色）── */
.right-inner { display: flex; flex-direction: column;
               gap: var(--space-4); }
.ra-section h4 { margin: var(--space-4) 0 var(--space-2);
                 font-size: var(--font-size-sm);
                 color: var(--fg-tertiary); font-weight: 600; }
.file-activity, .tree { list-style: none; margin: 0; padding: 0; }
.fa-item { display: flex; gap: var(--space-2); width: 100%;
           padding: var(--space-1) var(--space-2); border: none;
           background: transparent; color: var(--fg-primary);
           cursor: pointer; text-align: left;
           font-size: var(--font-size-sm); }
.fa-item:hover { background: var(--bg-raised); }
.fa-path { color: var(--fg-secondary); flex: 1; overflow: hidden;
           text-overflow: ellipsis; white-space: nowrap; }
.bad-badge { color: var(--bad); }
.warn-badge { color: var(--warn); font-size: var(--font-size-sm); }
.muted { color: var(--fg-secondary); font-size: var(--font-size-sm); }
.tree-file { border: none; background: transparent;
             color: var(--fg-primary); cursor: pointer;
             padding: var(--space-1) var(--space-2);
             font-size: var(--font-size-sm); text-align: left; }
.tree-file:hover { background: var(--bg-raised); }
.tree-dir { color: var(--fg-secondary); font-size: var(--font-size-sm); }
.preview pre { background: var(--bg-code);
               border: 1px solid var(--border); /* 白名单① 代码块 */
               border-radius: var(--radius-control);
               padding: var(--space-2); overflow: auto;
               font-size: var(--font-size-sm); white-space: pre-wrap; }
.preview .back { border: none; background: transparent;
                 color: var(--accent); cursor: pointer;
                 padding: 0 0 var(--space-2); }
.from-session { color: var(--fg-secondary);
                font-size: var(--font-size-sm); }
/* html 预览 iframe（M3 §4.2 akeel-preview；容器兜底 page 色、去描边） */
.html-frame { width: 100%; min-height: 240px; flex: 1; border: none;
              border-radius: var(--radius-control);
              background: var(--bg-page); }

/* ── 技能与连接器页（spec §4.4：卡片 chrome 面、图标砖、右上加号）── */
.skills-page { flex: 1; display: flex; flex-direction: column;
               gap: var(--space-3); padding: var(--space-4);
               min-height: 0; }
.skills-head { display: flex; align-items: center;
               gap: var(--space-3); }
.skills-head .back { display: inline-flex; align-items: center; gap: 4px;
                     border: none; background: transparent;
                     color: var(--accent); cursor: pointer; padding: 0; }
.skills-head h2 { font-size: var(--font-size-xl); margin: 0;
                  color: var(--fg-primary); }
.skills-tabs { display: flex; gap: var(--space-2); }
.skills-tabs .tab { background: transparent; border: none;
                    color: var(--fg-tertiary); cursor: pointer;
                    border-radius: var(--radius-control);
                    padding: var(--space-1) var(--space-3);
                    font-size: var(--font-size-md); }
.skills-tabs .tab:hover { color: var(--fg-primary); }
.skills-tabs .tab.active { background: var(--bg-raised);
                           color: var(--fg-primary); }
.skills-grid { display: grid; grid-template-columns: 1fr;
               gap: var(--space-2); overflow-y: auto; }
.skill-card { display: flex; align-items: center; gap: var(--space-3);
              background: var(--bg-chrome); border: none;
              border-radius: var(--radius-card); padding: var(--space-4);
              transition: background-color var(--dur-fast)
                          var(--ease-standard); }
.skill-card:hover { background: var(--bg-raised); }
/* 图标砖（spec §4.4）：48 方 r-control、按分区固定映射（复用语义色）；
   近白前景走主按钮 token（hex 红线） */
.skill-icon { width: 48px; height: 48px;
              border-radius: var(--radius-control);
              display: inline-flex; align-items: center;
              justify-content: center; color: var(--btn-primary-bg);
              flex-shrink: 0; }
.skill-icon.accent { background: var(--accent); }
.skill-icon.ok { background: var(--ok); }
.skill-icon.warn { background: var(--warn); }
.skill-main { flex: 1; min-width: 0; }
.skill-name { color: var(--fg-primary); font-size: var(--font-size-lg);
              font-weight: 600; display: flex; gap: var(--space-2);
              align-items: center; overflow: hidden;
              white-space: nowrap; }
.skill-tag { background: var(--bg-raised); color: var(--fg-secondary);
             border-radius: var(--radius-chip); padding: 1px 6px;
             font-size: var(--font-size-xs); font-weight: 400; }
.skill-desc { color: var(--fg-secondary); font-size: var(--font-size-sm);
              margin-top: var(--space-1); overflow: hidden;
              text-overflow: ellipsis; white-space: nowrap; }
.skill-add { width: 36px; height: 36px; border-radius: 50%;
             display: inline-flex; align-items: center;
             justify-content: center; background: var(--bg-raised);
             color: var(--fg-primary); border: none; cursor: pointer;
             flex-shrink: 0; }
.skill-add:hover { background: var(--bg-active); }
```

- [ ] **Step 5: main.tsx 导入序 + 删 styles.css**

`desktop/src/renderer/src/main.tsx` 导入区替换为：

```tsx
import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './tokens.css'
import './base.css'
import './layout.css'
import './components.css'
```

Run: `cd desktop && pnpm vitest run tests/css-files.test.ts tests/styles-guard.test.ts`
Expected: 全 PASS（守卫转绿：文件集齐 + 消费文件零 hex/零字号字面量）。

- [ ] **Step 6: 全量测试**

Run: `cd desktop && pnpm test && pnpm run typecheck`
Expected: 全绿。组件测试（jsdom）不依赖真 CSS，不受拆分影响；若 RightPanel/ChatApp 测试有断言 styles.css 内容的（不应有），就地改为行为断言。

> 中间态说明（勿当 bug 追）：Task 3 落地后、Task 4 落地前，旧根 div 仍是 `app shell3` 复合类，与新 `.app` 两行 grid 短暂叠加，页面视觉破损但测试不受影响——Task 3/4 背靠背落地；Task 4 后、Task 5 前，旧 `.input-row` 无规则且 textarea 失去 `flex:1`，composer 按钮换行降级但功能完好——Task 5 落地即恢复；Task 4 后、Task 12 前，顶条处于无品牌字标空窗（brand 已去、WindowChrome 品牌区未挂），属预期瞬态——Task 12 落地即恢复。

- [ ] **Step 7: Commit**

```bash
git add desktop/src/renderer/src/base.css desktop/src/renderer/src/layout.css desktop/src/renderer/src/components.css desktop/src/renderer/src/main.tsx desktop/tests/css-files.test.ts
git rm desktop/src/renderer/src/styles.css
git commit -m "feat(desktop): split styles.css into base/layout/components with final M4 values" -m "M4 spec sections 2/3/4: de-lining (chat-col borders removed, three columns chrome/page/page chrome), composer floating card r24, popover dual density 44/30 borderless, s-item full-width active bar, skill cards with icon bricks, scrollbar 4px capsule tokenized. Import order tokens-base-layout-components enforced by new css-files guard; hex/font-size guards now scan consumer set.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 4: 布局标记重构（.app grid / gate 外层 / TitleBar 去 brand）+ border 白名单守卫

**Files:**
- Modify: `desktop/src/renderer/src/App.tsx`
- Modify: `desktop/src/renderer/src/components/ChatApp.tsx:245`（根 div）
- Modify: `desktop/src/renderer/src/components/TitleBar.tsx`（去 brand + 注释更新）
- Modify: `desktop/tests/styles-guard.test.ts`（追加 border 白名单 + 滚动条守卫）

- [ ] **Step 1: 先落守卫（TDD 红）**

`desktop/tests/styles-guard.test.ts` 的 describe 内追加两个 it（其余不动）：

```ts
/** border 白名单（spec §2.4，M3 分隔线守卫的替代规则）：全消费 css
 *  仅这四个选择器可持描边。谓词：声明含 border、非 border-radius、
 *  非 box-sizing（border-box 是盒模型关键字，不是描边）、值非 none/0
 *  （复位与圆角不算描边——naive /border/ 行匹配会把全站圆角误判）。
 *  块注释先剥离：components.css 的守卫说明注释本身含「border」字样 */
const WHITELIST = new Set(['.modal pre', '.bubble.md pre', '.preview pre', '.sep'])

function judge(sel: string, chunk: string, bad: string[]): void {
  for (const part of chunk.split(';')) {
    const d = part.trim()
    if (!d || !d.includes('border') || d.includes('border-radius')) continue
    if (d.includes('box-sizing')) continue
    if (/:\s*(none|0)$/.test(d)) continue
    if (!WHITELIST.has(sel)) bad.push(`${sel} :: ${d}`)
  }
}

/** 逐行 tokenizer：先剥块注释再处理同行「选择器{声明」、单行规则、
 *  @media 头 */
function borderViolations(text: string): string[] {
  const bad: string[] = []
  let sel = ''
  const src = text.replace(/\/\*[\s\S]*?\*\//g, ' ')
  for (const raw of src.split('\n')) {
    let line = raw.trim()
    if (line.startsWith('@media')) line = line.replace(/^[^{]+\{/, '').trim()
    while (line) {
      const i = line.indexOf('{')
      const j = line.indexOf('}')
      if (i !== -1 && (j === -1 || i < j)) {
        sel = line.slice(0, i).trim()
        line = line.slice(i + 1).trim()
        continue
      }
      if (j !== -1) {
        judge(sel, line.slice(0, j), bad)
        line = line.slice(j + 1).trim()
        continue
      }
      judge(sel, line, bad)
      line = ''
    }
  }
  return bad
}

  it('border 白名单（spec §2.4；替代 M3 分隔线守卫）', () => {
    const css = CONSUMERS.map(read).join('\n')
    expect(borderViolations(css), '白名单外描边').toEqual([])
  })

  it('滚动条 4px 胶囊规则存在（spec §2.5）', () => {
    const base = read('base.css')
    expect(base).toMatch(/::-webkit-scrollbar\s*\{[^}]*width:\s*4px/)
    expect(base).toMatch(/::-webkit-scrollbar-thumb[^}]*var\(--scrollbar-thumb\)/)
  })
```

注意：上面两个 it 追加进现有 describe 块内；helper（WHITELIST/judge/borderViolations）放 describe 外与 HEX 同层。

Run: `cd desktop && pnpm vitest run tests/styles-guard.test.ts`
Expected: 全 PASS（Task 3 落的 CSS 已合规——本步是**验收门确认**，若红说明 Task 3 CSS 有漏网描边，修 CSS 而非放宽守卫）。

- [ ] **Step 2: App.tsx 加 .app grid 包装 + gate 外层**

`desktop/src/renderer/src/App.tsx` 全文替换：

```tsx
import { SidecarGate } from './components/SidecarGate'
import { ChatApp } from './components/ChatApp'
import { useAgentStore } from './stores/agentStore'

export default function App() {
  return (
    /* .app 两行 grid（layout.css）：行1 = 窗口 chrome 顶条（Task 12 前
       空壳占位，drag 区已生效），行2 = gate/shell3。WindowChrome 挂
       gate 外层（spec §2.2）：sidecar 引导期也保有顶条与拖拽区 */
    <div className="app">
      <div className="window-chrome" />
      <SidecarGate>
        {(port) => <ChatApp store={useAgentStore} port={port} />}
      </SidecarGate>
    </div>
  )
}
```

- [ ] **Step 3: ChatApp 根 div 去 .app 类**

`desktop/src/renderer/src/components/ChatApp.tsx:245`：

```tsx
// 原：<div className="app shell3">
<div className="shell3">
```

- [ ] **Step 4: TitleBar 去 brand**

`desktop/src/renderer/src/components/TitleBar.tsx`：删除 `<b className="brand">AgentKeel</b>` 行，文件头注释改为：

```tsx
/** 中栏 header（M4 spec §2.3/§6.4）：去线去 brand 降级为内容级——
 *  会话标题 + 徽章 + 连接状态点。品牌落位窗口 chrome 顶条（WindowChrome）；
 *  旧「系统边框，不自绘窗口控制」决策已被 M4 spec §0 D6 显式推翻
 *  （titleBarOverlay 路线，OS 绘制窗口控制，零新增 IPC 面） */
```

- [ ] **Step 5: 全量测试**

Run: `cd desktop && pnpm test && pnpm run typecheck`
Expected: 全绿。ChatApp.test 若断言根元素类名 `app shell3` 则改断言 `shell3`；SidecarGate.test 不受影响（gate 结构未动）。非 Windows dev 机上顶条是 40px 空条、无 OS 控件，属预期（spec §0 D3：darwin hiddenInset / linux 默认 frame 兜底），live 验收在 win32 上做。

- [ ] **Step 6: Commit**

```bash
git add desktop/src/renderer/src/App.tsx desktop/src/renderer/src/components/ChatApp.tsx desktop/src/renderer/src/components/TitleBar.tsx desktop/tests/styles-guard.test.ts
git commit -m "feat(desktop): two-row app grid with chrome placeholder, de-branded titlebar, border whitelist guard" -m "M4 spec sections 2.2/2.3/2.4: app/shell3 compound div split, WindowChrome mounts outside SidecarGate (drag strip alive during boot), gate height yields 40px, brand moves to window chrome (task 12), titlebar demoted to content header. Border whitelist guard replaces M3 divider guard per spec section 1.5 supersession; scrollbar rule guard added.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Chunk 2: Composer 重构

### Task 5: Composer 两行结构 + 圆形发送钮 + aria 锚点

**Files:**
- Modify: `desktop/src/renderer/src/components/Composer.tsx`
- Modify: `desktop/src/renderer/src/components/Composer.test.tsx`（受影响断言）

- [ ] **Step 1: 重构 Composer 返回结构**

`Composer.tsx` 的 return 块（167-255 行区间）替换为（import 区追加 lucide）：

```tsx
import { ArrowUp, ChevronDown, Plus, Square } from 'lucide-react'
```

```tsx
  return (
    <div className={hero ? 'composer hero-composer' : 'composer'}>
      <textarea
        value={draft}
        onChange={(e) => {
          if (hist.index !== -1) setHist(historyReset()) // 编辑脱离历史态
          sessionStore.getState().setDraft(activeId, e.target.value)
        }}
        onKeyDown={onKeyDown}
        placeholder="描述你的任务，/ 可调用技能，Shift+Enter 换行"
      />
      {attachments.length > 0 && (
        <div className="att-row">
          {attachments.map((a) => (
            <span className="chip" key={a.path} title={`${a.path}（以文本读入）`}>
              {a.name}
              <button
                className="chip-x"
                aria-label={`移除 ${a.name}`}
                onClick={() => useUiStore.getState().removeAttachment(a.path)}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}
      {/* 下行工具栏（spec §3.2）：＋/模式/模型 ghost + 尾部圆形发送。
          弹层锚点随钮移动，fixed 定位不受容器变化影响 */}
      <div className="composer-toolbar">
        <button
          ref={plusRef}
          className="add"
          aria-label="添加附件"
          onClick={() => setMenu(menu === 'plus' ? null : 'plus')}
        >
          <Plus size={18} strokeWidth={1.75} />
        </button>
        <Popover anchor={plusRef} open={menu === 'plus'} onClose={close}
                 testId="plus-menu">
          <button role="menuitem" onClick={pickFiles}>添加文件…</button>
        </Popover>
        <button
          ref={modeRef}
          className="ctl"
          disabled={busy}
          onClick={() => setMenu(menu === 'mode' ? null : 'mode')}
        >
          模式：{routeMode === '' ? '跟随全局' : routeMode}
          <ChevronDown size={14} strokeWidth={1.75} />
        </button>
        <Popover anchor={modeRef} open={menu === 'mode'} onClose={close}
                 testId="mode-menu" placement="top-start">
          {optionList(routeMode, selectorLists.routeModes,
            (v) => useUiStore.getState().setRouteMode(v))}
        </Popover>
        <button
          ref={modelRef}
          className="ctl"
          disabled={busy}
          onClick={() => setMenu(menu === 'model' ? null : 'model')}
        >
          模型：{profile === '' ? '跟随全局' : profile}
          <ChevronDown size={14} strokeWidth={1.75} />
        </button>
        <Popover anchor={modelRef} open={menu === 'model'} onClose={close}
                 testId="model-menu" placement="top-start">
          {optionList(profile, selectorLists.availableProfiles,
            (v) => useUiStore.getState().setProfile(v))}
        </Popover>
        <span className="spacer" />
        {busy ? (
          <button
            className="round-btn stop-btn"
            aria-label="停止"
            onClick={() =>
              void cancelTurn().then((res) => {
                if (!res.ok) {
                  useUiStore.getState().setSendError(`取消失败：${res.detail}`)
                }
              })
            }
          >
            <Square size={18} strokeWidth={1.75} />
          </button>
        ) : (
          <button
            className="round-btn send-btn"
            aria-label="发送"
            disabled={!draft.trim()}
            onClick={() => void send()}
          >
            <ArrowUp size={18} strokeWidth={1.75} />
          </button>
        )}
      </div>
      {sendError && <div className="send-error">{sendError}</div>}
    </div>
  )
```

要点：①上行 textarea（透明无边框已由 CSS 承接）；②att-row 仅在有附件时渲染（无附件零占位）；③＋ 钮移入工具栏（plus-menu testid 不动）；④模式/模型钮加 ChevronDown；⑤发送/停止变圆形 aria 钮——**可访问名「发送」「停止」维持**（Composer.test 与 e2e 的 `{ name: '发送' }` 定位不受影响）。「添加附件」是 §5.4 原则（icon-only 必带 aria-label）派生的计划级锚点——批末台账把该行补进 spec §5.4 表保持权威一致。

- [ ] **Step 2: 适配 Composer.test**

Run: `cd desktop && pnpm vitest run src/renderer/src/components/Composer.test.tsx`
Expected: 可能红在 ①以文本「＋」定位 add 钮的断言（改 `getByRole('button', { name: '添加附件' })`）②断言 .input-row/att-row 结构的断言（改 .composer-toolbar）③「发送」名定位应仍绿。逐条按新结构修断言，不删测试。

- [ ] **Step 3: 全量测试**

Run: `cd desktop && pnpm test`
Expected: 全绿（实测 ChatApp.test 无「＋」定位；其 ⚓ 触发钮文本断言由 Task 7 负责适配）。

- [ ] **Step 4: Commit**

```bash
git add desktop/src/renderer/src/components/Composer.tsx desktop/src/renderer/src/components/Composer.test.tsx
git commit -m "feat(desktop): composer two-row toolbar with circular send button" -m "M4 spec section 3.2: textarea on top row, toolbar row with plus/mode/model ghost buttons and chevrons, 36px circular send (ArrowUp, aria-label 发送) and stop (Square, aria-label 停止) buttons. Attachments row renders only when non-empty; accessible names pinned per spec section 5.4 so name-based locators survive.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 6: 消息操作栏（MsgActions 复制钮）

**Files:**
- Modify: `desktop/src/renderer/src/components/ConversationView.tsx`
- Modify: `desktop/src/renderer/src/components/components.test.tsx`（新增复制行为测试）

- [ ] **Step 1: 先写测试（TDD 红）**

`components.test.tsx` 追加（describe 与该文件现有渲染工具同层；MsgActions 从 ConversationView 具名导出）：

```tsx
import { MsgActions } from './ConversationView'

describe('MsgActions 消息复制栏（M4 spec §3.4）', () => {
  it('点击复制写入剪贴板并短暂切换 Check 图标后还原', async () => {
    vi.useFakeTimers()
    try {
      const writeText = vi.fn().mockResolvedValue(undefined)
      Object.assign(navigator, { clipboard: { writeText } })
      // 本文件无 afterEach(cleanup) 且 vitest 无 globals/setupFiles，
      // RTL 自动清理不激活、上方用例的「复制」钮残留在 body——
      // render 解构出的 getByRole 也绑 body（baseElement 兜底），必须
      // 用 within(container) 圈定本组件，防撞残留钮
      const { container } = render(<MsgActions content="hello world" />)
      await fireEvent.click(within(container).getByRole('button', { name: '复制' }))
      expect(writeText).toHaveBeenCalledWith('hello world')
      expect(within(container).getByRole('button', { name: '复制' })).toBeTruthy() // aria 不变
      act(() => { vi.advanceTimersByTime(200) }) // --dur-base 后还原（spec §3.4）
      expect(container.querySelector('svg.lucide-copy')).toBeTruthy() // 已切回 Copy
    } finally {
      vi.useRealTimers() // 本文件其余用例走 userEvent，假定时器泄漏会误伤
    }
  })
})
```

（import 与该文件既有 `./ConversationView` 导入行合并或并列均可；`fireEvent/render/screen` 已在，`within` 与 `act` 需新增，统一从 `@testing-library/react` 导入——与 Composer.test.tsx/ChatApp.test.tsx 同惯用法；jsdom 无 `navigator.clipboard`，`Object.assign` mock 全文件独占无冲突。`.then` 里的 `setCopied` 在 act 外触发属无害告警，勿据此改断言读 copied 态 DOM。`svg.lucide-copy` 依赖 lucide-react 默认类名 `lucide lucide-copy`（Check 为 `lucide-check`）——裸 `svg` 断言无法区分图标，此断言才真正校验「还原」行为。）

Run: `cd desktop && pnpm vitest run src/renderer/src/components/components.test.tsx`
Expected: FAIL（MsgActions 未导出）。

- [ ] **Step 2: 实现 MsgActions**

`ConversationView.tsx`：import 区追加 `import { Check, Copy } from 'lucide-react'`；在 DoneMessage 定义前新增：

```tsx
const COPY_RESET_MS = 200 // = --dur-base（spec §3.4 还原口径）

/** 消息操作栏（M4 spec §3.4）：AI 定稿消息下方唯一真实可用钮。
 *  只做复制（赞/踩/重生成无行为支撑，YAGNI）；成功后短暂切 Check 还原 */
export function MsgActions({ content }: { content: string }) {
  const [copied, setCopied] = useState(false)
  const onCopy = (): void => {
    void navigator.clipboard.writeText(content).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), COPY_RESET_MS)
    })
  }
  return (
    <div className="msg-actions">
      <button className="icon-btn" aria-label="复制" title="复制" onClick={onCopy}>
        {copied
          ? <Check size={16} strokeWidth={1.75} />
          : <Copy size={16} strokeWidth={1.75} />}
      </button>
    </div>
  )
}
```

DoneMessage 的 assistant 分支在 bubble 后挂 `<MsgActions content={item.content} />`：

```tsx
  return (
    <div className="msg assistant" data-kind="message">
      <div className="who">Agent</div>
      <div className="bubble md">
        <ReactMarkdown>{item.content}</ReactMarkdown>
      </div>
      <MsgActions content={item.content} />
    </div>
  )
```

流式槽不挂操作栏（在飞内容不可复制定稿语义）。

- [ ] **Step 3: 测试转绿 + 全量**

Run: `cd desktop && pnpm test`
Expected: 全绿。

- [ ] **Step 4: Commit**

```bash
git add desktop/src/renderer/src/components/ConversationView.tsx desktop/src/renderer/src/components/components.test.tsx
git commit -m "feat(desktop): message actions with real copy button" -m "M4 spec section 3.4: assistant finalized messages get a single copy action (clipboard write, brief Check swap then revert after --dur-base (200ms)). Streaming slots and user bubbles carry no actions; thumbs/regenerate omitted per YAGNI (no backing behavior).

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Chunk 3: 组件套皮（SessionList / SkillsPage）

### Task 7: SessionList 套皮（新会话 ghost / 触发钮 / 菜单 44 密度 + 版本辅助 / about-card）

**Files:**
- Modify: `desktop/src/renderer/src/components/SessionList.tsx`
- Modify: `desktop/src/renderer/src/components/SessionList.test.tsx`（受影响断言）
- Modify: `desktop/src/renderer/src/components/ChatApp.test.tsx`（:665/:681 触发钮文本定位，spec §7.1 点名）

- [ ] **Step 1: 重构 SessionList**

import 区追加 `import { Anchor, ChevronDown, Info, Puzzle, Plus, Settings } from 'lucide-react'`。JSX 变更点：

新会话钮（27 行）：

```tsx
<button className="new-session" aria-label="新会话" onClick={onNew}>
  <Plus size={16} strokeWidth={1.75} />
  新会话
</button>
```

触发钮（49-55 行）：

```tsx
<button
  ref={menuBtnRef}
  className="app-menu-btn"
  aria-label="AgentKeel 菜单"
  onClick={() => { setAboutOpen(false); setMenuOpen((o) => !o) }}
>
  <Anchor size={18} strokeWidth={1.75} />
  AgentKeel
  <ChevronDown size={14} strokeWidth={1.75} className="chev" />
</button>
```

app-menu 三项（59-71 行）——图标 + 右辅助版本（行高 44 密度由 CSS `.app-menu .popover button` 承接）：

```tsx
<button role="menuitem" disabled title="后续批次接入">
  <Settings size={18} strokeWidth={1.75} />
  设置
</button>
<button
  role="menuitem"
  disabled={busy}
  title={busy ? '任务执行中暂不可进' : undefined}
  onClick={() => { setMenuOpen(false); onOpenSkills() }}
>
  <Puzzle size={18} strokeWidth={1.75} />
  技能与连接器
</button>
<button role="menuitem"
        onClick={() => { setMenuOpen(false); setAboutOpen(true) }}>
  <Info size={18} strokeWidth={1.75} />
  关于
  <span className="menu-extra">{APP_VERSION}</span>
</button>
```

about-card（76-80 行）：

```tsx
<div className="about-card" data-testid="about-card">
  <div className="about-name">
    <Anchor size={16} strokeWidth={1.75} />
    AgentKeel
  </div>
  <div className="about-version">版本 {APP_VERSION}</div>
  <button role="menuitem" onClick={() => setAboutOpen(false)}>关闭</button>
</div>
```

要点：aria 锚点 = spec §5.4 表（`新会话`/`AgentKeel 菜单`）；菜单项文本（设置/技能与连接器/关于）不变——e2e `has-text("技能与连接器")` 定位不破；APP_VERSION 已在 import（6 行）。关于行加 menu-extra 版本辅助后可访问名变为「关于 {APP_VERSION}」——现有正则定位 `/关于/` 不受影响，未来勿对该行用精确名定位。

- [ ] **Step 2: 适配 SessionList.test**

Run: `cd desktop && pnpm vitest run src/renderer/src/components/SessionList.test.tsx`
Expected: 红點在以 `＋ 新会话`/`⚓ AgentKeel ▾` 文本定位的断言 → 改 `getByRole('button', { name: '新会话' })` / `getByRole('button', { name: 'AgentKeel 菜单' })`；菜单项文本断言应仍绿。

另 `ChatApp.test.tsx:665` 与 `:681` 以 `getByText('⚓ AgentKeel ▾')` 点击触发钮——两处同改为 `getByRole('button', { name: 'AgentKeel 菜单' })`（spec §7.1 点名的组件测试更新点，归本任务）。

- [ ] **Step 3: 全量 + Commit**

Run: `cd desktop && pnpm test`
Expected: 全绿（SessionList.test 与 ChatApp.test 均已在 Step 2 适配）。

```bash
git add desktop/src/renderer/src/components/SessionList.tsx desktop/src/renderer/src/components/SessionList.test.tsx desktop/src/renderer/src/components/ChatApp.test.tsx
git commit -m "feat(desktop): session list reskin with lucide icons and 44-density app menu" -m "M4 spec sections 4.1/4.2/5.4: ghost new-session button with Plus, anchor trigger with chevron (aria-label AgentKeel 菜单), menu items with icons and version info on the About row, about-card with anchor glyph. Text labels unchanged so has-text locators keep working.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 8: SkillsPage 套皮（图标砖 + 加号钮）

**Files:**
- Modify: `desktop/src/renderer/src/components/SkillsPage.tsx`
- Modify: `desktop/src/renderer/src/components/SkillsPage.test.tsx`（受影响断言）

- [ ] **Step 1: 重构数据与卡片**

`SkillsPage.tsx`：import 区追加 `import { FileText, Globe, Plug, Plus, Search } from 'lucide-react'`。SKILLS 数据带图标与分区色：

```tsx
const SKILLS = [
  { name: '网页阅读', tag: '已内置', icon: Globe, tone: 'ok',
    desc: '抓取并解析网页正文（占位文案，后续批次接入真实技能）' },
  { name: '文档解析', tag: '规划中', icon: FileText, tone: 'ok',
    desc: 'PDF/Word 等格式转文本（占位文案）' },
  { name: '代码检索', tag: '规划中', icon: Search, tone: 'ok',
    desc: '工作区内语义搜索（占位文案）' }
]
```

skills tab 卡片渲染（44-54 行区间）：

```tsx
{SKILLS.map((s) => (
  <div className="skill-card" key={s.name}>
    <span className={`skill-icon ${s.tone}`} aria-hidden>
      <s.icon size={24} strokeWidth={1.75} />
    </span>
    <div className="skill-main">
      <div className="skill-name">
        {s.name}
        <span className="skill-tag">{s.tag}</span>
      </div>
      <div className="skill-desc">{s.desc}</div>
    </div>
    <button className="skill-add" aria-label="添加">
      <Plus size={18} strokeWidth={1.75} />
    </button>
  </div>
))}
```

connectors 空态卡（56-60 行区间）——连接器分区 warn 砖、无加号：

```tsx
<div className="skill-card" data-testid="connectors-empty">
  <span className="skill-icon warn" aria-hidden>
    <Plug size={24} strokeWidth={1.75} />
  </span>
  <div className="skill-main">
    <div className="skill-name">暂无连接器</div>
    <div className="skill-desc">后续批次接入</div>
  </div>
</div>
```

要点：`tone` 值（ok/warn/accent）= CSS `.skill-icon.ok/.warn/.accent` 类名，分区固定映射（spec §4.4，复用语义色不新增 token）；加号钮 aria 锚点按 §5.4 钉为「添加」（三卡同名，当前无定位消费方——未来出现消费方时必须 `getAllByRole` 或按卡片 scope 定位，精确名 `getByRole` 会 strict-mode 撞多元素）；testid 冻结不动。

- [ ] **Step 2: 适配 SkillsPage.test + 全量**

Run: `cd desktop && pnpm vitest run src/renderer/src/components/SkillsPage.test.tsx && pnpm test`
Expected: 文本断言（卡名/tag/描述/testid）应仍绿；如断言卡片 DOM 结构则适配新层级（SkillsPage.test.tsx 大概率零改动——Files 标 Modify 以防万一）。

- [ ] **Step 3: Commit**

```bash
git add desktop/src/renderer/src/components/SkillsPage.tsx desktop/src/renderer/src/components/SkillsPage.test.tsx
git commit -m "feat(desktop): skills page cards with icon bricks and add buttons" -m "M4 spec section 4.4: 48px icon bricks with per-section fixed color mapping reusing semantic tokens (skills=ok, connectors=warn), title column lg semibold with one-line desc, circular add button on the right. Static data only; no stats row per YAGNI.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Chunk 4: 图标收尾 + emoji 守卫 + 选择器收口

### Task 9: ApprovalModal/ToolCard/思考条 emoji 清零 + 黑名单守卫

**Files:**
- Modify: `desktop/src/renderer/src/components/ApprovalModal.tsx`（🔒→Lock）
- Modify: `desktop/src/renderer/src/components/ToolCard.tsx`（🔧→Wrench）
- Modify: `desktop/src/renderer/src/components/ConversationView.tsx`（stripContent 去 🔧 前缀 + 注释清理；落地时 🔧 注释在 :15 附近——Task 6 加 lucide import 后原 :14 顺移一行）
- Modify: `desktop/src/renderer/src/components/Composer.tsx`（JSDoc ＋ 残留清理；落地时在 :22/:24 附近——Task 5 加 lucide import 后原 :21/:23 各顺移一行）
- Modify: `desktop/src/renderer/src/components/components.test.tsx`（stripContent 断言去 🔧）
- Create: `desktop/tests/emoji-guard.test.ts`

- [ ] **Step 1: 先落守卫（TDD 红）**

`desktop/tests/emoji-guard.test.ts`：

```ts
// @vitest-environment node
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// emoji 黑名单守卫（M4 spec §5.3）：图标一律 lucide-react，禁表情图形
// emoji 当 UI chrome。口径（spec §5.3）：黑名单=表情图形类；排版符号
// （● × ↑ ↓ ← ▶ ☑ ◻ 等）不在批内范围。扫描 renderer 源码 ts/tsx，
// 排除 *.test.*（fixture 不在扫描范围）与 applyEvent.ts（时间线消息
// 正文属内容层——spec §5.3 范围排除，架构「无业务逻辑改动」保持）。
const ROOT = fileURLToPath(new URL('../src/renderer/src', import.meta.url))
const BLACKLIST = ['⚓', '⚙', '🧩', 'ℹ', '＋', '🔒', '🔧', '❌', '✅', '🚀', '💡']

function walk(dir: string): string[] {
  const out: string[] = []
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) out.push(...walk(p))
    else if (/\.(ts|tsx)$/.test(name) && !/\.test\./.test(name)) out.push(p)
  }
  return out
}

describe('emoji 黑名单守卫（spec §5.3）', () => {
  it('renderer 源码零黑名单 emoji（下限集，盘点后只增不减）', () => {
    const hits: string[] = []
    for (const f of walk(ROOT)) {
      if (f.endsWith('applyEvent.ts')) continue
      const text = readFileSync(f, 'utf8')
      for (const e of BLACKLIST) if (text.includes(e)) hits.push(`${f}: ${e}`)
    }
    expect(hits, '发现黑名单 emoji').toEqual([])
  })
})
```

Run: `cd desktop && pnpm vitest run tests/emoji-guard.test.ts`
Expected: FAIL，命中清单应覆盖：ApprovalModal.tsx（🔒）、ToolCard.tsx（🔧，源码 2 处）、ConversationView.tsx（注释 🔧 + 源码 🔧 各 1 处，:15/:29 附近——Task 6 加 import 后顺移）、Composer.tsx（注释 ＋×2，:22/:24 附近——Task 5 只换了 JSX，JSDoc 残留归本任务）。（前置假设：Task 5/7 已清 Composer JSX 与 SessionList 层的 emoji——若单独跑本守卫于全批之前，命中清单会多出那几处，属正常。）残留即本任务处理对象。

- [ ] **Step 2: ApprovalModal 🔒→Lock**

import 区追加 `import { Lock } from 'lucide-react'`；25 行改：

```tsx
<h3 style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '0 0 8px' }}>
  <Lock size={18} strokeWidth={1.75} />
  请求执行：{payload.name}
</h3>
```

（若组件测试断言 header 文本含 🔒，改为断言文本 `请求执行：`。）

- [ ] **Step 3: ToolCard 🔧→Wrench**

```tsx
import { Wrench } from 'lucide-react'
```

summary 改图标+文本结构（CSS `.tool summary` 已是 flex）：

```tsx
  const summary = running
    ? `${tool.name}（执行中…）`
    : `${tool.name}（${((tool.duration_ms ?? 0) / 1000).toFixed(1)}s${tool.ok ? '' : ' · 失败'}）`
  return (
    <details className={`tool ${tool.ok === false ? 'fail' : ''}`}
             data-kind="tool"
             open={!running && tool.ok === false}>
      <summary>
        <Wrench size={14} strokeWidth={1.75} />
        {summary}
      </summary>
```

（snippet 只示意 summary 行的改法——`data-kind="tool"`、`open={!running && tool.ok === false}`、`.body`/`.args`/`.res` 渲染等其余部分原样保留，不做整块替换。）

components.test.tsx 的 stripContent 纯函数断言（该 describe 无渲染，`s` 是字符串）同步去前缀：:206 `expect(s).toContain('🔧 write_file')` → `toContain('write_file')`；:225 `expect(s).toBe('🔧 write_file {}')` → `toBe('write_file {}')`；:201 用例标题里的 🔧 一并去掉。DOM 层用例（:229-243）只断言 `list_dir`，无需改。

- [ ] **Step 4: stripContent 去 🔧 前缀 + 注释残留清理**

`ConversationView.tsx` 的 stripContent（思考条是纯文本槽，图标进不去——去前缀是最小改）：

```tsx
    return `${t.name} ${brief}`
```

（`▶ 步骤名` 的 ▶ 是排版符号不在黑名单，保留。）stripContent 相关单测断言同步去 🔧。

守卫是裸文本扫描、注释同算违规——注释里的黑名单字样一并清：`ConversationView.tsx`（Task 6 后 :15 附近）JSDoc 的「🔧 name 参数摘要」改为「工具卡 name 参数摘要」；`Composer.tsx`（Task 5 后 :22/:24 附近）JSDoc 的两处「＋」改为「加号钮」。applyEvent.test.ts 的 ❌ fixture 不动（spec §5.3 范围排除）。

- [ ] **Step 5: 守卫转绿 + 全量**

Run: `cd desktop && pnpm vitest run tests/emoji-guard.test.ts && pnpm test`
Expected: 守卫 PASS；全量绿（若 ChatApp.test/components.test 残留 emoji 文本断言，同法适配）。

- [ ] **Step 6: Commit**

```bash
git add desktop/src/renderer/src/components/ApprovalModal.tsx desktop/src/renderer/src/components/ToolCard.tsx desktop/src/renderer/src/components/ConversationView.tsx desktop/src/renderer/src/components/Composer.tsx desktop/src/renderer/src/components/components.test.tsx desktop/tests/emoji-guard.test.ts
git commit -m "feat(desktop): purge blacklist emojis, add emoji guard test" -m "M4 spec sections 5.2/5.3: approval modal lock icon, tool cards wrench icon, thinking strip drops the wrench text prefix (pure-text slot). Guard scans renderer sources excluding *.test.* and applyEvent.ts (timeline content layer out of scope); blacklist floor per spec, typographic symbols explicitly out of scope.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 10: e2e 选择器更新 + 全量收口

**Files:**
- Modify: `desktop/tests/e2e/smoke.e2e.spec.ts`（3 处定位式）

- [ ] **Step 1: 更新三处文本定位**

在 smoke.e2e.spec.ts 中定位并替换（行号以 grep 实测为准）：

1. `getByRole('button', { name: '＋ 新会话' })` → `getByRole('button', { name: '新会话' })`
2. `getByText('⚓ AgentKeel ▾')` → `getByRole('button', { name: 'AgentKeel 菜单' })`
   （**勿用**裸 `getByText('AgentKeel')`——顶条品牌字标会双匹配 strict-mode 失败）
3. `{ name: '发送' }` 两处：维持不动（aria 锚点已钉）。

另 grep 文件内其余 emoji/旧文本残留（`＋`/`⚓`）一并清理。

- [ ] **Step 2: e2e 串行验证（唯一允许跑 e2e 的两任务之一）**

Run: `cd desktop && pnpm run e2e`
Expected: 全绿（build + playwright 串行）。若窗口尺寸断言（如 1100 断点）受 260/320 宽度影响，修断言数值而非回退宽度 token。

- [ ] **Step 3: 全量 vitest + typecheck**

Run: `cd desktop && pnpm test && pnpm run typecheck`
Expected: 全绿。

- [ ] **Step 4: Commit**

```bash
git add desktop/tests/e2e/smoke.e2e.spec.ts
git commit -m "test(desktop): update e2e text locators to aria anchors" -m "M4 spec section 7.1: plus-session and anchor-trigger locators move to role/name queries per the section 5.4 anchor table; send locators unchanged (accessible name pinned). testids untouched per red line 4.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Chunk 5: 窗口 chrome 集成 + 批末收口

### Task 11: buildWindowOptions + Menu null + devtools 补注册

**Files:**
- Create: `desktop/src/main/windowOptions.ts` + `desktop/src/main/windowOptions.test.ts`
- Modify: `desktop/src/main/index.ts`（47-60 行 BrowserWindow 选项、import、Menu、devtools）

- [ ] **Step 1: 先写测试（TDD 红）**

`desktop/src/main/windowOptions.test.ts`：

```ts
// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { buildWindowOptions } from './windowOptions'

// 三平台窗口选项分支（M4 spec §6.1）：纯函数抽出便于主进程 vitest
// （先例 previewHandler.test）。overlay 字面量与 tokens --bg-chrome
// 人工锚定（overlay 不支持 CSS 变量，spec §6.1 注释要求）
describe('buildWindowOptions 三平台分支（M4 spec §6.1）', () => {
  it('win32：hidden + overlay 40px', () => {
    const o = buildWindowOptions('win32')
    expect(o.titleBarStyle).toBe('hidden')
    expect(o.titleBarOverlay).toMatchObject({ height: 40 })
  })

  it('darwin：hiddenInset 无 overlay', () => {
    const o = buildWindowOptions('darwin')
    expect(o.titleBarStyle).toBe('hiddenInset')
    expect(o.titleBarOverlay).toBeUndefined()
  })

  it('linux：默认 frame 兜底', () => {
    const o = buildWindowOptions('linux')
    expect(o.titleBarStyle).toBeUndefined()
    expect(o.titleBarOverlay).toBeUndefined()
  })

  it('三平台共同安全基线不回退（M2 §3.3）', () => {
    for (const p of ['win32', 'darwin', 'linux'] as const) {
      const o = buildWindowOptions(p)
      expect(o.webPreferences).toMatchObject({
        sandbox: true, contextIsolation: true, nodeIntegration: false
      })
    }
  })
})
```

Run: `cd desktop && pnpm vitest run src/main/windowOptions.test.ts`
Expected: FAIL（模块不存在）。

- [ ] **Step 2: 实现 windowOptions.ts**

`desktop/src/main/windowOptions.ts`：

```ts
import { join } from 'node:path'
import type { BrowserWindowConstructorOptions } from 'electron'

/** 窗口选项按平台分支（M4 spec §6.1 纯函数）。
 *  win32 走 titleBarOverlay：窗口控制由 OS 绘制与处理——零新增 IPC 面
 *  （比 WorkBuddy 全自绘更小的安全面，spec §0 D6）；overlay 色不支持
 *  CSS 变量，字面量与 tokens.css --bg-chrome(#1e1e1e)/--fg-primary(#e4e4e4)
 *  人工锚定。linux 无 overlay 机制，维持默认 frame 兜底。 */
export function buildWindowOptions(
  platform: NodeJS.Platform
): BrowserWindowConstructorOptions {
  const base: BrowserWindowConstructorOptions = {
    width: 1200,
    height: 800,
    minWidth: 900,
    minHeight: 600,
    title: 'AgentKeel',
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      // 三开关显式写——默认值虽同，显式是安全基线的自文档（M2 spec §3.3）
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false
    }
  }
  if (platform === 'win32') {
    return {
      ...base,
      titleBarStyle: 'hidden',
      // #1e1e1e=--bg-chrome / #d8d8d8≈--fg-primary 调亮一档（WCO 图标）
      titleBarOverlay: { color: '#1e1e1e', symbolColor: '#d8d8d8', height: 40 }
    }
  }
  if (platform === 'darwin') return { ...base, titleBarStyle: 'hiddenInset' }
  return base
}
```

Run: `cd desktop && pnpm vitest run src/main/windowOptions.test.ts`
Expected: PASS。

- [ ] **Step 3: index.ts 消费 + Menu null + devtools**

`desktop/src/main/index.ts`：

① import 区：`electron` 具名导入加 `Menu`；追加 `import { buildWindowOptions } from './windowOptions'`。

② `sessionToken` 声明附近（16 行后）加：

```ts
// 去英文默认菜单（M4 spec §6.2）：应用菜单整体移除；devtools 快捷键在
// createWindow 内 !app.isPackaged 分支补注册（打包版不注册）
Menu.setApplicationMenu(null)
```

③ createWindow 内 47-60 行的 `new BrowserWindow({...})` 整块替换为：

```ts
  const w = new BrowserWindow(buildWindowOptions(process.platform))
```

④ createWindow 内（setWindowOpenHandler 之前）追加 devtools 补注册：

```ts
  // 默认菜单已移除，devtools 快捷键补注册（仅 dev；spec §6.2）
  if (!app.isPackaged) {
    w.webContents.on('before-input-event', (e, input) => {
      if (input.type !== 'keyDown') return
      const isDevtools = input.key === 'F12' ||
        (input.control && input.shift && input.key.toLowerCase() === 'i')
      if (isDevtools) {
        w.webContents.toggleDevTools()
        e.preventDefault()
      }
    })
  }
```

红线自检：setWindowOpenHandler / will-navigate / url-gate / preload 逻辑零改动（仅 BrowserWindow 选项来源变化）。

- [ ] **Step 4: 全量 + Commit**

Run: `cd desktop && pnpm test && pnpm run typecheck`
Expected: 全绿（窗口选项来源变化不影响主进程/渲染进程任何现有测试）。

```bash
git add desktop/src/main/windowOptions.ts desktop/src/main/windowOptions.test.ts desktop/src/main/index.ts
git commit -m "feat(desktop): platform window options with titleBarOverlay, drop default menu" -m "M4 spec sections 6.1/6.2: buildWindowOptions pure function (win32 hidden+overlay 40px anchored to bg-chrome, darwin hiddenInset, linux default frame), consumed by createWindow. Application menu removed entirely; devtools shortcut re-registered via before-input-event in non-packaged builds only. Security gates untouched; zero new IPC.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 12: WindowChrome 组件 + 挂载 + mount 测试

**Files:**
- Create: `desktop/src/renderer/src/components/WindowChrome.tsx` + 同目录 `WindowChrome.test.tsx`
- Modify: `desktop/src/renderer/src/App.tsx`（占位空壳换真组件）

- [ ] **Step 1: 先写测试（TDD 红）**

`desktop/src/renderer/src/components/WindowChrome.test.tsx`：

```tsx
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { WindowChrome } from './WindowChrome'

// 窗口 chrome 顶条（M4 spec §6.3）：品牌三件套 + 版本号；零交互控件
// （drag 区语义纯粹，窗口控制全归 OS overlay——spec §6.5 零 IPC）
describe('WindowChrome（M4 spec §6.3）', () => {
  it('渲染 Anchor 图标 + AgentKeel 字标 + 版本号', () => {
    render(<WindowChrome />)
    expect(screen.getByText('AgentKeel')).toBeTruthy()
    expect(document.querySelector('.window-chrome svg')).not.toBeNull()
    expect(document.querySelector('.brand-version')?.textContent)
      .toBeTruthy() // vitest 无 define → APP_VERSION 兜底 'dev'
  })
})
```

Run: `cd desktop && pnpm vitest run src/renderer/src/components/WindowChrome.test.tsx`
Expected: FAIL（组件不存在）。

- [ ] **Step 2: 实现 WindowChrome.tsx**

```tsx
import { Anchor } from 'lucide-react'
import { APP_VERSION } from '../version'

/** 窗口 chrome 顶条（M4 spec §6.3）：drag 区 + 品牌锚点 + 版本号。
 *  品牌唯一落位在此（SessionList 不再设品牌区，防双品牌同屏）；
 *  右上留白给 WCO 控制钮（内容禁入右上 ~150px）；零交互控件零 IPC——
 *  窗口控制全归 OS overlay（spec §6.5）。图标色走 CSS currentColor
 *  （lucide 默认 stroke=currentColor，var() 不能进 SVG 属性） */
export function WindowChrome() {
  return (
    <header className="window-chrome">
      <Anchor size={16} strokeWidth={1.75} aria-hidden />
      <span className="brand-name">AgentKeel</span>
      <span className="brand-version">{APP_VERSION}</span>
    </header>
  )
}
```

Run: `cd desktop && pnpm vitest run src/renderer/src/components/WindowChrome.test.tsx`
Expected: PASS。

- [ ] **Step 3: App.tsx 挂载**

App.tsx：追加 `import { WindowChrome } from './components/WindowChrome'`；`<div className="window-chrome" />` 占位行替换为 `<WindowChrome />`（exact-match 编辑以该占位行为 old_string 锚点）；同时把 App.tsx grid 注释里的「Task 12 前 / 空壳占位」字样更新为「WindowChrome，spec §6.3」。

- [ ] **Step 4: 全量 + Commit**

Run: `cd desktop && pnpm test && pnpm run typecheck`
Expected: 全绿（WindowChrome mount 测试通过；组件测试不受顶条挂载影响）。

```bash
git add desktop/src/renderer/src/components/WindowChrome.tsx desktop/src/renderer/src/components/WindowChrome.test.tsx desktop/src/renderer/src/App.tsx
git commit -m "feat(desktop): WindowChrome top bar with brand anchor and version" -m "M4 spec section 6.3: replaces the placeholder strip in the app grid row; drag region, accent anchor glyph, wordmark and APP_VERSION (same source as about-card). No interactive controls, no IPC - window controls stay OS-drawn via titleBarOverlay.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 13: 批末收口（全量测试 + 台账 + live 清单交接）

**Files:**
- Modify: `docs/superpowers/specs/2026-11-26-desktop-m4-form-restore-design.md`（附批末台账节，可选）
- 无新代码（收口任务）

- [ ] **Step 1: 全量测试三连**

Run: `cd desktop && pnpm test && pnpm run typecheck && pnpm run e2e`
Expected: 全绿。e2e 必须串行（红线 6）；任何红先修实现/断言，**不得**删守卫或改 testid。

- [ ] **Step 2: 守卫验收门确认**

Run: `cd desktop && pnpm vitest run tests/styles-guard.test.ts tests/css-files.test.ts tests/emoji-guard.test.ts`
Expected: 三守卫文件全绿（token 档值/hex/字号/border 白名单/滚动条/feed mask/文件集/导入序/emoji 黑名单九类断言齐活）。

- [ ] **Step 3: 残留 grep 查漏**

Run: `cd desktop && grep -rn "styles.css" src/; grep -rn "var(--bg-card)\|var(--radius-bubble)" src/renderer/src/`
Expected: 双零命中。styles.css 只允许残留在 tests/css-files.test.ts 的退役断言与注释里（故只扫 src/）；`var(--bg-card)`/`var(--radius-bubble)` 消费点为零——tokens.css 注释里的「已退役」字样不算消费，勿为凑零去改守卫或注释。

- [ ] **Step 4: live 验收清单交接（用户执行，批末交）**

向用户交付 spec §7.3 的 15 项 live 清单（顶条一体含拖拽与右上三钮/无英文菜单/snap 悬浮、composer 悬浮卡片、三栏无竖线两档材质、弹层双密度、会话通栏亮条、技能卡图标砖、4px 滚动条、无黑名单 emoji、五档字号、devtools 快捷键、顶条品牌区、复制钮、右栏分区标题、badge/chip 无描边亮一档、about 卡新皮）+ 两件 dev 抽查项（ApprovalModal 新皮需触发审批流、busy 停止圆钮需发消息）。判定口径注：「同屏无第二处品牌字标」以窗口顶条为唯一品牌落位；左下角触发钮的 AgentKeel 字标是 spec §4.2 保留的控件文案，不算第二品牌区。

- [ ] **Step 5: 台账 commit（如有收尾修整；无则跳过本步）**

如前序任务产生了计划级锚点补充（如 Task 5 的「添加附件」），把对应行补进 spec §5.4 锚点表并随台账入库。台账另记两条有意分歧（实现保持现状、spec 暂不改文，后续批裁决）：①会话脏标记色保留 `--warn`（spec §4.1 写 `--fg-tertiary`）；②`.skill-card` padding 用 `--space-4`（spec §4.4 写 `--space-5`，token 集无该档）。

```bash
# 逐一点名其余收尾文件追加到 git add（禁 git add -A）
git add docs/superpowers/specs/2026-11-26-desktop-m4-form-restore-design.md
git commit -m "chore(desktop): M4 batch closing touches" -m "Final sweep per plan task 13: full vitest/typecheck/e2e green, all nine guard assertion categories verified, zero residual references to styles.css or retired tokens. Spec section 5.4 gains the plan-supplied anchor rows; live acceptance checklist handed to user per spec section 7.3.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## 批末交接（非任务）

- 用户执行 spec §7.3 live 清单 15 项 + 2 项 dev 抽查。
- 攒着的批末用户决策（与本批正交，勿代办）：push（M2 span 34 + M3 16 + M4 全部 commits）、M3 台账裁决、VERSION/v0.20 发布。
- 对照素材：`scratch/compare_out/cmp-*.png`（肉眼对照三栏材质/composer 形态）。

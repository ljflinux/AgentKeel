# AgentKeel Desktop M3 精装批 Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 按 `docs/superpowers/specs/2026-11-25-desktop-m3-polish-design.md`（已评审通过、用户已过目）落地桌面端精装批：皮肤 token 换血、对话流呈现（思考条/quiet 卡/md 实时渲染）、composer 形态（hero/弹层化/↑↓ 历史/渐隐）、新功能面（左下角菜单/关于卡/技能与连接器页）、行为修正（会话列表稳定排序 + html 沙箱预览协议）。

**Architecture:** 纯前端为绝对主体（renderer 的 tokens/组件/store）；Python 仅 `webserver.py` 排序键一处；Electron 主进程净增一个 `akeel-preview://` 协议 handler + dev/prod CSP 各增 `frame-src`（安全相邻代码的编辑）。15 任务 6 chunk，每任务 TDD（先红后绿）+ 独立 commit。批末 live 验证清单（spec §6.3 九项）留给用户统一执行——执行期不做任何人工验收。

**Tech Stack:** React 19 + zustand 5 + react-markdown 10（renderer）；Electron ^45.4.1 + electron-vite 6（main/preload）；vitest 5（全局 jsdom，主进程用例 per-file `@vitest-environment node`）；pytest + fastapi TestClient（sidecar）；Playwright electron（e2e）。

---

## 全局约定（每个任务适用，执行者必读）

- 仓库根 `D:\VibeCoding\AgentKeel`；desktop 命令一律先 `cd desktop`。
- Python 测试：`PYTHONUTF8=1 python -m pytest <path> -v`（Windows + Git Bash，编码前缀必须带）。
- vitest 单文件：`cd desktop && pnpm exec vitest run <文件相对路径>`；全量：`cd desktop && pnpm test`。
- typecheck：`cd desktop && pnpm run typecheck`；e2e：`cd desktop && pnpm run e2e`（内含 build）。
- commit：**显式文件清单 `git add`（禁 `-A`/目录通配）**；两段英文 `-m`；尾行 `Co-Authored-By: Claude <noreply@anthropic.com>`。**不 push**（攒着等用户批末统一决策）。
- 红线（spec §6.2，逐任务自查）：webapp/ 与 CLI 零改动；Python 侧仅 `webserver.py` 排序一处；Electron 既有安全门（setWindowOpenHandler/will-navigate/url-gate）零改动；`styles.css` 零 hex 字面量、零 `font-size: NNpx` 字面量。
- 注释用中文（仓库风格）；CSS 一律消费 tokens.css 变量，不得散写颜色/字号字面量（px 间距与 ≤8px 微圆角允许字面量）。
- 测试纪律：globals 未开 → RTL 不自动 cleanup，测试文件需 `afterEach(cleanup)`（现有文件均已如此，新文件照抄）。
- 计划内的「旧串 → 新串」编辑块按字面精确匹配（Edit 工具 old_string）；行号为写作时参考值，以字符串匹配为准。

## File Structure（本批全部落点）

**新建：**

| 文件 | 职责 |
|---|---|
| `desktop/src/renderer/src/components/Popover.tsx` | 共用弹层（锚点定位/外部点击/Esc 关闭）；composer 两弹层与左下角菜单唯一消费形态 |
| `desktop/src/renderer/src/components/SkillsPage.tsx` | 技能与连接器页（静态壳，两 tab） |
| `desktop/src/renderer/src/lib/inputHistory.ts` | ↑↓ 输入历史纯函数（回溯/越界回草稿/编辑脱离） |
| `desktop/src/renderer/src/version.ts` | `APP_VERSION`（构建期 define 注入 + vitest 兜底） |
| `desktop/src/shared/preview.ts` | `akeel-preview://` 共享纯函数（URL 造/解 + 显式响应 CSP 常量 + 大小写不敏感 html 判定） |
| `desktop/src/main/previewHandler.ts` | 协议 handler 逻辑本体（注入式依赖纯函数：html 门禁 + 回源 sidecar + 显式 CSP 响应头；main/index.ts 只装配 protocol/net 与 token） |
| `desktop/tests/styles-guard.test.ts` | styles.css 静态守卫（零 hex/零字号 px/分隔线绑 border/渐隐 mask） |
| `desktop/src/shared/preview.test.ts` | 协议纯函数用例（零依赖，jsdom 环境即可） |
| `desktop/src/main/previewHandler.test.ts` | handler 用例（注入 stub fetch；per-file `@vitest-environment node`） |

**修改：**

| 文件 | 涉及任务 |
|---|---|
| `desktop/src/renderer/src/tokens.css` | T1 |
| `desktop/src/renderer/src/styles.css` | T1/T2/T3/T4/T5/T9/T10/T11/T14 |
| `desktop/src/renderer/src/stores/agentStore.ts` | T3（hasHint 删） |
| `desktop/src/renderer/src/events/applyEvent.ts` | T3 |
| `desktop/src/renderer/src/components/ConversationView.tsx` | T3/T5 |
| `desktop/src/renderer/src/components/PlanCard.tsx` | T4 |
| `desktop/src/renderer/src/components/Composer.tsx` | T7/T8/T9 |
| `desktop/src/renderer/src/components/ChatApp.tsx` | T9/T11 |
| `desktop/src/renderer/src/components/SessionList.tsx` | T11 |
| `desktop/src/renderer/src/components/RightPanel.tsx` | T14 |
| `desktop/src/renderer/src/stores/uiStore.ts` | T11（viewMode） |
| `desktop/electron.vite.config.ts` | T11（define 版本注入；version.ts 用模块级 `declare const`，不碰 env.d.ts） |
| `desktop/src/renderer/index.html` | T13（prod CSP frame-src） |
| `desktop/src/main/index.ts` | T13（dev CSP frame-src + handler 注册） |
| `webserver.py` | T12（排序一处） |
| `desktop/src/renderer/src/events/applyEvent.test.ts` | T3 |
| `desktop/src/renderer/src/components/components.test.tsx` | T3/T4/T5 |
| `desktop/src/renderer/src/components/Composer.test.tsx` | T7/T8/T9 |
| `desktop/src/renderer/src/components/ChatApp.test.tsx` | T9/T11 |
| `desktop/src/renderer/src/components/SessionList.test.tsx` | T11 |
| `desktop/src/renderer/src/components/RightPanel.test.tsx` | T14 |
| `tests/test_v20_m2_sessions.py` | T12 |
| `desktop/tests/e2e/smoke.e2e.spec.ts` | T15 |

**新建测试：** `Popover.test.tsx`（T6）、`inputHistory.test.ts`（T8）、`SkillsPage.test.tsx`（T10）。

---

## Chunk 1: 皮肤 token 换血 + 滚动渐隐（spec §1 / §2.4）

### Task 1: tokens.css 换血 + styles.css 改绑与字面量清理 + 静态守卫

**Files:**
- Create: `desktop/tests/styles-guard.test.ts`
- Modify: `desktop/src/renderer/src/tokens.css`（整文件重写）
- Modify: `desktop/src/renderer/src/styles.css`（本任务做 E1–E3、E5–E19；E4 归 Task 2）

- [ ] **Step 1: 写守卫测试（先红）**

新建 `desktop/tests/styles-guard.test.ts`：

```ts
// @vitest-environment node
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// styles.css 静态守卫（spec §1.3 / §6.1）：零 hex 字面量 + 零 font-size px
// 字面量——M-2 复发防护。tokens.css 是字面量的合法居所，不检查。
// 守卫是文本层红线：注释里出现 hex 同样算违规（防「注释不算」滑坡）。
const cssPath = fileURLToPath(
  new URL('../src/renderer/src/styles.css', import.meta.url)
)
const css = readFileSync(cssPath, 'utf8')

const HEX = /#[0-9a-fA-F]{3,8}\b/g
const FS_PX = /font-size:\s*\d+px/g

describe('styles.css 静态守卫（spec §1.3）', () => {
  it('零 hex 字面量——颜色一律走 tokens.css', () => {
    const hits = css.match(HEX) ?? []
    expect(hits, `发现 hex 字面量：${hits.join(', ')}`).toEqual([])
  })

  it('零 font-size px 字面量——字号一律走 --font-size-*', () => {
    const hits = css.match(FS_PX) ?? []
    expect(hits, `发现字号字面量：${hits.join(', ')}`).toEqual([])
  })

  it('分隔线消费 --border（评审 BLOCKING ② 防复发）', () => {
    expect(css).toMatch(/\.titlebar[^}]*border-bottom:1px solid var\(--border\)/)
    expect(css).toMatch(/\.composer[^}]*border-top:1px solid var\(--border\)/)
  })
})
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd desktop && pnpm exec vitest run tests/styles-guard.test.ts`
Expected: FAIL——hex 命中 7 处（`#0c1116`×3、`#141a20`、`#08131f`×2、`#fff`）+ 字号命中 9 处 + 分隔线断言红。

- [ ] **Step 3: tokens.css 整文件重写**

`desktop/src/renderer/src/tokens.css` 全量替换为：

```css
/* 设计基准 tokens（spec §10：M2 首任务提炼；M3 精装一律消费本文件，
   不得散写魔法值。基准来源 WorkBuddy-UI/ 截图；M3 定档见
   docs/superpowers/specs/2026-11-25-desktop-m3-polish-design.md §1） */
:root {
  /* 色板：背景四层 */
  --bg-page: #0d0e10;
  --bg-raised: #15171a;
  --bg-card: #1b1e22;
  --bg-code: #0b0b0d;
  /* 前景两级 */
  --fg-primary: #e4e4e8;
  --fg-secondary: #8a8f98;
  /* 强调与语义 */
  --accent: #35c5d4;
  --ok: #57b26a;
  --warn: #e2b93b;
  --bad: #e26d5a;
  --border: #2a2e33;
  /* 主按钮基调（近白底深字，WorkBuddy 基准第 8 条） */
  --btn-primary-bg: #f2f3f5;
  --btn-primary-fg: #0b0b0d;
  /* 悬浮层统一 */
  --shadow-overlay: 0 8px 24px rgba(0, 0, 0, 0.5);
  --overlay-mask: rgba(0, 0, 0, 0.6);
  /* 字体层级 */
  --font-size-lg: 16px;
  --font-size-md: 13px;
  --font-size-sm: 12px;
  /* 间距基数（4 的倍数） */
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-6: 24px;
  /* 圆角三档 */
  --radius-bubble: 12px;
  --radius-card: 12px;
  --radius-control: 8px;
  /* 布局基准（spec §5.1 已定） */
  --width-session-list: 240px;
  --width-right-panel: 300px;
}
```

- [ ] **Step 4: styles.css 逐处编辑（E1–E3、E5–E19）**

每条按字面旧串精确替换（Edit 工具）：

**E1** body 字号基准（spec §1.2：不改则 --font-size-md 是死 token）：
```
旧: font:14px/1.6 "Segoe UI",system-ui,sans-serif; }
新: font:var(--font-size-md)/1.6 "Segoe UI",system-ui,sans-serif; }
```

**E2** .titlebar 分隔线改绑（BLOCKING ②）：
```
旧: .titlebar { padding:10px 16px; border-bottom:1px solid var(--bg-raised);
新: .titlebar { padding:10px 16px; border-bottom:1px solid var(--border);
```

**E3** .badge 圆角+字号：
```
旧: .badge { background:var(--bg-card); border:1px solid var(--border);
         border-radius:10px; padding:2px 10px; font-size:12px;
新: .badge { background:var(--bg-card); border:1px solid var(--border);
         border-radius:var(--radius-control); padding:2px 10px;
         font-size:var(--font-size-sm);
```

**E5** .msg .who：
```
旧: .msg .who { color:var(--fg-secondary); font-size:12px; margin-bottom:2px; }
新: .msg .who { color:var(--fg-secondary); font-size:var(--font-size-sm);
                margin-bottom:2px; }
```

**E6** 气泡代码底 ×2 → --bg-code：
```
旧: .bubble.md code { background:#0c1116; padding:1px 5px; border-radius:4px; }
新: .bubble.md code { background:var(--bg-code); padding:1px 5px;
                      border-radius:4px; }
```
```
旧: .bubble.md pre { background:#0c1116; padding:10px; border-radius:8px;
新: .bubble.md pre { background:var(--bg-code); padding:10px;
                     border-radius:8px;
```

**E6b** .modal pre 代码块底（同源 `#0c1116` 第三处，漏掉则守卫红不了场）：
```
旧: .modal pre { background:#0c1116; padding:10px; border-radius:8px;
             white-space:pre-wrap; max-height:300px; overflow-y:auto; }
新: .modal pre { background:var(--bg-code); padding:10px; border-radius:8px;
             white-space:pre-wrap; max-height:300px; overflow-y:auto; }
```

**E7** details.tool 底色：
```
旧: details.tool { border:1px solid var(--border); border-radius:8px;
               margin:8px 0; background:#141a20; }
新: details.tool { border:1px solid var(--border); border-radius:8px;
               margin:8px 0; background:var(--bg-raised); }
```

**E8** details.tool summary 字号（`font-size:13px; }` 在文件出现 4 次，须带前行保唯一）：
```
旧: details.tool summary { padding:6px 12px; cursor:pointer; color:var(--fg-secondary);
                       font-size:13px; }
新: details.tool summary { padding:6px 12px; cursor:pointer; color:var(--fg-secondary);
                       font-size:var(--font-size-md); }
```

**E9** details.tool .body 字号：
```
旧: details.tool .body { padding:8px 12px; font-size:13px; }
新: details.tool .body { padding:8px 12px;
                         font-size:var(--font-size-md); }
```

**E10** .plan-steps 字号：
```
旧: .plan-steps { margin:8px 0; color:var(--fg-secondary); font-size:13px; }
新: .plan-steps { margin:8px 0; color:var(--fg-secondary);
                  font-size:var(--font-size-md); }
```

**E11** 模态遮罩：
```
旧: .modal { position:fixed; inset:0; background:rgba(0,0,0,.6);
新: .modal { position:fixed; inset:0; background:var(--overlay-mask);
```

**E12** .composer 分隔线改绑（BLOCKING ②）：
```
旧: .composer { border-top:1px solid var(--bg-raised); padding:10px 20%;
新: .composer { border-top:1px solid var(--border); padding:10px 20%;
```

**E13** .chip 圆角+字号：
```
旧: .chip { background:var(--bg-card); border:1px solid var(--border);
        border-radius:10px; padding:2px 10px; font-size:12px;
新: .chip { background:var(--bg-card); border:1px solid var(--border);
        border-radius:var(--radius-control); padding:2px 10px;
        font-size:var(--font-size-sm);
```

**E14** .chip-x 字号：
```
旧:           padding:0 2px; font-size:13px; }
新:           padding:0 2px; font-size:var(--font-size-md); }
```

**E15** .add 圆角+字号：
```
旧: .add { background:none; border:1px dashed var(--border); color:var(--fg-secondary);
       border-radius:10px; padding:2px 10px; font-size:12px; cursor:pointer; }
新: .add { background:none; border:1px dashed var(--border);
       color:var(--fg-secondary); border-radius:var(--radius-control);
       padding:2px 10px; font-size:var(--font-size-sm); cursor:pointer; }
```

**E16** textarea 圆角：
```
旧:                      border:1px solid var(--border); border-radius:10px;
新:                      border:1px solid var(--border);
                         border-radius:var(--radius-control);
```

**E17** select 圆角：
```
旧:                    border:1px solid var(--border); border-radius:10px;
新:                    border:1px solid var(--border);
                       border-radius:var(--radius-control);
```

**E18** .send-error 字号：
```
旧: .send-error { color:var(--bad); font-size:12px; }
新: .send-error { color:var(--bad); font-size:var(--font-size-sm); }
```

**E19** 按钮基形重排（近白主按钮基调 + danger/ok 文字色语义复用，spec §1.2；三条规则整块替换）：
```
旧: button.primary, button.danger, button.ok,
.modal .row button { background:var(--accent); color:#08131f; border:0;
                     border-radius:10px; padding:10px 18px; cursor:pointer;
                     font-weight:600; }
button.danger, .modal .row button.danger { background:var(--bad);
                                           color:#fff; }
button.ok, .modal .row button.ok { background:var(--ok); color:#08131f; }

新: button.primary, button.danger, button.ok,
.modal .row button { border:0; border-radius:var(--radius-control);
                     padding:10px 18px; cursor:pointer;
                     font-weight:600; }
/* 主按钮近白基调（基准第 8 条）；modal 默认行按钮随主按钮基调 */
button.primary, .modal .row button { background:var(--btn-primary-bg);
                                     color:var(--btn-primary-fg); }
/* danger/ok 文字色复用主按钮 token 是「深字/近白字」语义复用而非色相
   绑定（spec §1.2）：danger 深字、ok 近白字 */
button.danger, .modal .row button.danger { background:var(--bad);
                                           color:var(--btn-primary-fg); }
button.ok, .modal .row button.ok { background:var(--ok);
                                   color:var(--btn-primary-bg); }
```

- [ ] **Step 5: 守卫与全量 vitest 转绿**

Run: `cd desktop && pnpm exec vitest run tests/styles-guard.test.ts` → PASS（3 用例）
Run: `cd desktop && pnpm test` → 全绿（组件测试不依赖色值，应零回归）

- [ ] **Step 6: Commit**

```bash
git add desktop/src/renderer/src/tokens.css desktop/src/renderer/src/styles.css desktop/tests/styles-guard.test.ts
git commit -m "feat(desktop): M3 §1 skin token swap per WorkBuddy baseline + literal cleanup with static guard" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 2: 对话流滚动渐隐（spec §2.4，E4）

**Files:**
- Modify: `desktop/tests/styles-guard.test.ts`（加第四用例）
- Modify: `desktop/src/renderer/src/styles.css`（E4：.feed 两处）

- [ ] **Step 1: 写断言测试（先红）**

在 `styles-guard.test.ts` 的 describe 内追加：

```ts
  it('.feed 渐隐 mask 声明存在（spec §2.4 防误删；真实视觉归批末 live）', () => {
    expect(css).toMatch(/\.feed[^}]*mask-image:\s*linear-gradient/)
  })
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd desktop && pnpm exec vitest run tests/styles-guard.test.ts`
Expected: FAIL——新用例红（mask 未声明），原 3 用例仍绿。

- [ ] **Step 3: 实现（E4 两处）**

```
旧: .feed { flex:1; overflow-y:auto; padding:var(--space-4) var(--space-6); }
@media (max-width:900px){ .feed { padding:var(--space-4); } }

新: /* 底部渐隐（spec §2.4）：内容滚近 composer 顶缘渐暗隐去；起止色用
       black/transparent 关键字（本文件 hex 红线）。padding-bottom 同步
       48px——渐隐带吃 padding 空隙，不吃 follow 态正在阅读的最新正文 */
    .feed { flex:1; overflow-y:auto; padding:var(--space-4) var(--space-6) 48px;
            mask-image:linear-gradient(to bottom, black calc(100% - 48px),
                       transparent 100%); }
    @media (max-width:900px){ .feed { padding:var(--space-4) var(--space-4) 48px; } }
```

- [ ] **Step 4: 跑测试转绿 + 全量回归**

Run: `cd desktop && pnpm exec vitest run tests/styles-guard.test.ts` → PASS（4 用例）
Run: `cd desktop && pnpm test` → 全绿

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/styles.css desktop/tests/styles-guard.test.ts
git commit -m "feat(desktop): M3 §2.4 feed bottom fade-out mask with 48px padding band" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

## Chunk 2: 对话流呈现——md 实时渲染 / PlanCard 收起 / 思考条（spec §5）

### Task 3: 流式消息 md 实时渲染 + hasHint 全链路清理（spec §5.3）

**Files:**
- Modify: `desktop/src/renderer/src/stores/agentStore.ts`（StreamingMsgItem 删 hasHint）
- Modify: `desktop/src/renderer/src/events/applyEvent.ts`（删 withHintCleared + 4 处 hasHint 赋值）
- Modify: `desktop/src/renderer/src/components/ConversationView.tsx`（流式槽 → `.bubble.md` + ReactMarkdown）
- Modify: `desktop/src/renderer/src/styles.css`（删 `.bubble .pre` / `.thinking-hint` / `@keyframes thinkpulse`）
- Modify: `desktop/src/renderer/src/events/applyEvent.test.ts`、`desktop/src/renderer/src/components/components.test.tsx`

- [ ] **Step 1: 改测试（先红）**

`applyEvent.test.ts` 五处：

(a) turn_started 用例（约 ：19-27）整段替换：
```ts
  it('turn_started：busy=true + 开流式槽（空文本槽，无 hint 字段）', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    const s = st.getState()
    expect(s.busy).toBe(true)
    // toEqual 严格形：槽对象不得再携带 hasHint（spec §5.3 清理防复发）
    expect(last(s)).toEqual({ kind: 'message', streaming: true, text: '' })
  })
```

(b) message_delta 追加用例（约 ：36-44）整段替换：
```ts
  it('message_delta：追加文本（槽形严格无 hint 字段）', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_delta', { text: '你' }))
    applyEvent(st, env('message_delta', { text: '好' }))
    const s = st.getState()
    expect(last(s)).toEqual({ kind: 'message', streaming: true, text: '你好' })
  })
```

(c) tool_call_started 用例（约 ：129-139）：标题 `'tool_call_started：清 hint + tools[call_index] running + timeline 插卡'` 改为 `'tool_call_started：tools[call_index] running + timeline 插卡'`；末行断言（旧串带前行消歧——`toMatchObject({ streaming: true, hasHint: false })` 行在文件两处出现 ：138/:178，单行旧串 Edit 不唯一）：
```
旧:     expect(last(s)).toEqual({ kind: 'tool', callIndex: 0 })
    expect(s.timeline[0]).toMatchObject({ streaming: true, hasHint: false })
新:     expect(last(s)).toEqual({ kind: 'tool', callIndex: 0 })
    expect(s.timeline[0]).toEqual({ kind: 'message', streaming: true, text: '' })
```

(d) plan_created 用例（约 ：166-179）：标题 `'plan_created：清 hint + 计划清单 pending + timeline 插 plan 槽'` 改为 `'plan_created：计划清单 pending + timeline 插 plan 槽'`；末行断言（同款前行消歧，两行组合唯一）：
```
旧:     expect(last(s)).toEqual({ kind: 'plan' })
    expect(s.timeline[0]).toMatchObject({ streaming: true, hasHint: false })
新:     expect(last(s)).toEqual({ kind: 'plan' })
    expect(s.timeline[0]).toEqual({ kind: 'message', streaming: true, text: '' })
```

(e) `message_delta 防御` 用例（:46-50）保持 toMatchObject 不动（无 hasHint 引用）。

`components.test.tsx` 两处：

(a) timeline 交错保序用例（约 ：108-129）：
```
旧:   it('timeline 交错保序：消息/流式槽(hint)/工具卡按序渲染', () => {
新:   it('timeline 交错保序：消息/流式槽/工具卡按序渲染', () => {
```
```
旧:         { kind: 'message', streaming: true, text: '', hasHint: true }
新:         { kind: 'message', streaming: true, text: '' }
```
删除断言行 `expect(screen.getByText(/思考中/)).toBeTruthy() // hint 占位`（Task 5 会以思考条测试补回语义）。

(b) 在 ConversationView describe 内追加新用例：
```ts
  it('流式槽实时走 react-markdown：未闭合围栏已渲染为代码块、源码反引号不直出（spec §5.3）', () => {
    const st = storeWith({
      timeline: [
        { kind: 'message', streaming: true, text: '写代码：\n\n```py\nprint(1' }
      ]
    })
    const { container } = render(<ConversationView store={st} />)
    expect(container.querySelector('.bubble.md')).toBeTruthy()
    expect(container.querySelector('pre code')).toBeTruthy()
    expect(container.textContent).not.toContain('```')
  })
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/events/applyEvent.test.ts src/renderer/src/components/components.test.tsx`
Expected: FAIL——toEqual 严格形吃到现存 hasHint 键、`.bubble.md` 查询落空。

- [ ] **Step 3: 实现**

**3.1** `agentStore.ts` StreamingMsgItem：
```
旧:
export interface StreamingMsgItem {
  kind: 'message'
  streaming: true
  text: string
  hasHint: boolean // thinking-hint 呼吸占位（§5.5：静默期防「卡住」感知）
}

新:
export interface StreamingMsgItem {
  kind: 'message'
  streaming: true
  text: string
}
```

**3.2** `applyEvent.ts` 删 withHintCleared 整个函数（注释带函数体一起删）：
```
旧:
/** 清流式槽的 thinking-hint（§5.5：delta/工具卡/计划卡到达时清）。
 *  只在有槽时有意义——无槽返回原数组（M1 streamingEl?.hint 同款语义） */
function withHintCleared(timeline: TimelineItem[]): TimelineItem[] {
  const i = lastStreamingIndex(timeline)
  if (i === -1) return timeline
  const it = timeline[i]
  if (it.kind !== 'message' || !it.streaming) return timeline
  const next = timeline.slice()
  next[i] = { ...it, hasHint: false }
  return next
}

新:（整块删除，new_string 为空串）
```

**3.3** turn_started 开槽：
```
旧:              { kind: 'message', streaming: true, text: '', hasHint: true }
新:              { kind: 'message', streaming: true, text: '' }
```

**3.4** message_delta 防御开槽：
```
旧:
      if (i === -1) {
        // 防御：无槽现开（M1 appendDelta 同款；hint 直接 false——已有内容）
        const slot: StreamingMsgItem = {
          kind: 'message', streaming: true, text, hasHint: false
        }
新:
      if (i === -1) {
        // 防御：无槽现开（M1 appendDelta 同款）
        const slot: StreamingMsgItem = {
          kind: 'message', streaming: true, text
        }
```

**3.5** delta 追加：
```
旧:       next[i] = { ...it, text: it.text + text, hasHint: false }
新:       next[i] = { ...it, text: it.text + text }
```

**3.6** tool_call_started（不再清 hint，直拼 timeline）：
```
旧:
      store.setState({
        timeline: withHintCleared([
          ...s.timeline,
          { kind: 'tool', callIndex: p.call_index }
        ]),
        tools: { ...s.tools, [p.call_index]: { ...p, status: 'running' } }
      })
新:
      store.setState({
        timeline: [...s.timeline, { kind: 'tool', callIndex: p.call_index }],
        tools: { ...s.tools, [p.call_index]: { ...p, status: 'running' } }
      })
```

**3.7** plan_created：
```
旧:
      store.setState({
        plan,
        timeline: withHintCleared(
          hasPlan ? s.timeline : [...s.timeline, { kind: 'plan' }]
        )
      })
新:
      store.setState({
        plan,
        timeline: hasPlan ? s.timeline : [...s.timeline, { kind: 'plan' }]
      })
```

**3.8** `ConversationView.tsx` 流式槽分支：
```
旧:
          if (item.streaming) {
            return (
              <div className="msg assistant" data-kind="message" key={`s${i}`}>
                <div className="who">Agent</div>
                <div className="bubble">
                  {item.hasHint && item.text === '' ? (
                    <span className="thinking-hint">（思考中…）</span>
                  ) : (
                    <span className="pre">{item.text}</span>
                  )}
                </div>
              </div>
            )
          }
新:
          if (item.streaming) {
            return (
              <div className="msg assistant" data-kind="message" key={`s${i}`}>
                <div className="who">Agent</div>
                <div className="bubble md">
                  <ReactMarkdown>{item.text}</ReactMarkdown>
                </div>
              </div>
            )
          }
```

**3.9** `styles.css` 删三段（连续块，new_string 用空串整体删除）：
```
旧:
.bubble .pre { white-space:pre-wrap; }
.thinking-hint { color:var(--fg-secondary); font-style:italic;
                 animation:thinkpulse 1.4s ease-in-out infinite; }
@keyframes thinkpulse { 0%,100%{opacity:.35} 50%{opacity:1} }
```

- [ ] **Step 4: 跑绿 + typecheck**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/events/applyEvent.test.ts src/renderer/src/components/components.test.tsx` → PASS
Run: `cd desktop && pnpm test` → 全绿（ChatApp.test 的 SSE 流若引用 hasHint 需同步删；grep 确认：`grep -rn hasHint desktop/src` 必须零命中）
Run: `cd desktop && pnpm run typecheck` → 零错误

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/stores/agentStore.ts desktop/src/renderer/src/events/applyEvent.ts desktop/src/renderer/src/components/ConversationView.tsx desktop/src/renderer/src/styles.css desktop/src/renderer/src/events/applyEvent.test.ts desktop/src/renderer/src/components/components.test.tsx
git commit -m "feat(desktop): M3 §5.3 stream markdown live via react-markdown; drop hasHint chain" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 4: PlanCard quiet 化——details 默认收起（spec §5.2）

**Files:**
- Modify: `desktop/src/renderer/src/components/PlanCard.tsx`
- Modify: `desktop/src/renderer/src/styles.css`（plan 区块）
- Modify: `desktop/src/renderer/src/components/components.test.tsx`

- [ ] **Step 1: 改测试（先红）**

`components.test.tsx` PlanCard describe 整段替换：
```tsx
describe('PlanCard', () => {
  it('quiet：<details> 默认收起；summary 带完成计数，展开区含 ◻▶☑ 步骤', () => {
    const { container } = render(<PlanCard plan={[
      { id: 's1', task: '调研', status: 'done' },
      { id: 's2', task: '实现', status: 'running' },
      { id: 's3', task: '验证', status: 'pending' }
    ]} />)
    const d = container.querySelector('details') as HTMLDetailsElement
    expect(d).toBeTruthy()
    expect(d.open).toBe(false) // 默认收起（spec §5.2 quiet 化）
    expect(screen.getByText('计划（1/3 完成）')).toBeTruthy()
    // jsdom 不做可见性裁剪：收起态的展开区仍可查文本——状态机断言保留
    expect(screen.getByText('☑ 调研')).toBeTruthy()
    expect(screen.getByText('▶ 实现')).toBeTruthy()
    expect(screen.getByText('◻ 验证')).toBeTruthy()
    expect(d.getAttribute('data-kind')).toBe('plan') // timeline 保序锚点
  })
})
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/components.test.tsx`
Expected: FAIL——PlanCard 根元素是 div，details 查询落空。

- [ ] **Step 3: 实现**

**3.1** `PlanCard.tsx` 全文件替换：
```tsx
import type { PlanStep } from '../../../shared/types'

const MARK = { pending: '◻', running: '▶', done: '☑' } as const

/** 计划卡（spec §5.4 ◻▶☑ 状态机；M3 §5.2 quiet 化：<details> 默认收起，
 *  summary 一行完成计数，展开才见步骤明细） */
export function PlanCard({ plan }: { plan: PlanStep[] }) {
  const done = plan.filter((s) => s.status === 'done').length
  return (
    <details className="plan-card" data-kind="plan">
      <summary>计划（{done}/{plan.length} 完成）</summary>
      <div className="plan-steps">
        {plan.map((st) => (
          <div key={st.id} className={st.status === 'done' ? 'done' : ''}>
            {MARK[st.status]} {st.task}
          </div>
        ))}
      </div>
    </details>
  )
}
```

**3.2** `styles.css`：Task 1 E10 之后的 `.plan-steps` 规则整块替换为：
```
旧:
.plan-steps { margin:8px 0; color:var(--fg-secondary);
                  font-size:var(--font-size-md); }
新:
/* 计划卡 quiet 化（spec §5.2）：details 默认收起，summary 一行计数 */
details.plan-card { border:1px solid var(--border); border-radius:8px;
                    margin:8px 0; background:var(--bg-raised); }
details.plan-card summary { padding:6px 12px; cursor:pointer;
                            color:var(--fg-secondary);
                            font-size:var(--font-size-md); }
.plan-steps { margin:0 12px 8px; color:var(--fg-secondary);
              font-size:var(--font-size-md); }
```

- [ ] **Step 4: 跑绿 + 全量**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/components.test.tsx` → PASS
Run: `cd desktop && pnpm test` → 全绿
Run: `cd desktop && pnpm run typecheck` → 零错误（PlanCard 全文件替换是型级改动，必须过）

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/components/PlanCard.tsx desktop/src/renderer/src/styles.css desktop/src/renderer/src/components/components.test.tsx
git commit -m "feat(desktop): M3 §5.2 PlanCard collapsed details with done-count summary" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 5: 思考条（单行 shimmer，spec §5.1）

**Files:**
- Modify: `desktop/src/renderer/src/components/ConversationView.tsx`（stripContent 导出 + 流式槽渲染）
- Modify: `desktop/src/renderer/src/styles.css`（.activity-strip + 动画 + 降级）
- Modify: `desktop/src/renderer/src/components/components.test.tsx`

- [ ] **Step 1: 写测试（先红）**

`components.test.tsx` 顶部 import 区加：
```ts
import { ConversationView, stripContent } from './ConversationView'
```
（原 `import { ConversationView } from './ConversationView'` 行替换掉。）

ConversationView describe 内追加两个用例：
```tsx
describe('stripContent 思考条三档优先级（spec §5.1）', () => {
  const tool = (n: number, name: string, args: Record<string, unknown>) => ({
    call_index: n, name, arguments: args, status: 'running' as const
  })
  it('① 最新工具卡摘要：🔧 name + 参数 JSON 截断 48', () => {
    const s = stripContent(
      { 2: tool(2, 'write_file', { path: 'a'.repeat(60) }) },
      [{ id: 's1', task: '写文件', status: 'running' }]
    )
    expect(s).toContain('🔧 write_file')
    expect(s.endsWith('…')).toBe(true)
  })
  it('② 无工具 → plan ▶ running 步骤', () => {
    expect(stripContent({}, [
      { id: 's1', task: '调研', status: 'done' },
      { id: 's2', task: '实现', status: 'running' }
    ])).toBe('▶ 实现')
  })
  it('③ 都无 → 思考中…', () => {
    expect(stripContent({}, null)).toBe('思考中…')
  })
})
```
ConversationView describe 内再追加：
```tsx
  it('思考条：空文本流式槽只渲染条；有文本时条附在气泡下方（spec §5.1）', () => {
    const st = storeWith({
      timeline: [
        { kind: 'message', streaming: true, text: '' },
        { kind: 'tool', callIndex: 0 },
        { kind: 'message', streaming: true, text: '来了' }
      ],
      tools: { 0: { call_index: 0, name: 'list_dir', arguments: {},
                    status: 'running' } }
    })
    const { container } = render(<ConversationView store={st} />)
    const strips = container.querySelectorAll('.activity-strip')
    expect(strips).toHaveLength(2)
    expect(strips[0].textContent).toContain('list_dir') // ① 工具卡优先
    expect(container.querySelectorAll('.thinking-hint')).toHaveLength(0)
  })
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/components.test.tsx`
Expected: FAIL——stripContent 未导出（import 报错即红）。

- [ ] **Step 3: 实现**

**3.1** `ConversationView.tsx`：import 区（现第 5-6 行）替换为：
```
旧:
import type { AgentState } from '../stores/agentStore'
import type { DoneMsgItem } from '../stores/agentStore'
新:
import type { AgentState, DoneMsgItem, ToolMap } from '../stores/agentStore'
// PlanStep 从 shared/types 来（agentStore 不再导出它，误从那里 import 会 TS2305）
import type { PlanStep } from '../../../shared/types'
```

**3.2** 在 `FOLLOW_THRESHOLD_PX` 常量之后新增导出纯函数：
```tsx
/** 思考条文案（spec §5.1 三档优先级；纯函数便于测试）：
 *  1) call_index 最大的工具卡（任意状态）→「🔧 name 参数摘要」
 *  2) 计划有 running 步骤 →「▶ 步骤名」
 *  3) 兜底 →「思考中…」 */
export function stripContent(
  tools: ToolMap,
  plan: PlanStep[] | null
): string {
  const indices = Object.keys(tools).map(Number)
  if (indices.length > 0) {
    const t = tools[Math.max(...indices)]
    const args = JSON.stringify(t.arguments)
    const brief = args.length > 48 ? `${args.slice(0, 48)}…` : args
    return `🔧 ${t.name} ${brief}`
  }
  const running = plan?.find((s) => s.status === 'running')
  if (running) return `▶ ${running.task}`
  return '思考中…'
}
```

**3.3** 流式槽分支（Task 3.8 之后的现状）替换：
```
旧:
          if (item.streaming) {
            return (
              <div className="msg assistant" data-kind="message" key={`s${i}`}>
                <div className="who">Agent</div>
                <div className="bubble md">
                  <ReactMarkdown>{item.text}</ReactMarkdown>
                </div>
              </div>
            )
          }
新:
          if (item.streaming) {
            const strip = (
              <div className="activity-strip">{stripContent(tools, plan)}</div>
            )
            if (item.text === '') {
              // 空文本槽：思考条是该槽唯一渲染物（spec §5.1 槽位归属）
              return (
                <div className="msg assistant" data-kind="message" key={`s${i}`}>
                  {strip}
                </div>
              )
            }
            return (
              <div className="msg assistant" data-kind="message" key={`s${i}`}>
                <div className="who">Agent</div>
                <div className="bubble md">
                  <ReactMarkdown>{item.text}</ReactMarkdown>
                </div>
                {strip}
              </div>
            )
          }
```

**3.4** `styles.css` 在 `.jump` 规则之后追加：
```css
/* ── 思考条（spec §5.1）：单行省略 + 从左到右明暗扫光；空文本流式槽
   的唯一渲染物。prefers-reduced-motion 降级为静态次级色 ── */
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
```

- [ ] **Step 4: 跑绿 + 全量 + typecheck**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/components.test.tsx` → PASS
Run: `cd desktop && pnpm test` → 全绿
Run: `cd desktop && pnpm run typecheck` → 零错误

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/components/ConversationView.tsx desktop/src/renderer/src/styles.css desktop/src/renderer/src/components/components.test.tsx
git commit -m "feat(desktop): M3 §5.1 quiet activity strip with shimmer sweep and reduced-motion fallback" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

## Chunk 3: composer 形态——Popover / 弹层化 / ↑↓ 历史 / hero（spec §2）

> 测试增量注：本 chunk 新增 19 用例（Popover 4 + 弹层互斥/busy 2 + inputHistory 9
> + 集成 2 + hero 2），高于 spec §6.1 估算 +12~18——覆盖优先；§6.2 红线是
> 「≥121 基线 + 新增全绿」，估算本身非红线。

### Task 6: Popover 共用组件（spec §2.2）

**Files:**
- Create: `desktop/src/renderer/src/components/Popover.tsx`
- Create: `desktop/src/renderer/src/components/Popover.test.tsx`
- Modify: `desktop/src/renderer/src/styles.css`（弹层样式块）

- [ ] **Step 1: 写测试（先红）**

新建 `desktop/src/renderer/src/components/Popover.test.tsx`：
```tsx
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useRef, useState } from 'react'
import { Popover } from './Popover'

afterEach(cleanup)

/** 受控 Harness：锚点按钮 toggle 弹层（真实消费形态） */
function Harness({ placement }: { placement?: 'top-start' | 'bottom-start' }) {
  const [open, setOpen] = useState(false)
  const anchor = useRef<HTMLButtonElement>(null)
  return (
    <>
      <button ref={anchor} onClick={() => setOpen((o) => !o)}>锚点</button>
      <Popover anchor={anchor} open={open} placement={placement}
               onClose={() => setOpen(false)} testId="pop">
        <button role="menuitem" onClick={() => {}}>菜单项</button>
      </Popover>
    </>
  )
}

describe('Popover（spec §2.2）', () => {
  it('open=false 不挂载；锚点 toggle 开合', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    expect(screen.queryByTestId('pop')).toBeNull()
    await user.click(screen.getByText('锚点'))
    expect(screen.getByTestId('pop')).toBeTruthy()
    await user.click(screen.getByText('锚点'))
    expect(screen.queryByTestId('pop')).toBeNull()
  })

  it('Esc 关闭', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    await user.click(screen.getByText('锚点'))
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByTestId('pop')).toBeNull()
  })

  it('外部 mousedown 关闭；内部与锚点 mousedown 不关', async () => {
    const user = userEvent.setup()
    render(
      <>
        <Harness />
        <button>外部</button>
      </>
    )
    await user.click(screen.getByText('锚点'))
    // 锚点 mousedown 不算外部——toggle 语义归调用方
    fireEvent.mousedown(screen.getByText('锚点'))
    expect(screen.getByTestId('pop')).toBeTruthy()
    fireEvent.mousedown(screen.getByRole('menuitem', { name: '菜单项' }))
    expect(screen.getByTestId('pop')).toBeTruthy()
    fireEvent.mousedown(screen.getByText('外部'))
    expect(screen.queryByTestId('pop')).toBeNull()
  })

  it('top-start：向上展开（bottom 定位非空）', async () => {
    const user = userEvent.setup()
    render(<Harness placement="top-start" />)
    await user.click(screen.getByText('锚点'))
    expect(screen.getByTestId('pop').style.bottom).not.toBe('')
  })
})
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/Popover.test.tsx`
Expected: FAIL——`Popover` 模块不存在（import 报错即红）。

- [ ] **Step 3: 实现**

新建 `desktop/src/renderer/src/components/Popover.tsx`：
```tsx
import { useEffect } from 'react'
import type { CSSProperties, ReactNode, RefObject } from 'react'

/** 共用弹层（spec §2.2）：锚点定位 + 外部 mousedown/Esc 关闭。
 *  open=false 返回 null 不挂载；锚点内部 mousedown 不算外部（toggle 语义
 *  归调用方 onClick）。fixed 定位基于锚点视口矩形；jsdom 矩形为 0 不影响
 *  行为断言。左下角菜单用 top-start 向上展开 */
export function Popover({
  anchor, open, onClose, children, testId, placement = 'bottom-start'
}: {
  anchor: RefObject<HTMLElement | null>
  open: boolean
  onClose: () => void
  children: ReactNode
  testId?: string
  placement?: 'top-start' | 'bottom-start'
}) {
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') onClose()
    }
    const onDown = (e: MouseEvent): void => {
      const t = e.target as Node
      const a = anchor.current
      const inPop = t instanceof Element && t.closest('[data-popover]')
      if (a?.contains(t) || inPop) return
      onClose()
    }
    window.addEventListener('keydown', onKey)
    window.addEventListener('mousedown', onDown)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('mousedown', onDown)
    }
  }, [open, onClose, anchor])

  if (!open) return null
  const r = anchor.current?.getBoundingClientRect()
  const style: CSSProperties = !r
    ? { position: 'fixed', left: 0, top: 0 }
    : placement === 'top-start'
      ? { position: 'fixed', left: r.left,
          bottom: window.innerHeight - r.top + 4 }
      : { position: 'fixed', left: r.left, top: r.bottom + 4 }
  return (
    <div className="popover" data-popover style={style}
         role="menu" data-testid={testId}>
      {children}
    </div>
  )
}
```

`styles.css` 在按钮基形块之后追加：
```css
/* ── 弹层（spec §2.2）与 composer 形态钮 ── */
.popover { position: fixed; z-index: 1000; min-width: 140px;
           background: var(--bg-raised); border: 1px solid var(--border);
           border-radius: var(--radius-card);
           box-shadow: var(--shadow-overlay); padding: var(--space-1); }
.popover button {
  display: block; width: 100%; text-align: left;
  padding: var(--space-2) var(--space-3);
  border: none; background: transparent; color: var(--fg-primary);
  cursor: pointer; font-size: var(--font-size-md);
}
.popover button:hover { background: var(--bg-card); }
.popover button[aria-checked='true'] { color: var(--accent); }
.popover button:disabled { opacity: 0.5; cursor: default; }
.composer .ctl { background: var(--bg-card); color: var(--fg-primary);
                 border: 1px solid var(--border);
                 border-radius: var(--radius-control); padding: 10px 8px;
                 font: inherit; cursor: pointer; white-space: nowrap; }
.composer .ctl:disabled { opacity: 0.5; cursor: default; }
```

- [ ] **Step 4: 跑绿 + 全量 + typecheck**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/Popover.test.tsx` → PASS（4 用例）
Run: `cd desktop && pnpm test` → 全绿（无消费方，零回归）
Run: `cd desktop && pnpm run typecheck` → 零错误

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/components/Popover.tsx desktop/src/renderer/src/components/Popover.test.tsx desktop/src/renderer/src/styles.css
git commit -m "feat(desktop): M3 §2.2 shared Popover with anchor placement, outside-click and Esc close" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 7: Composer 弹层化重写（spec §2.2）

**Files:**
- Modify: `desktop/src/renderer/src/components/Composer.tsx`（触发钮 + Popover；发送链路零改动）
- Modify: `desktop/src/renderer/src/components/Composer.test.tsx`（combobox → 弹层交互）

- [ ] **Step 1: 改测试（先红）**

`Composer.test.tsx` 7 组既有改动（(a) 3 + (b) 2 + (c) 1 + (d) 1）+ 两个新用例：

(a) 三件套元素齐用例：
```
旧:     expect(screen.getByRole('button', { name: /添加文件/ })).toBeTruthy()
新:     expect(screen.getByRole('button', { name: '＋' })).toBeTruthy()
```
```
旧:     expect(screen.getByRole('combobox', { name: '模式' })).toBeTruthy()
新:     expect(screen.getByRole('button', { name: /模式：/ })).toBeTruthy()
```
```
旧:     expect(screen.getByRole('combobox', { name: '模型' })).toBeTruthy()
新:     expect(screen.getByRole('button', { name: /模型：/ })).toBeTruthy()
```

(b) ＋按钮用例：开弹层后点「添加文件…」；× 断言换 aria-label：
```
旧:     await user.click(screen.getByRole('button', { name: /添加文件/ }))
新:     await user.click(screen.getByRole('button', { name: '＋' }))
    await user.click(await screen.findByRole('menuitem', { name: '添加文件…' }))
```
```
旧:     await user.click(screen.getAllByRole('button', { name: '×' })[0])
新:     await user.click(screen.getByRole('button', { name: '移除 b.py' }))
```

(c) Enter 发送 override 用例（selectOptions ×2 → 弹层 ×2；旧串带前行——'干活' 行全文件仅此一处，三行组合唯一）：
```
旧:     await user.type(screen.getByRole('textbox'), '干活')
    await user.selectOptions(screen.getByRole('combobox', { name: '模式' }), 'plan')
    await user.selectOptions(screen.getByRole('combobox', { name: '模型' }), 'glm')
新:     await user.type(screen.getByRole('textbox'), '干活')
    await user.click(screen.getByRole('button', { name: '模式：跟随全局' }))
    await user.click(await screen.findByRole('menuitemradio', { name: 'plan' }))
    await user.click(screen.getByRole('button', { name: '模型：跟随全局' }))
    await user.click(await screen.findByRole('menuitemradio', { name: 'glm' }))
```

(d) postTurn 非 ok 用例（单行 '模式' selectOptions 在 (c) 落前于文件 ：92/:149 两处出现——带前行两行组合消歧）：
```
旧:     await user.type(screen.getByRole('textbox'), 'hi')
    await user.selectOptions(screen.getByRole('combobox', { name: '模式' }), 'plan')
新:     await user.type(screen.getByRole('textbox'), 'hi')
    await user.click(screen.getByRole('button', { name: '模式：跟随全局' }))
    await user.click(await screen.findByRole('menuitemradio', { name: 'plan' }))
```

(e) describe 末尾追加两用例：
```tsx
  it('弹层互斥：开模式再点模型 → 模式关模型开（spec §2.2）', async () => {
    const store = createAgentStore()
    store.setState({
      selectorLists: { routeModes: ['auto', 'plan'], availableProfiles: ['glm'] }
    })
    const user = userEvent.setup()
    render(<Composer store={store} sessionStore={ss} />)
    await user.click(screen.getByRole('button', { name: '模式：跟随全局' }))
    expect(screen.getByTestId('mode-menu')).toBeTruthy()
    await user.click(screen.getByRole('button', { name: '模型：跟随全局' }))
    expect(screen.queryByTestId('mode-menu')).toBeNull()
    expect(screen.getByTestId('model-menu')).toBeTruthy()
  })

  it('busy 时模式/模型触发钮禁用（弹层禁开），＋仍可用', () => {
    const store = createAgentStore()
    store.setState({ busy: true })
    render(<Composer store={store} sessionStore={ss} />)
    expect((screen.getByRole('button', { name: /模式：/ }) as HTMLButtonElement)
      .disabled).toBe(true)
    expect((screen.getByRole('button', { name: /模型：/ }) as HTMLButtonElement)
      .disabled).toBe(true)
    expect((screen.getByRole('button', { name: '＋' }) as HTMLButtonElement)
      .disabled).toBe(false)
  })
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/Composer.test.tsx`
Expected: FAIL——combobox 查询落空（组件还是 select 形态）。

- [ ] **Step 3: 实现——Composer.tsx 全文件替换**

```tsx
import type { KeyboardEvent } from 'react'
import { useRef, useState } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { AgentState, DoneMsgItem } from '../stores/agentStore'
import { lastStreamingIndex } from '../events/applyEvent'
import { useUiStore } from '../stores/uiStore'
import { useSessionStore } from '../stores/sessionStore'
import type { SessionState } from '../stores/sessionStore'
import { postTurn, cancelTurn } from '../api/client'
import type { TurnRequestPayload } from '../api/client'
import { Popover } from './Popover'

type MenuKind = 'plus' | 'mode' | 'model' | null

/** Composer 三件套弹层化（spec §2.2）：＋（文件弹层）、模式/模型 per-turn
 *  弹层（'' = 跟随全局不传字段）、发送/停止双态键。busy 禁发不禁输；
 *  两形态触发钮 busy 禁用（旧 select disabled 语义平移），＋不禁（纯本地）。
 *  草稿 per-session（spec §5.3）；附件/routeMode/profile/sendError 全局
 *  uiStore。弹层互斥由 menu 单态实现（menu===kind 才 open）。 */
export function Composer({
  store,
  sessionStore = useSessionStore
}: {
  store: StoreApi<AgentState>
  sessionStore?: StoreApi<SessionState>
}) {
  const busy = useStore(store, (s) => s.busy)
  const selectorLists = useStore(store, (s) => s.selectorLists)
  const activeId = useStore(sessionStore, (s) => s.activeId)
  // ?? '' 兜底是字符串字面量——空串恒等稳定，无重渲染循环
  const draft = useStore(sessionStore, (s) => s.drafts[s.activeId] ?? '')
  const { attachments, routeMode, profile, sendError } = useUiStore()
  const [menu, setMenu] = useState<MenuKind>(null)
  const plusRef = useRef<HTMLButtonElement>(null)
  const modeRef = useRef<HTMLButtonElement>(null)
  const modelRef = useRef<HTMLButtonElement>(null)
  const close = (): void => setMenu(null)

  const send = async (): Promise<void> => {
    const text = draft.trim()
    if (!text || busy) return
    useUiStore.getState().setSendError('')
    const payload: TurnRequestPayload = { message: text }
    const paths = attachments.map((a) => a.path)
    if (paths.length) payload.attachments = paths
    const ov: { routeMode?: string; profile?: string } = {}
    if (routeMode !== '') ov.routeMode = routeMode
    if (profile !== '') ov.profile = profile
    if (ov.routeMode) payload.route_mode = ov.routeMode
    if (ov.profile) payload.profile = ov.profile
    const r = await postTurn(payload)
    if (r.ok && (ov.routeMode || ov.profile)) {
      // 本轮 override（spec §4.2：仅前端本地显示与随请求传参，不改事件协议）
      // ——置位须在 202 之后：请求被拒（409/422）时徽章不该闪出（本轮）标注
      store.setState({ turnOverride: ov })
    }
    if (r.ok) {
      // 用户气泡提前：202 即入 timeline，不等 turn_started。竞态背景（live
      // 验收缺陷 ④）：turn_started SSE 帧可能先于 202 回包落位——届时末尾
      // 已有流式槽，无条件追加会把用户气泡排到回答之后。故插到最后一个流
      // 式槽之前保序；busy 门控保证发送时至多一个在飞槽，插入点语义唯一
      const s = store.getState()
      const user: DoneMsgItem = {
        kind: 'message',
        streaming: false,
        role: 'user',
        content: text
      }
      const at = lastStreamingIndex(s.timeline)
      store.setState({
        timeline:
          at === -1
            ? [...s.timeline, user]
            : [...s.timeline.slice(0, at), user, ...s.timeline.slice(at)],
        busy: true
      })
      sessionStore.getState().setDraft(activeId, '')
      useUiStore.setState({ attachments: [] })
    } else {
      // 409 双保险 / 422 挡不住的 API 直发兜底——错误一行显示，对话流不动
      useUiStore.getState().setSendError(r.detail)
    }
  }

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>): void => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void send()
    }
  }

  const pickFiles = (): void => {
    close()
    void window.api.pickFiles().then((paths) => {
      if (paths.length) useUiStore.getState().addAttachments(paths)
    })
  }

  /** 弹层选项列：跟随全局（''）置顶，menuitemradio + aria-checked */
  const optionList = (
    value: string,
    options: string[],
    onPick: (v: string) => void
  ) => (
    <>
      {['', ...options].map((v) => (
        <button
          key={v || '_global'}
          role="menuitemradio"
          aria-checked={v === value}
          onClick={() => { onPick(v); close() }}
        >
          {v === '' ? '跟随全局' : v}
        </button>
      ))}
    </>
  )

  return (
    <div className="composer">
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
        <button
          ref={plusRef}
          className="add"
          onClick={() => setMenu(menu === 'plus' ? null : 'plus')}
        >
          ＋
        </button>
        <Popover anchor={plusRef} open={menu === 'plus'} onClose={close}
                 testId="plus-menu">
          <button role="menuitem" onClick={pickFiles}>添加文件…</button>
        </Popover>
      </div>
      <div className="input-row">
        <textarea
          value={draft}
          onChange={(e) =>
            sessionStore.getState().setDraft(activeId, e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="输入任务，Enter 发送，Shift+Enter 换行"
        />
        <button
          ref={modeRef}
          className="ctl"
          disabled={busy}
          onClick={() => setMenu(menu === 'mode' ? null : 'mode')}
        >
          模式：{routeMode === '' ? '跟随全局' : routeMode}
        </button>
        <Popover anchor={modeRef} open={menu === 'mode'} onClose={close}
                 testId="mode-menu">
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
        </button>
        <Popover anchor={modelRef} open={menu === 'model'} onClose={close}
                 testId="model-menu">
          {optionList(profile, selectorLists.availableProfiles,
            (v) => useUiStore.getState().setProfile(v))}
        </Popover>
        {busy ? (
          <button
            className="danger"
            onClick={() =>
              void cancelTurn().then((res) => {
                if (!res.ok) {
                  useUiStore.getState().setSendError(`取消失败：${res.detail}`)
                }
              })
            }
          >
            停止
          </button>
        ) : (
          <button
            className="primary"
            disabled={!draft.trim()}
            onClick={() => void send()}
          >
            发送
          </button>
        )}
      </div>
      {sendError && <div className="send-error">{sendError}</div>}
    </div>
  )
}
```

> 执行注意：上面代码块即 Composer.tsx 完整终态，**无占位/哨兵行**；`RefObject` 已从 import 收掉（文件内不再引用该类型，多留反成死 import）。发送链路（send/onKeyDown/双态键）与旧版逐字一致。

- [ ] **Step 4: 跑绿 + 全量 + typecheck**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/Composer.test.tsx` → PASS
Run: `cd desktop && pnpm test` → 全绿（ChatApp.test 用 textarea 发送，不受影响）
Run: `cd desktop && pnpm run typecheck` → 零错误

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/components/Composer.tsx desktop/src/renderer/src/components/Composer.test.tsx
git commit -m "feat(desktop): M3 §2.2 composer popover-form controls replacing selects" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 8: ↑↓ 输入历史（spec §2.3）

**Files:**
- Create: `desktop/src/renderer/src/lib/inputHistory.ts`
- Create: `desktop/src/renderer/src/lib/inputHistory.test.ts`
- Modify: `desktop/src/renderer/src/components/Composer.tsx`（接线）
- Modify: `desktop/src/renderer/src/components/Composer.test.tsx`（两用例）

- [ ] **Step 1: 写纯函数测试（先红）**

新建 `desktop/src/renderer/src/lib/inputHistory.test.ts`：
```ts
import { describe, expect, it } from 'vitest'
import {
  INITIAL_HISTORY, historyDown, historyUp, historyValue, userMessages
} from './inputHistory'
import type { TimelineItem } from '../stores/agentStore'

describe('inputHistory（spec §2.3）', () => {
  it('↑：空草稿 + 有历史 → 进历史态（index 0）', () => {
    expect(historyUp(INITIAL_HISTORY, '', ['第二条', '第一条'], true))
      .toEqual({ index: 0, stash: '' })
  })
  it('↑：非空草稿但光标在首行 → 也进历史态并暂存草稿', () => {
    expect(historyUp(INITIAL_HISTORY, '草稿', ['m1'], true))
      .toEqual({ index: 0, stash: '草稿' })
  })
  it('↑：非空草稿且光标不在首行 → null 放行换行', () => {
    expect(historyUp(INITIAL_HISTORY, '草稿', ['m1'], false)).toBeNull()
  })
  it('↑：无历史 → null', () => {
    expect(historyUp(INITIAL_HISTORY, '', [], true)).toBeNull()
  })
  it('↑ 历史态内再按：index 上移，钳到末条', () => {
    expect(historyUp({ index: 0, stash: '草稿' }, '', ['m1', 'm0'], true))
      .toEqual({ index: 1, stash: '草稿' })
    expect(historyUp({ index: 1, stash: '草稿' }, '', ['m1', 'm0'], true))
      .toEqual({ index: 1, stash: '草稿' })
  })
  it('↓：历史态 index 0 → 回草稿态（吐还暂存）；草稿态/非末行 → null', () => {
    expect(historyDown({ index: 0, stash: '草稿' }, true))
      .toEqual(INITIAL_HISTORY)
    expect(historyDown(INITIAL_HISTORY, true)).toBeNull()
    expect(historyDown({ index: 1, stash: '' }, false)).toBeNull()
  })
  it('↓：历史态下移一条', () => {
    expect(historyDown({ index: 2, stash: '' }, true))
      .toEqual({ index: 1, stash: '' })
  })
  it('historyValue：历史态取消息、草稿态取暂存', () => {
    expect(historyValue({ index: 1, stash: 'x' }, ['m1', 'm0'])).toBe('m0')
    expect(historyValue(INITIAL_HISTORY, ['m1'])).toBe('')
  })
  it('userMessages：仅 user 定稿、最新在前；流式槽/助手消息/工具卡剔除', () => {
    const tl: TimelineItem[] = [
      { kind: 'message', streaming: false, role: 'user', content: '第一问' },
      { kind: 'message', streaming: false, role: 'assistant', content: '答' },
      { kind: 'tool', callIndex: 0 },
      // 无 hasHint 键：T3 已删 StreamingMsgItem.hasHint（spec §5.3）——本用例
      // 按 T8 执行时点的类型形态书写，勿按当前 agentStore 补 hasHint: false
      { kind: 'message', streaming: true, text: '写一半' },
      { kind: 'message', streaming: false, role: 'user', content: '第二问' }
    ]
    expect(userMessages(tl)).toEqual(['第二问', '第一问'])
  })
})
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/lib/inputHistory.test.ts`
Expected: FAIL——模块不存在。

- [ ] **Step 3: 实现 inputHistory.ts**

新建 `desktop/src/renderer/src/lib/inputHistory.ts`：
```ts
import type { DoneMsgItem, TimelineItem } from '../stores/agentStore'

/** ↑↓ 输入历史（spec §2.3）纯函数。状态机：index=-1 = 草稿态（stash 存
 *  进入历史态前的草稿）；index>=0 = 历史态（显示 userMsgs[index]）。
 *  userMsgs 由调用方传「最新在前」的定稿用户消息数组 */

export interface HistoryState {
  index: number
  stash: string
}

export const INITIAL_HISTORY: HistoryState = { index: -1, stash: '' }

/** ↑：草稿为空或光标在首行且存在历史才拦截（返回新状态）；否则 null 放行。
 *  进历史态时暂存当前草稿；已在历史态则上移（钳到末条） */
export function historyUp(
  hist: HistoryState,
  draft: string,
  userMsgs: string[],
  caretAtFirstLine: boolean
): HistoryState | null {
  if (userMsgs.length === 0) return null
  if (hist.index === -1) {
    if (draft !== '' && !caretAtFirstLine) return null
    return { index: 0, stash: draft }
  }
  return { ...hist, index: Math.min(hist.index + 1, userMsgs.length - 1) }
}

/** ↓：非历史态或光标不在末行 → null 放行；index 0 → 回草稿态（吐还暂存）；
 *  否则下移一条 */
export function historyDown(
  hist: HistoryState,
  caretAtLastLine: boolean
): HistoryState | null {
  if (hist.index === -1 || !caretAtLastLine) return null
  if (hist.index === 0) return INITIAL_HISTORY
  return { ...hist, index: hist.index - 1 }
}

/** 当前应显示的文本：历史态取历史消息，草稿态取暂存草稿 */
export function historyValue(hist: HistoryState, userMsgs: string[]): string {
  return hist.index === -1 ? hist.stash : userMsgs[hist.index]
}

/** 编辑脱离历史态（onChange 调） */
export function historyReset(): HistoryState {
  return INITIAL_HISTORY
}

/** 从 timeline 提取定稿用户消息，最新在前。源 = timeline 的 user 定稿
 *  （spec §2.3）：202 乐观插入与历史重放同构，一条路径覆盖两来源 */
export function userMessages(timeline: TimelineItem[]): string[] {
  return timeline
    .filter(
      (t): t is DoneMsgItem =>
        t.kind === 'message' && !t.streaming && t.role === 'user'
    )
    .map((t) => t.content)
    .reverse()
}
```

- [ ] **Step 4: 跑绿**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/lib/inputHistory.test.ts` → PASS（9 用例）

- [ ] **Step 5: Composer 集成测试（先红）**

`Composer.test.tsx` describe 末尾追加（import 区补 `act`——RTL re-export：`import { act, cleanup, render, screen } from '@testing-library/react'`）：
```tsx
  it('↑↓ 历史：↑ 召回最近定稿；继续 ↑ 上翻；↓ 到底回草稿；编辑脱离', async () => {
    const store = createAgentStore()
    store.setState({
      timeline: [
        { kind: 'message', streaming: false, role: 'user', content: '第一问' },
        { kind: 'message', streaming: false, role: 'assistant', content: '答' },
        { kind: 'message', streaming: false, role: 'user', content: '第二问' }
      ]
    })
    const user = userEvent.setup()
    render(<Composer store={store} sessionStore={ss} />)
    const ta = screen.getByRole('textbox') as HTMLTextAreaElement
    await user.type(ta, '{arrowup}')
    expect(ta.value).toBe('第二问')
    await user.type(ta, '{arrowup}')
    expect(ta.value).toBe('第一问')
    await user.type(ta, '{arrowdown}')
    expect(ta.value).toBe('第二问')
    await user.type(ta, '{arrowdown}')
    expect(ta.value).toBe('')
    // 编辑脱离：召回后输入 → 回草稿态；再 ↑ 回到最近一条
    await user.type(ta, '{arrowup}')
    expect(ta.value).toBe('第二问')
    await user.type(ta, 'x')
    expect(ta.value).toBe('第二问x')
    await user.type(ta, '{arrowup}')
    expect(ta.value).toBe('第二问')
  })

  it('切换会话重置历史态（回到目标会话草稿）', async () => {
    const store = createAgentStore()
    store.setState({
      timeline: [
        { kind: 'message', streaming: false, role: 'user', content: '旧问' }
      ]
    })
    const user = userEvent.setup()
    render(<Composer store={store} sessionStore={ss} />)
    const ta = screen.getByRole('textbox') as HTMLTextAreaElement
    await user.type(ta, '{arrowup}')
    expect(ta.value).toBe('旧问')
    act(() => ss.getState().setActive('s2')) // 同步 DOM 断言须在 act 内落定
    expect(ta.value).toBe('') // s2 无草稿、历史态已随 activeId 重置
  })
```

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/Composer.test.tsx` → 新两用例 FAIL（未接线）。

- [ ] **Step 6: Composer 接线**

**6.1** import 区追加：
```
旧: import type { TurnRequestPayload } from '../api/client'
新: import type { TurnRequestPayload } from '../api/client'
import {
  INITIAL_HISTORY, historyDown, historyReset, historyUp,
  historyValue, userMessages
} from '../lib/inputHistory'
import type { HistoryState } from '../lib/inputHistory'
```

**6.2** 头部注释第一行同步（弹层化 → 弹层化 + ↑↓ 历史，保持注释与实现一致）：
```
旧: /** Composer 三件套弹层化（spec §2.2）：＋（文件弹层）、模式/模型 per-turn
新: /** Composer 三件套弹层化 + ↑↓ 输入历史（spec §2.2/§2.3）：＋（文件弹层）、模式/模型 per-turn
```

**6.3** useState 区追加状态与 effect：
```
旧:   const [menu, setMenu] = useState<MenuKind>(null)
新:   const [menu, setMenu] = useState<MenuKind>(null)
  // ↑↓ 历史态（spec §2.3）：会话切换即重置（历史源是本会话 timeline）
  const [hist, setHist] = useState<HistoryState>(INITIAL_HISTORY)
```

**6.4** 订阅区追加 timeline（放在 `const draft = ...` 行后）：
```
旧:   const { attachments, routeMode, profile, sendError } = useUiStore()
新:   const timeline = useStore(store, (s) => s.timeline)
  const { attachments, routeMode, profile, sendError } = useUiStore()
```

**6.5** `const close = (): void => setMenu(null)` 行后追加 recall 辅助：
```
新:   const close = (): void => setMenu(null)
  const recall = (h: HistoryState): void => {
    setHist(h)
    sessionStore.getState().setDraft(activeId, historyValue(h, userMessages(timeline)))
  }
```

**6.6** onKeyDown 整函数替换：
```
旧:
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>): void => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void send()
    }
  }
新:
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>): void => {
    const ta = e.currentTarget
    if (e.key === 'ArrowUp') {
      // 首行判定：光标前无换行 = 在首行 → 劫持翻历史；非首行 ↑ 交给光标移动不劫持（spec §2.3）
      const before = ta.value.slice(0, ta.selectionStart)
      const next = historyUp(hist, ta.value, userMessages(timeline),
                             !before.includes('\n'))
      if (next) {
        e.preventDefault()
        recall(next)
        return
      }
    }
    if (e.key === 'ArrowDown') {
      const after = ta.value.slice(ta.selectionStart)
      const next = historyDown(hist, !after.includes('\n'))
      if (next) {
        e.preventDefault()
        recall(next)
        return
      }
    }
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void send()
    }
  }
```

**6.7** onChange 整段替换（编辑脱离）：
```
旧:           onChange={(e) =>
            sessionStore.getState().setDraft(activeId, e.target.value)}
新:           onChange={(e) => {
            if (hist.index !== -1) setHist(historyReset()) // 编辑脱离历史态
            sessionStore.getState().setDraft(activeId, e.target.value)
          }}
```

**6.8** send 成功分支草稿清空行后追加历史复位：
```
旧:       sessionStore.getState().setDraft(activeId, '')
      useUiStore.setState({ attachments: [] })
新:       sessionStore.getState().setDraft(activeId, '')
      setHist(INITIAL_HISTORY) // 发送后回草稿态（spec §2.3）
      useUiStore.setState({ attachments: [] })
```

**6.9** 会话切换重置（import useEffect 并加 effect，放在组件体内订阅区之后）：
```
旧: import type { KeyboardEvent } from 'react'
import { useRef, useState } from 'react'
新: import { useEffect } from 'react'
import type { KeyboardEvent } from 'react'
import { useRef, useState } from 'react'
```
```
旧:   const recall = (h: HistoryState): void => {
新:   useEffect(() => {
    setHist(INITIAL_HISTORY) // 切会话：历史态作废（spec §2.3 编辑脱离的会话级版本）
  }, [activeId])
  const recall = (h: HistoryState): void => {
```

- [ ] **Step 7: 跑绿 + 全量 + typecheck**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/Composer.test.tsx src/renderer/src/lib/inputHistory.test.ts` → PASS
Run: `cd desktop && pnpm test` → 全绿
Run: `cd desktop && pnpm run typecheck` → 零错误

- [ ] **Step 8: Commit**

```bash
git add desktop/src/renderer/src/lib/inputHistory.ts desktop/src/renderer/src/lib/inputHistory.test.ts desktop/src/renderer/src/components/Composer.tsx desktop/src/renderer/src/components/Composer.test.tsx
git commit -m "feat(desktop): M3 §2.3 up/down input history recall from finalized user turns" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 9: 欢迎态 hero（spec §2.1）

**Files:**
- Modify: `desktop/src/renderer/src/components/ChatApp.tsx`（timelineEmpty 条件渲染）
- Modify: `desktop/src/renderer/src/components/Composer.tsx`（hero prop）
- Modify: `desktop/src/renderer/src/styles.css`（.hero 块）
- Modify: `desktop/src/renderer/src/components/ChatApp.test.tsx`、`Composer.test.tsx`

> 本任务只做 timelineEmpty 单条件；viewMode==='skills' 分支归 Task 11（Chunk 4），保证每任务结束时全绿。

- [ ] **Step 1: 写测试（先红）**

`ChatApp.test.tsx` describe 末尾追加：
```tsx
  it('M3 欢迎态：空 timeline 渲染 hero；有内容切回对话流（spec §2.1）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal('fetch', mockFetch({ ...SNAP1, history: [] }))
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    expect(await screen.findByText('你好，今天要做点什么？')).toBeTruthy()
    expect(screen.getByRole('textbox')).toBeTruthy() // hero composer 可输入
    expect(screen.queryByText('早前问题')).toBeNull()
    // delta 进流式槽 → timeline 非空 → hero 隐、对话流现
    act(() => {
      FakeEventSource.last!.emit('message_delta', {
        type: 'message_delta', seq: 1, ts: '', data: { text: '开始回答' }
      })
    })
    expect(await screen.findByText('开始回答')).toBeTruthy()
    expect(screen.queryByText('你好，今天要做点什么？')).toBeNull()
  })
```

`Composer.test.tsx` describe 末尾追加：
```tsx
  it('hero 形态：wrapper 类换 hero-composer（皮肤归 CSS）', () => {
    const { container } = render(
      <Composer store={createAgentStore()} sessionStore={ss} hero />)
    expect(container.querySelector('.composer.hero-composer')).toBeTruthy()
  })
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/ChatApp.test.tsx src/renderer/src/components/Composer.test.tsx`
Expected: FAIL——ChatApp 无 hero 渲染（问候标题元素缺失。注：vitest 不做类型检查，类型错由实现落盘后的 typecheck 步骤暴露）。

- [ ] **Step 3: 实现**

**3.1** Composer hero prop（Task 8 终版基础上；spec §2.1 写 `variant: 'hero' | 'dock'` 两形态——实现收敛为 `hero?: boolean` 单 prop（缺省即 dock），语义等价，皮肤类名 `hero-composer`）：
```
旧:
export function Composer({
  store,
  sessionStore = useSessionStore
}: {
  store: StoreApi<AgentState>
  sessionStore?: StoreApi<SessionState>
}) {
新:
export function Composer({
  store,
  sessionStore = useSessionStore,
  hero = false
}: {
  store: StoreApi<AgentState>
  sessionStore?: StoreApi<SessionState>
  /** 欢迎态（spec §2.1）：换 hero-composer 皮肤，逻辑零差异 */
  hero?: boolean
}) {
```
```
旧:   return (
    <div className="composer">
新:   return (
    <div className={hero ? 'composer hero-composer' : 'composer'}>
```

**3.2** ChatApp：订阅区追加
```
旧:   const pending = useStore(sessionStore, (s) => s.pending)
  const needsRefresh = useStore(store, (s) => s.needsRefresh)
新:   const pending = useStore(sessionStore, (s) => s.pending)
  const needsRefresh = useStore(store, (s) => s.needsRefresh)
  const timelineEmpty = useStore(store, (s) => s.timeline.length === 0)
```

**3.3** ChatApp JSX 中栏替换 + dock Composer 条件化（ApprovalModal 保持条件外——审批与欢迎态零耦合）：
```
旧:         <TitleBar store={store} sessionStore={sessionStore} />
        <ConversationView store={store} />
新:         <TitleBar store={store} sessionStore={sessionStore} />
        {timelineEmpty ? (
          <div className="hero">
            <h1>你好，今天要做点什么？</h1>
            <Composer store={store} hero />
          </div>
        ) : (
          <ConversationView store={store} />
        )}
```
```
旧:         <Composer store={store} />
新:         {!timelineEmpty && <Composer store={store} />}
```
hero 可见时 dock Composer 必须同时摘除——否则 DOM 同屏两个 textbox（hero
用例 getByRole('textbox') 命中歧义；UI 上也是双输入框）。

**3.4** `styles.css` 追加（放弹层块之后）：
```css
/* ── 欢迎态 hero（spec §2.1）：空 timeline 中栏整体替换 ── */
.hero { flex: 1; display: flex; flex-direction: column;
        align-items: center; justify-content: center;
        gap: var(--space-6); min-height: 0; }
.hero h1 { font-size: var(--font-size-lg); font-weight: 600;
           color: var(--fg-primary); margin: 0; }
.composer.hero-composer {
  border-top: none;
  /* 覆盖 .composer 的 10px 20% 横向大内边距——680px 框内不吃 20%；
     900px 媒询内的窄窗覆盖（特异性 0-1-0）也一并被本块 0-2-0 压过 */
  padding: var(--space-3) var(--space-4);
  width: min(680px, 92%);
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
}
```

- [ ] **Step 4: 跑绿 + 全量 + typecheck**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/ChatApp.test.tsx src/renderer/src/components/Composer.test.tsx` → PASS
Run: `cd desktop && pnpm test` → 全绿（既有用例绝大多数带 SNAP1 历史不走 hero；唯一例外是终审 I-1 回归用例切到 timeline 为空的会话 C，会瞬时穿 hero 分支——hero 态下 queryByText('早前问题') 本就为 null、断言照过，勿把瞬时 hero 渲染误读为回归）
Run: `cd desktop && pnpm run typecheck` → 零错误

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/components/ChatApp.tsx desktop/src/renderer/src/components/Composer.tsx desktop/src/renderer/src/styles.css desktop/src/renderer/src/components/ChatApp.test.tsx desktop/src/renderer/src/components/Composer.test.tsx
git commit -m "feat(desktop): M3 §2.1 welcome hero state replacing empty feed, hero composer variant" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

## Chunk 4: 新功能面——技能与连接器页 / 左下角菜单 / 版本注入（spec §3）

### Task 10: SkillsPage 静态壳（spec §3.3）

**Files:**
- Create: `desktop/src/renderer/src/components/SkillsPage.tsx`
- Create: `desktop/src/renderer/src/components/SkillsPage.test.tsx`
- Modify: `desktop/src/renderer/src/styles.css`（.skills-* 块）

- [ ] **Step 1: 写测试（先红）**

新建 `desktop/src/renderer/src/components/SkillsPage.test.tsx`：
```tsx
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { SkillsPage } from './SkillsPage'

afterEach(cleanup)

describe('SkillsPage（spec §3.3 静态壳）', () => {
  it('默认技能 tab：三张静态卡', () => {
    render(<SkillsPage onBack={vi.fn()} />)
    expect(screen.getByTestId('skills-page')).toBeTruthy()
    expect(screen.getByText('网页阅读')).toBeTruthy()
    expect(screen.getByText('文档解析')).toBeTruthy()
    expect(screen.getByText('代码检索')).toBeTruthy()
  })

  it('切连接器 tab：空态卡', () => {
    render(<SkillsPage onBack={vi.fn()} />)
    fireEvent.click(screen.getByRole('tab', { name: '连接器' }))
    expect(screen.getByTestId('connectors-empty')).toBeTruthy()
    expect(screen.queryByText('网页阅读')).toBeNull()
  })

  it('Esc 与返回按钮都回调 onBack', () => {
    const onBack = vi.fn()
    render(<SkillsPage onBack={onBack} />)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(onBack).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByText('← 返回对话'))
    expect(onBack).toHaveBeenCalledTimes(2)
  })
})
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/SkillsPage.test.tsx`
Expected: FAIL——模块不存在。

- [ ] **Step 3: 实现**

新建 `desktop/src/renderer/src/components/SkillsPage.tsx`：
```tsx
import { useEffect, useState } from 'react'

/** 技能与连接器页（spec §3.3 静态壳）：两 tab、Esc/返回回 chat。
 *  不落盘、不依赖任何 store——唯一出口 onBack（零耦合） */
const SKILLS = [
  { name: '网页阅读', tag: '已内置',
    desc: '抓取并解析网页正文（占位文案，后续批次接入真实技能）' },
  { name: '文档解析', tag: '规划中', desc: 'PDF/Word 等格式转文本（占位文案）' },
  { name: '代码检索', tag: '规划中', desc: '工作区内语义搜索（占位文案）' }
]

export function SkillsPage({ onBack }: { onBack: () => void }) {
  const [tab, setTab] = useState<'skills' | 'connectors'>('skills')
  useEffect(() => {
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') onBack()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onBack])
  return (
    <div className="skills-page" data-testid="skills-page">
      <div className="skills-head">
        <button className="back" onClick={onBack}>← 返回对话</button>
        <h2>技能与连接器</h2>
      </div>
      <div className="skills-tabs" role="tablist">
        <button
          role="tab" aria-selected={tab === 'skills'}
          className={tab === 'skills' ? 'tab active' : 'tab'}
          onClick={() => setTab('skills')}
        >
          技能 Skill
        </button>
        <button
          role="tab" aria-selected={tab === 'connectors'}
          className={tab === 'connectors' ? 'tab active' : 'tab'}
          onClick={() => setTab('connectors')}
        >
          连接器
        </button>
      </div>
      {tab === 'skills' ? (
        <div className="skills-grid">
          {SKILLS.map((s) => (
            <div className="skill-card" key={s.name}>
              <div className="skill-name">
                {s.name}
                <span className="skill-tag">{s.tag}</span>
              </div>
              <div className="skill-desc">{s.desc}</div>
            </div>
          ))}
        </div>
      ) : (
        <div className="skill-card" data-testid="connectors-empty">
          <div className="skill-name">暂无连接器</div>
          <div className="skill-desc">后续批次接入</div>
        </div>
      )}
    </div>
  )
}
```

`styles.css` 追加：
```css
/* ── 技能与连接器页（spec §3.3 静态壳）── */
.skills-page { flex: 1; display: flex; flex-direction: column;
               gap: var(--space-3); padding: var(--space-4); min-height: 0; }
.skills-head { display: flex; align-items: center; gap: var(--space-3); }
.skills-head .back { border: none; background: transparent;
                     color: var(--accent); cursor: pointer; padding: 0; }
.skills-head h2 { font-size: var(--font-size-lg); margin: 0;
                  color: var(--fg-primary); }
.skills-tabs { display: flex; gap: var(--space-2); }
.skills-tabs .tab { background: var(--bg-card); border: 1px solid var(--border);
                    color: var(--fg-secondary); cursor: pointer;
                    border-radius: var(--radius-control);
                    padding: var(--space-1) var(--space-3);
                    font-size: var(--font-size-md); }
.skills-tabs .tab.active { color: var(--fg-primary);
                           outline: 1px solid var(--accent); }
.skills-grid { display: grid; grid-template-columns: 1fr;
               gap: var(--space-2); overflow-y: auto; }
.skill-card { background: var(--bg-card); border: 1px solid var(--border);
              border-radius: var(--radius-card); padding: var(--space-3); }
.skill-name { color: var(--fg-primary); font-size: var(--font-size-md);
              display: flex; gap: var(--space-2); align-items: center; }
.skill-tag { background: var(--bg-raised); color: var(--fg-secondary);
             border-radius: var(--radius-control); padding: 1px 6px;
             font-size: var(--font-size-sm); }
.skill-desc { color: var(--fg-secondary); font-size: var(--font-size-md);
              margin-top: var(--space-1); }
```

- [ ] **Step 4: 跑绿 + 全量 + typecheck**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/SkillsPage.test.tsx` → PASS（3 用例）
Run: `cd desktop && pnpm test` → 全绿
Run: `cd desktop && pnpm run typecheck` → 零错误（SkillsPage 两文件本任务落盘即验，不拖到 T11 才暴露类型错）

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/components/SkillsPage.tsx desktop/src/renderer/src/components/SkillsPage.test.tsx desktop/src/renderer/src/styles.css
git commit -m "feat(desktop): M3 §3.3 skills-and-connectors static page shell with two tabs" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 11: 接线——viewMode / 版本注入 / 左下角菜单（spec §3.1-§3.3）

**Files:**
- Create: `desktop/src/renderer/src/version.ts`
- Modify: `desktop/src/renderer/src/stores/uiStore.ts`、`desktop/electron.vite.config.ts`
- Modify: `desktop/src/renderer/src/components/SessionList.tsx`、`ChatApp.tsx`、`styles.css`
- Modify: `desktop/src/renderer/src/components/SessionList.test.tsx`、`ChatApp.test.tsx`

- [ ] **Step 1: version.ts + define 注入（无独立测试，消费方测试覆盖）**

新建 `desktop/src/renderer/src/version.ts`：
```ts
/** 构建期由 electron-vite define 注入 package.json version（spec §3.2，
 *  单落点=关于卡）；vitest 无 define → 兜底 'dev'，测试断言不依赖构建
 *  产物（live ① 看真值） */
declare const VITE_APP_VERSION: string | undefined
export const APP_VERSION: string =
  typeof VITE_APP_VERSION === 'string' ? VITE_APP_VERSION : 'dev'
```

`electron.vite.config.ts` 两处：
```
旧:
import { defineConfig, externalizeDepsPlugin } from 'electron-vite'
import react from '@vitejs/plugin-react'
import type { Plugin } from 'vite'
新:
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig, externalizeDepsPlugin } from 'electron-vite'
import react from '@vitejs/plugin-react'
import type { Plugin } from 'vite'
```
```
旧: export default defineConfig({
  main: { plugins: [externalizeDepsPlugin()] },
  preload: { plugins: [externalizeDepsPlugin()] },
  renderer: { plugins: [react(), stripCspMetaInDev()] }
})
新: const pkg = JSON.parse(
  readFileSync(fileURLToPath(new URL('./package.json', import.meta.url)),
               'utf8')) as { version: string }

export default defineConfig({
  main: { plugins: [externalizeDepsPlugin()] },
  preload: { plugins: [externalizeDepsPlugin()] },
  renderer: {
    plugins: [react(), stripCspMetaInDev()],
    // 关于卡版本号构建期注入（spec §3.2）；vitest 侧由 version.ts 兜底
    define: { VITE_APP_VERSION: JSON.stringify(pkg.version) }
  }
})
```

- [ ] **Step 2: uiStore 加 viewMode**

`uiStore.ts` 四处：
```
旧: interface UiState {
  attachments: Attachment[]
新: interface UiState {
  attachments: Attachment[]
  /** 中栏视图（spec §3.3）：chat=对话流 / skills=技能与连接器页；
   *  临时态不落盘（重启即回 chat） */
  viewMode: 'chat' | 'skills'
```
```
旧:   followBottom: boolean
  sendError: string
  addAttachments(paths: string[]): void
新:   followBottom: boolean
  sendError: string
  setViewMode(m: 'chat' | 'skills'): void
  addAttachments(paths: string[]): void
```
```
旧:   followBottom: true,
  sendError: '',
新:   followBottom: true,
  sendError: '',
  viewMode: 'chat',
```
```
旧:   setFollowBottom: (b) => set({ followBottom: b }),
新:   setFollowBottom: (b) => set({ followBottom: b }),
  setViewMode: (m) => set({ viewMode: m }),
```

- [ ] **Step 3: 改测试（先红）**

`SessionList.test.tsx`：**不新增 import**（本批新增用例全用既有 fireEvent）+ helper 签名扩展：
```
旧: function mount(onSwitch = vi.fn(), onNew = vi.fn()) {
  return render(<SessionList store={st} onSwitch={onSwitch} onNew={onNew} />)
}
新: function mount(
  onSwitch = vi.fn(),
  onNew = vi.fn(),
  busy = false,
  onOpenSkills = vi.fn()
) {
  return render(
    <SessionList store={st} busy={busy} onSwitch={onSwitch} onNew={onNew}
                 onOpenSkills={onOpenSkills} />
  )
}
```
（`busy` props 不存在会 typecheck 红——实现前测试红即此。）

describe 末尾追加：
```tsx
describe('SessionList 应用菜单（spec §3.1）', () => {
  it('⚓ 开菜单：设置置灰；技能与连接器回调；关于开卡显版本', () => {
    st.getState().setSessions({ sessions: [], active_id: '' })
    const onOpenSkills = vi.fn()
    mount(vi.fn(), vi.fn(), false, onOpenSkills)
    fireEvent.click(screen.getByText('⚓ AgentKeel ▾'))
    expect(screen.getByTestId('app-menu')).toBeTruthy()
    expect((screen.getByRole('menuitem', { name: /设置/ }) as HTMLButtonElement)
      .disabled).toBe(true)
    fireEvent.click(screen.getByRole('menuitem', { name: /技能与连接器/ }))
    expect(onOpenSkills).toHaveBeenCalledTimes(1)
    expect(screen.queryByTestId('app-menu')).toBeNull() // 点完即关
    fireEvent.click(screen.getByText('⚓ AgentKeel ▾'))
    fireEvent.click(screen.getByRole('menuitem', { name: /关于/ }))
    expect(screen.getByTestId('about-card')).toBeTruthy()
    expect(screen.getByText(/版本/)).toBeTruthy() // vitest 兜底 'dev'
  })

  it('busy 时技能与连接器置灰（spec §3.3 idle 才可进）', () => {
    st.getState().setSessions({ sessions: [], active_id: '' })
    const onOpenSkills = vi.fn()
    mount(vi.fn(), vi.fn(), true, onOpenSkills)
    fireEvent.click(screen.getByText('⚓ AgentKeel ▾'))
    const item = screen.getByRole('menuitem',
      { name: /技能与连接器/ }) as HTMLButtonElement
    expect(item.disabled).toBe(true)
    fireEvent.click(item)
    expect(onOpenSkills).not.toHaveBeenCalled()
  })
})
```

`ChatApp.test.tsx`：beforeEach 头部加 uiStore 复位：
```
旧:   beforeEach(() => {
    window.api = {
新:   beforeEach(() => {
    useUiStore.setState({ viewMode: 'chat', sendError: '' }) // M3 中栏视图复位
    window.api = {
```
describe 末尾追加两用例：
```tsx
  it('M3 技能页：菜单进入 → 中栏替换、左右栏保留；Esc 回对话（spec §3.3）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal('fetch', mockFetch())
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    await within(screen.getByRole('navigation')).findByText('会话 1')
    await screen.findByText('早前问题')
    fireEvent.click(screen.getByText('⚓ AgentKeel ▾'))
    fireEvent.click(screen.getByRole('menuitem', { name: /技能与连接器/ }))
    expect(await screen.findByTestId('skills-page')).toBeTruthy()
    expect(screen.queryByText('早前问题')).toBeNull() // 中栏已替换
    expect(screen.getByRole('navigation')).toBeTruthy() // 左栏保留
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(await screen.findByText('早前问题')).toBeTruthy() // 回对话流
  })

  it('M3 busy 时技能与连接器入口置灰（agentStore busy 直通菜单）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal('fetch', mockFetch({ ...SNAP1, busy: true }))
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    await within(screen.getByRole('navigation')).findByText('会话 1')
    await screen.findByText('早前问题') // busy 随 refreshState 到位后再点菜单
    fireEvent.click(screen.getByText('⚓ AgentKeel ▾'))
    expect((screen.getByRole('menuitem', { name: /技能与连接器/ }) as HTMLButtonElement)
      .disabled).toBe(true)
  })
```

- [ ] **Step 4: 跑测试确认失败**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/SessionList.test.tsx src/renderer/src/components/ChatApp.test.tsx`
Expected: FAIL——SessionList 无 busy/onOpenSkills props（菜单元素缺失。注：vitest 不做类型检查，TS 报错要到实现落盘后的 typecheck 步骤才暴露，此步红以断言为准）。

- [ ] **Step 5: 实现**

**5.1** `SessionList.tsx` 全文件替换：
```tsx
import { useRef, useState } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { SessionMarks, SessionState } from '../stores/sessionStore'
import { Popover } from './Popover'
import { APP_VERSION } from '../version'

/** 左栏会话列表 + 左下角应用菜单（spec §3.1）。busy 经 props 注入（
 *  agentStore 归 ChatApp 持有）：技能页入口 busy 时置灰（§3.3 idle 才可进） */
export function SessionList({
  store, busy, onSwitch, onNew, onOpenSkills
}: {
  store: StoreApi<SessionState>
  busy: boolean
  onSwitch: (sid: string) => void
  onNew: () => void
  onOpenSkills: () => void
}) {
  const sessions = useStore(store, (s) => s.sessions)
  const activeId = useStore(store, (s) => s.activeId)
  const marks = useStore(store, (s) => s.marks)
  const [menuOpen, setMenuOpen] = useState(false)
  const [aboutOpen, setAboutOpen] = useState(false)
  const menuBtnRef = useRef<HTMLButtonElement>(null)
  return (
    <nav className="session-list" aria-label="会话列表">
      <button className="new-session" onClick={onNew}>＋ 新会话</button>
      <ul>
        {sessions.map((s) => {
          const m: SessionMarks | undefined = marks[s.session_id]
          const busyNow = m?.busy || s.busy
          const dirty = m?.dirty ?? false
          return (
            <li key={s.session_id}>
              <button
                className={s.session_id === activeId ? 's-item active' : 's-item'}
                onClick={() => onSwitch(s.session_id)}
                title={s.title}
              >
                <span className="s-title">{s.title}</span>
                {busyNow && <span className="dot busy" title="运行中" />}
                {dirty && <span className="dirty-mark" title="有未读更新">●</span>}
              </button>
            </li>
          )
        })}
      </ul>
      <div className="app-menu">
        <button
          ref={menuBtnRef}
          className="app-menu-btn"
          onClick={() => { setAboutOpen(false); setMenuOpen((o) => !o) }}
        >
          ⚓ AgentKeel ▾
        </button>
        <Popover anchor={menuBtnRef} open={menuOpen}
                 onClose={() => setMenuOpen(false)} placement="top-start"
                 testId="app-menu">
          <button role="menuitem" disabled title="后续批次接入">⚙ 设置</button>
          <button
            role="menuitem"
            disabled={busy}
            title={busy ? '任务执行中暂不可进' : undefined}
            onClick={() => { setMenuOpen(false); onOpenSkills() }}
          >
            🧩 技能与连接器
          </button>
          <button role="menuitem"
                  onClick={() => { setMenuOpen(false); setAboutOpen(true) }}>
            ℹ 关于
          </button>
        </Popover>
        <Popover anchor={menuBtnRef} open={aboutOpen}
                 onClose={() => setAboutOpen(false)} placement="top-start"
                 testId="about-pop">
          <div className="about-card" data-testid="about-card">
            <div className="about-name">⚓ AgentKeel</div>
            <div className="about-version">版本 {APP_VERSION}</div>
            <button role="menuitem" onClick={() => setAboutOpen(false)}>关闭</button>
          </div>
        </Popover>
      </div>
    </nav>
  )
}
```

**5.2** `ChatApp.tsx` 三处：
```
旧: import { SessionList } from './SessionList'
新: import { SessionList } from './SessionList'
import { SkillsPage } from './SkillsPage'
```
```
旧:   const timelineEmpty = useStore(store, (s) => s.timeline.length === 0)
新:   const timelineEmpty = useStore(store, (s) => s.timeline.length === 0)
  const busy = useStore(store, (s) => s.busy)
  const viewMode = useUiStore((s) => s.viewMode)
```
```
旧:       <SessionList store={sessionStore} onSwitch={(sid) => void switchTo(sid)}
                   onNew={() => void handleNew()} />
新:       <SessionList store={sessionStore} busy={busy}
                   onSwitch={(sid) => void switchTo(sid)}
                   onNew={() => void handleNew()}
                   onOpenSkills={() =>
                     useUiStore.getState().setViewMode('skills')} />
```
```
旧:         {timelineEmpty ? (
          <div className="hero">
            <h1>你好，今天要做点什么？</h1>
            <Composer store={store} hero />
          </div>
        ) : (
          <ConversationView store={store} />
        )}
新:         {viewMode === 'skills' ? (
          <SkillsPage onBack={() => useUiStore.getState().setViewMode('chat')} />
        ) : timelineEmpty ? (
          <div className="hero">
            <h1>你好，今天要做点什么？</h1>
            <Composer store={store} hero />
          </div>
        ) : (
          <ConversationView store={store} />
        )}
```

**5.3** `styles.css` 追加：
```css
/* ── 左下角应用菜单与关于卡（spec §3.1/§3.2）── */
.app-menu { margin-top: auto; position: relative; }
.app-menu-btn {
  width: 100%; padding: var(--space-2);
  background: var(--bg-card); border: 1px solid var(--border);
  border-radius: var(--radius-control); color: var(--fg-primary);
  cursor: pointer; font-size: var(--font-size-md);
}
.about-card { padding: var(--space-2); display: flex;
              flex-direction: column; gap: var(--space-1); }
.about-name { color: var(--fg-primary); font-weight: 600; }
.about-version { color: var(--fg-secondary); font-size: var(--font-size-sm); }
```

- [ ] **Step 6: 跑绿 + 全量 + typecheck**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/SessionList.test.tsx src/renderer/src/components/ChatApp.test.tsx` → PASS
Run: `cd desktop && pnpm test` → 全绿
Run: `cd desktop && pnpm run typecheck` → 零错误

- [ ] **Step 7: Commit**

```bash
git add desktop/src/renderer/src/version.ts desktop/electron.vite.config.ts desktop/src/renderer/src/stores/uiStore.ts desktop/src/renderer/src/components/SessionList.tsx desktop/src/renderer/src/components/ChatApp.tsx desktop/src/renderer/src/styles.css desktop/src/renderer/src/components/SessionList.test.tsx desktop/src/renderer/src/components/ChatApp.test.tsx
git commit -m "feat(desktop): M3 §3 app menu with about card (build-time version) and skills page wiring" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

## Chunk 5: 行为修正——会话列表稳定排序 / html 预览协议（spec §4）

### Task 12: GET /api/sessions 稳定排序（spec §4.1，Python 唯一改动点）

**Files:**
- Modify: `webserver.py:587-592`（api_sessions 排序键）
- Modify: `tests/test_v20_m2_sessions.py:489-512`（排序契约改写 + 新增并列 tiebreak 用例）

背景：M2 live 验收发现列表顺序抖动——`updated_at` 降序下，同刻创建的会话随
内部 dict 迭代顺序漂移。spec §4.1 定档：排序键改 `(created_at, session_id)`
元组倒序（按创建先后，同毫秒并列时 session_id 字典序大者在前）。

- [ ] **Step 1: 改测试（先红）**

`tests/test_v20_m2_sessions.py` 两处。

**① 改写 `test_sessions_list_sorted_and_busy_marked`**（旧契约 updated_at 降序
作废；显式钉死 created_at，不赌时钟精度）：
```python
旧:
def test_sessions_list_sorted_and_busy_marked(web):
    """GET /api/sessions（spec §4.1）：updated_at 降序；busy 只标 owner。"""
    state, client, _tmp = web
    rec_b = state.store.create()
    rec_b.title = "会话 B"
    state.store.touch(rec_b)
    state.store.save(rec_b)
    state.active_id = rec_b.session_id
新:
def test_sessions_list_sorted_and_busy_marked(web):
    """GET /api/sessions（spec §4.1）：(created_at, session_id) 元组倒序；
    busy 只标 owner。"""
    state, client, _tmp = web
    rec_b = state.store.create()
    rec_b.title = "会话 B"
    rec_b.created_at = "2099-01-01T00:00:00.000Z"   # 显式钉死，不赌时钟精度
    state.store.save(rec_b)
    state.active_id = rec_b.session_id
```
```
旧:     ids = [s["session_id"] for s in body["sessions"]]
    assert ids[0] == rec_b.session_id               # touched → 降序首位
新:     ids = [s["session_id"] for s in body["sessions"]]
    assert ids[0] == rec_b.session_id               # created_at 最新 → 首位
```
（其余 busy 断言与摘要字段断言不动。注意：重写后的排序用例在旧实现下也
可能绿——updated_at 与 created_at 单调同向；本用例职责是钉死新契约防回归，
**红由下面新增的并列 tiebreak 用例承担**。）

**② describe 末尾（`test_create_session_switches_active_even_when_busy` 之前）
新增用例**：
```python
def test_sessions_list_tiebreak_by_session_id(web):
    """同 created_at 并列时按 session_id 字典序倒序（spec §4.1 稳定排序：
    同毫秒会话不再随内部 dict 顺序抖动）。"""
    state, client, _tmp = web
    base = "2026-03-01T00:00:00.000Z"
    rec_a = state.store.create()
    rec_a.created_at = base
    rec_a.title = "同毫秒 A"
    state.store.save(rec_a)
    rec_z = state.store.create()
    rec_z.created_at = base
    rec_z.title = "同毫秒 Z"
    state.store.save(rec_z)
    r = client.get("/api/sessions")
    assert r.status_code == 200
    body = r.json()
    ids = [s["session_id"] for s in body["sessions"]]
    ia, iz = ids.index(rec_a.session_id), ids.index(rec_z.session_id)
    assert abs(ia - iz) == 1                        # 两并列会话相邻
    tied = [body["sessions"][i] for i in sorted((ia, iz))]
    assert tied == sorted(tied, key=lambda s: s["session_id"],
                          reverse=True)             # 字典序大者在前
```

**③ 同法新增回归用例**（spec §4.1 点名的「跑完一轮 turn 后列表顺序不变」
——M2 live 观察到的漂移缺陷类别直接回归）：
```python
def test_sessions_list_order_immune_to_touch(web):
    """回归（spec §4.1）：turn 收尾 touch/save（updated_at 推进）后列表
    顺序零漂移——排序键已与 updated_at 解耦。"""
    state, client, _tmp = web
    rec_x = state.store.create()
    # created_at 与 updated_at 必须都钉旧值：SessionRecord 构造时两者同为
    # now_iso()（session_store.py:42-43），只钉 created_at 则 updated_at 仍比
    # 夹具新 → 旧排序下 X 天然居首，touch 前后不动，红门虚设
    rec_x.created_at = "2026-04-01T00:00:00.000Z"
    rec_x.updated_at = "2026-04-01T00:00:00.000Z"   # 双旧值 → 旧排序恒居次位
    rec_x.title = "次序 X"
    state.store.save(rec_x)
    before = [s["session_id"]
              for s in client.get("/api/sessions").json()["sessions"]]
    assert before[1] == rec_x.session_id            # 前提自证：X 确居次位
    rec_x.title = "次序 X 改"
    state.store.touch(rec_x)          # 模拟 turn 收尾：updated_at 被推进
    state.store.save(rec_x)
    after = [s["session_id"]
             for s in client.get("/api/sessions").json()["sessions"]]
    assert before == after            # 旧实现下 X 跳到首位 → 必红
```

- [ ] **Step 2: 跑测试确认失败**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -q`
Expected: `2 failed`——`test_sessions_list_order_immune_to_touch`（旧实现
下 touch 后跳位，必红）+ `test_sessions_list_tiebreak_by_session_id`（旧
实现按 updated_at 排；session_id 是随机字典序，此用例约五成概率红——
偶发绿属良性，用例职责是钉死新契约，勿因偶绿卡壳）；其余全过。

- [ ] **Step 3: 实现**

`webserver.py` 一处（本批 Python 唯一改动点，spec §6.2 红线）：
```python
旧:     @app.get("/api/sessions")
    def api_sessions():
        items = [_session_summary(state, rec) for rec in
                 sorted(state.store.snapshot(),
                        key=lambda r: r.updated_at, reverse=True)]
        return {"sessions": items, "active_id": state.active_id}
新:     @app.get("/api/sessions")
    def api_sessions():
        # 稳定排序（spec §4.1）：(created_at, session_id) 元组倒序——
        # 按创建先后，同毫秒并列时 session_id 字典序大者在前，
        # 消除 updated_at 同刻并列随 dict 迭代顺序的漂移
        items = [_session_summary(state, rec) for rec in
                 sorted(state.store.snapshot(),
                        key=lambda r: (r.created_at, r.session_id),
                        reverse=True)]
        return {"sessions": items, "active_id": state.active_id}
```

- [ ] **Step 4: 跑绿 + 全量**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -q` → 全过
Run: `PYTHONUTF8=1 python -m pytest -q` → 全过（基线 ≥428 用例 + 本批新增，
spec §6.2 红线：零失败）

- [ ] **Step 5: Commit**

```bash
git add webserver.py tests/test_v20_m2_sessions.py
git commit -m "fix(web): stable session list ordering by (created_at, session_id) tuple" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 13: akeel-preview:// 协议纯函数 + 主进程注册 + 父页 CSP（spec §4.2）

**Files:**
- Create: `desktop/src/shared/preview.ts`（两端共用纯函数，零依赖）
- Create: `desktop/src/shared/preview.test.ts`
- Create: `desktop/src/main/previewHandler.ts`（handler 逻辑本体：注入式依赖，零 electron import）
- Create: `desktop/src/main/previewHandler.test.ts`（node 环境 per-file 标记）
- Modify: `desktop/src/main/index.ts`（协议注册 + 端口持有 + dev CSP 增 frame-src）
- Modify: `desktop/src/renderer/index.html`（prod meta CSP 增 frame-src）

架构决策（spec §4.2 定档）：iframe 不吃 srcdoc、不经 renderer fetch——主进程
注册自定义协议，handler 用 `net.fetch` 带 Bearer 向 sidecar 取文件，响应挂
**显式 CSP**；token 只在主进程 handler 里用，**不进 iframe URL**。纯函数放
`shared/` 两端共用（renderer 造 URL / main 解析 URL）；handler 逻辑本体抽到
`main/previewHandler.ts`——依赖注入式、零 electron import，node 环境 per-file
可测，index.ts 只装配 protocol/net。

**workspace 防穿越的落点（spec §4.2 之 1 的显式交代）**：委托 sidecar 单点
执行——api_workspace_file 以 pathlib.resolve 解引用 symlink 后校验越界、
越界与不存在统一 404（webserver.py:667-678），已有
`test_workspace_file_blocks_traversal_and_escape` 钉死；主进程若复制一份
不解 symlink 的词法校验只会叠加假信心。handler 仅做 .html/.htm 门禁
（spec §4.2 之 3），路径裁决权在 sidecar。

- [ ] **Step 1: 写测试（先红）**

新建 `desktop/src/shared/preview.test.ts`：
```ts
import { describe, expect, it } from 'vitest'
import { PREVIEW_CSP, isHtmlPath, parsePreviewPath, previewUrl } from './preview'

describe('preview 纯函数（spec §4.2）', () => {
  it('isHtmlPath 大小写不敏感且只认 .html/.htm', () => {
    expect(isHtmlPath('a.html')).toBe(true)
    expect(isHtmlPath('report.HTML')).toBe(true)
    expect(isHtmlPath('index.HtM')).toBe(true)
    expect(isHtmlPath('a.htm')).toBe(true)
    expect(isHtmlPath('a.md')).toBe(false)
    expect(isHtmlPath('a.html.bak')).toBe(false)
    expect(isHtmlPath('html')).toBe(false)
  })

  it('previewUrl：路径进 query，中文与 # 不破坏 URL 且可往返', () => {
    const u = previewUrl('docs/页面#1.html')
    expect(u.startsWith('akeel-preview://local/?p=')).toBe(true)
    expect(parsePreviewPath(u)).toBe('docs/页面#1.html')
  })

  it('previewUrl 往返：反斜杠与盘符路径不丢段', () => {
    expect(parsePreviewPath(previewUrl('sub\\dir\\x.htm'))).toBe('sub\\dir\\x.htm')
    expect(parsePreviewPath(previewUrl('D:\\ws\\a.html'))).toBe('D:\\ws\\a.html')
  })

  it('parsePreviewPath：无参/坏 URL 返回 null', () => {
    expect(parsePreviewPath('akeel-preview://local/')).toBeNull()
    expect(parsePreviewPath('not a url :://')).toBeNull()
  })

  it('PREVIEW_CSP 锁 default-src none 且无 frame-src', () => {
    expect(PREVIEW_CSP).toContain("default-src 'none'")
    expect(PREVIEW_CSP).toContain("script-src 'unsafe-inline'")
    expect(PREVIEW_CSP).not.toContain('frame-src')
  })
})
```

新建 `desktop/src/main/previewHandler.test.ts`（handler 逻辑本体用例；
`// @vitest-environment node` per-file——零 DOM、零 electron import，
依赖全部注入；token 用合成值 `'t'.repeat(64)` 只做等值断言）：
```ts
// @vitest-environment node
import { describe, expect, it, vi } from 'vitest'
import { PREVIEW_CSP } from '../shared/preview'
import { fetchPreviewPage, type PreviewHandlerDeps } from './previewHandler'

const token = 't'.repeat(64)
const deps = (fetchImpl: unknown, port: number | null = 49152):
  PreviewHandlerDeps => ({
  getPort: () => port,
  getAuthHeader: () => ({ Authorization: `Bearer ${token}` }),
  fetchImpl: fetchImpl as PreviewHandlerDeps['fetchImpl']
})
const ok = (): typeof fetch =>
  vi.fn(async () => new Response('', { status: 200 })) as unknown as typeof fetch

describe('previewHandler（spec §4.2，注入式纯函数）', () => {
  it('200（大小写不敏感 PAGE.HTML）：回源 Bearer 等值 + 显式 CSP 与 text/html 响应头 + path 走 query', async () => {
    const f = vi.fn(async (url: string, init?: { headers: Record<string, string> }) =>
      new Response(JSON.stringify(
        { path: 'PAGE.HTML', content: '<p>hi</p>', truncated: false }),
        { status: 200 }))  // sidecar 回 JSON 信封，非裸 html
    const res = await fetchPreviewPage(
      'akeel-preview://local/?p=PAGE.HTML', deps(f))
    expect(res.status).toBe(200)
    expect(await res.text()).toBe('<p>hi</p>')   // 只透 content 字段
    expect(res.headers.get('Content-Security-Policy')).toBe(PREVIEW_CSP)
    expect(res.headers.get('Content-Type')).toContain('text/html')
    expect(f.mock.calls[0]?.[0]).toBe(
      'http://127.0.0.1:49152/api/workspace/file?path=PAGE.HTML')
    expect(f.mock.calls[0]?.[1]?.headers.Authorization).toBe(`Bearer ${token}`)
  })

  it('非 .html/.htm（含大写 .MD）→ 404 且零回源', async () => {
    const f = ok()
    expect((await fetchPreviewPage(
      'akeel-preview://local/?p=notes.md', deps(f))).status).toBe(404)
    expect((await fetchPreviewPage(
      'akeel-preview://local/?p=NOTES.MD', deps(f))).status).toBe(404)
    expect(f).not.toHaveBeenCalled()
  })

  it('无参 URL / 端口未就绪 → 503 且零回源', async () => {
    const f = ok()
    expect((await fetchPreviewPage(
      'akeel-preview://local/', deps(f))).status).toBe(503)
    expect((await fetchPreviewPage(
      'akeel-preview://local/?p=a.html', deps(f, null))).status).toBe(503)
    expect(f).not.toHaveBeenCalled()
  })

  it('回源 404 → 404 透传', async () => {
    const f = vi.fn(async () => new Response('nf', { status: 404 }))
    expect((await fetchPreviewPage(
      'akeel-preview://local/?p=gone.html', deps(f))).status).toBe(404)
  })

  it('回源 reject → 502 sidecar unreachable', async () => {
    const f = vi.fn(async () => {
      throw new Error('boom')
    })
    expect((await fetchPreviewPage(
      'akeel-preview://local/?p=a.html', deps(f))).status).toBe(502)
  })
})
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd desktop && pnpm exec vitest run src/shared/preview.test.ts src/main/previewHandler.test.ts`
Expected: FAIL——两文件 import 的模块尚不存在（无法解析）。

- [ ] **Step 3: 实现 preview.ts + previewHandler.ts**

新建 `desktop/src/shared/preview.ts`：
```ts
/** akeel-preview:// 协议共享纯函数（spec §4.2）：renderer 造 iframe src、
 *  main handler 解析——两端共用一份事实源。零依赖纯 TS，vitest 直接可测 */

export const PREVIEW_SCHEME = 'akeel-preview'

/** iframe 响应显式 CSP：default-src 'none' 锁死一切外联；脚本/样式仅内联
 *  （静态导出页形态）；图片放 data:；form-action 'none' 防表单外提。
 *  刻意无 frame-src——预览页自身不嵌框。自导航（location.href /
 *  meta refresh / base+链接）不在响应 CSP 射程内，由消费端 iframe
 *  sandbox（无 allow-same-origin）+ 主进程远程内容外抛姿态缓解 */
export const PREVIEW_CSP =
  "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; form-action 'none'"

/** 大小写不敏感 .html/.htm 判定（spec §4.2） */
export function isHtmlPath(p: string): boolean {
  return /\.html?$/i.test(p)
}

/** workspace 相对路径 → iframe src。路径进 query 而非 pathname：
 *  绕开盘符/反斜杠/中文/井号的 URL 解析歧义 */
export function previewUrl(p: string): string {
  return `${PREVIEW_SCHEME}://local/?p=${encodeURIComponent(p)}`
}

/** 协议入口 URL → workspace 相对路径；无参或坏 URL 返回 null */
export function parsePreviewPath(url: string): string | null {
  try {
    return new URL(url).searchParams.get('p')
  } catch {
    return null
  }
}
```

新建 `desktop/src/main/previewHandler.ts`（handler 逻辑本体——注入式依赖
纯函数，零 electron import，vitest node 环境直接可测；index.ts 只装配）：
```ts
import { PREVIEW_CSP, isHtmlPath, parsePreviewPath } from '../shared/preview'

export interface PreviewHandlerDeps {
  getPort(): number | null
  getAuthHeader(): Record<string, string>
  /** 收窄为 string 入参：装配侧（net.fetch）与测试 mock 都只按两参结构
   *  匹配——typeof fetch 的宽并集会掩盖装配处丢 init 的静默 bug */
  fetchImpl: (url: string, init?: RequestInit) => Promise<Response>
}

export async function fetchPreviewPage(
  url: string,
  deps: PreviewHandlerDeps
): Promise<Response> {
  const p = parsePreviewPath(url)
  const port = deps.getPort()
  if (!p || port === null) {
    return new Response('preview unavailable', { status: 503 })
  }
  // 非 html 直接 404（spec §4.2 之 3）：协议入口不服务任意 workspace 文件。
  // 目录穿越防御委托 sidecar 单点（api_workspace_file pathlib.resolve
  // 解 symlink + 统一 404，pytest 已钉死）——主进程不复制词法校验
  if (!isHtmlPath(p)) {
    return new Response('not found', { status: 404 })
  }
  try {
    const r = await deps.fetchImpl(
      `http://127.0.0.1:${port}/api/workspace/file?path=${encodeURIComponent(p)}`,
      { headers: deps.getAuthHeader() }
    )
    if (!r.ok) return new Response('not found', { status: 404 })
    // sidecar 回 JSON 信封 {path, content, truncated}（api_workspace_file）
    // ——只取 content 字段进 iframe（spec §4.2 之 2），整包透传会渲染 JSON
    const j = (await r.json()) as { content?: string }
    return new Response(j.content ?? '', {
      headers: { 'Content-Type': 'text/html; charset=utf-8',
                 'Content-Security-Policy': PREVIEW_CSP }
    })
  } catch {
    return new Response('sidecar unreachable', { status: 502 })
  }
}
```

- [ ] **Step 4: 跑绿**

Run: `cd desktop && pnpm exec vitest run src/shared/preview.test.ts src/main/previewHandler.test.ts` → PASS（5 + 5 用例）

- [ ] **Step 5: 主进程注册 + dev CSP**

`desktop/src/main/index.ts` 四处：

**① import 区**：
```
旧: import { app, BrowserWindow, dialog, ipcMain, session, shell } from 'electron'
新: import { app, BrowserWindow, dialog, ipcMain, net, protocol, session,
           shell } from 'electron'
```
```
旧: import { externalOpenable, isLocalUrl, isSelfPageUrl } from './url-gate'
新: import { externalOpenable, isLocalUrl, isSelfPageUrl } from './url-gate'
import { PREVIEW_SCHEME } from '../shared/preview'
import { fetchPreviewPage } from './previewHandler'
```

**② 模块级（`const sessionToken = generateToken()` 之后）**：
```ts
/** html 预览协议（spec §4.2）：standard 的真实收益在 renderer 侧 iframe
 *  文档语义（规整 origin、location.search 可用）；协议注册必须在 app
 *  ready 前 */
protocol.registerSchemesAsPrivileged([
  {
    scheme: PREVIEW_SCHEME,
    privileges: { standard: true, secure: true, supportFetchAPI: true, stream: true }
  }
])

/** sidecar 端口（handler 闭包读变量拿最新值，restart 换端口不需重注册；
 *  null = sidecar 未就绪，预览一律 503） */
let sidecarPort: number | null = null
```

**③ `app.whenReady().then` 开头（`if (isDev) installDevCsp()` 之前）注册 handler**：
```ts
  // html 预览 handler（spec §4.2）：逻辑本体在 previewHandler.ts（注入式
  // 纯函数、vitest 直测）；此处只装配 electron 件与 token——token 永不进
  // iframe URL，renderer 拿到的只是 akeel-preview:// 地址
  protocol.handle(PREVIEW_SCHEME, (req) =>
    fetchPreviewPage(req.url, {
      getPort: () => sidecarPort,
      getAuthHeader: () => ({ Authorization: `Bearer ${sessionToken}` }),
      fetchImpl: (u, init) => net.fetch(u, init)
    }))
```

**④ 端口回填两处 + dev CSP 增 frame-src**：
```
旧:   try {
    await manager.start()
  } catch {
    /* start 内部已推 error 状态，renderer 错误屏接管（含重试按钮） */
  }
新:   try {
    sidecarPort = await manager.start()
  } catch {
    // 失败即作废旧端口：防 Bearer 发往抢占端口的陌生进程，预览回 503 未就绪
    sidecarPort = null
    /* start 内部已推 error 状态，renderer 错误屏接管（含重试按钮） */
  }
```
```
旧:   ipcMain.handle('sidecar:retry', async () => {
    if (!manager) return
    try {
      await manager.restart() // 失败时 onStatus 已推 error
    } catch {
      /* 已推送，此处只兜住 reject 不炸主进程 */
    }
  })
新:   ipcMain.handle('sidecar:retry', async () => {
    if (!manager) return
    try {
      sidecarPort = await manager.restart() // 失败时 onStatus 已推 error
    } catch {
      // 失败即作废旧端口：防 Bearer 发往抢占端口的陌生进程，预览回 503 未就绪
      sidecarPort = null
      /* 已推送，此处只兜住 reject 不炸主进程 */
    }
  })
```
```
旧:           'Content-Security-Policy': [
            "default-src 'self'; script-src 'self' 'unsafe-inline' http://localhost:5173; style-src 'self' 'unsafe-inline'; connect-src 'self' http://127.0.0.1:* http://localhost:5173 ws://localhost:5173; img-src 'self' data:"
          ]
新:           'Content-Security-Policy': [
            "default-src 'self'; script-src 'self' 'unsafe-inline' http://localhost:5173; style-src 'self' 'unsafe-inline'; connect-src 'self' http://127.0.0.1:* http://localhost:5173 ws://localhost:5173; img-src 'self' data:; frame-src akeel-preview:"
          ]
```

**⑤** `desktop/src/renderer/index.html` meta（prod 父页 CSP 第二处）：
```
旧:       content="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self' http://127.0.0.1:*; img-src 'self' data:"
新:       content="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self' http://127.0.0.1:*; img-src 'self' data:; frame-src akeel-preview:"
```

- [ ] **Step 6: 跑绿 + 全量 + typecheck**

Run: `cd desktop && pnpm test` → 全绿（含 preview/previewHandler 新 10 用例）
Run: `cd desktop && pnpm run typecheck` → 零错误

- [ ] **Step 7: Commit**

```bash
git add desktop/src/shared/preview.ts desktop/src/shared/preview.test.ts desktop/src/main/previewHandler.ts desktop/src/main/previewHandler.test.ts desktop/src/main/index.ts desktop/src/renderer/index.html
git commit -m "feat(desktop): akeel-preview protocol for html file preview with explicit response CSP" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 14: RightPanel html 预览 iframe（spec §4.2 消费端）

**Files:**
- Modify: `desktop/src/renderer/src/components/RightPanel.tsx`（Preview union + iframe 分支）
- Modify: `desktop/src/renderer/src/components/RightPanel.test.tsx`（stubFetch 回显 path + html 用例）
- Modify: `desktop/src/renderer/src/styles.css`（.html-frame）

- [ ] **Step 1: 改测试（先红）**

`RightPanel.test.tsx` 三处：

**① TREE fixture 加 html 文件**（文案与 a.md/tree-a.md 可区分，多命中防呆）：
```
旧:     { name: 'tree-a.md', path: 'tree-a.md', type: 'file' }
  ],
  truncated: false
新:     { name: 'tree-a.md', path: 'tree-a.md', type: 'file' },
    { name: 'page.html', path: 'page.html', type: 'file' }
  ],
  truncated: false
```

**② stubFetch 回显请求里的 path**（html 用例要按 path 断言 iframe）：
```
旧: function stubFetch(opts?: { content?: string; truncated?: boolean }) {
  const m = vi.fn(async (url: RequestInfo | URL) =>
    new Response(JSON.stringify(
      String(url).includes('workspace/file')
        ? { path: 'tree-a.md', content: opts?.content ?? '# 标题',
            truncated: opts?.truncated ?? false }
        : TREE),
      { status: 200 }))
  vi.stubGlobal('fetch', m)
  return m
}
新: function stubFetch(opts?: { content?: string; truncated?: boolean }) {
  const m = vi.fn(async (url: RequestInfo | URL) => {
    const u = String(url)
    const body = u.includes('workspace/file')
      // baseUrl 为空串时 fetch 收到相对串（/api/workspace/file?path=…）——
      // new URL 必须带 base，否则 TypeError（绝对 URL 时 base 被忽略）
      ? { path: new URL(u, 'http://localhost').searchParams.get('path')
            ?? 'tree-a.md',
          content: opts?.content ?? '# 标题',
          truncated: opts?.truncated ?? false }
      : TREE
    return new Response(JSON.stringify(body), { status: 200 })
  })
  vi.stubGlobal('fetch', m)
  return m
}
```

**③ describe 末尾新增用例**：
```tsx
  it('M3 html 文件 → iframe 预览（akeel-preview URL、sandbox 无 same-origin）', async () => {
    stubFetch({ content: '<p>hi</p>' })
    mount()
    fireEvent.click(await screen.findByText('page.html'))
    const frame = (await screen.findByTitle('page.html')) as HTMLIFrameElement
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts') // 无 allow-same-origin（spec §4.2）
    expect(frame.src.startsWith('akeel-preview://local/?p=')).toBe(true)
    expect(frame.src).not.toContain('Bearer') // token 不进 iframe URL（spec §4.2）
  })
```
（回老用例不破坏：test 3 点 tree-a.md 仍走 `kind:'file'` 分支，`正文` 断言不变。）
（大小写覆盖：html 判定只在 handler 侧 `shared/preview.ts` `isHtmlPath`（`/i` 不敏感——preview.test 用例① 断言 `isHtmlPath('report.HTML') === true`，previewHandler.test 200 用例以 `PAGE.HTML` 走全链路正覆盖，404 用例则以大写 `.MD` 钉「大写扩展名的非 html 仍被拒」）；RightPanel 只管造 `previewUrl`，不重复判断。）

- [ ] **Step 2: 跑测试确认失败**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/RightPanel.test.tsx`
Expected: FAIL——新用例 iframe 不存在（findByTitle 超时）。

- [ ] **Step 3: 实现**

`RightPanel.tsx` 四处：

**① import 区**：
```
旧: import { getWorkspaceFile, getWorkspaceTree } from '../api/client'
新: import { getWorkspaceFile, getWorkspaceTree } from '../api/client'
import { isHtmlPath, previewUrl } from '../../../shared/preview'
```

**② Preview union 扩展**：
```
旧: type Preview =
  | { kind: 'activity'; entry: FileActivityEntry }
  | { kind: 'file'; path: string; content: string; truncated: boolean }
  | { kind: 'loading'; path: string }
新: type Preview =
  | { kind: 'activity'; entry: FileActivityEntry }
  | { kind: 'file'; path: string; content: string; truncated: boolean }
  | { kind: 'html'; path: string; url: string; truncated: boolean }
  | { kind: 'loading'; path: string }
```

**③ openFile 分流**：
```
旧:       .then((r: FilePreviewResponse) => {
        if (seq !== reqSeq.current) return
        setPreview({ kind: 'file', path: r.path, content: r.content,
                     truncated: r.truncated })
      })
新:       .then((r: FilePreviewResponse) => {
        if (seq !== reqSeq.current) return
        // html 走协议 iframe（spec §4.2）：仅换渲染形态，同一回包顺带
        // 验证了文件存在与 truncated——iframe 内容由主进程另行回源
        if (isHtmlPath(r.path)) {
          setPreview({ kind: 'html', path: r.path,
                       url: previewUrl(r.path), truncated: r.truncated })
        } else {
          setPreview({ kind: 'file', path: r.path, content: r.content,
                       truncated: r.truncated })
        }
      })
```

**④ JSX html 分支**（`preview.kind === 'file'` 块之后插入）：
```tsx
          {preview.kind === 'html' && (
            <>
              <h4>{preview.path}</h4>
              {preview.truncated && <span className="warn-badge">已截断</span>}
              {/* sandbox 只放脚本：无 same-origin → 预览页碰不到父页
                  store/token；CSP frame-src 已把可嵌来源钉死为协议（spec §4.2） */}
              <iframe className="html-frame" sandbox="allow-scripts"
                      src={preview.url} title={preview.path} />
            </>
          )}
```

**⑤** `styles.css` 追加：
```css
.html-frame { width: 100%; min-height: 240px; flex: 1;
              border: 1px solid var(--border);
              border-radius: var(--radius-control);
              background: var(--bg-card); }
```

- [ ] **Step 4: 跑绿 + 全量 + typecheck**

Run: `cd desktop && pnpm exec vitest run src/renderer/src/components/RightPanel.test.tsx` → PASS（4 用例）
Run: `cd desktop && pnpm test` → 全绿
Run: `cd desktop && pnpm run typecheck` → 零错误

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/components/RightPanel.tsx desktop/src/renderer/src/components/RightPanel.test.tsx desktop/src/renderer/src/styles.css
git commit -m "feat(desktop): render html workspace files via akeel-preview iframe in right panel" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

## Chunk 6: 端到端验收与回归红线

### Task 15: e2e 第三条 + 全量回归 + 红线核对

**Files:**
- Modify: `desktop/tests/e2e/smoke.e2e.spec.ts`（追加 M3 菜单/技能页用例）

说明：e2e 在功能落地后编写，跑绿即**集成验收**——红色形态（元素缺失）
已在 Task 10/11/14 的单元层先行暴露，此处不再强求红先绿后。

- [ ] **Step 1: 追加 e2e 用例**

`smoke.e2e.spec.ts` 文件末尾追加（沿用既有 2 条的 page 未初始化哨兵；本条
是纯渲染态切换、无 sidecar 依赖，10s/默认超时已足。前两条已把 busy 回落到
false，菜单入口可进）：
```ts
test('M3 菜单与技能页：⚓ 开菜单 → 技能与连接器替换中栏 → Esc 回对话', async () => {
  if (!page) throw new Error('page 未初始化')
  await page.getByText('⚓ AgentKeel ▾').click()
  await expect(page.getByTestId('app-menu')).toBeVisible()
  // busy 已回落（上一条以「发送」键可见收尾），入口不置灰
  await page.getByRole('menuitem', { name: /技能与连接器/ }).click()
  await expect(page.getByTestId('skills-page')).toBeVisible({ timeout: 10_000 })
  // 左栏保留（spec §3.3：中栏替换，三栏壳不拆）
  await expect(page.locator('.session-list')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('skills-page')).toHaveCount(0)
})
```

- [ ] **Step 2: 跑 e2e**

Run: `cd desktop && pnpm run e2e`
Expected: `3 passed`（既有 2 条 + 本条；不跑 pnpm dev、不手动 kill 进程）

- [ ] **Step 3: 全量回归四套件 + 红线核对（spec §6.2）**

Run: `cd desktop && pnpm test` → 全绿（用例数 ≥ 基线 121 + 本批新增 ~35）
Run: `cd desktop && pnpm run typecheck` → 零错误
Run: `cd desktop && pnpm run e2e` → `3 passed`
Run: `PYTHONUTF8=1 python -m pytest -q` → 零失败（用例数 ≥ 基线 428 + 本批新增 2——Task 12 ② tiebreak + ③ touch 回归）

红线核对表（逐项打勾，任何一项不符立即停下升级到主会话）：
- [ ] webapp/ 与 CLI 零改动：`git log --stat <本批首个 commit>^..HEAD` 输出
      中不含 `webapp/` 或 CLI 路径；Python 侧仅 `webserver.py` 与
      `tests/test_v20_m2_sessions.py`
- [ ] styles.css 无裸 hex、无 `font-size:<n>px` 字面量（styles-guard.test.ts 全绿即证）
- [ ] html 预览三安全不变量未动：聊天链接外抛安全门
      （setWindowOpenHandler/will-navigate/url-gate）、workspace 只读防穿越
      （webserver api_workspace_file）、renderer 无 credential material
      （token 只存在于主进程 handler 闭包）
- [ ] Electron 侧净增面恰为 spec §6.2 允许口径：仅 preview 协议
      （`desktop/src/shared/preview.ts` + main/index.ts 注册）与两处 CSP
      frame-src（renderer/index.html meta、installDevCsp）；主进程/preload
      无其他改动

- [ ] **Step 4: Commit**

```bash
git add desktop/tests/e2e/smoke.e2e.spec.ts
git commit -m "test(desktop): e2e coverage for app menu and skills page round-trip" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## 附录 A: M3 live 验收清单（批末用户统一执行，spec §6.3）

批末由用户统一验证，执行者**不跑**（需要真窗口与真交互）。十项（spec §6.3
九项全集 + 本批 §5 新特性可视化抽查；两项新增项为 6/9，不顶替 spec 原项）：

1. 关于卡版本号 = package.json version（packaged build 验真 VITE_APP_VERSION 注入）
2. 会话列表顺序稳定：快速连开三个会话后刷新/重进，顺序不漂移
3. html 文件右面板 iframe 渲染正常：**打包版**验证内联脚本可跑（spec §4.2
   dev-works/prod-broken 已消除，dev/prod 行为一致）、页内外链资源不加载
   （显式响应 CSP 生效）
4. 皮肤换血整体观感（WorkBuddy 对表色/圆角/阴影/字体五处抽查）
5. hero 欢迎态 + 渐隐 mask 观感（长对话滚到边缘渐隐、底部 48px 呼吸区）
6. 思考条 shimmer 单行 + PlanCard 收起形态
7. composer 弹层化：模式/模型选择器与附件 Popover 外点关闭；↑↓ 翻看历史
   （多行草稿中 ↑ 不翻历史）
8. 左下角菜单：三项齐、busy 时「技能与连接器」置灰、Esc/返回按钮双向回 chat
9. md 流式实时渲染（代码块/表格在流式中即成形，定稿不跳变）
10. 既有回归（spec §6.3 之 9）：A/B 不串线、审批与后台审批、草稿、持久化、
    流式顺序、composer 可见

## 附录 B: M3 执行期新增挂账台账（执行期随手记，批末统一决策）

执行中发现的新问题、顺手修但超出本批范围的项、以及任何偏离计划的临时
决定，**当场**在此表追加一行（不得只留在会话记忆里）。批末与 M2 计划
附录台账一起交用户决策（进下批 / 立即修 / 放弃）。

| # | 日期 | 来源任务 | 问题/偏离 | 处置建议 |
|---|------|---------|-----------|---------|
| R1 | 2026-11-25 | 计划评审 C4 | 关于卡菜单条目用 menuitem 无障碍语义，与其非标准菜单行为不完全匹配 | 下批无障碍专项复核 |
| R2 | 2026-11-25 | 计划评审 C4 | 左下角菜单 fixed 定位 + transform，若祖先链出现 transform 可能被裁剪 | 执行期观察；M3 live 验收（附录 A）看实际渲染 |
| R3 | 2026-11-25 | 计划评审 C4 | 关于卡版本注入有 VITE_APP_VERSION 缺失兜底，兜底分支无直接断言 | 批末 live 验收顺带人工确认版本显示 |
| Q1 | 2026-11-25 | T1 质量评审 | 圆角字面量一半走 token 一半散写（4px/8px 属全局约定豁免「≤8px 微圆角允许字面量」；modal .card 12px 等值于 --radius-card 未换绑）；守卫不盯圆角 | 批末决策：等值换绑 or 维持豁免现状 |
| Q2 | 2026-11-25 | T1 质量评审 | styles-guard 射程不含 rgba()/具名色字面量；--shadow-overlay 已定义暂无消费方，后续任务散写 box-shadow 字面量守卫拦不住 | 批末决策：是否补 rgba 红线用例（T1 复审附注：rgba 用例最迟随 T2 落地——T2 是 --shadow-overlay 首个消费点与字面量 shadow 首个现实回归窗口）。**T12 期核实：未随 T2 落地**（styles-guard.test.ts 仍 4 用例，无 rgba/具名色红线）；T6 起 --shadow-overlay 已有消费方，转 T15 候选交接项 + 批末决策 |
| Q3 | 2026-11-25 | T1 质量评审 | styles.css 头注释仍写「M2 Task 1」（陈旧）；~~--font-size-lg 全仓库无消费（死 token）~~（**T9 更正：.hero h1 已消费，死 token 项消除**）；T1 引入 7 处续行缩进偏离仓库对齐惯例 | 批末统一格式化 + 注释同步（死 token 项已完成） |
| Q4 | 2026-11-25 | T2 质量评审 | mask-clip 默认 border-box → Chromium 经典滚动条最底 48px 段随渐隐发虚（thumb 尾端变淡）；装饰级、不损功能，属已知预期效果 | 批末 live 验收（附录 A）注明此为预期效果，勿当缺陷误报 |
| Q5 | 2026-11-25 | T3 质量评审 | T3↔T5 中间提交态存在「turn_started → 首 delta 前空气泡」回归窗口（原「思考中」断言已删）；T5 思考条落地时在 ConversationView 空槽分支旁补「Task 5 思考条接管」注释 | ✅ 已落实（T5 交接项在位，spec 评审复核确认） |
| Q6 | 2026-11-25 | T5 质量评审 | stripContent 每条 message_delta 重算 Object.keys + Math.max 展开 + 最新工具 arguments 全量 stringify；Math.max(...indices) 展开无长度上限（tools 仅 resync 清空，长会话跨轮累积） | 性能债；当前规模不阻塞，长会话卡顿再优化（reduce 替代展开 + 按 arguments 引用 WeakMap 缓存） |
| Q7 | 2026-11-25 | T5 质量评审 | 空文本槽→有文本切换时三子元素无 key，React 按子索引把 strip 节点复用成 .who，shimmer 动画重启一次（首个 token 到达瞬间的相位跳变） | 子元素加 key 可消除；视觉影响微小未改，随下批 polish 顺手处理 |
| Q8 | 2026-11-25 | T5 质量评审 | stripContent 档① 测试仅单工具形状，「取 call_index 最大」核心语义与 48 截断左边界（恰好 48 不截）未覆盖 | 测试补强项，进下批或批末统一 |
| Q9 | 2026-11-25 | T6 质量评审 | Popover 可访问性短板：Esc 关闭不回焦锚点、anchor 侧无 aria-haspopup/aria-expanded 契约、role="menu" 硬编码（非菜单弹层无覆盖口）；T7 补充：Composer 三触发钮同样缺 aria-haspopup/aria-expanded；T11 追加：about 卡被迫套 menu 语义、关闭键标 menuitem——理想解是 Popover 支持容器 role 覆盖 | 与 R1 同桶，下批无障碍专项复核（T11 菜单消费时一并看） |
| Q10 | 2026-11-25 | T6 质量评审 | .popover z-index:1000、min-width:140px、.composer .ctl padding:10px 8px 散写魔法值，与 tokens.css 头注「M3 精装一律消费本文件」冲突；10px 不在 space 刻度上 | 批末与 Q1 同款决策：补 token（--z-index-overlay 等）or 豁免；可归 T15 红线核对顺手清 |
| Q11 | 2026-11-25 | T7 质量评审 | **计划缺陷漏网**：Task 7 终态模式/模型 Popover 未传 placement，默认 bottom-start 在视口底部锚点（input-row 底缘 ≈ innerHeight−10）向下展开 → 真实客户端菜单一像素不可见；jsdom 矩形为 0 测不出（137 全绿假阴性）；计划评审 C3 未抓到 | ✅ 已修复（两处 placement="top-start" + 互斥用例 style.bottom 非空断言防复发）；T15 e2e 复核弹层可见性 |
| Q12 | 2026-11-25 | T7 质量评审 | styles.css `.composer select` / `.composer select:disabled` 因 select 全部移除成死 CSS（全 renderer 无 `<select`） | ✅ 已完成（T15 顺手删，spec+质量双评审确认零残留零孤儿） |
| Q13 | 2026-11-25 | T7 质量评审 | 「跟随全局」（'' 哨兵）点击路径与 `v === ''` 标签分支未测（选中后回退全局的 payload 收缩） | 测试补强项，下批或批末统一 |
| Q14 | 2026-11-25 | T8 质量评审 | ↑ 进历史态时原草稿 stash 只活在 hist.stash（recall 已覆写 drafts[sid]），切会话触发 reset effect 即丢弃——切走切回后原草稿永久丢失 | 行为系 spec 钉死（合规已过）；后续批次可加 stash 回写原会话（reset effect 内 ref 存前值） |
| Q15 | 2026-11-25 | T8 质量评审 | 「↑ 召回 → Enter 发送 → send 后复位」整链无集成用例（spec §2.3 关键闭环，现有用例止步编辑脱离） | 测试补强项，下批或批末统一 |
| Q16 | 2026-11-25 | T9 质量评审 | resync 清 timeline 瞬间非空会话闪一帧问候语（原防「闪空白」现为「闪问候语」，单 RTT 瞬态、频度极低） | 可接受；若要消除需连接代际守卫，后续批次酌情 |
| Q17 | 2026-11-25 | T9 质量评审 | dock→hero 反向切换（切空会话/新建）与 hero 形态发送链路（输入+Enter → 乐观插入 → dock 切换）零测试覆盖 | ✅ 已完成（T15 补 2 用例：正向发送链含焦点续接 + 反向切换，spec/质量双评审过；170 基线含此） |
| Q18 | 2026-11-25 | T10 质量评审 | SkillsPage 三条测试加固：非 Esc 键不触发 onBack 的反向断言、skill-tag/skill-desc 渲染覆盖、连接器→技能 tab 切回覆盖 | 测试补强项，下批统一；不扩本批 diff |
| Q19 | 2026-11-25 | T10 质量评审 | `.skills-head .back` 与 `.preview .back` 四条声明重复（仅 padding 异）；`.tab.active` 用 outline 表达选中态为全文件唯一手法（焦点圈观感贴 Q9 边缘） | outline 部分并入 Q9 无障碍专项；选择器合并留批末 CSS 收敛决策 |
| Q20 | 2026-11-25 | T11 质量评审（I-1 疑似） | skills 态下 dock Composer 未随 viewMode 门控（计划 5.2 逐字 `{!timelineEmpty && <Composer/>}`）：非空会话进技能页时输入框仍挂载可用，发送写进隐形会话流零可见反馈；且空/非空会话技能页呈现不一致。连带衍生面：SkillsPage window 级 Esc 监听无 isComposing 守卫（T8 IME 纪律被组合打破）——若门控落地则技能页无输入框、冲突自然消失。**T15 e2e 期实证：非空会话技能页 dock composer 真实可见（真机 Electron 视口临时断言 toBeVisible() 通过，ChatApp.tsx:283 确无 viewMode 门控）** | 口径裁决项：批末与附录 A live 验收一并看真实形态（门控一行 vs SkillsPage 加 IME 守卫）；实证已齐，批末裁决可直接做 |
| Q21 | 2026-11-25 | T11 质量评审 | 版本兜底断言弱：`getByText(/版本/)` 对「版本 undefined」同样绿，未钉死 vitest 兜底 'dev'（计划逐字如此） | 下批改 `getByText('版本 dev')` 精确匹配 |
| Q22 | 2026-11-25 | T12 质量评审 | `desktop/src/renderer/src/api/client.ts:133` 注释仍写「updated_at desc」——T12 后 wire 契约已是 (created_at, session_id) 倒序，消费端注释事实性错误（系计划「Python 唯一改动点」范围切割所致） | 批末或下批一行修正（不扩 T12 diff） |
| Q23 | 2026-11-25 | T12 质量评审 | `from_disk`（session_store.py:76-77）对「存在但异构」的 created_at/updated_at（手编档/外部写手）原样入库，异构值在新元组排序下会静默错序（如 "abc" 排最前）——无崩溃、str-str 比较；now_iso 恒定等宽格式主路径安全，latest() 在本批前就依赖同一字典序假设，暴露面未扩大 | 既有暴露面记录；from_disk 加 timestamp 格式校验属下批容错语义增强 |
| Q24 | 2026-11-25 | T13 质量评审 | 特权集 `{standard, secure, supportFetchAPI, stream}` 中 stream/supportFetchAPI 当前无消费方（预览经主进程 handler 回源，不经 renderer fetch）——纯预留特权面 | 下批评估移除或注释标明预留用途；最小特权收敛候选 |
| Q25 | 2026-11-25 | T13 质量评审 | previewHandler 零日志（回源失败/JSON 解析失败静默转 502/503，排障需读 sidecar 日志反推）；502 文案「sidecar unreachable」偏窄（r.json() 抛错同路径） | 下批加 console.warn（协议/路径/status）+ 文案细分；行为增强不扩本批 diff |
| Q26 | 2026-11-25 | T13 质量评审 | 主进程回源 net.fetch 无超时——sidecar 挂死时预览请求无限挂起（对照 sidecar.ts waitReady 已用 AbortSignal.timeout(2000)） | 下批一致化 AbortSignal.timeout（5-10s 值需定档）；行为增强不扩本批 diff |
| Q27 | 2026-11-25 | T14 质量评审 | RightPanel.test 用例 4 判别力两处漏钉：html 分支 truncated 徽标无用例（徽标被删测试全绿）；src 断言只查前缀未钉 query 完整值（`?p=` 空串仍绿）。另记疑似：重复点击同文件 src 不变 → iframe 不重载（重开≠拉最新；spec 无此要求，非缺陷） | 下批测试加固：用例 4 传 truncated:true + findByText('已截断')；src 断言改 toBe('akeel-preview://local/?p=page.html') |
| Q28 | 2026-11-25 | T14 质量评审 | client.test.ts（:131-150）未断言 getWorkspaceFile 请求 URL 含 path 参数——非 html 请求丢参将两层静默绿（stubFetch `?? 'tree-a.md'` 兜底 + client 层只查 calls[0]）；html 侧已由 T14 用例 4 兜住 | 既有缺口非本批引入；client.test.ts 补一行 URL toContain('path=') 断言闭环，下批处理 |
| Q29 | 2026-11-25 | T15 spec 评审 | 红线第 4 项「主进程/preload 无其他改动」文字列举缺两项批内实改：electron.vite.config.ts 的 VITE_APP_VERSION define（f98883f，spec §3.2 计划内构建期注入）与 main/index.ts 的 sidecarPort 接线（消费 sidecar.ts 批前既有 start/restart 返回值 + 失败作废）——两者经独立复核均判授权范围内（无运行时安全面扩张），但未来审计按字面列举会误报 | 台账补列：红线第 4 项允许口径 = preview 协议 + 两处 CSP frame-src + VITE_APP_VERSION define + sidecarPort 接线 |
| Q30 | 2026-11-25 | T15 e2e 执行 | ~~e2e 与 pytest 并发跑时偶发失败 1 次（串行复跑即绿）~~ **T15 质量评审实测修正：纯串行连跑 6 轮 2 红（复发率 2/6）**——失败点 `smoke.e2e.spec.ts:122`（M2 批产物 749ba6c 的「消息B」15s 可见断言超时；turn 收尾补刷链消费/sessions 回包时序，连跑时上轮 Electron/sidecar 资源回收窗口挤压断言）；因果链排除非本批引入（失败轮中本批第三条照常 passed，6/6 全绿）；完整日志 `.tmp/e2e_review_rerun.log` | 下批修：放宽 ：122 窗口 / 补刷链诊断 / sidecar 日志采集（现 stdio:'ignore' 丢弃）+ 连跑间隔；批末知悉口径：**「e2e 3 passed」基线仅冷启动首跑可靠** |
| Q31 | 2026-11-25 | T15 质量评审 | `SessionList.tsx:51` app-menu-btn 无 data-testid，三层测试（SessionList.test ×3 + ChatApp.test ×2 + e2e）共用文案锚 `⚓ AgentKeel ▾`——文案改动即全线碎 | 下批给按钮补 testid（同 app-menu/skills-page 既有模式），一次性消除文案耦合 |
| Q32 | 2026-11-25 | T15 质量评审 | `Composer.tsx:23` 注释「旧 select disabled 语义平移」指向 Q12 已删除的 select 形态——历史溯源注释仍可读但已过时 | 批末注释同步与 Q3 头注释陈旧同批处理（一行重写） |
| （执行期追加） | | | | |

## 执行方式

本计划 REQUIRED 走 superpowers:subagent-driven-development：每任务派全新
subagent 实现（带本任务全文 + 场景上下文），完成后先 spec 合规评审、后
代码质量评审，双过才进下一任务。修复派单必带「不要动任务清单」边界。
不得在 main 直跑 dev 服务、不得 kill 非自身启动的进程；push 决策留给用户。

# Desktop 设计基准记录（M2 Task 1）

- 日期：2026-11-24
- 来源：`WorkBuddy-UI/` 六张参考截图（scratch 资产，永不入库）
- 产出：`desktop/src/renderer/src/tokens.css`（变量名钉死，M2 后续任务与 M3 一律消费本文件，不得散写魔法值）
- spec：`2026-11-23-desktop-m2-ui-skeleton-design.md` §10

## 保真度口径

截图是参照非像素复刻——**结构对齐、风格借鉴**。本任务只钉变量名与现有样式的
值不变消费链路（styles.css 机械替换，渲染结果零变化）；色值与 WorkBuddy 观测值
的偏差逐条记录于下文，M3 精装按六张截图逐张再对表一轮后再动。

## 逐截图归因

| 截图 | 定夺的 token | 明显差异点（AgentKeel 基准 vs WorkBuddy 观测） |
|---|---|---|
| 1主页面.png | `--bg-page/--bg-card/--bg-raised` 三层背景、`--fg-primary/--fg-secondary` 两级前景、间距 4px 栅格、气泡/卡片圆角 | 页面底 WorkBuddy 更黑更中性（观测 ~#0B0B0D–#111214）vs 基准 #101418 带蓝相；正文更亮（~#E4E4E8 vs #d7dde3）；强调色为青 teal（~#35C5D4–#63C7D8）vs 基准蓝 #4da3ff；卡片圆角偏大（~12–16px）vs 基准 `--radius-card` 8px |
| 2左下角菜单.png | `--bg-raised`（悬浮层底）、`--border`、悬浮层阴影特征、菜单圆角（~14–16px） | WorkBuddy 悬浮层不透明深灰（~#242424）+ 大模糊软阴影 vs 基准 #232b33（取自现有 titlebar 分隔线字面量，带蓝相）；基准暂无阴影 token |
| 3对话框菜单1添加文件.png | `--bg-card/--bg-raised` 层级差、`--border`、chip 形态（圆角 8–10px）、字号层级（菜单项 ~14–15px / 元数据 ~12–13px） | 选中态用浅灰底（~#343434）而非强调色底；文件图标 tile 为 teal（~#22B8C7）；composer 圆角偏大（~16–20px） |
| 3对话框菜单2模型选择.png | `--fg-primary/--fg-secondary`、badge 暗底亮字形态（teal/amber pill → `--ok/--warn` 的用法参考）、选中行 accent 竖条 | 勾选与品牌强调偏 teal（~#50A79A）；危险色见于品牌字（~#FF4D67，比基准 `--bad` #e26d5a 更饱和偏粉） |
| 4右侧边栏预留文件.png | `--width-right-panel` 语义、右栏略亮于主区的层级、文件行圆角 ~8px（对齐 `--radius-card`） | WorkBuddy 右栏约占屏宽 43%，远宽于基准 300px——基准按 spec §5.1 钉死，M3 不跟 |
| 5专家技能连接器页面.png | `--radius-card`（卡片 ~10–12px）、`--border`（~#292B2E 低对比描边）、字号三级（标题 ~17–18 / 描述 ~14–15 / badge ~11–12px）、`--ok/--warn/--bad` 语义色相（绿 ~#24B96C / amber ~#E6A23C / red ~#E55353） | 主按钮近白底深字 vs 基准 accent 蓝底深字——主按钮基调 M3 单独决策；付费 badge 暗金底亮金字（`--warn` 暗底形态可复用） |

## 本任务色值决策

**零微调**：tokens.css 全部色值取自现有 styles.css 字面量（八个 `:root` 变量原值 +
`#2b3540` → `--border`、`#232b33` → `--bg-raised`），保证 styles.css 的消费替换是
**值不变的机械替换**（渲染零变化）。WorkBuddy 观测偏差全部挂到下方 M3 对表清单，
不在本步动——避免「提炼 token」与「换肤」混进同一个 diff。

## M3 待对表清单（精装时逐截图再对表一轮）

1. 三层背景去蓝相转中性黑（#101418 / #1a2129 / #232b33 → 中性系）
2. 强调色：蓝 #4da3ff vs WorkBuddy teal 系（选中态/勾选/图标 tile）——牵动主按钮
   与品牌色，改动面大，单独决策
3. `--fg-primary` 提亮（#d7dde3 → ~#e4e4e8）；`--fg-secondary` 提亮（#7a828a → ~#8a8a8a–#9a9aa3）
4. 圆角 10px（badge/chip/bubble/按钮）无对应档位（`--radius-bubble` 12 / `--radius-card` 8）
   → 归档或引入第三档
5. 字号 13px（tool summary/body、plan-steps、chip-x）无对应档位（md 14 / sm 12）
   → 定档或引入 `--font-size-xs`
6. 未 token 化字面量定档：用户气泡 #1d2833、代码块底 #0c1116、tool 卡底 #141a20、
   按钮深字 #08131f、button.danger 前景 #fff（styles.css:92）、
   modal 遮罩 rgba(0,0,0,.6)
7. 悬浮层阴影 token（WorkBuddy 大模糊软阴影，如 `--shadow-raised`）
8. 主按钮基调：accent 底 vs 近白底（截图 5）
9. 字体栈：现有 "Segoe UI",system-ui vs WorkBuddy 中文 UI 栈——中文字形渲染对表
10. 分隔线借用悬浮层底 token：`.titlebar` border-bottom 与 `.composer` border-top
    消费 `--bg-raised`（styles.css:9/:64），现与悬浮层同值 #232b33——M3 去蓝相
    调色时若动 `--bg-raised` 会顺带染色分隔线；考虑引入 `--border-divider` 或让
    分隔线复用 `--border`

口径收口：第 4/5 条的「归档/定档」按窄读执行——分类定档位、记录在案即止，
本批不替换消费点（零渲染变化纪律）。

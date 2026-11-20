# AgentKeel 设计笔记 —— Agent 设计开发素材库

> **代码版本**：2026-10-08（本文所有代码摘录、行数、行为描述均对应此版本的仓库状态）
> **素材采集**：2026-10-08 技术会话（含真实运行记录与外部案例检索）
> **定位**：图书素材库 —— 不是教程，不是成稿。每节自成一体，写书时按主题检索取材。

---

## 0. 使用说明

**这是什么**：AgentKeel 项目（一个约 500 行的智谱 GLM 学习型 Agent）的完整设计解析，
覆盖架构原理、代码逻辑、数据结构、模块划分、已知缺陷与演进设计。

**这不是什么**：不是从零教程（默认读者会 Python），不是 API 文档，不是书的章节草稿。

**怎么用**：
- 写书时按章检索：要讲"工具调用机制"直接翻第 4 章；要讲"记忆系统设计"翻 5.3
- 每节开头的"本节回答的问题"就是未来图书小节标题的候选
- 标注 `【写书钩子】` 的句子是提炼好的观点/金句，可直接发展为图书论述

**毕业规则**：第 7 章的演进主题（多厂商适配、安全/HITL、MCP/Skills、
Prompt 资产化、Subagent 专家架构、Extensions 扩展机制）在后续会话完成设计后，迁入第 5 章。

---

## 1. 全景与心智模型

### 1.1 Agent = LLM + Harness + Tools

**本节回答的问题：去掉所有框架包装，Agent 的不可再减的构成是什么？**

一个公式：**Agent = LLM + Harness + Tools**。

| 构件 | 角色比喻 | 职责 |
|------|----------|------|
| LLM | 大脑 | 决策：下一步做什么（输出结构化 tool_calls JSON） |
| Harness | 骨架 / 驱动器 | 有状态化：用循环、提示词工程、记忆、工具调用、观察把模型变成状态机 |
| Tools | 手脚 | 行动：真正触达世界（HTTP 请求、文件 IO、时钟） |

**先立一个关键事实：LLM 是无状态（stateless）服务。**

每次 API 调用都是孤立的：服务器不记得上一轮说过什么，调用结束即遗忘。
所谓"对话"，是客户端每轮把全部历史重新发一遍的重放（replay）——模型
表现出的"记得"，只是它看到了上下文里的历史文本。

**Harness 的全部使命，就是把无状态的 LLM 有状态化**——把一个纯函数包装成
一台会持续推进的状态机。五个机制各司其职：

| Harness 机制 | 状态机角色 | AgentKeel 对应 |
|--------------|------------|----------------|
| 循环 | 转移驱动力：一遍遍调用 LLM，让状态向前推进 | run_agent 的 while 循环（2.3） |
| 提示词工程 | 初态设定：system prompt 决定状态机的起始行为模式 | PLANNER_SYSTEM 等常量（2.4 / 7.4） |
| 工具调用 | 行动输出：文本意图 → 现实操作 | TOOL_SCHEMA / execute_tool（4.1-4.3） |
| 观察 | 反馈输入：工具结果回填进状态，供下一轮决策 | tool role 消息回填 messages（4.5） |
| 记忆 | 状态持久化：跨轮次 / 跨会话保留状态 | ⚠️ AgentKeel 缺失（5.3 补全设计） |

messages 数组就是这个模型里的状态变量（4.5）——精确的闭环刻画见 1.2：
`S_t → C_t → A_t → O_t → S_{t+1}`。

**用户感知到的"有记忆、能自主运行的智能体"，是 Harness 制造出来的。**
"记忆感"来自上下文重放（未来加上 5.3 的持久化），"自主感"来自循环在
无人干预下持续推进。模型没有变聪明——是骨架让智能变得可用。

AgentKeel 的 v0.1（`agent-v0.1.py`）用 87 行实现了这套 Harness 的最小形态，
且能真实工作。这证明：**Agent 的本质不是某个重型框架，而是一个模式**。

【写书钩子】Agent 不是"更聪明的模型"，而是"模型 + 骨架 + 手脚"——
智能在模型里，**状态在 Harness 里，行动力在 Tools 里**。模型只能输出文本，
Harness 让文本变成对世界的操作，再让世界的变化回流为新的状态。

【写书钩子】理解 Agent 的正确方式不是读框架源码，而是先手写 87 行裸循环——
之后再看 LangChain / Claude Code / Pi，看到的都是这 87 行的工程化放大。
各家框架之争，本质是 Harness 设计之争（对照 7.6 Pi 的"极简内核"路线）。

【术语的现实注脚（2026-10-12）】"Harness" 不是本书自造词，而是业界命名法——
LangChain 的 DeepAgents 开篇自我介绍即 "The batteries-included **agent
harness**"（并自述 "Inspired by Claude Code"）；腾讯开源的 Octop 更是把
产品直接拆成 harness-agent / harness-gateway / harness-memory /
harness-browser 四件。完整的分层生态链与逐项对照见 7.6 对照研究 2。

### 1.2 Agent 是闭环动态系统：S / P / LLM / Tool / δ

**本节回答的问题：1.1 说清了 Agent 有哪些零件，但这些零件凭什么能
"连续工作、显得有记忆"？——组件视角不回答运行机制。**

【写书钩子】"Agent = LLM + Tools + Loop"只告诉我们有什么零件，好比
"汽车 = 发动机 + 轮胎 + 方向盘"——没错，但没解释汽车**为什么能跑**。
把 Agent 从"一个会调用工具的大模型"提升为"一个闭环动态系统"，
才进入运行机制层。

**核心循环**（五符号闭环）：

```
S_t --P--> C_t --LLM--> A_t --Tool--> O_t --δ--> S_{t+1} --P--> C_{t+1} → ...
```

| 符号 | 全称 | 人话 |
|------|------|------|
| S_t | State | 完整状态：真实世界与 Agent 内部世界的全部记录（历史、副作用、配置） |
| C_t | Context | 这一轮真正交给模型的内容——"Agent 这一刻看到的世界" |
| A_t | Action | 模型的决策：下一步做什么 |
| O_t | Observation | 环境反馈：动作执行后世界实际发生了什么 |
| P | Projection | 状态投影函数：从巨大 S_t 中挑选"现在需要知道什么" |
| δ | transition | 状态转移：旧状态 + 动作 + 反馈 → 新状态 |

> **State ≠ Context ≠ Action ≠ Observation。** 很多 Agent 系统设计混乱，
> 恰恰是把这四样混在了一起。

**第一条：`C_t = P(S_t)`——整套模型最重要的一条。**

S_t 可能巨大（以 37 轮的编码任务为例：用户需求、system prompt、37 轮对话史、
读过的 27 个文件、改过的 8 个文件、Git diff、bash 历史、失败尝试、token
用量……二十来项），不可能全塞给模型。Harness 用 P 投影出这一轮的 C_t：
system prompt + 当前任务 + 压缩摘要 + 正在改的 3 个文件 + 上一轮
tool result + 可用工具定义。

- **State 是世界，Context 是 Agent 这一刻看到的世界。**
- Context Engineering 就是设计 P：Prompt Engineering 问"这句话怎么写"，
  Context Engineering 问"**这一刻，到底该让模型知道什么？**"
- 工程上更完整的形式是 `C_t = P(S_t, G, B, R)`——Goal / token Budget /
  Rules 在约束投影。5.2 的上下文预算管理，本质就是在 B 约束下设计 P；
  AgentKeel v0.1 的 P 是**恒等投影**（messages 原样全量回放），这正是
  溢出缺陷（5.1/5.2）的模型化解释。

**第二条：`A_t = LLM(C_t)`——LLM 是瞬时决策函数。**

模型只看 C_t，不保存任何东西。"Agent 在思考"的准确说法是：**Harness 反复
调用 LLM，让它在不同状态投影下做一系列瞬时决策**——一个不断被唤醒的
决策 CPU，每次醒来："这是现在的情况 C_t，你决定下一步干什么？"答毕即眠。
"我是谁、刚才干了什么、失败几次、改到哪里"原则上全部由 Harness 保存，
下一轮重新告诉它（1.1"无状态→有状态化"在机制层的展开）。

**第三条：`O_t = Tool(A_t)`——想做的和实际发生的要分开。**

Action 是 Agent 想做什么；Observation 是世界告诉它做完后发生了什么，
二者不能混。模型自己不改变世界，执行永远在 Harness 侧。4.3 的
"错误即反馈"就是把失败的 O_t 也合法地回流进循环。

**第四条：`S_{t+1} = δ(S_t, A_t, O_t)`——Harness Engineering 的核心。**

δ 里大量逻辑应该是**确定性程序**，不要什么都问 LLM：

```
连续失败 > 5      → 触发 Loop Breaker
token > 80%       → 触发 Compaction
权限不足          → 拒绝 Action
超过最大运行时间   → Terminate
```

问 LLM"你觉得自己是不是循环太多次了？"是荒谬的——Harness 自己知道
`if retry_count >= MAX_RETRIES: terminate()`。

> **优秀的 Agent = 概率决策（LLM）+ 确定性控制（δ 的 Guard 部分）。**

循环直到 `S_t ∈ F`（SUCCESS / FAILED / CANCELLED / TIMEOUT / ABORTED）——
4.4 的两级终止条件就是 AgentKeel 最简的终止状态集 F。

**感知→决策→行动→反馈的闭环**，与机器人 / 自动驾驶 / 控制系统同构：
摄像头→环境状态→决策模型→方向盘→车辆运动→新环境，对照
代码/测试/Git→Context→LLM→read/edit/bash→代码变化→新的测试结果。
Agent 的本质从"聊天机器人"变成**环境中的闭环执行系统**。

**用五盒子解剖 AgentKeel**（拿着模型读代码，而不是跟着代码走）：

| 五盒子 | AgentKeel 对应 | 备注 |
|--------|----------------|------|
| S_t | messages 数组 + plan 黑板 | ⚠️ 工具对世界的真实副作用（如已写入的文件）不在 S 里——状态记录不全 |
| P | v0.1 = 恒等投影（全量回放）；v0.2 = `_build_context()` | 恒等投影 = 5.2 溢出缺陷的根源 |
| LLM | `client.chat.completions.create(...)` | 每次调用即一次唤醒 |
| Tool | TOOL_FUNCTIONS + execute_tool（4.2/4.3） | |
| δ | 工具结果回填 messages + plan 状态 pending→in_progress→done | δ 逻辑隐式散落，未集中 |
| Guard | max_iterations（4.4） | 唯一显式的确定性控制 |

**概念归位**（有了模型，长期混乱的术语各就各位）：

| 概念 | 在模型中的位置 | AgentKeel 现状 |
|------|----------------|----------------|
| Session | S_t 的持久化载体 | ⚠️ 无（进程退出即失忆，5.3 M1） |
| Memory | S_t 中长期可恢复的信息 | ⚠️ 无（5.3 M2） |
| Context | C_t = P(S_t) | messages |
| Context Engineering | 设计 P | 5.2 |
| Tool | A_t → O_t 的通道 | tools.py |
| Agent Loop | S→C→A→O→S′ 的递归 | run_agent |
| Harness Engineering | 设计整个闭环：State + P + Loop + Tool + Guard + Persistence | 本书主线 |

**与 5.4 的衔接**：P 的多专家形态——每个 Soul 有自己的 ContextProjector，
同一份 Shared State 投影出不同角色看到的 C_t，即 `C_t^i = P_i(S_t)`。

**待深挖 open question**：S_t 本身怎么分层？文件系统状态、Session 状态、
任务状态、Conversation 状态、Memory 状态并不是同一种 State——拆开之后，
Session Tree / Context / Compaction 这类设计的动机会更清楚。
（与 5.4 的"Soul 递归深度"并列的另一 open question。）

### 1.3 两种范式：ReAct vs Plan-and-Execute

**本节回答的问题：同样是"LLM + Harness + Tools"，规划放在哪里决定了什么？**

| 维度 | v0.1 ReAct（agent-v0.1.py） | v0.2 Plan-and-Execute（agent.py） |
|------|------------------------------|-----------------------------------|
| 规划位置 | 隐式，在 LLM"脑子里"，每轮临时决定 | 显式，先由 Planner 生成子任务清单 |
| 执行方式 | 单循环，走一步看一步 | Planner → Executor → Synthesizer 三阶段 |
| 上下文结构 | 一个 messages 滚雪球 | 每个子任务独立 messages，互不污染 |
| 复杂任务表现 | 容易绕路、中途偏离目标 | 按清单执行，全局目标始终在 context 里 |
| 简单任务开销 | 1-2 次 LLM 调用，最省 | 至少 3 次（规划+执行+综合），有固定税 |
| 类比 | 无 GPS 的司机，凭路感边走边找 | 先看地图定路线，再逐段开 |

【写书钩子】Plan-and-Execute 的本质是**把"想清楚"和"动手做"拆成两次独立的
LLM 调用**——Planner 不带工具纯推理（想清楚），Executor 带工具少推理（动手做）。
角色分离带来的专注度提升，和人类组织里的"规划岗/执行岗"分离是同构的。

**实测对比**（2026-10-08 采集，同一问题"现在几点了"）：

- v0.1：2 次 LLM 调用（iter 1 调工具 → iter 2 出答案）
- v0.2：4 次 LLM 调用（Planner 生成 1 个子任务 → Executor iter 1 调工具 →
  Executor 输出子任务结果 → Synthesizer 综合）——简单问题上多付一倍税

【写书钩子】范式没有优劣，只有匹配：简单查询用 ReAct，多步复杂目标才值得
付 Plan-and-Execute 的"规划税"。生产系统的常见形态是**自适应路由**——
先让一个便宜模型判断任务复杂度，再决定走哪条流水线。
（这一形态已展开为完整设计，见 5.5 范式路由。）

### 1.4 项目文件地图

**本节回答的问题：这个项目有哪些零件，各自管什么？**

| 文件 | 职责 | 行数级 |
|------|------|--------|
| `console.py` | 终端工程：UTF-8 编码修复（环境）+ Spinner 等待动画 + verbose 开关（屏幕） | 160 |
| `lineedit.py` | 终端输入工程：行编辑（历史/光标/草稿）+ 双击 ESC 中断监听 + suspended 让路 | 504 |
| `tools.py` | 工具层：5 个工具本体 + TOOL_SCHEMA + TOOL_FUNCTIONS + execute_tool 分发 | 337 |
| `agent-v0.1.py` | ReAct 最小循环（load_config / run_agent / main） | 87 |
| `planner.py` | 目标 → 子任务 JSON 清单（纯推理，不带工具） | 88 |
| `executor.py` | 子任务执行 + 结果综合（execute_subtask / synthesize） | 121 |
| `agent.py` | v0.2 Plan-and-Execute 入口（三阶段流程 + 详细打印） | 134 |
| `demo.py` | 逐轮打印 messages 演化的可视化教学入口 | 122 |
| `agent-v0.2.py` | ⚠️ `agent.py` 的逐字节副本（历史遗留，diff 确认 IDENTICAL） | 134 |

**已知局限**：`agent-v0.2.py` 副本没有任何独立价值，只会让读者困惑"该跑哪个"。
保留它是为了记录演进痕迹——图书写作时应把它作为"文件卫生"的反例素材。

依赖方向（无环）：

```
agent.py ──→ planner.py ──┐
   │                      ├──→ tools.py ──→ .env（配置）
   └──→ executor.py ──────┘
agent-v0.1.py ────────────────→ tools.py
demo.py ──────────────────────→ tools.py
（三个入口都先过 console.setup_utf8_console）
```

### 1.5 端到端时序（真实运行记录）

**本节回答的问题：一次"用户提问 → Agent 回答"中间到底发生了什么？**

**实证 1：demo.py 运行记录**（2026-10-08 10:09 采集，问题"现在几点了"）：

```
messages 长度 = 1
  [0] role=user, content='现在几点了？请用工具查一下'

循环第 1 轮：调用 LLM
  LLM 返回 finish_reason=tool_calls          ← LLM 决定调工具
    -> 想调用工具: get_current_time {}
  messages 长度 = 2                          ← assistant(tool_calls) 入列
  执行工具 get_current_time{} -> '2026-10-08 10:09:31'
  messages 长度 = 3                          ← tool 结果入列

循环第 2 轮：调用 LLM
  LLM 返回 finish_reason=stop                ← 不再调工具，循环终止
    -> 直接给出回答: '现在是 **2026年10月8日 上午 10:09:31**。'
  messages 长度 = 4
```

**实证 2：v0.2 同问题运行记录**（2026-10-08 10:11 采集）：

```
阶段 1: Planner —— 生成 1 个子任务：
  1. 调用 get_current_time 工具获取当前时间，并将结果报告给用户
阶段 2: Executor —— [iter 1] tool: get_current_time({})
  输出: 当前时间是：**2026年10月8日 10:11:03**（星期四）。
阶段 3: Synthesizer ——
  最终回答: 现在是 **2026年10月8日 10:11:03**，星期四。
```

messages 长度轨迹 `1 → 2 → 3 → 4` 是理解 Agent 的钥匙：**每轮至多 +2
（assistant + tool），长度就是"Agent 想过几步"的直接度量**。

---

## 2. 模块解析

> 统一模板：职责 → 接口 → 实现要点 → 设计动机 → 已知局限

### 2.1 console.py —— 环境工程

**职责**：让中文在 Windows CMD/PowerShell 的 GBK 默认编码下不乱码。

**接口**：`setup_utf8_console()`（进程级一次性设置）、`safe_print()`（永不因编码崩溃的 print）。

**实现要点**（`console.py:19-45`）三层策略：
1. `os.environ.setdefault("PYTHONIOENCODING"/"PYTHONUTF8", ...)` —— 影响子进程
2. Windows 下 `ctypes.windll.kernel32.SetConsoleOutputCP(65001)` —— 切控制台代码页
3. `stream.reconfigure(encoding="utf-8", errors="replace")` —— 重配 stdout/stderr，失败静默降级

**设计动机**：LLM 的回答绝大部分是中文，编码问题是这个项目遇到的第一坑。
三个入口都在**任何 print 之前**调用它——顺序错了就白设。

**已知局限**：`safe_print` 实际上没有被任何入口使用（备用工具）。
2026-10-08 管道测试中还发现：Git Bash 管道喂中文给 `input()` 时，
`stdin` 侧读到代理字符（`\udc86`）导致 httpx 编码崩溃——`setup_utf8_console`
只管输出侧，输入侧要靠运行时 `PYTHONUTF8=1`。**环境问题不会因为用了 LLM 就消失。**

**v0.11 扩展——Spinner 与 verbose 开关**：本模块从"编码工程"长出
"屏幕工程"的第二根支柱：

- `Spinner`：上下文管理器形态的行内等待指示器（`with Spinner("思考中"):`
  包住阻塞调用）。后台 **daemon 线程**每 0.1s 重写一行「帧符 + 文本 +
  (Ns)」——create() 不返回，主线程没法既等又画，动画只能住后台；
  `threading.Event.wait(0.1)` 一石二鸟（帧间隔即停止信号，少一次竞态）。
  行内刷新用 `\r` 重写同一行（不依赖 ANSI 转义，Windows 传统控制台
  也能用），行尾补空格清上一帧残影
- 两个兜底是本设计的精华：**非 TTY 自动退化**（`sys.stdout.isatty()`
  判定——\r 动画重定向到管道/文件/测试捕获流里是一屏乱码，此时进入
  打一次静态行、退出零输出、线程整个跳过；日志可 grep、测试确定性
  免费获得）；**帧集随 stdout 编码选**（utf-8 用 braille 转轮
  ⠋⠙⠹…，GBK 等旧编码退 `|/-\`——兜底不放在 try/except 打印处，
  放在源头选帧集处）
- `_verbose` 模块级状态位（`set_verbose`/`is_verbose`）：/quiet 安静
  模式的开关，与 tools._approve_override 同款模式（简单、可测、测试
  手工 save/restore）；默认值读 `AGENT_QUIET` 环境变量，默认**详细**
  ——教学项目的立身之本是观测行，安静模式是日常使用的选项

**设计动机（v0.11 的核心句）**：安静模式折叠的只是**屏幕投影**，不是
事实源——工具结果全文仍在 messages 里，模型照样看得见。UI 层的省略
永远不该影响模型看到什么；把"屏幕"和"事实源"分开，安静模式才敢删。

### 2.2 tools.py —— 工具层（全项目最核心的模块）

**职责**：定义 Agent 能做什么（5 个工具），并提供"LLM 点单 → Python 执行"的分发机制。

**接口**：
- `TOOL_SCHEMA: list[dict]` —— 5 个工具的 JSON Schema 描述（给 LLM 看）
- `TOOL_FUNCTIONS: dict[str, callable]` —— 名字 → 函数对象映射（给执行器用）
- `execute_tool(name: str, arguments: dict) -> str` —— 唯一分发入口
- `WORKSPACE_ROOT` —— 从 `AGENT_WORKSPACE` 环境变量读取的文件访问沙箱根

**5 个工具一览**：

| 工具 | 功能 | 外部依赖 | 防御性设计 |
|------|------|----------|------------|
| `get_current_time` | 当前时间字符串 | 无 | 无参数 |
| `tavily_search(query, max_results=5)` | 联网搜索 | Tavily API | max_results 钳到 ≤10；摘要截 300 字 |
| `qweather_now(location)` | 城市实时天气（两步：GeoAPI 城市名→LocationID，再查天气） | 和风天气 API | 城市找不到/接口错误码都转字符串 |
| `list_dir(path=".")` | 列目录（不递归） | 无 | 沙箱校验 `relative_to(WORKSPACE_ROOT)` |
| `read_file(path, max_lines=100, start_line=0)` | 读文本文件 | 无 | max_lines 钳到 ≤500；拒绝二进制（探 8KB 找 `\x00`）；沙箱校验 |

**实现要点**：
- 工具返回值**一律是字符串**——因为它们最终要塞进 messages 的 `content` 字段
- 每个工具内部把异常捕获后转成 `"失败：原因"` 字符串，不向上抛
- 沙箱用 `Path.relative_to()` 做前缀校验（`tools.py:150-154`），逃出工作区直接拒绝

**设计动机**：新增工具 = 写函数 + 加 schema + 注册字典，三步完成，agent 循环零改动
（见 4.2 双注册表分发）。

**已知局限**：
- `read_file` 整文件 `readlines()` 读进内存后才切片——超大文件会先撑爆内存再谈 500 行上限
- 沙箱校验对符号链接（symlink 逃逸）无防护
- `tavily_search` 把 api_key 放在请求体里（Tavily 旧式做法），新式应为 header

### 2.3 agent-v0.1.py —— ReAct 最小循环

**职责**：用最少代码实现"接收目标 → LLM 决策 → 工具执行 → 循环 → 回答"。

**接口**：`run_agent(user_input, client, model, max_iterations) -> str`；`main()` 是 REPL。

**实现要点**（逐段）：
- `load_config()`（23-33 行）：读 .env 的 key/model/max_iter，key 缺失直接 raise——
  **配置错误要在启动时爆，不要跑到一半爆**
- `run_agent()`（36-65 行）：核心 30 行，见 4.1-4.5 的机制解析
- `main()`（68-83 行）：REPL，`q/quit/exit` 退出；**每个问题新建 messages——无跨问题记忆**（缺陷，见 5.3）

**设计动机**：教学价值优先——30 行核心循环里能看到 Agent 的全部本质机制。
没有任何抽象层，每个概念（messages、tool_calls、tool 角色）都以最裸的形态出现。

**已知局限**：无 system prompt（人格/规则全缺）；API 异常无捕获（429/超限直接崩穿
REPL）；工具结果无长度预算。三条都在第 5 章展开。

### 2.4 planner.py —— 纯推理规划

**职责**：把用户目标拆成可执行子任务清单（JSON 数组）。

**接口**：`create_plan(client, model, goal) -> list[dict]`。

**实现要点**：
- `PLANNER_SYSTEM`（planner.py:16-35）：不带 tools 的纯推理 prompt——**规划时
  把可用工具清单写进 system，让 Planner"知道自己有什么牌"**；要求"简单问题只出
  1 个子任务"避免过度拆解；要求"只输出 JSON 数组"便于解析
- `create_plan()`：`temperature=0.3`（低温求稳定结构化输出）
- `_parse_plan()`（52-88 行）——**三级降级解析**，这是全项目最值得图书展开的防御性代码：
  1. 剥 markdown 代码栅栏（LLM 爱用 ` ```json ` 包裹，尽管你要求它别包）
  2. `find("[")` / `rfind("]")` 截取——容忍 JSON 前后有寒暄文字
  3. `json.JSONDecodeError` → 退化为单任务计划 `[{"id":1, "task": 目标原文}]`
     ——**解析失败不报错，降级成"至少能跑"的形态**
- 规范化：str 项和缺 id 项都能修；硬上限 10 个子任务防失控

【写书钩子】对 LLM 的输出做解析，要像对待用户输入一样不信任——
**"结构化输出"是愿望，"降级解析"才是工程**。

**已知局限**： Planner 与 Executor 之间没有"计划评审"环节——坏计划会被照单全收；
子任务间依赖关系只在 prompt 里用自然语言暗示（"后面的任务可能用到前面任务的结果"），
没有结构化的 DAG。

### 2.5 executor.py —— 计划执行与综合

**职责**：按 plan 顺序执行每个子任务（子任务内部是一个小 ReAct 循环），最后综合。

**接口**：`execute_subtask(client, model, goal, plan, current_id) -> str`、
`synthesize(client, model, goal, plan) -> str`、`run_plan(...)`（编排两者）。

**实现要点**：
- `_build_context()`（36-52 行）：每个子任务的 context = 总目标 + 当前子任务 +
  已完成步骤的输出（每个截 300 字）+ 待办步骤 id 列表。**"你只需关心当前步骤"——
  用上下文工程实现注意力聚焦**
- `execute_subtask()`：`max_internal_iter=5`（子任务级防死循环，和全局
  max_iterations 是两级保险）；带 `EXECUTOR_SYSTEM`（"严格围绕当前子任务，不要跑题"）
- `synthesize()`：`temperature=0.5`；system 要求"直接回答，不要复述步骤，保留关键数据"

**设计动机**：子任务间通过 plan 清单里的 `output` 字段传递信息——**plan 清单就是
v0.2 的"黑板"（blackboard 架构）**，各子任务不直接对话，全靠读写黑板。

**已知局限**：顺序执行无并行（独立子任务本可并发）；`_build_context` 只截已完成
输出前 300 字——如果前序步骤的关键数据恰好在 300 字之后，后续步骤会拿到残缺信息。

### 2.6 agent.py（v0.2 入口）与 demo.py（可视化教学）

**职责**：agent.py 把三阶段串成用户可交互的流程；demo.py 把 ReAct 循环的每一步
内部状态打印出来。

**实现要点**：
- agent.py 的 `run_agent()` 三阶段都带 `hr()` 分隔线详细打印——它本身是个
  "自带 trace 的执行器"
- demo.py 的 `show_messages()`（demo.py:30-48）同时兼容 dict（tool 消息）和
  SDK 对象（assistant 消息）——**打印函数比业务代码更能暴露"消息有两种形态"
  这个坑**

**已知局限（agent.py 的死代码，评审实测确认）**：
- `_execute_subtask_verbose()`（agent.py:77-112）与 `executor.execute_subtask()`
  功能重复——同一逻辑两份实现
- 顶部 `from executor import run_plan`（agent.py:22）与循环内的
  `from executor import execute_subtask`（agent.py:61）导入后未使用
- 教学价值：**"先写死代码后忘记删"是真实项目的常态**，图书可借此讲代码卫生

### 2.7 lineedit.py —— 终端输入工程【v0.12】

（2026-10-13 当日定稿当日实现。这一节回答：input() 够用 为什么还要
自己写行编辑器？答案是"按上下键翻历史"在 input() 里做不到—— POSIX
不给、Windows msvcrt 一次只给一个键。）

**架构 = 薄平台层 + 纯语义层**（本模块最大的设计决策）：

```
平台层（不可单测）                 语义层（纯状态机，单测喂事件序列）
┌────────────────────┐            ┌────────────────────────────────┐
│ Windows msvcrt     │  按键事件   │ LineEditor：buffer + cursor +  │
│   getwch 宽字符直读  │ ────────→ │   hist_idx + draft             │
│ POSIX termios      │ (K_UP 等)  │ InterruptWatcher：双击 ESC 判定 │
│   cbreak + os.read  │           │ + interrupt_main               │
│ 非 TTY / 异常 → 降级  │           │ suspended()：让路原语           │
└────────────────────┘            └────────────────────────────────┘
```

- **按键事件常量**（K_CHAR / K_ENTER / K_UP / …）是两层之间唯一的桥。
  单测不碰 msvcrt/termios——直接喂事件序列，编辑状态机、历史浏览、
  草稿恢复全部可测（v12 套件 5 项）。**平台无关性不是口号，是把
  "读键"压成一层薄皮后测试的自然结果**
- Windows 用 msvcrt.getwch 宽字符直读（\xe0 前缀表方向键），没有
  ANSI 序列问题；渲染靠开启 VT（ENABLE_VIRTUAL_TERMINAL_PROCESSING）
  用 `\r` 回行首重画。POSIX 用 termios 只关 ICANON|ECHO 保留 ISIG
  （Ctrl+C 仍是信号）+ os.read 原始字节 + UTF-8 增量解码 + CSI 序列
  正则拼装。**两套读者殊途同归到同一串事件**
- **降级纪律**（Spinner 非 TTY 退化同款）：非 TTY、无 termios、VT 开启
  失败 → 一律退回 input()。单测和管道场景天然走降级路径，编辑功能
  是"有终端时的增益"，不是"没终端时的依赖"

**双击 ESC 中断的信号机制选型**：执行期后台 daemon 线程监听按键，
两次孤立 ESC 间隔 ≤0.4s（纯函数 `is_double_esc` 可单测）→
`_thread.interrupt_main()` 注入 KeyboardInterrupt。为什么不是
os.kill？——**Windows 上 os.kill(pid, 非 CTRL_*) 是无条件
TerminateProcess（等于自杀）**，CTRL_C_EVENT 又波及同控制台进程组；
interrupt_main 走 pending-signal 机制，与真实 Ctrl+C 完全同路径，
既有取消纪律（F11/F18）零改动复用。

**执行期监听 × 确认门抢 stdin 的解法**：监听线程开着的时候，确认门
的 input() 会被抢走按键（Windows getwch 直接掏控制台缓冲；POSIX
cbreak 破坏行缓冲回显）。解法是 `lineedit.suspended()` 让路原语 +
`tools.set_interactive_confirm()` 模块级注入（_approve_override 同款
模式）：确认门读输入前暂停 watcher 并还原终端，读完再恢复。**协调
收在编排层（main），内核 tools.py 只多认识一个注入点——它到现在都
不知道"监听"这个概念存在**。

**诚实边界**：打断省的是后续轮次，**已花的那轮费用照付**（LLM 请求
在途无法撤回）；执行期非监听键一律丢弃（不排队不缓存）；多行粘贴
按逐行处理；Git Bash（mintty 非 Windows 控制台）下 reader 起不来，
自然落降级；Ctrl+Z 在 Windows 是挂起不是 EOF，与 POSIX 语义不同。

---

## 3. 数据结构

### 3.1 messages 数组 —— Agent 的全部状态

**本节回答的问题：Agent 运行时的状态存在哪里，长什么样？**

答案：只存在 `messages: list` 里。四种 role：

| role | 谁产生 | 内容 | 出现时机 |
|------|--------|------|----------|
| `system` | 开发者 | 人设/规则/记忆 | 循环外，至多 1 条（v0.1 竟然没有，见 5.1） |
| `user` | 用户 | 目标/问题 | 开头 |
| `assistant` | LLM | 文本回答 或 tool_calls | 每轮 1 条 |
| `tool` | 执行器 | 工具结果字符串 | 紧跟带 tool_calls 的 assistant |

**tool_call_id 配对不变式**（`agent-v0.1.py:59-63`）：
assistant 消息的 `tool_calls[i].id` 必须与紧随其后的 `role:"tool"` 消息的
`tool_call_id` 一一对应。违反 → API 直接 400。**这条不变式在第 5.2 的上下文
裁剪设计里会成为主要约束**（不能只删半对）。

**增长模型**：每轮迭代至多 +2 条（1 assistant + N tool 合并为逻辑上的一组）。
运行 n 轮后 messages 长度 ≈ `1 + 2n`。上下文体积的大头不是结构，是 tool 结果的
文本体——read_file 单次可达 500 行。

### 3.2 plan 清单 —— v0.2 的黑板

**本节回答的问题：Planner 和 Executor 之间传什么？**

```python
plan = [
    {"id": 1, "task": "搜索今天的AI新闻", "status": "pending",  "output": ""},
    {"id": 2, "task": "总结成3条",          "status": "done",    "output": "1. ... 2. ..."},
]
```

- 由 Planner 生成 `[{id, task}]`，执行侧补 `status`/`output` 两列
- 状态机：`pending → in_progress → done`（executor.py:118-120 顺序置位）
- **id 是随机访问的键**：`_build_context` 用 `next(t for t in plan if t["id"]==current_id)` 定位当前任务
- v0.1 里它不存在；v0.2 里它是唯一跨阶段的共享数据结构——黑板模式的极简实现

### 3.3 工具双注册表 —— 手动同步契约

**本节回答的问题：同一个工具为什么要"登记"两次？**

| 注册表 | 形态 | 消费者 | 内容性质 |
|--------|------|--------|----------|
| `TOOL_SCHEMA` | JSON Schema 列表 | LLM（云端） | 自然语言描述 + 参数规格 |
| `TOOL_FUNCTIONS` | `name → callable` 字典 | 本地执行器 | 真实 Python 函数 |

两者靠**工具名字符串**对齐。这是手动契约：schema 描述的参数和函数签名之间
没有自动校验——schema 写错（函数没有的参数），要等 LLM 真的传了那个参数、
`execute_tool` 抛 TypeError、错误串喂回 LLM，才能发现。

【写书钩子】双注册表就是 Agent 世界的依赖注入容器：schema 是接口声明，
functions 是实现绑定，execute_tool 是容器。现代 Agent 框架用装饰器
（`@tool`）把两者合成一次注册——本质没变，只是把"手动同步"这个坑自动化了。

### 3.4 配置面 —— .env 键位表

**本节回答的问题：这个 Agent 有哪些可调参数，哪个坑最深？**

| 键 | 默认 | 用途 |
|----|------|------|
| `ZHIPUAI_API_KEY` | 无（必填） | GLM 认证 |
| `ZHIPUAI_MODEL` | 代码默认 glm-4-flash / 实际 .env 为 glm-4.7 | 模型选择 |
| `ZAI_BASE_URL` | SDK 默认通用端点 | **端点选择（最深的坑，见 5.1 案例）** |
| `TAVILY_API_KEY` | 无 | 搜索工具 |
| `QWEATHER_API_HOST` / `QWEATHER_API_KEY` | 无 | 天气工具 |
| `MAX_ITERATIONS` | 10 | 全局防死循环 |
| `AGENT_WORKSPACE` | 空=不限 | 文件沙箱根 |

**注意**：`ZAI_BASE_URL` 不是项目自己定义的键——是 zai SDK 原生读取的
（`zai/_client.py:94`，`os.environ.get('ZAI_BASE_URL')`）。`load_dotenv()`
先于 client 创建执行，所以 .env 里的值能生效。**用第三方 SDK 前值得读一下它
读哪些环境变量——一个 env 键省掉一轮代码改造。**

---

## 4. 核心机制专题

### 4.1 tool call 协议 —— 文字世界与 Python 世界的边界

**本节回答的问题：LLM 明明只能输出文本，怎么"调用"Python 函数？**

关键认知：**LLM 从头到尾没有执行任何东西**。协议全貌：

```
① 本地 → 云端：请求带 TOOL_SCHEMA（"这是菜单"）
② 云端 → 本地：assistant 消息携带 tool_calls JSON（"我要这个，参数这样"）
     name: "qweather_now"
     arguments: '{"location": "北京"}'      ← 注意是 JSON 字符串，不是对象
③ 本地：json.loads(arguments) → dict
④ 本地：查 TOOL_FUNCTIONS → 函数对象 → (**arguments) 解包调用
⑤ 本地 → 云端：结果字符串作为 role:"tool" 消息回填
⑥ 云端：读到结果，生成下一轮回答（或继续 ②）
```

`arguments` 是字符串这个细节常被忽略——它意味着参数类型完全靠
`json.loads` 的解析结果，LLM 写 `"max_results": "5"`（字符串数字）就会
在函数签名期待 int 时炸掉（炸掉后被 execute_tool 捕获喂回，见 4.3）。

### 4.2 双注册表分发 —— `TOOL_FUNCTIONS[name](**arguments)`

**本节回答的问题：一行代码怎么扛起"任意工具、任意参数"的调度？**

`tools.py:334` 的这一行做了两件事：
1. **字典分发**：字符串 → 函数对象（注册表模式 / 模拟一等公民函数引用）
2. **`**` 解包**：`{"location": "北京"}` → `qweather_now(location="北京")`

推论：**分发是数据驱动的**。新增工具不改 execute_tool、不改 agent 循环——
这就是 2.2 说的"三步注册"。对比 if/elif 硬编码写法：每加一个工具要改
分发逻辑，且 LLM 看到的 schema 和执行的分发逻辑可能悄悄失同步。

### 4.3 容错模型 —— 错误即反馈

**本节回答的问题：工具执行失败，Agent 会崩吗？**

不会。`execute_tool`（tools.py:329-337）的结构是**两道防线 + 一次强制转换**：

```python
def execute_tool(name: str, arguments: dict) -> str:
    if name not in TOOL_FUNCTIONS:            # 防线一：未知工具名（LLM 幻觉）
        return f"错误：未知工具 {name}"
    try:
        result = TOOL_FUNCTIONS[name](**arguments)   # 防线二：参数错误/网络失败/任何异常
        return str(result)                      # 强制转换：任何返回值变字符串
    except Exception as e:
        return f"工具 {name} 执行失败：{e}"
```

两道防线在代码上同属一个"转字符串"语义域：**一切失败都变成 LLM 可读的
输入**。LLM 下一轮看到 `"工具 xxx 执行失败：..."`，可以修正参数重试、
换工具、或向用户坦白。

【写书钩子】传统程序的容错目标是"不让用户看到报错"；Agent 的容错目标是
"让模型看到报错"——**错误信息是 Agent 的感官，截断它等于弄瞎它**。
这条原则的反面教材：把工具错误统一替换成 "error" 会显著降低 LLM 自纠率。

### 4.4 终止条件 —— 两级保险

**本节回答的问题：循环凭什么会停？**

正常终止：LLM 返回不带 tool_calls 的纯文本（`agent-v0.1.py:50-51`）——
**终止权在模型手里**，代码只是识别它。

异常终止：`max_iterations`（.env 可调，默认 10）——**兜底权在代码手里**，
防止模型陷入"调工具→失败→再调→再失败"的打转。

两级之外其实还有隐含第三级：API 报错直接崩穿循环（无 try/except）——
这是缺陷不是设计，见 5.2 的 L4。

### 4.5 上下文即状态 —— 无状态 API 上的有状态错觉

**本节回答的问题：多轮对话的"连续感"从哪来？**

GLM/Anthropic/OpenAI 的 chat API 都是无状态的：每次请求必须携带完整
messages 历史。"记忆"是每轮重发全部历史制造的错觉。

推论一：**Agent 的上下文体积 = 历史总量，只增不减**（除非主动裁剪）。
推论二：上下文管理（第 5.2）本质是在"带全历史"和"带得动"之间做工程权衡。

【写书钩子】新手以为 Agent 的记忆存在程序里，其实只存在每一次 API 请求的
payload 里——**断点续跑、多设备共享、崩溃恢复，全都归结为一个问题：
messages 数组怎么持久化**。这正是 5.3 记忆系统的入口。

---

## 5. 缺陷分析与演进设计

### 5.1 缺陷总表

**本节回答的问题：这个能跑的 Agent，欠了哪些债？**

| # | 缺陷 | 位置 | 后果 | 演进方案 |
|---|------|------|------|----------|
| 1 | 无上下文预算管理 | 循环整体 | 长任务溢出模型上限 | 5.2（L1-L4） |
| 2 | API 异常无捕获 | agent-v0.1.py:41 | 4xx 崩穿 REPL | 5.2 L4 |
| 3 | 无跨问题记忆 | main() 每问重建 messages | 重启即失忆 | 5.3（M1-M4） |
| 4 | 无 system prompt | v0.1 | 人格/规则/输出约束全缺 | 5.3 M3 顺带修 |
| 5 | agent.py 死代码 | agent.py:22,61,77-112 | 双份实现易失同步 | 重构 |
| 6 | agent-v0.2.py 冗余副本 | 仓库根 | 读者困惑 | 删除 |

**排错案例：401 → 429 → coding 端点**（2026-10-08 真实排查，图书"实战调试"节素材）：

1. **401 身份验证失败**（`APIAuthenticationError, code 1000`）——项目停更 4 个月后
   key 过期。换新 key。
2. **429 余额不足**（`APIReachLimitError, code 1113`"余额不足或无可用资源包"）——
   key 有效但没余额？实际根因：**GLM 编程套餐（Coding Plan）的 key 只在
   Coding 专用端点有额度**，通用端点视为无余额。同一个 key 换
   `ZAI_BASE_URL=https://open.bigmodel.cn/api/coding/paas/v4` 后成功。
3. 教训：**429 和"key 失效"症状难分**。遇到 429 先查端点与套餐的匹配关系，
   再怀疑余额。厂商的"计费边界"错误码语义是排错的重要隐性知识。

### 5.2 上下文预算管理【完整设计】

**本节回答的问题：怎么让 Agent 在长任务里不撑爆上下文，且体面地失败？**

**问题量化**：
- 增长源：read_file 单次 ≤500 行（tools.py:181）、tavily ≤10 条 ×300 字摘要、
  每轮 +2 条结构消息
- max_iterations=10 限制的是**轮数不是体积**——3 次 read_file 大文件即可逼近上限
- 溢出行为链：请求超限 → SDK 自动重试数次（慢）→ 抛 APIStatusError →
  run_agent 无 except → main 无 except → **REPL 整体崩溃，用户被迫重启**
- 即便不溢出：膨胀上下文 = 每轮重复计费 + 延迟线性涨。预算管理同时是
  稳定性问题和成本问题。

**四级方案**（L1→L3 递增复杂度，L4 独立于它们必须做）：

**L1 源头截断** —— 在 tools.py 给所有工具结果加统一字符预算（如单次 ≤4K 字符）：
```python
MAX_TOOL_RESULT_CHARS = 4000
def clamp_result(s: str) -> str:
    return s if len(s) <= MAX_TOOL_RESULT_CHARS else (
        s[:MAX_TOOL_RESULT_CHARS] + f"\n[截断，原始长度 {len(s)} 字符]")
```
`execute_tool` 统一收口处调用即可。做完这步，10 轮的体积上界可计算
（≈10×4K+结构开销），溢出在数学上不可能。

**L2 滑动窗口** —— 发送前裁剪旧消息：
```python
def compact_messages(messages: list, budget_chars: int) -> list:
    # 保留：system、首条 user（目标不可丢）、最近 K 条
    # 中段超预算时：整组删除 assistant(tool_calls)+其 tool 消息
    # 或将 tool 内容替换为 "[结果已省略]" 占位符
```
**核心约束（最大的坑）**：3.1 的 tool_call_id 配对不变式——裁剪必须以
"assistant(tool_calls) + 其全部 tool 消息"为原子单位，删半对 = API 400。

**L3 compaction 摘要压缩** —— 超预算时发起一次额外 LLM 调用，把中段历史
压缩成一段摘要，以 `[历史摘要]` user 消息替换。生产级做法（Claude Code 的
auto-compact 即此思路），代价是压缩本身的一次调用开销和摘要保真度风险。
【已实现 ✅ v0.8，compaction.py】

> **实现注记（2026-10-10）**：阈值触发（est > 0.9×budget，
> COMPACTION_THRESHOLD 可配；余量数学：budget 已含输出预留，触发点
> ≈0.88×窗口，摘要调用自身装得下）；切分点必须落在非 tool 消息上（I1
> 配对的压缩版 = I15，切分点自动回退）；压缩只在内存生效不落库（I14
> "存档 ≠ 全量回灌"的运行时版）；摘要失败降级不压缩、滑窗兜底（F19
> ——压缩是优化，优化失败不能升级成故障）。设计升级：一个共享摘要器
> `summarize_messages` 收敛三个消费点——react 循环内（单轮工具往返撑爆）、
> main 派发前压 history（跨轮复用压缩结果 + `--resume` 长历史同路径覆盖）、
> 退出归档（M4 改调同一函数，提示词只写一份）。实测：小窗口 + 20 条历史，
> est 3703→1417，模型凭摘要跨轮综合出正确结论。

**L4 优雅降级** —— 无论哪层都必须做：
```python
try:
    response = client.chat.completions.create(...)
except APIError as e:
    return f"[LLM 调用失败：{e}] Agent 停止但对话继续，可换个小任务重试"
```
REPL 存活是底线。

**推荐组合**：L1 + L4 必做（合计 ~20 行），L2 简化版可选，L3 留作 v0.3 练习题。
【状态更新 2026-10-10】v0.7 落地 L1 + L2（fit_context，v0.3 起）+ L4；
v0.8 落地 L3——四级全部闭环，见上方实现注记。
【写书钩子】预算设计的次序是"先让溢出不可能，再让失败体面，最后才追求聪明"。
【续章候选】（2026-10-12，DeepAgents 对照输入）**offload 工具结果到磁盘**——
大体积工具结果落盘、上下文只留句柄，比 L1 截断更激进的"第五级"；
已列入对照研究 2 的差距表，留给 5.2 续章。

### 5.3 记忆系统【已实现 ✅ v0.7】

> **实现注记（2026-10-10，commit 见 ReleaseNotes v0.7）**：M1-M4 全部落地
> ——M2 记忆工具（memory.py 纯 sqlite3 层 + remember/recall 进双注册表，
> 循环零改动）；M1 会话延续（messages 落库 + `--resume`，react 逐条重放 /
> plan 进 Planner 参考上下文；只落 QA 骨架 → tool_call_id 重映射问题从根上
> 消失）；M3 热记忆注入（preference 进 Lead system prompt，2000 字符预算，
> SubAgent 不注入）；M4 退出归档（LLM 摘要存 sessions 表，失败不拦退出）。
> 多角色协调（末节设计）同步落地：author 列由 delegate 挂载 soul 名、
> analyst 只 recall / sre 读写都给。L1 源头截断同步收口（execute_tool
> 出口统一 clamp_result 4000，bash 本地 2000 更严）。实测教训：FTS trigram
> 是字面匹配、多词取交集——查询语义在 schema 描述里直接告知模型；运行中
> compaction 已于 v0.8 落地（见 5.2 L3 实现注记），记忆 forget 留待后续
> （SPEC §2 不做清单）。

**本节回答的问题：怎么让 Agent 跨问题、跨会话地记住事情？**

**问题**：main() 每个问题 `messages = [...]` 从零开始（agent-v0.1.py:38）；
终端关闭即全部遗忘。4.5 的推论指出：记忆问题的本质是 **messages 的持久化
与选择性重放**。

**记忆分层模型**（通用框架，任何 Agent 都适用）：

| 层 | 内容 | 寿命 | 载体 |
|----|------|------|------|
| 工作记忆 | 当前对话的 messages | 单次任务 | 内存 |
| 会话记忆 | 历史对话原文 | 跨会话 | 持久化（落库） |
| 长期记忆 | 提炼过的事实/偏好 | 长期 | 小而精的注入 + 大而全的可检索 |

**外部案例：Hermes Agent（NousResearch）三层架构**（检索于 2026-10-08，
URL 见第 8 章）：

- **L1 热记忆**：MEMORY.md（~2,200 字符，Agent 笔记）+ USER.md（~1,375 字符，
  用户画像），每次会话启动以**冻结快照**注入 system prompt（会话中改文件不影响
  当前 prompt——保住 LLM 前缀缓存）；写入用 memory 工具（add/replace/remove），
  **超容量直接报错**，逼迫 Agent 当轮合并压缩而非悄悄挤掉旧条目
- **L2 冷档案**：SQLite（WAL 模式）state.db，sessions/messages/messages_fts 三表，
  全部历史对话自动落库；`session_search` 工具做 FTS5 全文检索（~20ms，
  零 LLM 成本），discovery/scroll/read/browse 四种检索模式
- **L3 技能层**："Memory stores facts; skills store procedures"——可复用操作
  步骤抽成 skill 文件，不进记忆
- **工程细节**：FTS5 默认 unicode61 分词器对中文无效，Hermes 用 native CJK
  tokenizer + trigram 索引解决——**中文项目用 FTS5 必须处理分词**（trigram
  需 SQLite ≥ 3.34）

**AgentKeel 的演进路线 M1-M4**：

**M1 会话延续**（最小持久化）：
- messages 逐条落 SQLite（schema：`messages(id, session_id, role, content,
  tool_call_id, created_at)`）
- 启动参数 `--resume <session_id>` 重放历史进 messages
- 关键决策点：tool 消息里的旧 tool_call_id 重放时是否需重映射（待实现时验证 API 行为）

**M2 记忆工具**（架构最自洽的一步——**长期记忆就是两个新工具**，完全复用
现有三件套，Claude Code 的 memory 亦是此模式）：

```python
# 注册进 TOOL_SCHEMA / TOOL_FUNCTIONS 即可，agent 循环零改动
def remember(content: str, category: str = "fact") -> str:
    """INSERT INTO memories ...; FTS5 索引自动更新"""

def recall(query: str, top_k: int = 3) -> str:
    """SELECT ... FROM memories_fts WHERE memories_fts MATCH ? ORDER BY rank"""
```

schema 草案：
```sql
CREATE TABLE memories (
  id INTEGER PRIMARY KEY,
  content TEXT NOT NULL,
  category TEXT DEFAULT 'fact',   -- fact / preference / project
  source_session TEXT,
  created_at TEXT DEFAULT (datetime('now'))
);
CREATE VIRTUAL TABLE memories_fts USING fts5(
  content, category, content='memories',
  tokenize='trigram'              -- 中文分词关键；SQLite ≥ 3.34
);
```

交互形态（图书示例对话）：
```
你: 记住，我的服务器是 Ubuntu 24.04
Agent: [remember(content="服务器: Ubuntu 24.04")] → 已记住
（一周后，新会话）
你: 我的服务器什么系统来着？
Agent: [recall(query="服务器 系统")] → 你的服务器是 Ubuntu 24.04（10-08 记录）
```

**M3 热记忆注入**：启动时把 memories 中 category=preference 的条目（或单独的
memory.md）渲染进 system prompt——**顺带补上 v0.1 缺失的 system prompt**（缺陷#4）。
注入内容要设字符预算（对照 Hermes 的 2,200 字符硬限），超限报错逼整理。

**M4 会话归档**：会话结束时一次 LLM 调用把对话压缩成摘要存库（与 5.2 L3
compaction 共享技术）。此后 recall 可同时检索"事实记忆"和"历史会话摘要"。

**推荐实施序**：M2 最先（一个下午的工作量，架构收益最大）→ M1 → M3 → M4。
【写书钩子】记忆系统的设计哲学是**检索代替回放**：存得全（SQLite 任意容量）
+ 取得精（按需 top-k 注入）——全量回放既撑爆预算（5.2）又稀释注意力，
"记住一切"的正确姿势是"能查到一切"。

**多角色记忆协调**（v0.6 SubAgent 落地后的补充设计，2026-10-10 定稿；
v0.7 与 M1-M4 一并实现）：

以上 M1-M4 是单 Agent 视角。v0.6 有了 Lead/SubAgent 后，记忆多了
"谁的记忆"这一维。协调方案一句话：

> **隔离的是上下文，共享的是知识。** v0.6 的上下文隔离（5.4.3）防的是
> 过程污染；长期记忆是组织级知识沉淀，天然该共享——两者不矛盾。

为什么 M2 的"记忆即工具"已把协调问题解决了大半：M2 把记忆做成
remember/recall 两个工具，记忆的接口就**是工具接口**——而工具表本来就
按角色裁剪（ToolScope 白名单），"谁能读、谁能写记忆"不需要新机制，
白名单一行配置。用 1.2 五盒子模型说：长期记忆不在任何角色的 C_t 里，
它在**世界**里（外部数据库）；remember/recall 是 A_t，与 bash/read_file
触达世界同构。上下文隔离管的是 S_t，记忆共享管的是世界状态——两套设计
各管各的层，零冲突。

三层记忆 × 两角色协调矩阵：

| 记忆层 | Lead | SubAgent | 协调原则 |
|--------|------|----------|---------|
| 工作记忆（messages） | 自己的循环上下文 | 独立 messages | 不共享。回传结论是唯一同步点（v0.6 已定，隔离是特性） |
| 会话记忆（M1/M4 落库） | 对话全量落库 | 也落库，打 agent 标签 | **存档 ≠ 回灌**：SubAgent 过程落库为调试/审计/将来蒸馏，永不自动回进 Lead 上下文 |
| 长期记忆（M2/M3） | remember/recall + 启动注入 | 同一张表，recall 按需查 | **共享**：组织知识库，不是角色私有笔记 |

长期记忆该共享的直观理由：sre 专家干活时发现"服务器是 Ubuntu 24.04"，
若只有 Lead 能记，下次 analyst 干活还得 Lead 转告——知识被困在路由器手里。

持久化 schema 增量（M1/M2 各加一列）：

```sql
ALTER TABLE messages ADD COLUMN agent TEXT DEFAULT 'lead';   -- 谁说的记谁
ALTER TABLE memories ADD COLUMN author TEXT DEFAULT 'lead';  -- 谁写的记谁
```

author 列让 recall 结果带来源——"analyst 记的"与"sre 记的"可信度
可以不同（5.4 证据模型在记忆上的延伸）。

记忆维度的 ToolScope：analyst（只读研究员）只给 recall 不给 remember
——能查组织知识，但不能单方面沉淀"事实"；sre 两个都给。

三个不做（防过度设计）：
1. 不给 SubAgent 自动注入记忆（M3 只注入 Lead）——需要时自己 recall，
   工具制天然按需；自动注入是回到"灌上下文"的老路
2. 不做跨角色实时同步——Lead 该让 SubAgent 知道的事写进 delegate 的
   task 参数，定向投喂，v0.6 已有机制够用
3. 不处理并行写冲突——深度 1 串行派生下 SQLite 单写者没问题；WAL 留给
   5.4 演进路径的 Selective Parallelism（Hermes 用 WAL 正是同一伏笔）

待实现时验证：SubAgent 写入质量——专家可能把中间过程当"事实"记下。
缓解：soul prompt 加"只记结论性事实"约束 + author 列可追溯；先不上
更复杂的审核机制。

【写书钩子】这一节是"记忆即工具"架构红利的最佳展品：多角色协调没有
引入任何新机制——白名单裁剪读写权、delegate task 定向投喂、独立
messages 天然隔离工作记忆，全部是已有设计在新维度的自然延伸。
**好架构的标志：新需求到来时，答案早已在其中。**

### 5.4 Subagent 专家架构【已实现 ✅ v0.6；v0.9 多层化】

**本节回答的问题：怎么从"一个 Agent"长成"专家团队"，而不失控？**

> 素材来源：用户提供的设计稿（2026-10-08 会话，AI SRE Team 场景），
> 与 AI FDE Team 讨论同源。本节是 7.5 stub 的毕业设计。

**核心公式**（全节的浓缩）：

```
Agent Team = Shared Runtime + Shared World Model + Shared State + Multiple Agent Souls

Soul_i = Role + MentalModel + Skills + Knowledge + ContextProjector + ToolScope + Policy
```

【落地注记（v0.13）】公式里的 Skills 项当日兑现：SOP 类知识不再塞进
Role 的 system prompt，而是落 `skills/<name>/SKILL.md`（元数据常驻、
正文按需装载）；ToolScope 的对应变化 = 白名单显式加 `load_skill`——
元数据对模型可见的工具，白名单必须放行装载，否则"看得见够不着"
（完整设计见 5.8）。

【写书钩子】不是造五个机器人，而是在一个统一的数字工作环境里，
建立五种专业认知角色。

**5.4.1 团队形态：1 个 Lead + N 个 Domain Expert（SRE 实例）**

```
                SRE Lead Agent（Incident Commander）
       业务可靠性 / SLA/SLO 影响判断 / 任务分解 / 路由 / 综合研判 / HITL
                            │
    ┌──────────────┬────────┴───────┬──────────────────┐
    ▼              ▼                ▼                  ▼
Linux&Cloud     Network&Security   App&K8s          Database
Expert          Expert             Expert           Expert
OS/VM/磁盘/     TCP/IP/DNS/LB/     Pod/Ingress/     SQL/锁/连接池/
systemd/云资源   防火墙/证书         Gateway/日志      执行计划/主从
```

专业边界与现实 SRE 团队一致：复杂 IT 系统天然存在专业边界，
但一次故障又天然跨越这些边界 —— 这正是多专家架构的存在理由。

**5.4.2 反模式警告：千万不要做成 N 套完整 Agent**

若 `Agent_i = LLM_i + Memory_i + Context_i + Tools_i + StateMachine_i` 全套独立，
立刻得到：状态不一致、Context 重复、Token 成本翻倍、结论冲突、权限失控——
【写书钩子】最后为了管理 5 个 Agent，又得开发一个"管理 Agent 的 Agent"。
正确的分割线：**共享身体（Runtime/World Model/State/Tool Fabric/Policy/Audit），
不同大脑（Soul）**。

**5.4.3 Context Projection —— 世界唯一，投影不同**

```
C_t = P(S_t)                    全局：context 是世界状态的投影
C_t^DB      = P_DB(S_t)         DB 专家取：DB topology/连接池/锁/IO/近期变更
C_t^Network = P_Network(S_t)    网络专家取：拓扑/路由/ACL/DNS/TCP 状态
```

【写书钩子】世界还是同一个世界，只是不同专家观察世界的投影不同。
缩小 Context 不仅省 Token，反而提高判断质量（Context_Domain ≪ Context_Global）。

**AgentKeel 里的种子**：executor.py 的 `_build_context()` 就是最简陋的
ContextProjector——它把 plan 状态投影成"总目标+当前任务+已完成摘要"。
SRE 版只是把它换成按领域取数的投影器。

**5.4.4 Lead 的路由：成本控制的关键**

不是每次 Incident 启动全部 4 个专家，而是：

```
Incident → Lead 判断（SLO 影响 → 查 World Model/CMDB → 依赖链推理）
         → Select Experts（Login 504 → Auth 依赖链 → 先派 App/K8s + DB；
            DB 正常而连接池等待严重 → 不必惊动 Network Expert）
```

**5.4.5 证据模型，不是辩论模型**

多 Agent 论文爱写的"互相辩论"在生产 SRE 不推荐：Token ↑↑ 而
InformationGain ≈ 0，甚至相互强化错误结论。正确模型：

```
Hypothesis → Expert → Evidence（专家的职责不是发表观点，是为假设找专业证据）
```

专家输出结构化：`Finding / Evidence / Hypothesis / Confidence / Impact /
RecommendedNextStep / ProposedAction / Risk`，Lead 负责综合
（案例：四域证据汇总 → 最大概率根因 = 昨晚防火墙策略变更）。

**5.4.6 分层状态机（衔接 3.2 的状态机）**

```
全局：OBSERVING → ASSESSING → INVESTIGATING → PLANNING → MITIGATING
      → VERIFYING → RESOLVED
进入 INVESTIGATING 后派生：Investigation Task #k（DB/K8s/Network 各一）
子任务：CREATED → RUNNING → EVIDENCE_FOUND → COMPLETED
Join(Task_1..Task_k) → Lead 重新评估全局状态
```

从软件工程角度这是 **Hierarchical State Machine**，不是五个独立 Agent Loop。

**5.4.7 真实收益与真实成本**

收益四条：① Context 缩小（质量反而可能提升）② 专业知识独立演进
（Oracle 知识和 K8s 知识分别积累）③ **Tool 最小权限**（DB Agent 拿 DB 工具，
网络 Agent 拿网络工具——没人拿到 root+kubectl+DBA 全家桶，衔接 7.2 安全）
④ 并行取证（T_total ≈ max(T_DB, T_Net, T_K8s)，直接降 MTTR）。

成本公式：`Multi-Agent Cost = Orchestration + StateConsistency +
ContextIsolation + ConflictResolution + Permission + Observability + TokenCost`。

**5.4.8 演进路径（不过度设计的次序）**

```
Single Runtime → Multi Role → Multi Expert → Selective Parallelism
（一个Runtime+一个LLM，但先定义 5 个 Soul Profile：Role+ContextProjector
 +Skills+ToolScope；等真出现"需 DB 和 Network 并行调查"的 Incident，
 再让两个 Expert Worker 并发运行）
```

简单故障 Lead 自己处理；专业问题委派一个 Expert；跨域复杂 Incident
才组成临时 War Room——**这最像成熟 SRE 团队的真实工作方式**。

**5.4.9 与 AgentKeel 的概念映射（图书的"从小到大"叙事桥）**

| SRE 设计概念 | AgentKeel 中的对应物 / 种子 |
|--------------|------------------------------|
| Shared Runtime | `run_agent()`（messages+tools 进，答案出）——runtime 本来就是通用的 |
| Agent Soul | 三个硬编码 prompt 常量 = 三个 proto-Soul（资产化后成 Soul 文件，见 7.4） |
| World Model / State Store | plan 清单黑板（3.2）—— 极简 World Model |
| ContextProjector | `_build_context()`（executor.py:36-52）—— 投影 plan 状态 |
| ToolScope | 双注册表裁剪 TOOL_SCHEMA —— 天然支持按专家授工具 |
| Evidence 结构化 | 工具结果字符串（4.3 错误即反馈）—— 结构化证据的雏形 |
| 路由（Select Experts） | 未有——v0.2 是"全员固定分工"，Lead 路由是下一步 |
| 递归深度限制 | 未设计（open question，Soul 能否再派 Soul） |

【写书钩子】统一模型同样解释 FDE Team（PM+领域专家）与 SRE Team
（Lead+领域专家）：`Agent Team = Shared Runtime + World Model + State
+ Multiple Souls`——Multi-Agent 的准确说法不是"多个 Agent"，
而是"一套环境，多种认知角色"。

> **【v0.6 实现注记】**（2026-10-09）本节 Multi Role 已在 AgentKeel 落地：
> `souls/*.md` 配置即角色（description 简历 + tools 白名单 + 正文角色设定）；
> `soul.tools_for_soul` 裁剪双注册表 = ToolScope；`subagent.delegate(soul,
> task)` = Lead 路由（5.4.4），SubAgent 独立 messages 只回传结论 =
> 上下文隔离；`subagent.register()` 运行时注册三张表 = 7.6 Extensions
> 原型位。递归深度 open question 的 v0.6 答案：硬性 = 1（schema 裁剪 +
> execute_tool 硬校验双防线，不变量 I12）——需要"派活的专家（PM）"之日
> 才重开多层决策（5.4.8 演进次序）。上面表格中"路由/递归深度"两行的
> "未有/未设计"状态自 v0.6 起作废。

> **【v0.9 实现注记】**（2026-10-12）"递归深度"open question 重开并收官：
> 硬性 1 改写为深度公式——深度 d 的角色拥有 delegate ⟺ d <
> MAX_SUBAGENT_DEPTH（默认 2，最小钳 1，I12 v0.9 版）。多层化的全部
> 新增物：`souls/pm.md` 协调者（白名单含 delegate + 记忆读写，示范
> "中层也是被投影的"）；派生链标签 `subagent:pm>analyst` 落进存档与
> 记忆 author 列（溯源到完整路径）；花名册条件从"是 Lead"改为"有
> delegate"（PM 也要选人）；防失控只靠深度上限兜底一切环——pm 派 pm
> 也会在深度上限处停，不做环检测（有界状态机不需要额外机制）。
> MAX=1 精确退回 v0.6 行为（回归测试钉死）。

### 5.5 范式路由：入口处判断走 ReAct 还是 Plan-and-Execute【已实现 ✅ v0.4】

**本节回答的问题：两范式各有代价（1.3 实测：简单任务 Plan 多付一倍税，
复杂任务 ReAct 绕路），能否在入口自动选对？**

**问题**：v0.1 与 v0.2 是两个独立入口，用户必须自己选对。生产形态应是
单一入口 + 路由器（router）：先判断任务形态，再派发给对应范式执行。

**统一入口流程**：

```
用户输入 → Router 判断 → mode = "react" → run_agent 循环（v0.1 内核）
                       → mode = "plan"  → create_plan + run_plan（v0.2 内核）
        → 统一格式返回最终回答
```

**判断信号**（哪些任务特征指向哪种范式）：

| 信号 | → ReAct | → Plan |
|------|---------|--------|
| 目标结构 | 一问一答 / 单点查询（"现在几点"） | 多步骤且步骤间有依赖（调研→分析→成文） |
| 工具需求 | 0-1 次工具调用即可达成 | 需要多种工具多次组合 |
| 交付物 | 答案本身 | 中间产物 + 最终成品（清单 / 报告 / 方案） |
| 失败代价 | 答错重来成本低 | 中途偏离浪费大量已付调用 |

**两级实现**（先便宜后聪明）：

M0 启发式路由（零成本，规则先行）：

```python
def route_heuristic(user_input: str) -> Decision:
    # 输入长 / 含序列连接词（"然后""再""最后"）/ 含交付物名词
    # （报告、清单、方案）→ plan；否则 react
```

M1 LLM 判别路由（一次轻量调用，temperature=0）：

```python
@dataclass
class Decision:
    mode: str      # "react" | "plan"
    reason: str    # 判断依据（进日志，是路由准确率评测的标注素材）

def route(client, model, user_input: str) -> Decision:
    # ROUTER_SYSTEM 要求只输出 {"mode": "...", "reason": "..."} 严格 JSON；
    # 解析失败按 planner.py _parse_plan 的三级降级风格处理：
    # 剥代码围栏 → 正则提取 mode 字段 → 兜底 Decision(mode="react")

# 入口派发：
decision = route(client, model, user_input)
if decision.mode == "plan":
    plan = create_plan(client, model, user_input)
    answer = run_plan(client, model, plan)
else:
    answer = run_agent(client, model, user_input)   # v0.1 内核
```

**设计要点**：
- 兜底默认 ReAct：日常输入以短任务为主，先验命中率最高；且其判错代价
  （多绕几步）相对可控，Plan 判错则是每题都交固定规划税
- reason 字段不是装饰：持久化到日志，是后续做路由准确率评测的标注基础
- 路由粒度先按消息级（每条输入判一次）；会话级锁定模式待实测再定
  （v0.16 手动挡兑现了后半句的"手动版"，见下）

**深层连接**：Router 是 5.4 Subagent 编排的最简形——只做"派给谁"一个决策，
Soul 退化为两个（ReAct 灵魂 / Plan 灵魂），共享同一 runtime。范式选择
本身就是一种编排决策。route() 挂在输入入口，也正好是 7.6 Extensions
input 事件钩子的第一个真实用户。

**v0.16 增补：手动挡——自动化的出路不是更聪明，是可越过**

自动判别上线 12 个版本后补的不是更准的判别器，而是 `/route` 手动挡：
auto / react / plan 三档，`_override > ROUTE_MODE 环境变量 > auto` 三级
优先级，`route()` 开头查一次生效模式、非 auto 提前 return。三个设计点：

1. **强制直达是零开销的**——判别省了，M1 的 LLM 往返也省了；手动挡的
   全部实现是 router.py 里约 40 行 + main 零改动（决策在事实源内部
   短路，派发方根本不知道有手动挡存在）
2. **"会话级锁定"与"消息级判别"不是对立选项**——待解决问题里的
   "会话级锁定模式待实测再定"，答案是先给手动版（用户锁定），自动版
   （Router 按会话特征锁定）仍待实测：手动锁定的存在本身会产生评测
   数据（哪些任务用户觉得 Router 判错了），是自动版的免费标注集
3. **兜底语义跟着档位走**——I6"解析失败兜底 react"精确化为只属于
   auto 档：手动挡里用户就是兜底，轮不到 Router 说话

**v0.17 增补：任务类型学——分野不是步骤多少，是反馈是否改写计划**

用户之问"编程是否更适合 react"暴露了路由的系统性偏差：编程指令天然
爱用序列词（"先读配置，再改逻辑，然后跑测试"），被三个序列词直判
plan——而反馈密集恰是 plan 的最差场景。类型学两栏：

| 任务类型 | 范式 | 判定性特征 |
|---------|------|-----------|
| 一问一答、单点查询 | react | 无多步依赖 |
| 代码修改类（写/改/修/调试/重构） | react | 反馈密集，测试/编译输出改写下一步 |
| 诊断排查类（看报错/析日志） | react | 路径未知，计划无从预冻结 |
| 环境试错类（装依赖/配环境） | react | 每步结果决定下一步 |
| 创作生成类 | react | 纯生成，无多步依赖 |
| 含序列词的执行类指令 | react | 序列词陷阱：有先后 ≠ 计划可冻结 |
| 调研汇总类 | plan | 子任务独立，分解 = 并行分工 |
| 批量同类改动 | plan | 路径已知，执行互不依赖 |
| 多阶段流水线 | plan | 步骤固定可预先声明 |
| 明确成品交付（报告/对比表） | plan | 交付物名词是硬信号 |

泛化判据三问：①执行中会出现硬反馈改写计划吗→react ②子任务能拆成
互不依赖的独立块吗→plan ③明确要成品交付物吗→倾向 plan；拿不准一律
react（I6 代价不对称）。落地三处：M0 加执行动词表否决 plan 短路
（M1 的类型学只在 M0 拿不准时被问到，不改 M0 等于白改）；M1 提示词
提为模块常量 _ROUTER_SYSTEM、按三问判据重写 + 四条 few-shot（含序列词
陷阱样本）；planner.py 刻意不动——类型学是选择器的知识，不是被选者
的知识。

**待解决问题**：
1. 混合任务（先查资料再写文件）：单次路由不够，plan 执行中能否降级 / 重路由
2. 执行中重路由的触发条件（如 Executor 连续失败 N 次 → 回 Router 重判）
3. 路由准确率评测（标注集从 reason 日志来，衔接 7.7 eval 占位）

### 5.6 Provider 层：多厂商适配与上下文窗口守卫【已实现 v0.3】

（2026-10-08 由 7.1 毕业实现：provider.py 约 200 行，三个入口全部收口。
这一节是"从路标到落地"的完整记录，含 4 条实测事实。）

**三个设计决策**（brainstorm 确认）：
1. **openai SDK 当协议层，不当"OpenAI 的 SDK"**——凡 OpenAI 兼容端点
   （智谱/DeepSeek/Moonshot/Ollama/vLLM）共用一个 SDK，差异全部收敛到
   base_url + model + api_key 三个配置键。不写各厂商 SDK 适配器
2. **守卫 + 滑动窗口**，不做精确 token 计数——估算（CJK 1 字≈1 token，
   其余 4 字符≈1 token）+ 超预算裁剪 + 单条超窗 fail-fast
3. **新旧配置键兼容**——`LLM_*` 新键优先，`ZHIPUAI_*`/`ZAI_BASE_URL`
   旧键兜底，.env 零改动即可升级

**provider.py 结构**：
- `ProviderConfig` dataclass：provider / api_key / base_url / model /
  context_window 五字段，全项目唯一的配置视图
- `create_client(cfg)`：**唯一的 SDK 触点**——换 SDK/换协议只改这一处
- `load_provider_config()`：键优先级解析 + `_infer_provider(base_url)`
  （bigmodel→zhipu、deepseek、moonshot、localhost→local）
- `fit_context(cfg, messages)`：超窗守卫（详见下）

**上下文窗口三级解析**（谁声明窗口大小）：
```
.env 的 LLM_CONTEXT_WINDOW  >  MODEL_REGISTRY[模型名]  >  保守兜底 8192
     （人最清楚）                  （代码内置官方数字）        （宁可小不可大）
```
注册表诚实原则：只登记**查证过来源**的数字（GLM-4.7/4.6/5.x=200K，
GLM-5.3=1M，GLM-4.5-Air/Flash=128K，GLM-4-Long=1M），拿不准的一律
8192 兜底——"宁可窗口估小触发裁剪，不可估大导致服务端 400"。
（教训：GLM-5.3 曾被按"5.x 一律 200K"误登记，用户实测指出其为 1M——
系列号外推不算查证，每个型号单独确认。）

**fit_context 滑动窗口**（预算 = window - min(4096, window//4)，
除法兜底避免小窗口下预算变负）：
1. 估算总量 ≤ 预算 → 原样返回（快路径）
2. 超预算 → 保留 system 前缀 + 从最新往回保留能放下的消息；
   因为保留段是连续尾部，孤儿 tool 消息只可能出现在保留段开头——
   `while kept[0].role == "tool": kept.pop(0)` 一行即保证
   tool_call_id 配对完整（assistant 的 tool_calls 与 tool 结果同生共死）
3. 裁剪后插入占位 user 消息告知模型"较早 N 条已裁剪"
4. 单条消息本身超预算 → `ContextWindowExceededError` fail-fast
   （5.2 预算分级里的 L4 兜底位）

**四条实测事实**（写书的硬素材）：
1. **openai SDK × 智谱端点零适配**：2.26.0 实测 tool_calls 返回结构逐字段
   一致（tc.function.name / arguments JSON 字符串 / finish_reason='tool_calls'），
   "OpenAI 兼容"不是营销词，是事实标准
2. **Coding 端点的模型路由**：GLM 编程套餐端点把非 GLM-5.3 系列请求统一
   路由到 GLM-5.3-Flash（200K）——配置的模型名只是"请求名"，≠服务模型。
   结论写进了 .env.example：拿不准窗口就显式配 LLM_CONTEXT_WINDOW
3. **计费边界藏在端点里（5.1 案例的可复现版）**：同一把 key，
   `LLM_BASE_URL` 指向通用端点 → 429 / 1113「余额不足或无可用资源包」，
   指向 coding 端点 → 正常。provider 化之后，5.1 的排错故事从"一次事故"
   变成"一条可以随时演示的配置对照实验"
4. **守卫是客户端估算**：`LLM_CONTEXT_WINDOW=250` 时客户端按 250 裁剪，
   请求照样成功——因为服务端真实窗口仍是 200K。窗口值是"客户端对预算的
   信念"，不是服务端事实；信念错了只会导致多余裁剪，不会导致超窗

**概念归位**：provider 层实现的是 1.2 模型里的 **B（Budget）约束**——
`C_t = P(S_t, G, B, R)` 中的 B 不再是抽象概念，而是
`cfg.context_window` 这个可配置、可解析、可在启动横幅打印出来的具体数字。
fit_context 则是 5.2 预算分级的最简 L2 实现（超了就砍）+ L4 兜底（砍不动就报）。

**待解决问题**：
1. token 估算误差：CJK 1:1 / 英文 4:1 是经验近似，生产应换 tokenizer
   或用服务端返回的 usage 字段回填校准
2. 滑动窗口是"无记忆的遗忘"——裁掉的历史直接消失，应衔接 5.3 记忆系统
   （裁剪前先落 Memory，需要时检索回来）
3. `_infer_provider` 是 if/elif 而非注册表；stream / 多模态 / 每厂商
   特有参数（如智谱 thinking）未建模
4. temperature 等调用参数的跨厂商语义差异（同名参数不同分布）未处理

**v0.14 增补：命名档案制——从"一个配置"到"一组可切换的档"**
【已实现 ✅ v0.14】

（2026-10-14：用户有 GLM 与 MiniMax 两个 token 计划，要求像 Claude Code
一样 /model 切换。这是 provider 层的第二次跃迁：v0.3 解决"换厂商不改
代码"，v0.14 解决"同时挂多组端点、运行时挑一个用"。）

**范围决策先于机制**：用户原话包含"复杂任务用强模型、简单任务用便宜
模型"——但讨论后定为**先手动切换**。理由：自动分诊的前提是"档"这个
概念先存在且被验证好用；先立 /model 手动切换，v0.15 的分诊只是把"人
判断"换成"规则判断"，机制面零重写。**先手动后自动不是缩水，是把
分诊的学习成本从实现期挪到使用期**。

**配置形状**（一条新键 + 一族键）：
```
LLM_PROFILES=glm,mini              # 档案名清单（不设 = 单档案 default）
LLM_DEFAULT_PROFILE=glm            # 启动默认档
LLM_GLM_API_KEY=...  LLM_GLM_MODEL=...  LLM_GLM_BASE_URL=...
LLM_MINI_API_KEY=... LLM_MINI_MODEL=... LLM_MINI_BASE_URL=...
```
每档案键 = `LLM_<名大写>_` 前缀 + v0.3 的既有四键——**档案制没有发明
新概念，只是给既有概念加了命名空间**。向后兼容不变量：不设
LLM_PROFILES = 单档案 "default"，v0.13 的 .env 一行不用改。

**四个设计决定**：
1. **状态面最小化**：档案表 `_PROFILES` 启动建好即只读（client 预建，
   切换零构造），`_CURRENT` 是唯一运行时可变状态——**切一个模型 =
   改一个字符串**。切换语义因此极简：主循环每轮 `active()` 现取，
   切换在轮边界生效，正在跑的轮次不受影响；不需要任何同步机制
   （单线程 REPL 下，顺序即一致性）。会话级不落盘（/approve 同款）
2. **家务与思考分离**：压缩摘要/归档固定走启动默认档（compaction
   启动时 set_housekeeping 绑定一次），/model 只换"思考档"。为什么：
   摘要器若跟着切换，压缩产物的长度与开销随思考档漂移——流水账调用
   不该占用思考档的额度，也不该被思考档的成本特征污染。**绑定的边界
   是考点**：只影响 summarize_messages 内部的 LLM 调用，maybe_compact
   的触发口径仍按会话档窗口算——口径跟着绑走，会把压缩线画到别的
   模型窗口上（hk 档窗口小 → 提前误触发）
3. **delegate 跟随的落点**：Lead 换档后，它派出去的专家用哪颗脑子？
   答案：跟随。但跟随点不能放命令处理器里（commands 层禁 import
   subagent——L2 分层纪律），于是放在 main 的 REPL 轮边界做
   change-detection：**分层纪律裁决了实现位置，而不是实现位置迁就
   便利性**
4. **诚实失败**：非法档案名（REPL 与 CLI 同语义）列出可用清单后退出/
   回提示符，绝不静默回退默认档——静默会制造"用对了模型"的假象，
   用户以为在用 MiniMax 省钱，实际还在烧 GLM 额度

**坏档案的容错分级**（I16 的应用）：坏一个档案（缺键/非法名）警告
跳过，其余照用；全部不可用才 RuntimeError 指路 .env.example。对比
单档案路径的"云端缺 key 直接报错"——**单档案失败 = 没得用，多档案
失败 = 少一个选项，容错级别跟着选项余量走**。

**顺带修正（F37）**：写档案键解析时发现单档案路径的
`LLM_CONTEXT_WINDOW` 非法值会 int() 裸崩（v0.3 起潜伏 11 版）——
收敛到 `_window_for` 共用后顺带治好（告警回退注册表/兜底）。**新代码
复用旧逻辑的每一次"抽公共函数"，都是给旧路径的一次免费体检**。

**实测事实**（MiniMax 接入核对，2026-10-14 查证官方文档
platform.minimax.cn）：
1. OpenAI 兼容端点：国内 `https://api.minimax.cn/v1` / 海外
   `https://api.minimax.io/v1`——openai SDK 零适配即通，再次验证
   v0.3 的"协议层"判断。**坑案（F38）**：.env.example 模板初版把
   国内域名写成 `api.minimaxi.com`（第三方教程与旧资料的说法），
   用户照模板配置后一切就报错；实机诊断发现 .env 里最终落的是
   **嵌合域 `api.minimaxi.cn`**（旧域名的 minimaxi × 新域名的 .cn，
   DNS 能解析但那台服务器不提供 TLS → openai SDK 报
   APIConnectionError）。**分层判据**：curl 打 API 得 401 = 域名层
   已通、只差凭证（401 是朋友）；TLS/连接失败 = 域名或网络层错，
   还轮不到 key 背锅——官方文档是唯一可信源，第三方教程会过期，
   凭印象更会错，抄域名时逐字符核对
2. **凭证的门（F38 实测收官，最终根因在此）**：key 有多重身份要
   对——① **Key 类型**：「接口密钥」页的按量付费 Key 与「订阅管理」
   页的订阅 Key 是两套页面两个额度池，相互独立不能混用；拿错 key
   的报错指纹——按量模型（M2.7/M3）→ `402 insufficient_balance
   (1008)`（去扣 0 余额的钱包），订阅专属模型（M3.1-Flash-Preview）
   → `400 unknown model(2013)`（对按量 key 直接不可见）；② **模型
   资格清单**：订阅套餐文本模型仅 `MiniMax-M3.1-Flash-Preview`
   （M Plan 与老 Token Plan 的文本模型都是它），M2.x 系全是按量
   计费模型——key 换对后 M2.7 也用不了；③ **key 区域锁**：哪个
   平台发的 key 配哪个域名，跨区认证必败。与 GLM Coding 端点坑
   同构：**订阅制凭证 = 域名 + Key 类型 + 模型白名单，报"余额不
   足"先怀疑"资格不足"**；每修好一层下一层的错才浮出来——三层的
   报错（TLS 握手失败 / 402 / 400）各自都准确，错的只是人以为的层
3. MiniMax-M2.x 全系上下文窗口 204,800（M3 / M3.1-Flash-Preview 为
   1M）——初版模板写的 196608 同样是查证前的印象值，与域名一处同
   修。查证后 M2.x 全系已登记进 MODEL_REGISTRY（注册表诚实原则：
   查证过的才登记，查证了就该登记）
4. **模型选型的用户实证**：openrouter.ai 对比 GLM-5.3-flash 与
   MiniMax-M2.7，前者更快也更聪明——所以第二档的价值不是"便宜换
   聪明"，而是**第二个额度池**（quota 池 2）。多模型配置的真实用途
   常常不是能力分层，而是**配额分摊**
5. MiniMax 另有 Anthropic 兼容端点（/anthropic）——本项目用不上
   （provider 是 OpenAI 协议），但"一家厂商多协议端点"是趋势实证。
   另：M2.x 在 content 里以 `<think>` 标签输出思考内容，多轮工具调
   用必须原样回传（本项目消息历史回填 SDK 对象，天然合规）；
   M3.1-Flash-Preview 强制 thinking 且 `reasoning_effort` 默认 max
   （AgentKeel 不发采样参数即吃最深档，订阅额度烧得快——每档案
   额外参数是 v0.15 候选）

**写书启示**：
- Claude Code 的 /model 是"多档"心智模型的用户教育者——抄交互形态
  （/model 名字、无参列表 * 标当前、切换即席生效）比发明新交互便宜
- "手动 → 自动"的演进路径本身是素材：v0.14 的档案表就是 v0.15 分诊
  的路由目标表，**先建可寻址的档，才有可路由的活**

### 5.7 成本工程：cache 快照、观测投影、平台事实注入【已实现 ✅ v0.10】

（2026-10-12 当日定稿当日实现。这一节回答三个"不功能、但致命"的问题：
钱花在哪、Agent 跑起来像什么、为什么专家看起来很蠢。）

**① prompt cache 前缀稳定性（SPEC I20）**

前缀缓存（provider 侧自动）：请求的 messages 前缀与近期请求逐字相同
→ 命中缓存按缓存价计费（远低于全价）。system prompt 是最长、最稳定
的候选前缀——**前缀缓存是"不要动前缀"的纪律**。

本项目两大隐形杀手（都不报错，只是默默全价计费）：
1. **分钟级时间戳**：环境块里"当前时间"每次 build 都变 → 每条请求
   的 system prompt 都不同 → 缓存永远不命中
2. **热记忆现查**：每次 build_system_prompt 都打一次 SQLite 查记忆
   → 注入内容随库漂移 → 同样杀前缀

修复 = **快照语义**：环境块与热记忆会话内只采一次（模块级
`_env_snapshot`/`_memory_snapshot`，首次 build 时冻结），SubAgent
（include_memory=False）既不读也不写快照——否则 SubAgent 先启动会把
空前缀冻结成整个会话的前缀（快照的写时机本身就是个坑）。`[llm]` 行
打印 `cache=<cached_tokens>`（usage.prompt_tokens_details）做命中率
对账；端点没给就不打印，不编造。

对账闭环（v0.4 文档承诺"启动时注入，会话内不刷新"，直到 v0.10 才在
代码层面成立——**文档承诺与代码事实的漂移，靠观测行才能发现**）。

诚实边界：L2 滑窗 / L3 压缩必然重置缓存（前缀变了）——压缩的成本
不是缺陷；不做显式 Context Caching API，端点自动前缀缓存已够用。

**输出成本的上限要用协议字段钉死**（F21 实录）：提示词里写"摘要
200 字以内"是软约束——推理模型（glm-5.3-flash）的**思考 token 计入
completion**，实测一次退出归档 completion=3094、耗时 57s，用户感知
就是"/q 又慢又贵"。生成成本的方差从不来自你希望它写多少，来自模型
决定写多少（含看不见的思考）。修复 = `max_tokens` 协议标准字段封顶
（给摘要目标数倍余量，思考 token 也要花钱），截断/空摘要走降级
（摘要是优化不是故障）。软约束管行为，硬上限管成本——两个都要有。

F21 治了"贵"，v0.12 治了"慢"——同一病灶的另一半：**预计算改惰性
计算**。退出归档的摘要在 /q 路径上是同步 LLM 调用，max_tokens 封顶
后仍要 20-60s，而用户此刻只想走人。判据是一句话："**这笔计算的收益
在将来兑现，将来还有没有兑现的时机？**"——摘要的收益只在将来 recall
命中时出现，而 REPL 退出后有 --resume 可补（/archive 显式归档），
惰性成立；单发模式退出后没有第二次时机，所以单发的 --archive 仍是
显式开关而非默认。**惰性化不是"不做"，是把做的时间点从"现在必须"
挪到"将来需要时"——前提是将来真的有"时"**。

**② /status：观测是投影，不是第二份状态**

装载状态报表全部**现算**：已加载扩展名（`loaded_names()`）、钩子归属
（`_hooks` 本就存 (扩展名, 回调) 元组——零新增状态）、工具来源表
`_TOOL_ORIGIN`（core / builtin / 扩展名，register_tool 落笔，幂等
重注册不覆盖）、souls 花名册 + 深度上限。若为报表另存一份缓存表，
它必然漂移、必然在最重要的时候说谎（I14"报表不造状态"的观测版）。

v0.15.1 的 /banner 把这条原则推到"重看"场景：启动面板收拢为共享渲染器
`startup_panel`，启动与 /banner 共用同一投影——随时重看天然反映**现在**
的开关状态（/quiet 换档后立刻变），而不是启动那一刻的快照。投影做成
纯函数，多一个消费点是零成本的事。

v0.15.2 的启动 LOGO 补上另一半：大字是**仪式**（启动这一刻打一次），
面板是**投影**（随查随在）。/banner 重看不带 LOGO——查状态不是重演
仪式，"屏幕上什么是恒定的、什么是活的"想清楚了，两类渲染就互不污染。
顺带的工程点：LOGO 选了可 GBK（cp936）编码的制表符（GBK 终端原样可
显；复审更正：其中只有 ─ 在 strict GB2312 09 区，其余在 GBK A8 扩展
区——"可编码"与"在某区"是两个命题，声明必须与事实同宽），"编码安全"
不写运行时降级分支、用回归测试钉住——声明靠测试守着，不靠自觉。

**③ 节奏观测：诚实的进度条**

每层独立计时（Lead 与每个嵌套 SubAgent 各自 monotonic 起点毫秒无关）；
iter 行 `n/max + 进度条 + 已耗时`、工具行 ⏱ 前缀、完成行与每轮
`[done]` 总耗时。两个"不"：
- **不做 ETA**：LLM 每轮耗时方差太大，预测即编造——进度条分母只用
  可预测的 max_iterations
- **不做热键**：input() 阻塞读做不了按键事件（重写 msvcrt 不值得），
  用 /approve 命令替代——做不到的事明说，不装做到了

**④ 平台事实注入：专家不蠢，是瞎**

实录：sre（时名 devops）/analyst 专家在 Windows 上直接跑 sed 连败两次才想起
wsl；对着不存在的 K8s 集群反复巡检。专家不缺领域知识，缺"先确认
环境再动手"的公共本能。v0.10 两刀：
1. **环境块自述 OS/shell**——`platform.system()` 进程内一行代码
   就能拿到的事实，注入优于让模型用失败去试出来。Windows 下
   明说"bash 工具实走 cmd.exe，POSIX 命令需 wsl bash -c 或 PowerShell"
2. **公共工作纪律由 runtime 追加到所有角色**（先验证目标可达；同类
   失败两次必须换方法；写命令前看平台说明）——关键坑：Soul 的
   system **整体替换** base prompt，纪律写进 AGENT_BASE_PROMPT 到
   专家就丢；放 runtime 追加层才全角色可达。delegate 的 task 描述
   同时要求写明环境约束（专家只看得到 task 字符串，上下文不写进去
   就是没带过去）

---

### 5.8 Skills 能力：开放标准兼容的知识胶囊【已实现 ✅ v0.13】

**本节回答的问题：`souls/` 是启动即定型的"你是谁"，可变的"这类事
怎么做"（SOP）放哪？生态里已发布的 Skills 怎么一条命令接入？**

> 素材来源：2026-10-13 三家实现调研 + Anthropic 开放标准
> （agentskills.io，2025-10-16 推出、2025-12-18 开放规范）。
> 7.3 stub #4（"Skill 的文件格式与触发机制"）的毕业设计。

**5.8.1 三家对照（设计输入）**

| 实现 | 装载机制 | 安装/分发 | 可借鉴点 |
|------|----------|-----------|----------|
| Claude Code | **专用 Skill 工具** + 元数据列表 1% 上下文预算（溢出 LRU 逐出）+ Skill(name) 权限规则 | 官方 plugin 市场 / 文件夹拷贝 | 渐进式披露三级；预算管理；`/skill-doctor` 命中观测 |
| DeepAgents | SkillsMiddleware 钩子（before_agent/wrap_model_call）+ **裸 read_file** 载正文 | pip 包内置 | 钩子注入位的干净 |
| Pi | 宿主扩展代码接入 | 扩展机制 | "Extension 是动词，Skill 是菜谱"的分工观 |

> 【写书钩子·核实纪律的又一例】2025-10 的工程博客说 Claude Code 用
> "Bash 裸读正文"，现行官方文档已推翻（专用 Skill 工具）——引用第
> 三方机制不核实真的会翻车（与 5.6 的 API 核实教训同源）。

**5.8.2 核心设计（与 SPEC §18 定稿一一对应）**

- **范围与格式**：只做 Skills（MCP 留 v0.14）；格式完全跟开放标准，
  不发明私有格式——设计目标是"直接装社区发布的 skill"
- **B 路线（专用 load_skill 工具）**：DeepAgents 的裸 read_file 看似
  更少代码，但 skills/ 在工作区外——裸读要么开沙箱洞，要么让模型
  拼绝对路径；专用工具自定位、注册进三张表（extensions 钩子天然
  覆盖）、调用天然可观测。教学金句：**"读知识不用确认，但装载知识
  值得留痕"**
- **installer = 搬运工 + 扫描器**：生态流通的标准货币是"一个含
  SKILL.md 的文件夹"——市场（官方 plugin 市场 / skills.sh）只是发现
  与分发渠道，接住文件夹即兼容全部渠道。本地目录 / zip / git URL
  三通道自动识别，递归扫 SKILL.md 摊平安装，staging 先行无半成品
- **宽容度按亲疏分级**：Soul（自己人）fail-fast；Skill（外人）宽容收
  ——只认标准 6 字段、未知静默忽略、name 缺省 = 目录名、坏文件跳过
  + 警告一次。社区产物的格式参差是常态不是异常
- **I20 与"立刻能用"的和解**：独立 `_skills_snapshot` + 管理动作显式
  `refresh_skills_snapshot()`——装完下一轮生效，但无人干预的磁盘
  变化不自动换前缀（prompt cache 友好）。前缀稳定的例外只能由
  管理动作触发
- **可信只读路径**：skills/ 对 read 级（read_file/list_dir）放行、
  write 照拒、捆绑脚本照走 bash 确认门（I25/I27）——**安装放行
  知识，不放行执行**；信任模型 = 安装即信任声明，审计提醒落在
  安装报告里

**5.8.3 实现纪要（2026-10-13，146 单测全绿）**

skills.py（知识胶囊层：解析/扫描/装载/注入块/installer，~290 行）；
tools.py（`_ensure_in_workspace` 加 allow_skills + 工具 9 上架）；
runtime.py（`_skills_snapshot` + refresh）；main.py（--install-skill /
/skill install / /skills 报表）；souls/*.md（白名单 + load_skill）；
skills/release-notes（纯指导型示例）与 skills/loc-report（带捆绑脚本
示例——确定性统计活交给代码执行，不烧 token）。测试侧顺手清了
5 处"先注册后快照"的全局表泄漏（见 ReleaseNotes v0.13 学习要点）。

**5.8.4 审计轮纪要（2026-10-13 同日，166 单测全绿）**

用户建议全面 Review，方法 = 对抗式自查 + 两个独立复审代理 + 关键
疑点实验验证。最重要的发现是 **F24：绝对路径内嵌 `..` 的沙箱逃逸**
（v0.5 起潜伏）——`Path` 构造不折叠 `..`、`relative_to` 是纯词法
前缀匹配、`_resolve_path` 只对相对路径 resolve，三者叠加使
`ws\sub\..\..\secret` 这种路径词法上在区内、OS 层 open 时逃到区外；
修复 = 无条件 `.resolve()` + 沙箱校验前移到存在性检查之前。这条给
写书的启示：**沙箱是一个"系统"，词法检查、路径解析、报错顺序三个
环节只要有一个环节的语义和直觉不符（Python 的 `..` 不在构造时折叠
就是典型），边界就有缝**。

其次的通用教训：**注释里的安全声明要用实验复核**——zipfile 自带
路径净化的声明经实验证实为真，而".git 不会进技能目录""旧内容就绪
后才删"两句被实验证伪（遂有 F26 的两步落位：.part 在 staging 就绪
→ 旧内容挪 staging → 归位，归位失败搬回）。另有"可用清单 = 可装载
清单"一致性原则（清单里列的必须装得上，装得上的必须列得出）与
installer 目录通道丢源目录名（无 frontmatter 的技能全装成 "src"）
这类只有对抗测试才掀得出的边角。

**诚实边界**：手写单行 frontmatter 解析（不撑多行数组/嵌套）；
元数据无 1% 预算/LRU（技能多的部署照 Claude Code 方案裁剪，注释
留档）；无卸载命令（删文件夹即卸载，文件系统即安装态）。

**5.8.5 live 冒烟 A/B 对照：同一天里 harness 的胜负（2026-10-13，177 单测全绿）**

Skills 装好后的第一个真实任务（"查我书架 Agent 书单"）给了本书最
完整的一个案例——**同一个模型、同一个任务、同一个技能包，只改
harness，从十轮饿死到顺利完成**，而且失败与成功发生在同一天。

v0.13 首跑失败（2m04s，被 10 轮上限杀死，颗粒无收）。逐轮账目定位
出三个 harness 根因，全是"模型被饿死"而非"模型不会"：

1. 导航 + 读技能说明书吃掉 5 轮——前面的观察没有教它省路；
2. shelf.md 150 行被 read_file 默认 100 行窗口拆成两轮——纯浪费；
3. Windows cmd 吞掉多行 `python -c`：exit 0 + 零输出 + 无线索——
   观察面上是一片"成功"的空白，模型无从自救。

v0.13.1 五修复（SPEC F27-F31，统一主题**"让模型看见该看见的"**）：
预算 cap 10→20 + 剩 3 轮一次性收尾提示（F27）；read 默认窗口
100→400（F28）；bash 空 stdout 追加 Windows 恢复路径提示（F29）；
写前冲突检测 `_READ_SNAPSHOT` 记 (mtime_ns, size)（F30，Claude Code
源码同款机制）；连续拒绝软熔断（F31；硬熔断刻意不做——HITL 基线
不被 harness 抢权，**"不做"也是设计**）。

同日复测：**3m01s 顺利完成，57 本书单交付**，与事先从 API 原始响应
直接提取的答案一致（交叉验证通过）。

残余观察反而成了彩蛋：模型只展示前 15 本并自述"单次输出有截断"，
主动问用户要不要继续——这是 v0.7 的 clamp_result 4000 字符工具出口
预算在截断，而模型的反应是教科书级的**优雅降级**：如实标注、交付
已获取的部分、询问下一步，而不是幻觉补全剩下 42 本。

写书启示三条：

1. **Harness 细节决定成败**——"同一模型在不同 Harness 下的表现
   差异，远大于不同模型在同一 Harness 下的表现差异"，这条跨项目
   调研的共识在自己的项目里拿到了同日 A/B 实证；
2. **观察反馈要教恢复路径**——五个修复没有一个是"更长的提示词"，
   全是让模型在下一次观察里看见它需要的线索：还剩几轮、文件有多
   长、命令为什么沉默、文件是否被人动过、连续被拒几次；
3. **模型的适应行为值得记录**——它没有抱怨 4000 字符限制，而是
   围绕限制重组了输出策略；"截断诚实标记 + 模型适应"与收尾提示
   同属一条设计链。

### 5.9 Token 经济学：消耗机理与成本分诊【实战问答 2026-10-14】

> 起因是两个真实体感：v0.13.3+v0.13.4 复审轮后问"怎么 token 消耗
> 这么快？是因为全面 Review 导致 Cache 命中率低吗？"；再前一天
> weread skills 调试"巨快——以前 5 小时正常编码约 50% 额度都用不完"。
> 这不是玄学，是一笔可以算的账；算清楚它本身就是 Harness 设计的一部分。

#### 5.9.1 成本公式：两个乘数与缓存的三件事

**总消耗 ≈ 上下文体积 × API 调用次数 × 缓存折扣 + 每轮新增 token。**

缓存的三件事实（与直觉相反处）：

1. **新增工具结果永远全价**——缓存只折扣旧前缀；agent 循环每一步
   拉回来的 diff、文件通读、报错堆栈都是当轮全价新 token。顺序追加型
   读取的缓存命中率其实不差，贵在**基数**；
2. **前缀乘数**——每追加一次调用，整个前缀重新过一遍（命中部分约
   一折，但"上下文长度 × 调用次数 × 0.1"仍是乘数效应，越长越明显）；
3. **两个重置点**——上下文压缩即旧缓存全废、后续全价重读；轮间
   停顿超过缓存 TTL（通常 5 分钟，等人跑完测试的间隙就够）前缀同样
   重新全价。"命中率低"多半是这两个重置点的误称。

#### 5.9.2 高消耗工作类型学（按乘数归类）

**体积型（单次调用变贵）**：
- 大输出工具结果：全量 diff、整文件通读、长日志——且**失败输出
  永久留痕**：每次失败的大输出从此都是上下文的一部分，之后每轮
  都为它付过路费；
- 图片：一张截图 ≈ 1-2k token，不可"扫一眼"；
- MCP 工具 schema 固定税：每个挂载 server 的全部工具定义常驻
  system prompt，每轮都背（chrome-devtools 一个 server 30+ 工具）；
- **会话曲线**：几小时的工作堆一个会话，后半段每轮携带全部历史——
  "以前 50%"与"这次巨快"的差别不是工作变了，是上下文曲线陡了；
- 中文注释密集仓库的放大器：同等内容 token 密度约为英文 1.5-2 倍，
  而 Review 不能跳注释（见 5.9.3）——注释越厚审计越贵。

**次数型（轮次变多）**：
- **重试循环**：调试 = 跑→失败→读→改→再跑，一环至少一次调用，
  一个环境坑消耗 5-10 环；失败环同时是体积型推手；
- 外部系统活体调试：真实 API/终端每次运行的输出不可预测，
  常引发连环排查；
- 探索式工作：陌生代码库"边读边猜"（20-30 次调用）vs 正常编码
  "知道改哪改完走"（2-3 次）；
- 串行依赖：模型一轮可并行发多个独立工具调用（算一轮 API），
  A 依赖 B 的结果必须串行时轮次翻倍。

**缓存型（倍率变差）**：被动压缩、轮间长停顿、冷启动重付固定开销。

#### 5.9.3 项目自身的例证：复审轮的账与 weread 的账

- **复审轮（本节直接起因）**：审计面决定基数——两个提交全量 diff
  （~1000 行）+ commands/main 全文重读 + 测试与文档互查 ≈ 十万
  token 量级输入；写代码轮只读几个函数，Review 是刻意全量通读，
  天然高一个数量级。而 F35（死导入的注释指向已迁走的职责）与
  F34（docstring 声明与测试事实相悖）恰好都藏在注释里——**注释
  厚度 = Review 成本，跳过注释的 Review 会漏掉这类发现**，
  高成本买的是这个覆盖面；
- **weread skills 调试**：重试循环 + 外部 API 大 JSON 响应 + 环境坑
  连环排查（Python 版本/编码/依赖）三件叠加——每次失败输出永久
  留痕，类型学上同时踩中体积型与次数型。

#### 5.9.4 实操纪律（按性价比排序）

1. **一个任务一个会话，任务边界主动 `/clear`**——最大杠杆，直接
   压平上下文曲线；主动清比被动压缩便宜（压缩 = 全价重算）；
2. **机器对账前置**：能用脚本断言的别用模型读——复审轮的 ast 反查
   附录 C（SPEC F36）是范例，几行脚本替代人工通读 34 个变量；
   全量 diff 通读可收窄为"行为变更文件全读、纯迁移/纯文档抽查"；
3. **大输出截断/落盘**：测试输出接 `| tail`，日志写文件再选择性读；
   `--stat` 先看面、可疑文件再拉单文件 diff；
4. **环境折腾隔离到专门会话**，主会话只带回结论；
5. **MCP 瘦身**：当天用不到的 server 禁用（固定税每轮都交）；
6. **子代理分片**：把大审计切给子代理各审一块、只回传发现——总
   消耗未必省，但主上下文寿命长（v0.13 审计轮 F24-F26 的打法）。

#### 5.9.5 写书启示

1. **Agent 的 token 经济学是 Harness 设计的内生问题**——AgentKeel
   自己的 L1 结果截断、迭代上限、压缩阈值治的就是同一种病；"你写
   的 harness 和你用的 harness 得同一种病"是现成的章节钩子；
2. **成本分诊与认知分诊同构**——"复杂任务用强模型、简单任务用
   便宜模型"（模型档位路由）与"复杂任务先规划、简单任务直接
   ReAct"（范式路由，5.5）是同一个判断在两个维度的投影；
3. **对账脚本 vs 模型通读的成本分界**：结构化、可枚举、有事实源的
   检查（分层断言、状态对账、数字一致性）永远该是代码；需要理解
   意图的检查（命名是否达意、教学叙事是否连贯）才值得花模型 token。

### 5.10 为什么 Claude Code 换模型不降智——智力在 Harness 不在权重【实战问答 2026-10-17】

> 起因是用户的一个体感："使用 Claude Code 的过程就是让我体会到 CC
> 比较聪明，即使后台调用的 LLM 换掉了，也不会有明显的降智，CC 是
> 如何做到的？"顺带的第二问：如何通过优化提示词内容，提升 AgentKeel
> 的聪明程度。两问一体两面——CC 的聪明大半不住在模型权重里，住在
> Harness 里；想通第一问，第二问就是"把 AgentKeel 的提示词面逐个
> 补到同样的密度"。

#### 5.10.1 CC 的四层"不降智"机制

**① 上下文组装做掉了大部分决策**（1.2 的 C_t = P(S_t)：CC 的 P 极重）

- 系统提示是**行为契约**而非能力介绍——"先读再改、不确定就问、
  改完要验证"这类策略全部写死，弱模型照着执行即可，不需要自己悟；
- **工具描述本身就是教程**——何时用、何时不用、反模式（"优先用
  专用文件工具而不是 shell 拼 grep"）。模型每次调用都会读到，
  这是最便宜的知识注入；
- CLAUDE.md / 记忆文件每次会话注入——"资深开发懂这个仓库"的
  体感来自注入的上下文，不是模型记忆。

**② 流程脚手架把"希望它聪明"变成"照清单执行出聪明结果"**

- 航空业教训：飞行员水平一般没关系，清单足够好就行。plan mode、
  头脑风暴→设计→计划→子代理执行、TDD、系统化调试——程序性
  知识的过程化；
- 子代理编排更明显：fresh context + 两段评审（先规格符合性后代码
  质量），评审质量是流程机械产出的，不靠模型自觉。

**③ 护栏把错误变成可恢复状态，而不是灾难**

- 编辑前必须先读、精确匹配替换（错了就报错而不是破坏文件）、
  权限门、worktree 隔离——弱模型犯错时在最小代价处失败；
- 反馈回路代替首次正确率：Harness 排列现实，让"试错修正"替代
  "一次做对"。

**④ 诚实的边界**：模型并非不重要——推理深度、指令遵循、工具调用
精度仍有差异。"不明显降智"是因为所换的模型本来就足够强，Harness
盖住的是**习惯差异**（不看文件就改、忘了跑测试），不是**推理能力
差异**；真换弱得多的模型，窟窿仍会露出来。

#### 5.10.2 项目自身的证据链：同一个模型，Harness 决定成败

- **v0.13.1 weread**：十轮饿死 vs 修复后 3 分钟交付——同一个模型，
  改的全是 Harness（读窗口 100→400、cap 10→20、收尾提示）。模型
  从来没笨过，是 Harness 让它饿死在预算里；
- **v0.15 冒烟**：write_file 被拒 → F5 拒绝文案回喂 → 模型自主换道
  MCP fs 工具——聪明的行为是反馈回路制造的；
- **F39 复审**：两处 wait 都捕了 TimeoutExpired、唯独 taskkill 漏
  ——不是模型蠢，是"加调用先看邻居"这条纪律没进提示词；
- **runtime.py:66 的背景注释**：sre 做 K8s 巡检反复连不存在的集群、
  在 Windows 上凭 Unix 直觉写 sed 连败两轮——专家不缺领域知识，
  缺的是"先确认环境再动手"的公共本能。_WORK_DISCIPLINE 的诞生
  现场就是本节命题的项目内实证。

#### 5.10.3 AgentKeel 的七个提示词面

关键转念：**提示词不只在 system prompt 里**。逐面审计的问句只有
一个：**这个面有没有教会模型一个它本来会做错的决定？**

| # | 提示词面 | 现状（代码事实） | 优化方向 |
|---|---------|-----------------|---------|
| 1 | 工具 schema 描述 | 已不弱：write_file 带"先读后写+冲突重读"契约、recall 带"字面匹配/至少 3 字符"查询语义、load_skill 是完整 SOP（tools.py）——教训入 schema 有先例（v0.7/v0.13.1） | 环境坑知识进描述（bash：Windows 下多行 python -c 会被吞 → 先 write_file 脚本再执行）——教训从"失败后的恢复提示"前移到"调用前就知道" |
| 2 | 系统基础提示 | _WORK_DISCIPLINE（runtime.py，v0.10）已是行为契约风格，但只覆盖环境纪律 | 扩开发纪律：改前先读、多步任务结束必须总结改动、不确定先问——每行一个策略，不是形容词 |
| 3 | Soul 角色提示 | analyst/pm/sre/dba/network 领域人格（souls/*.md） | 纪律写清单式；"资深开发"三角色（architect/dev/reviewer）为候选 |
| 4 | 结构化输出提示 | router/planner 严格 JSON + temp=0 | 补极简 few-shot：弱模型对"照这个样子输出"的遵守明显强于"只输出 JSON" |
| 5 | 失败反馈文案 | F5 拒绝、F31 熔断升级、bash 空输出恢复提示——已是强项 | 推广成纪律：每个护栏返回教学文案——错了+为什么+下一步怎么走；拒绝不是终点是转折 |
| 6 | 循环状态提示 | 收尾提示（v0.13.1，剩 3 轮注入）已是实例 | 推广为状态机提示：探索期"大胆试"、收敛期"别开新坑快总结"——按循环阶段换指令 |
| 7 | 压缩摘要提示 | 共享 summarize_messages（compaction.py） | 强化"对下游有用的是决定和事实，不是对话过程" |

**落地（✅ v0.17 当日兑现）**：面 1（bash/read_file 描述）、面 2
（工作纪律 3→6 条）、面 4（M0 执行动词对冲 + M1 三问判据与 few-shot，
类型学见 5.5 增补）、面 7（摘要排除项——决定/事实 v0.8 起已在，补的
是"不是过程"）＋面 3 Soul 三件套（architect/dev/reviewer）；面 5 已是
强项、面 6 已有收尾提示实例，本轮不动。面板代号 Router→Prompts。

#### 5.10.4 三条反面纪律（5.9 Token 经济学的延伸）

1. **别把一切塞进 system prompt**——常驻的每个字都要付全程租金
   （体积 × 调用次数 × 缓存折扣）。判断式：>50% 轮次需要的进
   system；任务相关的进 skill（按需 load）；历史相关的进 memory
   （recall）——5.8 的三级渐进披露就是为这道分配题设计的；
2. **静态大提示 < 动态小组装**——v0.10 环境块按平台自述 OS/shell，
   比写死"注意 Windows 兼容"便宜且准；
3. **提示词优化要红态实证**——先找到真失败案例（F39 的 taskkill、
   sre 的 sed 连败）再针对性加提示，不凭空堆砌"你要很聪明"。

#### 5.10.5 写书启示

1. 核心命题可直接当节标题：**CC 不降智的秘密 = 把智力从权重搬进
   上下文组装和流程结构**——也是 7.4"prompt 是源代码"的论证素材；
2. 七个提示词面 = 提示词工程的工程化清单：让七个面各教对一件事，
   而不是让 system prompt 一个面教所有事；
3. 状态机提示（按循环阶段换指令）是教学书里少被讲的一类——
   v0.13.1 收尾提示是现成例证；
4. 与 7.4 的分工：7.4 解决 prompt 放哪（资产化，从代码独立），
   本节解决 prompt 写什么（面面审计）——结构改造之前先有内容账本。

#### 5.10.6 涌现实录：`!dir` 事件——工具描述是模型查的词典【2026-10-17】

用户在 AgentKeel REPL 里敲了 `!dir`（Claude Code 的 shell 直通肌肉记忆），
而 AgentKeel **没有任何** `!` 前缀处理——但目录列表真的出来了。还原：

- `!dir` 四个字符原封不动作为用户消息进 Router：score=0 且 33 字在短
  输入阈值内 → M0 直判 react（router.py:140 短输入分支）；
- LLM 对 `!dir` 做的是**语义解读**：意图"看目录" → 调
  `list_dir{'path': '.'}`——**不是 bash**。铁证三条：tool_calls 只有
  list_dir；输出是 list_dir 自己的 📁 排版而非 cmd.exe 的 dir 格式；
  list_dir 是 read 级纯 Python，全程没碰 shell；
- 模型凭什么认识 `dir`？tools.py 工具描述白纸黑字：「Windows 下相当于
  dir，Linux/Mac 下相当于 ls」——git 考古确认这句话**从 v0.5（ce238ac）
  第一天就在**，埋到 v0.17 十几个版本、没有一个人类"用"过它。它的读者
  从来不是人：模型每轮都读，今天终于有用户词汇（dir）踩中了它。
  **面 1"工具描述即教程"的活标本：你以为在写注释，其实在编词典。**

三条推论：

1. **意图 ≠ 字面**：没有任何代码"解析"过 `!dir`，每个字节都进了 LLM。
   所谓"成功" = 语义解读 + 恰好有合适工具；
2. **涌现无契约**：`!` 在代码里无语义，`!dir` 走运不代表 `!del *.tmp`
   可预测——行为是概率不是保证。下限有兜底：模型真去跑 bash 也撞
   execute 级确认门（v0.5 HITL）；
3. **代价不对称**：真 `dir` 约 50ms 零成本；这轮 14s + 两轮 LLM 调用
   （约 6.5k prompt tokens）。便捷是涌现的，账单是真实的。

设计决策：**真 `!` 直通（REPL 层拦截 → bash() → 0 token）挂账不做**——
教学项目里"看模型怎么解读你的输入"本身就是教材；不做也达到目的，
做了反而消灭这个案例。

#### 5.10.7 冒烟翻车实录：stocks 首飞双双触顶——预算×任务规模、隔离的代价、软提示的边界【2026-10-27 会话】

stocks soul（b019655）的首次 live 冒烟：「帮我分析股票：中国中免，给出评判
依据和建议」，mini 档，总耗时 5m42s，最终输出「已达最大迭代次数，Agent
未给出最终回答」——零最终答案、零报告落盘。作为交付是失败的，作为靶子
是金矿：一发烧出四类问题。

**时间线**（SubAgent 2m14s + Lead 3m28s，各撞 10 轮上限）：

1. Lead 第 1 轮委派 stocks，任务简报质量在线（报出 601888.SH 全名）；
2. stocks 按 soul 执行：recall×2（关注池/风险偏好）→ 写 fetch_quotes.py
   → bash 首跑 `cd /d VibeCoding/...` 漏盘符（11s 白烧）→ 补 K线/财务
   脚本 → inspect_fin 检查数据 → **收尾提示注入后**写全场最大的一轮
   analyze_cdf.py（83 秒 / 12390 completion tokens）→ 第 10 轮触顶被杀；
3. delegate 对 Lead 回传失败占位文案（I4 如实），但控制台打的是
   「完成…结论已回传上层」——**模型没被骗，屏幕骗了人**；
4. Lead 接到失败状态后不报告用户，默默亲自重做全程：考古工作区文件
   （list_dir/读 4 个脚本/curl）、再写 analyze_cdf2.py（102 秒 / 17109
   tokens，比子代理的还大）→ 再触顶。时长与 token 双倍，同一堵墙撞两次。

**三课**：

1. **预算×任务规模失配是结构性的**。完整个股分析 ≈ 15-20 轮活（recall→
   快照→K线→财务→核验→计算→资讯→写报告），cap=10 必然双双触顶；现场
   cap=10 而代码默认 20——`.env` 里躺着 v0.13.1 之前的覆盖值。修复最省
   路径是环境变量改回 20（零代码）。**配置漂移不会报错，只会在最不合适
   的时刻以任务失败的形式现形。**
2. **上下文隔离的代价现场**（5.4 的 B 面）：隔离=只回传结论不共享过程；
   结论没产出时，全部过程信息锁死在已死的 SubAgent 里，Lead 只能考古
   工作区。**隔离省 token 的前提是子任务有结论可回传——失败路径上隔离
   是纯损耗。**
3. **软提示压不住大步子**。收尾提示（剩 3 轮注入）说的是抽象的"不要开启
   新的探索或大动作"，stocks 转头写了 12k-token 的脚本——模型对具体
   动词（写文件/跑脚本/检索）的服从度远高于对抽象范畴（"大动作"）的。
   修复后话术点名禁止动词。**提示词工程的一般规律：名词和动词比形容词
   有用**（5.10 面 1"工具描述即教程"的同源结论）。

**四项修复**（3340949，红态实证全走）：① react.py 失败占位提为
BUDGET_EXHAUSTED 常量，delegate 控制台文案按回传事实分流（触顶打
「未完成（达迭代上限）」——屏幕投影不得比回传事实乐观）；② 收尾提示
点名具体禁止动词；③ 工作纪律第 7 条：子任务回传失败先向用户如实转达，
不要无说明默默重做全程；④ stocks soul 加工作区卫生句（scratch 一律放
analysis/ 子目录——本次 6 个脚本甩在仓库根，把结构测试顶红）。

**数据面遗留**：analysis_digest.txt 的 SECTION 1（实时快照）全是 None
——东财 push2 快照字段没解析到，SubAgent 没停没报直接跳去了 K线（K线/
财务/技术指标都是真数据）。「拿不到就明说未获取到」这条纪律没机会执行，
因为报告根本没写出来——**纪律的失效常常不是被违反，而是被流程中断剥夺
了执行机会**。

**复跑 A/B 对照（同日，cap=20）**：四修落地后重跑同一问题——交付闭环
达成（完整报告 + reports/601888/ 21 个文件落盘 + 根目录零污染，结构测试
保持绿），三项修复全部 live 验证：① 控制台原文「SubAgent<stocks> 未完成
（达迭代上限）」；② SubAgent 六个脚本全落 analysis/；③ Lead 接到失败
状态后先侦察（查 reports/ 为空）再重做，最终报告开头「执行说明」如实
转达子任务失败——上次默默重做，这次重做+披露。soul 数据纪律「拿不到
就明说」首次获得执行机会并兑现（北向/融资融券/603069/DCF 模型全部明示
未取到不做结论）。但 SubAgent 在 20 轮下**仍触顶**：M3.1 强制 thinking
单轮烧 15k completion tokens（大头是思考不是动作），叠加「全量取数」
策略本身就是 25+ 轮的活——**交付是被 Lead 兜底救回来的，不是预算够了**。
两个残余：报告目录无约定（SubAgent 数据放 analysis/、Lead 只查
reports/，重复取数仍发生——两代产物位置不对齐，隔离的代价之二，同日
以 soul 补「报告落 reports/ + 分阶段交付」兑现）；收尾提示被 `python -c`
内联字面绕过（不写文件✅、继续取数❌——字面服从、精神未服从，纯观察
记录，20 轮下无实害）。

#### 5.10.8 plan 内核翻车实录：石家庄→保定出差查询——多内核修复传播漏网【2026-11-10 会话】

/approve all 下的 live 冒烟：「我要去保定出差…C字头的火车和票价…保定
火车站附近的酒店和价格」。Router 判 mode=plan（M1 判词正确——多信息源
检索正是 Plan-and-Execute 的主场），Planner 生成 4 个子任务，然后
**Executor 四步全部 5 轮触顶零交付**，总耗时 3m39s，Synthesizer 输出
MiniMax 原生格式泄漏乱码。与 5.10.7 stocks 案同日不同内核——stocks
死在 react 内核的配置漂移，这次死在 plan 内核的代码欠账。

**八根因链**（按因果序）：

1. **cap 硬编码 5**（executor.py 两执行器 + agent.py:77）：v0.13.1
   「预算 10→20」只修了 react 入口，plan 分支的 max_iter 参数根本没传
   ——**多内核修复传播漏网**，修了 react ≠ 修了 plan；
2. 收尾提示守卫 `max_iterations > 5` 豁免小 cap——executor 循环压根
   没有这个机制，5 轮的预算连"提醒收尾"都轮不到；
3. SYNTHESIZER_SYSTEM 无失败处理指引——综合阶段是**无工具纯文本区**，
   模型接到四个"未完成"后幻觉 delegate 补救；
4. **新故障类别①：无工具阶段幻觉工具调用 + M3.1 原生格式泄漏**——
   Synthesizer 吐出 `]<]minimax[>[<tool_call>` 开头的乱码派活请求。
   react 内核不会遇到（有工具时走标准 tool_calls 通道），plan 内核的
   综合阶段独有敞口；
5. 12306 station_name.js 正则字段序 bug：格式 `@bjb|北京北|VAP|
   beijingbei|...`，模型把 (拼音,中文) 捕获当 (中文,电报码) 用，站名码
   全 None——iter 5 已抓到正确格式但预算用完（**根因 1 的直接牺牲品**）；
6. cmd.exe 适配坑四连（head/`mkdir -p`/`ls -la`、POSIX 与 cmd 摇摆）——
   每个坑烧 1-2 轮，5 轮预算根本容错不起；
7. **新故障类别②：沙箱≠沙盒 live 首证**——SubAgent 用 bash curl 把
   HTML 写到 `C:/Users/Public/`（工作区外）。SPEC §3 声明的边界首次
   拿到实物证据：确认门管的是"危险动作问不问"，不是"写到哪里"；
8. **「不是缺口」确认**：_build_context 的步骤间传递机制存在且健康
   （completed 步骤 output 前 300 字传下游）——它空转是因为四步全灭，
   没有任何一步产出可传。传递机制没坏，是被预算剥夺了输入。

**stocks 三课的 plan 版对账**（5.10.7 的结论跨内核复检）：

| 5.10.7 三课（react 版） | plan 内核现场 | 结论 |
|---|---|---|
| 预算×规模失配（cap=10 vs 15-20 轮活） | cap=5 vs 15-25 轮活（4 步检索型任务） | ✅ 结构性复现，且更极端 |
| 隔离的代价（失败路径上隔离是纯损耗） | _build_context 传递链四步空转 | ✅ 同构复现 |
| 软提示压不住大步子（抽象"大动作"输给具体动词） | 收尾提示压根没注入——不是压不住，是缺席 | ➕ 新形态：机制缺失比文案弱更致命 |

**三修**（红态实证：新套件 4 红→修后 6 passed 全绿，全套 292 绿）：

- **修 A 预算链对齐**：main.run_turn plan 分支补传 max_iter（此前只有
  react 分支传）；run_agent/run_plan/两执行器默认 5→20。一行漏传 +
  两处硬编码 = 三个病灶同链；
- **修 B 综合器失败指引**：SYNTHESIZER_SYSTEM 第四条——未完成步骤如实
  转达、不编造数据补齐、不调不存在的工具（直指根因 3/4 的幻觉 delegate）；
- **修 C 收尾提示补课**：文案提为 `react.BUDGET_NUDGE` 共享常量（单一
  事实源，两内核不漂移——v0.4 prompt 漂移问题的预防针），两个执行器
  同款"剩 3 轮注入一次"，守卫与 react 一致（小 cap 豁免）。

**配套发现：测试盲区**。plan 内核自 v0.2 起零测试覆盖——22 套件 286
项全绿，但 plan 内核从没被测过，cap=5 因此潜伏至今。红态套件
tests/test_plan_kernel_offline.py 是它的第一份覆盖（6 测试：预算链
行为+签名 pin、零漂移守卫、综合器提示、注入行为、常量共享）。
**"全绿"的可信度以覆盖面为界——没测过的代码，绿不绿都只是运气。**

**教学点**：多内核架构下，每个横切修复（预算/提示/压缩/观测）必须
问一句**"另一个内核吃到没有"**。v0.13.1 的修复传播漏网不是手滑，是
结构必然：横切关切没有单点收口，就会随内核数量线性增殖漏网点。
（同源先例：v0.4 prompt 漂移——EXECUTOR_SYSTEM 弱化手抄副本；本次是
它的预算版。）

**观察项**（挂账，无翻车不修）：① 命令适配反馈强化——cap 修复后
cmd.exe 坑是否自愈，观察；② 沙箱边界收不收（禁止写工作区外）是产品
决策，非 bug；③ 卫生目录统一锚点（analysis/ vs reports/ 的 plan 版
约定）；④ M3.1 原生格式泄漏的精确机制需 live 抓原始响应才能定位
（离线不可复现）。另：agent.py 步骤未完成也标 `status="done"` 的
语义失真——下游 _build_context 会把"未完成"当"已完成"传，暂观察。

**复跑与速度解剖（同日，三修后代码，22m48s）**：同一任务复跑交付
**完整**——C28/C800 两趟车次票价、8 家酒店与价位档、未完成项如实转达。
三修全部 live 验证：预算 20 轮让步骤 3/5 活到收尾；收尾提示两次起效
（步骤 3 第 18 轮 73.8s 写出完整酒店结论、步骤 5 第 17 轮收尾）；
Synthesizer 第四条生效（「未完成项说明」段，零乱码零幻觉工具调用）。
**从「坏」修成了「慢」**。22m48s 解剖：~95 次 LLM 调用（5 子任务均值
~19 轮 + Synthesizer）× M3.1 强制 thinking 单轮 3-9k completion tok
（iter 18 一轮 8926 tok/67s、Synthesizer 10084 tok/146s——5.10.7
"大头是思考不是动作"复现）；三处纯浪费：三个触顶步骤共 60 轮零产出、
station_name.js 下载+正则解析在步骤 1/2/5 各做一遍（步骤 5 因上游无
产出重做查车次——隔离的代价从"传递链空转"换成"下游重做"）、cmd.exe
适配坑 5 个子任务各冷启动重踩一次 head。**两补丁落地（红态先行）**：
① runtime._collect_env Windows 行点名 head/tail 并给替代（more/写
脚本文件）——旧文案只点 sed/grep/awk，head 靠"等"字类推没压住（
名词动词比形容词有用的又一实证；纪律 #3"对照平台说明"同样没拦住，
因为说明里没写 head）；② PLANNER_SYSTEM 第 4 条粒度收紧（同主题多问
合并为一步+冷启动代价说明）——实测 5 步里"查询+核验""酒店+报价"
两两重叠。**顺带修潜伏测试缺陷**：v08 est_sys 边界断言在全套运行时
拿到前序测试缓存的 prompt 快照（_fresh_db 不重置 runtime 快照=
顺序依赖），环境块加行顶出水面——补 runtime.reset_prompt_cache()。
结构性优化挂账不做：触顶半成品传递（考古路径实测是通的，缺的只是
触顶步骤无产出可考）、子任务并行（教学内核不进线程/async）、工具
结果缓存。速度账：M3.1 thinking 是时间大头，换默认档预计 <10 分钟
（用户取舍，非 bug）。

**三跑对照与范式边界（同日，同一任务第三跑 1m37s 收尾）**：用户复跑
同任务——glm-5.3-flash + --resume（8 条历史，上轮结论在内）+ Router
判 react（M1 判词「单点查询，无需预先冻结计划」），3 轮 tavily_search
复核后直接交付，1m37s。三跑同任务构成黄金对照：

| 跑 | 内核 | 模型 | 输入上下文 | 耗时 | 结果 |
|---|---|---|---|---|---|
| 1 翻车 | plan（cap=5） | mini M3.1 | 全新查询 | 3m39s | 零交付+乱码 |
| 2 三修后 | plan（cap=20） | mini M3.1 | 全新查询 | 22m48s | 完整交付 |
| 3 复核 | react | glm-5.3-flash | --resume 历史 | 1m37s | 完整交付 |

归因拆解（不可混算）：1→2 = 三修的修复价值（从坏到好）；2→3 的 14
倍是**三变量混跑**（模型档 M3.1 单轮 3-9k thinking tok vs glm 693-1240
/ 任务性质全新 vs 复核 / 内核 plan vs react），不可单归因给范式——
同条件的范式税是 1.3 实测的 2 倍调用（简单任务），不是 14 倍。

**范式慎用的精确边界**（用户结论「react 比 plan 高效很多、plan 慎用」
的对账）：方向与项目设计同源——v0.4 范式路由 + v0.16 /route 手动挡
就是这个结论的制度化。但两处精确化：① 这次 plan 慢的账大头在 M3.1
thinking 不在范式结构（plan 的结构开销=Planner/Synthesizer 两次固定
调用+子任务冷启动，换 glm 走 plan 预估 5-10 分钟量级）；② plan 买到
的正是 1.3 表第 4 行——复杂任务防绕路、全局目标始终在 context：五步
清单把「区分石家庄/石家庄北、保定站/保定东」钉死在每一步，react 全新
跑这种多源任务容易中段丢约束。**精确版结论：react 是默认，plan 是
付费升级——简单/复核任务 react 永远更省；确定的多源复杂任务才值得付
规划税；不确定时交 Auto（M1 判词），手动挡 /route 留给纠偏。**

旁证一则：同一输入第一跑判 plan、第三跑判 react，不是路由抖动——
M1 把会话历史算进了判词（带结论的历史使任务从"全新多源检索"变成
"复核"），与 v0.7 history 传 Planner 是同一机制的两个消费点。

**默认档落地：react 成为出厂设置（同日拍板，"精确版结论"推到极致）**：
用户随后决策「将 react 做成默认动作，auto 和 plan 由 /route 设置」——
上面的精确版结论里"不确定时交 Auto（M1 判词）"这一条被主动放弃：既然
react 判错只多绕几步、M1 判词对多数简单任务是纯损耗，那就不该为少数
不确定任务让每一轮都付判词钱；不确定任务的用户自己 /route auto 打开
判别（M0/M1 机器一点没拆，只是不再默认上电）。改动面：effective_route_mode
fallback react、来源标签"默认"只归未设态（ROUTE_MODE=auto/react/plan
都算"环境"显式选择）、坏值回退 react、/route auto 文案从"恢复自动"改
"打开自动判别"（它不再是默认，"恢复"是误导）、面板 react(默认)。
诚实代价：丢掉了"不确定任务自动升级 plan"的保护网——三跑对照证明这个
网对简单任务收的保费（每轮 M1 判词）大于赔付（判 plan 后多付的规划税
反而不发生），复杂任务的保护改由用户按需开启。

**用户对策略的补充表述**（拍板原话的精神）：「用默认相对低成本的
react 先跑，效果不好再用更高成本的 plan 跑」——默认档决策不只是省
判词钱，是一级**失败升级梯**：便宜档是入口，贵档是效果不满时的重跑
通道。这与项目自身的分层哲学同构（Router 先 M0 后 M1 的"先便宜后
聪明"、解析三级递减、模型档案手动切换），范式选择现在也长成了同一
形状；且升级信号由人给出（效果不好），比 M1 预判更准——人看的是
交付质量，M1 看的是输入形状（三跑对照里 M1 两次判词一对一错，人工
复盘零错）。

**MCP 握手三连翻车的诊断与自愈补丁（次日，live 现象驱动）**：用户连开
三次 AgentKeel，fetch server（uvx 拉起的 modern server）第一次「initialize
在 10s 内无响应」、第二次「initialize 被拒（-32022 connection is serving
the 2026-07-28 protocol）」、第三次成功。诊断还原时间线：三次都是同一个
modern server，波动的只是 uvx 启动耗时落在 3s 探测窗的哪一侧——冷启
（>13s）initialize 也等不到=超时；温启（3-13s）误判 legacy 后 initialize
被 modern server 按设计拒绝（-32022 的拒绝消息反而把 server 本相亮了，
证明 discover 本该成功只是迟到）；全热（<3s）直达 modern。**根因是
mcp.py 设计文档自己预言过的取舍**（docstring 原文："若 modern server
响应 discover 慢过探测超时会被误判 legacy——initialize 对它必败"），而
"stdio 本地 spawn 下 3s 已极宽裕"的假设被 uvx 打破——**超时窗口的宽度
不是协议属性，是启动链属性**；同窗口对 npx（fs server，Node 秒起）极
宽裕、对 uvx 不够用。两补丁（红态先行，新夹具 mcp_slow_modern_server.py
把 live 时间线浓缩到测试尺度，红态异常消息与 live 一字不差）：
①DISCOVER_TIMEOUT 3→10（加长只惩罚沉默 legacy 的超时回退路径，-32601
即败回退不变）；②握手状态机第④转移：initialize 被拒且 code=-32022
（server 亲口承认是 modern，此时进程已醒）→ 重发 discover 秒回自愈，
非 -32022 照常上抛（否决面：server 没声明自己是 modern，不许把一切
拒绝都当迟到）。配套小改：JSON-RPC error 响应改抛 McpRejected（带结构
化 code——嗅探自家错误文案太脆）。残余风险记档：uvx 极端冷启动超
discover+init 总窗仍标 failed，重启即愈（uv 缓存随跑变热——用户"第二次
或第三次就成功"的体感正是这个机制）。教学点两则：**失败消息本身是诊断
的第一现场**（-32022 一句话完成定位）；**docstring 里的"已知取舍"不是
免责声明，是等待实证的预测**——当初如果按取舍写测试（慢 modern 夹具），
这次红态就是现成的。

红态先行还逮住一个潜伏哨兵碰撞：最初实现 `os.getenv("ROUTE_MODE",
"react")` 想 fallback 默认档，但 fallback 值 "react" 会撞进 `raw in
("react","plan")` 的环境分支——未设态被误标"环境"。修法：None 判断
前置于清洗（`if raw is None: return "react", "默认", None`）。教训与
F37 同源：**getenv 的 fallback 是哨兵不是分支值，哨兵选择必须避开
合法值域**——v0.16 没踩是因为旧 fallback "auto" 恰好不撞 react/plan
分支、语义又同向；换成 "react" 后撞了。

#### 5.10.9 Web GUI M1 实录：给同步内核装流式交互面——三条缝纪律与一条跨层契约教训【2026-11-20 会话】

v0.18 给 AgentKeel 装了第二块交互面：浏览器对话页（SSE 流式打字机/
工具卡/计划清单/审批模态）+ FastAPI 服务层，CLI 一字不变。44 个
commit、测试 298→360（25 套），没有造第二套内核——全部工程代价花在
"给既有内核开缝"上：emitter/cancel_check/on_fail 三条**新增缝**（可选
参数默认 None，零迁移）+ confirm 一条**加宽的旧缝**（全量迁移）。四条
纪律，前三条关于缝，第四条关于约：

**① 协作式取消 = 标志位，不靠异常穿透**。Python 的线程无法从外部安全
中断——pending-signal 式异常注入（v0.12 双击 ESC 的 interrupt_main）
只对主线程干净；worker 线程里的异常会落在任意帧：可能正在工具的 HTTP
调用里、可能正在审批的 Event.wait 里，"取消"就变成"在不可知位置抛
不可知异常"，恢复语义无从钉起。解法是把取消变成内核**自己问自己的
问题**：cancel_check 探针在每个 chunk 消费前/每个工具调用前/plan 步骤
间与工具循环头（agent.py 两处）被问一次，内核只在它自己选好的检查点
响应取消；Stream
Cancelled 由 provider 流式层抛出、react 层捕获转译（零文本取消 → 返回
None，有部分文本 → 带全文落库），**绝不穿透到 web worker**——worker
的 interrupted/error 判别只读标志位。诚实残余：turn 已过末次检查点后
cancel 的 set 无效果（协作式固有的"幽灵取消"），注释点名不装零竞态
——协作式的代价就是"取消时机有粒度"，换到的是"取消后的状态可推理"。

**② 重试收窄 = 首个可观察片段前才重试**。非流式重试重发整个请求，天然
幂等；流式一旦开始，已发的 content 片段已经上了屏幕、进了前端气泡，重试
= 从零重发 = 用户看到重复文本。所以 chat_completion_stream 的重试窗口
收窄到首个可观察片段到达前：之前瞬态错误照走 3 次线性退避，之后任何
错误立即翻译 LLMUnavailableError——**宁可失败，不重发**。精确边界画在
**可观察性**上：reasoning **不算**"已输出"（成对专测各钉一半——
test_retry_after_reasoning_only_output 钉 reasoning-only 仍可重试、
test_no_retry_after_first_token 钉首 token 后不重试）——思考片段不进
打字机不进气泡，本就不是可观察输出，重发没有可见重复文本的代价。
一般化：**重试的幂等性以"无可观察输出"为前提；流式打破了这个前提，
重试策略必须跟着输出语义收窄**——不是给重试函数加一个流式分支，是
重试条件本身变了。

**③ 加宽既有缝，先量迁移面**。web 审批模态要画 diff 预览，需要的不是
confirm 回调手里那句每值截 60 字的 description 文本，是结构化的
(name, arguments)——缝必须从单参加宽成三参。缝是契约不是参数：契约
一动，**缝上的每个实现都要迁移**（内置 2 处 + 7 个测试文件 35 处假
回调，机械改动，一个 commit 收口）。对照本版另外三条缝：emitter/
cancel_check/on_fail 是新增可选缝（默认 None，零迁移）；confirm 是
加宽既有缝（全量迁移）——两种动法成本差一个数量级，**选择前先数缝上
住着多少人**，波及面勘定写进设计文档（"已勘定，机械改动"）再动手。
迁移的验收线：CLI 打印行为一字不变——diff 预览是 web 模态的事，CLI
不加行，输出形状 pin 钉死（"加宽"不许顺带改变旧消费者的视野）。

**④ 执行期教训：SSE 信封跨层契约，字段名核对替代不了契约测试**。设计
文档里 wire format 是完整信封 {type, seq, ts, data}（events.py 构造、
webserver sse() 原样序列化），页面 handler 要的是解包后的载荷——计划
文本的 dispatcher 示例却写了 `fn(JSON.parse(e.data))`，把信封当载荷
直传。照抄落地（be70a44）后：打字机/工具卡/计划清单/审批模态/token
徽章**五类功能对真实后端全废**（d.text 全 undefined；审批 POST
/api/approve/undefined → 404，WebConfirm 挂到 600s 超时 deny）——而
离线套件全绿（页面测试根本不接真后端）。**两道评审为何一个放行一个
逮住**：spec 评审按计划逐字比对，landed 忠实实现了计划 = 忠实实现了
缺陷，天然放行；质量评审拿 wire format 实测 JS 逻辑，当场逮住（
a60dd10 修复：解包 + 合并回 type）。主控核对过"内核发射的载荷字段名"，
漏核的恰是"wire format vs 前端解包"这条边界——**字段名核对是词汇表
对账，不是契约测试；跨层契约必须钉在测试里**（配套
test_sse_envelope_shape_and_page_unwraps，红态先行：wire 半钉信封键集、
page 半钉解包证据）。诚实边界照记：该测试拦得住"不解包"，拦不住"含
解包字样但丢 type 合并"——真守门要无头浏览器分发测试（M2）。两条
衍生：**计划文本自身可能是缺陷源，"按计划比对"的评审有结构性盲区**；
**评审的对赌对象必须是真实对端（wire/实测），不是另一份文档**。

四条的公共形状：**缝与契约是 GUI 化的真实成本，内核分叉不是**——
"CLI 一字不变"不是白来的，是每条缝都以"默认 None 零改动"为验收线、
每处交互差异都收口在可跳过的终端件上换来的。交互面可以换，装配序列
不许换（webserver.build_state 与 REPL 同序列、只跳三件交互件）——
"同内核并存"才有教学意义：GUI 展示的循环机制与 CLI 是同一个。

### 5.11 对照研究 3：腾讯 WorkBuddy——生产级桌面 Agent 的工程底牌【2026-10-27 会话】

来源：人人都是产品经理《我用 REA 实拆了腾讯 WorkBuddy》（2026-10-22），
作者用逆向实证工具 REA 抽检 WorkBuddy 客户端的提示词模板、运行主循环与
安全禁令代码。**诚实边界：转述级未实证**——对照研究 1/2 都是直接翻仓库
逐条核对的，这次全部细节来自二手转述、无法复核；入册价值在"另一家生产级
Agent 的工程取舍清单"，不在细节精确性。谱系观察（推测）：`~/.workbuddy/`
四文件 + SOUL.md + skills 的形态与 Octop（对照研究 2 已录 SOUL.md 撞名）
和 OpenClaw 系惯例同构——该谱系第三次现身。

**总判断**：文章的大部分"底牌"，AgentKeel 已用更小的代码量独立撞上——
不是巧合，是同一批工程问题在不同体量上的必然解。真借鉴 2.5 个，全部以
素材形式兑现（零代码零机制，"不过度设计"红线不破）。

**逐条对账**：

| WorkBuddy 底牌 | AgentKeel 现状 | 结论 |
|---|---|---|
| 六步生命周期（路由→装配→推理→护栏→交付→沉淀） | run_turn 管线全有：pre-flight 压缩→route→每轮 build_system_prompt→execute_tool 四道门→落库/退出归档 | ✅ 已有（形态验证） |
| 骨架+插槽（378 行宪法模板引擎+动态槽） | runtime 拼装就是插槽哲学的代码形态：base 骨架 + soul 整体替换 + 环境块/纪律/技能段动态注入 | ✅ 已有（千行体量不需要模板引擎） |
| 模式裁剪（Ask 153 行 vs Craft 378 行，省 50% token） | soul 工具白名单同一思想：reviewer/analyst 只读 soul 连 write/bash 的 schema 都不进工具表 | ✅ 已有 |
| 动态信息走消息流（system-reminder 保 Prompt Cache） | v0.10 用快照冻结解同一问题（runtime.py:22-23 白纸黑字"两大隐形杀手"），cache= 实测递增 | ⚖️ 同题两解，见借鉴② |
| 分段注入抗遗忘（首中尾三段） | v0.17 七面审计同主题；剩 3 轮收尾提示=尾部注入 | ✅ 已有 |
| USER.md 用户画像 | preference 热记忆 + M3 注入（Jeff Lee 案例即此机制） | ✅ 已有 |
| Skill 三声明（权威/边界/交接） | SKILL.md 只要求标准 6 字段，描述写法无规范 | 📥 借鉴③（素材） |
| 失败禁变通重试铁律 | 纪律 #2 原允许"换方法"分支 | ⚡ 借鉴①（已兑现 v0.17 patch） |
| 交付卡片 present_files | /quiet 折叠投影（"折叠的是投影不是事实源"） | ➖ CLI 无卡片场景 |
| BOOTSTRAP 破冰 / IDENTITY.md | CLI 教学工具无 onboarding；soul 已是人设载体 | ➖ 不适用 |
| 四文件明文记忆 | sqlite（M2 记忆即工具）——教学项目反而要展示"记忆就是一张表" | ➖ 不适用 |

#### 借鉴①（已兑现）：失败纪律类分——确认门守初动，不守败后变招

文章铁律：「执行失败后，严禁使用变通方法盲目重试」——破坏性操作失败后
变招会几何级放大错误（删错了换个参数再删，可能删掉整个目录）。

AgentKeel 纪律 #2 原文「同类操作连续失败两次：必须换方法或如实报告障碍，
禁止第三次盲试」——两条分支等权。它不能废：出生场景（runtime.py:66 注释，
sre 反复连不存在的 K8s 集群）是 read/连接类失败，换法（sed→wsl）恰恰
正确。但平移到 write/execute 类有真实敞口：

- **确认门守"第一次动手"，不守"失败后的第二次变着花样动手"**——
  /approve all 下一次写失败后模型自主换姿势重写，全程无第二道确认；
- v0.13.1 软熔断只数**拒绝**（denials），不数**执行失败**（failures）
  ——失败这条路没有熔断。

v0.17 patch（71b9bbb）落地类分：read/研究类"两次换法"不变；write/execute
类一旦失败**不得换方法重试**，立即停下如实报告失败经过并请用户确认下一步。
教学点：**同一条纪律按操作类别分叉——"变通"是研究的美德，是破坏的风险**；
红态实证照旧（新断言先对旧文案证 FAIL）。

#### 借鉴②（素材）：同题两解——动态状态放 system prompt 还是消息流

WorkBuddy/Claude Code 的解法：System Prompt 永久冻结，动态状态以
`<system-reminder>` 塞消息流。AgentKeel（v0.10 I20）的解法：会话级快照
把动态量冻进 system prompt。两者保同一个东西（前缀稳定→缓存折扣）：

| 维度 | 快照冻结（AgentKeel） | 消息流注入（WorkBuddy/CC） |
|---|---|---|
| 机制 | 分钟级时间戳/热记忆会话首采一次全程复用 | system prompt 一字不改；动态警告作为消息插入 |
| 新鲜度 | 会话内陈旧（时间戳分钟级；会话内新 remember 不进热记忆——M3 设计边界） | 每轮最新 |
| 代价 | 实现极简（两个全局变量） | 占历史轮次；L3 压缩后可能被摘要掉 |
| 实测 | cache= 2240→4032→5888 递增（v0.10 快照生效实证） | 文章称省 80%（未复核） |

AgentKeel 不换道：快照已被实测验证，换道无收益；但"同一道缓存题两家交
不同答卷、代价各自可量化"是 5.9 Token 经济学的现成续章——**缓存友好有
两条路：把变化冻住，或把变化挪出前缀**。

#### 借鉴③（素材+挂账）：Skill 三声明法则——词典的技能页

每个技能描述强制三句：**这事归我管（权威）/ 这事不管（边界）/ 干完交给
谁（交接）**——防技能功能重叠互相抢单，"公司的岗位职责说明书"。AgentKeel
v0.17 已确立"工具描述是模型查的词典"（5.10.6），技能元数据是同一张词典
的技能页：**选择质量 = 描述质量**。现仅 2 个技能撞不了车，落机制（校验/
模板）即过度设计；写作规范入册即可，挂账：技能多到互抢单时再考虑写进
installer 提示文案。

#### 方法论收获：拆解纪律的同构

文末"REA 三步法"（本地档案→总控规则→搜"严禁/必须"的禁区）与本项目
实证纪律同构：!dir 案的全仓 grep 证伪（5.10.6）、F1-F39 故障表=自己花
钱买来的排雷地图、"凡被大写标明严禁处 100% 是踩过坑的地方"="每个 F 编号
背后是一次真实故障"。竞品拆解的意义不在抄功能清单，在**用别人的学费换
自己的判断**（呼应对照研究 2 的"学费单"叙事）。

**图书叙事**：三篇对照研究恰成三级——对照研究 1 看扩展机制之争（钩子 vs
注册）、对照研究 2 看 Harness 生态之争（谁包谁）、对照研究 3 看生产工程
之争（提示词装配/成本/安全护栏）。同一套对账方法打穿三层，"为我所用"
先看清自己已有什么。

## 6. 设计原则提炼（写书的观点矿）

每条 = 原则 + 项目例证 + 反例。

1. **双注册表即依赖注入**：schema 是接口声明，functions 是实现绑定，
   execute_tool 是容器（tools.py 三件套）。反例：if/elif 硬编码分发，
   加工具要改分发逻辑，schema 与执行悄然失同步。

2. **容错即反馈**：把失败变成 LLM 可读的输入，而不是让异常炸穿循环
   （execute_tool 两道防线；反例：agent-v0.1.py:41 的 API 调用无捕获，
   429 直接崩穿 REPL——同一项目里正反例都有）。

3. **检索代替回放**：长期记忆 = 全量存储 + 按需检索，而非全量注入
   （5.3 M2 设计；反例：把所有历史塞回 messages，撑爆预算稀释注意力）。

4. **规划显式化**：复杂任务把"想清楚"（Planner 纯推理）和"动手做"
   （Executor 带工具）拆成独立调用（v0.2 三阶段；反例：ReAct 在多步任务里
   走一步看一步绕路）。附代价意识：简单任务付"规划税"不划算（1.3 实测 2 倍调用）。

5. **沙箱意识**：教学项目也要有安全边界——AGENT_WORKSPACE +
   `relative_to` 前缀校验（tools.py:150-154）。附诚实的局限：symlink 逃逸无防护，
   校验逻辑本身也要被审视。

6. **schema 即 prompt**：工具参数的 description 是给 LLM 的接口文档，
   描述质量直接决定传参质量（read_file 的"默认 400 最大 500"让 LLM 知道
   合理范围）。反例：`{"path": {"type": "string"}}` 无描述——LLM 只能猜。

7. **降级解析**（planner.py:52-88 三级降级）：LLM 的"结构化输出"是愿望，
   解析端的不信任才是工程。附带设计：解析失败退化单任务计划而不是报错。

8. **智力外置**：Agent 的聪明大半不住在模型权重里，住在 Harness 的
   上下文组装与流程结构里（5.10：CC 换模型不降智的四层机制；项目
   例证：v0.13.1 weread 同一个模型，改 Harness 即从十轮饿死到 3 分钟
   交付；_WORK_DISCIPLINE 把"先确认环境"写成所有角色的本能，而非
   指望模型自觉）。反例：裸提示词调用——把聪明全部押在模型身上，
   换模型即换手感，聪明与模型共沉浮。

---

## 7. 演进路线图（v0.3+ 规划主题）

> 每个主题是路标不是设计：范围界定 / 架构接口点 / 待 brainstorm 问题清单 /
> 素材连接点。完成设计后迁入第 5 章。stub 体量上限 30 行。

### 7.1 多厂商大模型 API 适配 —— ✅ 已毕业 → 见 5.6 完整实现记录
（2026-10-08 实现为 provider.py 并三入口收口。遗留 open question：
token 估算校准、裁剪前落 Memory、stream/多模态——见 5.6 待解决问题。）

### 7.2 安全与 HITL（人在回路）
（部分毕业：待 brainstorm #1 权限分级 → v0.5 三级落地；#2 确认门交互
（y/N + 配置白名单）→ v0.5 落地、v0.10 /approve 档位化（off/write/all
会话级覆盖）；#4 越权反馈 → v0.5 起拦截文案回模型。v0.10 附带一条
架构裁决：**危险命令黑名单住内核不住扩展**——"免确认档位全开仍要拦
rm -rf /"这条硬约束，不能押在用户可卸载的 guard 扩展上；内核
check_dangerous 在确认门之前、任何档位都拦，guard 扩展降级为委托
同一份清单（两层防御一个事实源）。rm 特判逐 token 解析防误杀
（`rm -rf /tmp/build` 是合法清理）。#3 粒度、#5 注入/投毒、#6 审计、
#7 叙事仍开放。）
- **范围**：工具权限分级、敏感操作确认门、写操作审批流
- **接口点**：tools.py 现有 AGENT_WORKSPACE 沙箱；execute_tool 唯一收口
  （插审批钩子的天然位置）
- **素材连接点**：现有只读工具 vs 假想的 write_file/delete_file 的风险差异；
  Hermes write_approval 分级审批案例
- **待 brainstorm**：
  1. 权限分级标准（只读/写/删/外发）怎么定
  2. 确认门的交互形态（REPL 里 y/N？配置白名单免确认？）
  3. 审批的粒度（每工具/每参数/每会话）
  4. LLM 请求越权时给模型什么反馈
  5. 提示注入（prompt injection）防护与记忆投毒（M2 的 remember 可被污染）
  6. 审计日志要不要独立于会话存档
  7. 图书叙事：用"给 Agent 加 sudo"作比喻吗

### 7.3 MCP 与 Skills 能力设计 —— 全毕业 ✅（Skills v0.13 → 见 5.8；MCP v0.15 → 见下方已回答与设计文档）
- **范围**：从本地双注册表演进到 MCP 协议接入外部工具服务器；Skills 作为
  程序性知识的载体
- **接口点**：tools.py 双注册表是"硬编码注册表 → 协议化接入"的活教材
  （4.2 的"三步注册"对比 MCP 的动态发现）
- **素材连接点**：Hermes "facts vs procedures"（记忆存事实、技能存步骤）；
  Claude Code 的 Skill/MCP 生态实例
- **✅ 已回答（v0.13，2026-10-13）**：#4 Skill 的文件格式与触发机制——
  格式 = Anthropic 开放标准 SKILL.md（frontmatter 元数据 + Markdown SOP
  正文 + 可选捆绑资源），触发 = 元数据常驻 + load_skill 按需装载，
  完整设计与实现纪要见 5.8
- **✅ 已回答（MCP，v0.15，2026-10-15）**：五问全部落答，完整设计与
  协议事实基线（自官方规范逐条核实、含来源清单）见
  `docs/superpowers/specs/2026-10-15-mcp-client-design.md`：
  1. MCP client 最小方法集 → legacy 三步握手（initialize → 收
     serverInfo/capabilities → notifications/initialized）+ tools/list
     + tools/call；modern 换用 server/discover 探测 + 每请求 _meta
     盖章（protocolVersion/客户端能力/客户端身份）
  2. 远程 schema 与本地 TOOL_SCHEMA 合并 → 命名空间化
     `mcp__<server>__<tool>`（防撞名 + 模型从名字知来源）+
     extensions.register_tool 全量并入三表——schema 固定税如实记
     边界（挂载 server 的全部工具定义每轮都背），瘦身仍挂账 5.9
  3. 容错差异 → 超时是协议的一部分（探测超时即回退信号——沉默的旧
     server 不回 -32601）；请求按 id 配对，陈旧响应天然丢弃；一切
     故障以错误文本回模型（F5），tool 配对不断（I1）
  4. 信任边界 → annotations 映射三级安全门（destructiveHint→execute /
     readOnlyHint→read / 其余→write）+ 从严默认；hints 不是保证——
     映射到的是确认档位不是信任本身，边界永远在 Host 的确认门与沙箱
     （7.2 的"确认门"原样复用，MCP 不新增信任面）
  5. 图书叙事 → "从 5 个工具到无限工具"与 Skills 的"知识无限"对仗
     成章：Skills 接住的是整个知识生态（含 SKILL.md 的文件夹），MCP
     接住的是整个工具生态（任何语言写的 server），两章对仗成立

#### v0.15 教材点（素材向，2026-10-15）

1. **探测-回退模式（probe-and-fallback）**：不确定对端说哪代方言，
   先发一个便宜的探测再按响应形态选会话——探 `server/discover` 得
   正常响应走 modern，JSON-RPC 错误或超时回退 legacy initialize
   （官方 Inspector 的 Protocol Era "auto" 同款）。
2. **超时是协议的一部分**：规范的 server 对未知方法必须回 -32601，
   不规范的 server 沉默——3s 探测超时是识别沉默 legacy server 的
   唯一信号（官方 Inspector 默认 legacy 同因：discover 探测对沉默的
   legacy stdio server 会卡死）。
3. **线程 + 队列是 Windows 管道阻塞 IO 的唯一跨平台解**：Windows
   管道没有 select——读线程把 stdout 每行塞进队列，请求方带超时取
   队列按 id 配对；请求严格串行（ReAct 本就串行调工具），最简实现
   就是诚实实现。
4. **npx/uvx 的 .cmd shim 坑**：Windows 的 CreateProcess 不解析
   .cmd shim——spawn 前 shutil.which 解析全路径再入参数列表；退出要
   taskkill /T /F 树杀（真 server 是 shim 的孙进程，terminate 只杀
   中间层，孤儿握着 stdout 写端能让 stop() 挂死）。
5. **两代协议并存的生态现实（Inspector protocol eras）**：MCP 规范
   按日期版本化，2026-07-28 是代际分界（无状态化，server/discover
   取代 initialize 握手）；官方 Inspector 有一等设置 Protocol Era
   （legacy/auto/modern）且默认 legacy——"client 必须双代兼容"不是
   过度设计，是官方承认的生态现实。

### 7.4 Prompt 资产化（从代码中独立）
- **范围**：把硬编码在 .py 里的 prompt 字符串常量抽到独立文件（如 `prompts/*.md`），
  配加载器与模板变量（goal / 可用工具清单），prompt 获得与代码同级的版本管理
- **接口点**：planner.py:16-35（`PLANNER_SYSTEM`）、executor.py:17-33
  （`EXECUTOR_SYSTEM` / `SYNTHESIZER_SYSTEM`）—— 三处常量是现成迁移对象
- **素材连接点**：2.4"prompt 即接口"、6.6"schema 即 prompt"的直接延伸；
  也是 7.5 的前置依赖（prompt 埋在代码里就无法派生专家变体）；
  内容侧的账本见 5.10（7.4 解决 prompt 放哪，5.10 解决 prompt 写什么）
- **待 brainstorm**：
  1. 文件格式（纯 markdown？带前置元数据 name/tools/model？）
  2. 模板变量机制（str.format / jinja2 / 自定义占位符）
  3. prompt 版本与代码版本的对应关系（同一 commit 里怎么追溯）
  4. 加载失败/缺失的降级策略（对照 planner.py 三级降级的风格）
  5. 温度等调用参数跟 prompt 走还是跟代码走（planner 0.3 / synthesize 0.5 的归属）
  6. 图书叙事："prompt 是源代码"——论证 prompt 工程的工程化

### 7.5 Subagent 专家架构 —— ✅ 已毕业 → 见 5.4 完整设计
（2026-10-08 依据用户提供的 AI SRE Team 设计稿完成设计并迁入第 5 章。
遗留 open question：递归深度限制——Soul 能否再派生 Soul。
→ 已回答（v0.9，2026-10-12）：深度公式 d < MAX_SUBAGENT_DEPTH，见 5.4
v0.9 实现注记。）

### 7.6 Extensions 能力扩展机制【已实现 ✅ v0.9】
- **范围**：仿 Pi Agent（badlogic/pi-mono）的扩展系统设计 ExtensionAPI——
  事件钩子（监听并介入）+ 能力注册（register_tool / register_command），
  让"加工具 / 改行为"从改源码降为装扩展
- **接口点**：run_agent 循环埋钩子点；execute_tool 唯一收口 = tool_call 事件
  天然拦截位；双注册表 = register_tool 的种子——`register_tool(schema, func)`
  一次注册两表，顺手消灭 3.3 的手动同步契约
- **素材连接点**：Pi 的两种扩展形态（事件介入 / 注册新能力）；"Skill vs
  Extension"分工表（Extension 在宿主进程跑代码故能保护秘密，Skill 由 LLM 经
  bash 跑故看得到一切）；7.2 确认门、5.2 预算钩子（before_llm_request 即
  L2/L3 实现位）、7.3 MCP、5.4 Subagent 在 Pi 里全部是扩展实现的
  （"内核不做决定，把决定权留给扩展"）
- **待 brainstorm**：
  1. 事件语义分级：notify / transform / block 的返回值约定怎么设计
  2. 多扩展同事件的处理顺序与 tool_result 改写链的组合规则
  3. 发现机制：目录扫描 + importlib 还是显式清单（对照 Pi 信任目录 + trust 门槛）
  4. Python 侧沙箱的诚实取舍：Pi 不沙箱化靠信任，AgentKeel 学不学
  5. 事件最小集选哪些（before_llm_request 直接服务 5.2 预算管理）
  6. 图书叙事："极简内核 + 一切皆扩展"对照"大而全内置"的哲学之争
     ——对照研究 2 后升级为三极：Pi 钩子 / Claude Code 分工 /
     DeepAgents 组件可覆写
  7. 扩展运行位置：进程内（Pi 式，全信任高表达力）还是进程外 shell 钩子
     （Claude Code 式，最小接口强隔离）——初步倾向进程内，理由见下

#### 实现注记（2026-10-12，v0.9）—— 7 个待定项当日全部拍板

| # | 待定项 | 拍板结果 |
|---|--------|---------|
| 1 | 事件语义分级 | 三级：回调返回 None = notify；返回新值 = transform（链式，前一个输出是后一个输入）；抛 ExtensionBlock(reason) = block 短路 |
| 2 | 多扩展同事件顺序 | 注册顺序（= extensions/ 目录文件名序）链式执行；block 短路整条链，后续回调不再执行 |
| 3 | 发现机制 | 目录扫描 + importlib（spec_from_file_location），跳过 `_` 前缀文件；目录缺失/为空 = 零扩展零开销（AC16） |
| 4 | 沙箱取舍 | 不沙箱——进程内全信任（Pi 同款），诚实边界写进文档，不假装有隔离 |
| 5 | 事件最小集 | 5 个：session_start / before_llm_request / tool_call / after_tool_result / session_end——每个钩子位都对应一个内置先例（启动注入 / 预算钩子位 / 确认门 / clamp 截断 / 退出归档） |
| 6 | 图书叙事 | 三极哲学（Pi 钩子 / Claude Code 分工 / DeepAgents 组件可覆写），见对照研究 1/2 |
| 7 | 运行位置 | 进程内（Pi 式）——代码量小、一条主线好讲；钩子只埋 react 内核，plan 内核与 compaction 摘要器不埋（基础设施不是推理，诚实边界） |

三条新不变量（机制收获）：**I16 内核存活**——扩展 setup 崩 → 跳过该扩展
照常启动；回调崩 → 降级 notify 告警一行。扩展是客人，不能把主人赶走。
**I17 注册原子性**——register_tool 一次写三张表，permission 缺省
"execute"（默认最严，安全侧失配）。**I18 block 必须反馈**——reason 必须
送达该看见的一方：tool_call 拦截 → 作为工具结果回模型；before_llm_request
拦截 → 作为本轮回答返回。F8"拦截必须给模型可消化的反馈"的制度化。

最重要的重构叙事（图书 7.6 章主线索）：**subagent.register() 降格为
"第一个扩展"**——v0.6 的 delegate 注册自己搬三张表，正是 Extensions 的
原型位；v0.9 起内置功能与第三方扩展走同一个 register_tool 通道，delegate
与 guard 在内核眼里没有区别。"内核不做决定，把决定权留给扩展"从口号
变成代码结构。

示例扩展 guard.py（~40 行）：bash 危险模式拦截（rm -rf / 等），演示
block 语义的完整链路——模型发起危险命令 → guard 抛 ExtensionBlock →
reason 作为工具结果回模型 → 模型改口。模式清单是示意性的（子串匹配
可被绕过），重点是机制：**安全策略长在扩展里，不长在内核里**。

#### 对照研究 1：Claude Code Hooks vs Pi Extension（2026-10-10 会话）

同源思想：**生命周期拦截**——内核在固定钩子点让出控制权，"策略"不属于
内核。两套生态的事件与语义几乎一一对应，实现哲学恰好相反。

**事件映射**（Claude Code hook 事件 ↔ AgentKeel 钩子位）：

| Claude Code | AgentKeel |
|-------------|-----------|
| UserPromptSubmit | 输入入口（v0.8 输入侧 pre-flight 所在） |
| PreToolUse | tool_call（execute_tool 收口，确认门所在） |
| PostToolUse | after_tool_result（L1 截断 clamp_result 所在） |
| PreCompact | L3 压缩前（before_llm_request） |
| SessionStart / SessionEnd | 环境注入（runtime）/ 退出归档（M4） |

**语义三级映射**：notify（退出码 0，仅通知）↔ notify；transform（JSON
改写工具入参）↔ transform；block（退出码 2 + stderr 喂回模型）↔ block。
其中 **exit 2 的 stderr 回喂 ≈ 本项目 F8"拒绝文案返回模型、不抛异常"**
——两套生态独立收敛到同一条原则：**拦截必须给模型可消化的反馈，而不是
让调用方崩掉**。图书可作"殊途同归"的普适设计原则例证。

**根本差异——进程内 vs 进程外**：

| 维度 | Pi 式 Extension | Claude Code Hooks |
|------|-----------------|-------------------|
| 运行位置 | 宿主进程**内**（importlib 加载，直接函数调用） | 宿主进程**外**（事件触发时 spawn shell 命令） |
| 注册方式 | 代码：`ext.on("tool_call", cb)` | 声明式：settings.json 配 matcher + command |
| 通信协议 | 无——拿到的是活对象 | stdin 喂 JSON 事件快照进，exit code + stdout JSON 回传出 |
| 能力边界 | 与宿主同权限、全信任——故也**能注册新能力**（形态 A） | 天然最小接口——只影响 exit code 约定内的行为 |
| 能否加新工具 | 能（register_tool） | **不能**——加工具走 MCP，教知识走 Skills |

**两种哲学的取舍**：Pi = 统一 API（钩子 + 注册一个 ExtensionAPI 全包，
表达力拉满；代价：装扩展 = 完全信任，没有隔离边界可讲）；Claude Code =
专职分工（hooks 只管拦截/审计、MCP 加工具、Skills 注入知识、settings 配
行为；代价：机制林立、用户要分清"这事儿该用哪个"，且 hook 拿到的只是
JSON 快照，表达力受限——改写工具入参可以，参与内核逻辑不行）。

**实用差异**：声明式配置让非程序员也能配 hooks（改 JSON 即加一条
"Bash 前过我的审计脚本"），`ext.on()` 必须程序员写 Python——安全机制
下沉到配置层，是它作为企业级权限钩子的前提；Claude Code 的 permission
/审计生态长在 hooks 上而非插件上，根源在此。

**v0.9 设计启示**：AgentKeel 走 Pi 的进程内路线（代码量小、一条主线好
讲）；"Pi 统一 vs Claude Code 分工"整段对照进图书 7.6 章；exit2→stderr
与 F8 的同构作为"拦截必须反馈"原则的例证。

#### 对照研究 2：DeepAgents 与 Octop——第三种扩展哲学与 Harness 分层生态（2026-10-12 会话）

来源：腾讯开源 Octop（TencentCloud/Octop，多用户多 Agent 自托管助手）
与其 Harness 内核 langchain-ai/deepagents。用户观察："它的 harness 内核
也是包装的开源 Agent：DeepAgents"——这句话本身就是分层生态的注脚。

**Harness 分层生态链**——DeepAgents 的 FAQ 自己把三层说破（LangGraph 是
图运行时 → create_agent 是最小 harness → Deep Agents 是 opinionated
harness，"same building blocks, but bundled"）：

```
LangGraph           图运行时（循环本体）
 └─ create_agent    最小 agent harness（LangChain）
     └─ Deep Agents opinionated harness：文件系统/子代理/上下文管理/技能全内置
         └─ Octop   产品组合：不造内核，包装 DeepAgents 再叠 Gateway/Memory/Browser
```

AgentKeel 自研的 while 循环对应 create_agent 那一层。图书定位直接用这条
链：**看清最底下那层，上面三层都是包装**（呼应 1.1"各家框架之争，本质是
Harness 设计之争"）。

**Octop 四组件 ↔ AgentKeel 概念映射**：

| Octop 组件 | 职责 | AgentKeel 对应 |
|-----------|------|----------------|
| harness-agent | 模型路由、工具、技能、对话检查点 | provider/router + tools + souls + `--resume`（messages 表即最简检查点） |
| harness-gateway | 多平台 IM 归一为统一处理管线 | 无（SPEC §2 刻意只留 REPL）——Web/IM/Cron 共用一条 HarnessProcessor 链，"入口归一"的成品样例 |
| harness-memory | 分层记忆 + 全文检索，随工作区迁移 | memory.py memories + FTS5 trigram；"分层"是我们没有的 |
| harness-browser | CDP 浏览器自动化 | 无（7.7 预留） |

两个同款架构选择值得写进图书：**单进程**（Octop ADR 001，重启后从控制面
DB 重建全部状态——本项目"无并发、单进程"的刻意省略被证明能扛到产品级）；
**专家即文件**（每个 Agent 工作区 = `SOUL.md + skills/`，与 v0.6
souls/*.md 撞名——"Agent = Soul + Shared Runtime" 英雄所见略同，
5.4 的独立佐证）。

**扩展性第三哲学**：对照研究 1 里是"Pi 统一 vs Claude Code 分工"两极，
DeepAgents 给出第三条路——不打钩子，而是 **batteries-included + 每块组件
可 override/replace**（"Extend, override, or replace any piece without
forking"，依赖注入式整体替换，不设事件面）：

| 路线 | 机制 | 扩展者拿到什么 | 代价 |
|------|------|----------------|------|
| Pi 极简内核 | 事件钩子 + 能力注册 | 进程内活对象回调 | 装扩展 = 完全信任 |
| Claude Code 专职分工 | hooks 拦截 / MCP 加工具 / Skills 注知识 | 进程外 shell + JSON 快照 | 机制林立、表达力受限 |
| DeepAgents 大而全可覆写 | 组件可整体替换 | 内核对象模型的配置入口 | 扩展者须懂内核内部结构 |

**DeepAgents 功能单 ↔ AgentKeel 逐条对账**（重合度高到可以逐项核）：

| DeepAgents | AgentKeel 现状 |
|-----------|----------------|
| Sub-agents：隔离上下文窗口 | v0.6 一字不差——多层化（②）只需放开深度 + 派生机制，隔离模型不用动 |
| 上下文管理：摘要长线程 | = v0.8 L3 |
| 上下文管理：**offload 工具结果到磁盘** | **没有**——结果落盘换句柄，比 L1 截断更激进的进阶，5.2 候选续章 |
| HITL：approve / **edit** / reject | v0.5 确认门缺 edit（审阅时改参数再放行）——差距点 |
| Skills 按需加载 / 任意 MCP server 当工具 | 7.3 |
| 安全："trust the LLM"，边界做在工具/沙箱层，不指望模型自律 | 与 7.2"沙箱≠沙盒"同款诚实 |

**"重不重"的体感（讨论记录）**：DeepAgents 建在 LangChain + LangGraph
之上，两层都是重依赖——LangChain 的抽象层（Runnable/链/模板/解析器）与
LangGraph 的图运行时（state channel / reducer / checkpointer）把"发请求、
收 tool_calls、循环"包了好几层，调试要看穿整条栈。AgentKeel 的选择是
**只留协议层（openai SDK）、编排层手写**——协议薄且稳定值得用现成，
编排是 Agent 灵魂所在、手写一遍才有判断力。但公平地说，"重"买到的是
checkpoint/流式/HITL 持久化原语与模型无关路由；产品团队（如腾讯）选择
包装而非自造是理性取舍——他们要的是交付速度。图书叙事：**协议层可买，
编排层值得手写；手写的代价我们全记在故障表 F1-F20 里，这正是"看清再选"
的学费单**。

**对 v0.9 的直接验证**：Octop 规划中的 AgentTeams（"协调者自主调度、
编排多位专家"）= ② 多层 SubAgent 的业界背书；③ 归档摘要接 recall ↔
harness-memory 的分层召回是业界通行做法。

系列注：对照研究 3（腾讯 WorkBuddy，生产工程总账：提示词装配/成本/安全
护栏）在 **5.11**——主题从扩展机制扩展到工程全景，编号延续不断档。

### 7.7 其他预留
评测（eval）、多 Agent 协作、RAG、流式输出——各一行占位，有素材再立项。

---

## 8. 素材元信息

### 8.1 代码版本 ↔ 章节对应

| 章节 | 依赖的代码事实 | 版本状态 |
|------|----------------|----------|
| 1.5 / 4.x 运行记录 | demo.py、agent-v0.1.py、agent.py 输出 | 2026-10-08 实测 |
| 1.2 闭环动态系统模型 | 用户提供的文章（五符号 S/P/LLM/Tool/δ、C_t=P(S_t)、概率决策+确定性控制、概念归位表） | 2026-10-08 用户提供 |
| 2.2 工具表 | tools.py 337 行、5 工具 | 2026-10-08 |
| 2.4 三级降级 | planner.py:52-88 | 2026-10-08 |
| 2.6 死代码 | agent.py:22,61,77-112 | 2026-10-08 评审 diff 确认 |
| 5.1 排错案例 | 401/429 报文、ZAI_BASE_URL 修复 | 2026-10-08 实测 |
| 5.3 Hermes 数据 | 字符上限/延迟/架构 | 2026-10-08 检索 |
| 7.4-7.6 路线 | 三处硬编码 prompt 常量；run_agent 的 runtime 通用性；双注册表可原子化 | 2026-10-08 会话讨论 |
| 5.4 Subagent 专家架构 | 用户提供的 AI SRE Team 设计稿（Lead+4 专家/Soul+Runtime/证据模型/分层状态机/演进路径） | 2026-10-08 用户提供 |
| 5.5 范式路由 | 两范式实测对比（1.3）+ Router 接口设计 | 2026-10-08 会话讨论 |
| 5.6 Provider 层 | provider.py ~200 行；GLM 官方模型概览窗口数字；429/1113 端点对照实测；GLM-5.3-Flash 路由（用户确认+实测） | 2026-10-08 实现并冒烟 |
| 5.7 成本工程 | runtime.py 快照（_env_snapshot/_memory_snapshot）；provider.py cached_tokens 对账行；main.py /status 投影 + 耗时；react.py 进度条；tools.py _TOOL_ORIGIN/_approve_override/check_dangerous | 2026-10-12 实现（v0.10，105 单测全绿） |
| 7.2 安全与 HITL（部分毕业） | tools.py 三级权限/确认门/AUTO_APPROVE（v0.5）；/approve 三档 + check_dangerous 内核层（v0.10） | 2026-10-12 |
| 5.8 Skills 能力 | 三家实现调研（Claude Code 官方文档 / DeepAgents / Pi）+ agentskills.io 开放标准 + 知乎 skills.sh 实战文；skills.py（解析/装载/installer）+ tools.py allow_skills + runtime _skills_snapshot + 2 个示例 skill | 2026-10-13 实现（v0.13，146 单测全绿） |
| 5.11 对照研究 3 | toutiao《我用 REA 实拆了腾讯 WorkBuddy》（**转述级未实证**）；runtime.py 纪律 #2 类分（71b9bbb）；v0.10 快照 cache= 实测数字 | 2026-10-27 会话 |
| 5.10.7 冒烟翻车实录 | stocks 首飞 live 日志（用户实测，双双触顶零答案）；四修实现（3340949）；.env 旧覆盖值漂移（10→20） | 2026-10-27 会话 |
| 5.10.8 plan 内核翻车实录 | 石家庄→保定出差查询 live 日志（用户实测，四步全灭 3m39s + 综合器乱码）；三修实现（BUDGET_NUDGE 共享常量 + main plan 分支传 cap + SYNTHESIZER_SYSTEM 第四条）；tests/test_plan_kernel_offline.py 6 测试；复跑 22m48s 速度解剖 + 两提示词补丁（环境块 head/tail 点名 + Planner 粒度收紧）+ v08 快照顺序依赖修复；三跑对照（3m39s/22m48s/1m37s）与范式边界对账；默认档 react 落地（getenv 哨兵碰撞红态逮住，auto 降为显式选择）；MCP 握手 uvx 慢启动三连翻车诊断 + DISCOVER_TIMEOUT 3→10 + -32022 自愈转移（slow_modern 夹具，298 全绿） | 2026-11-10 会话 |
| 5.10.9 Web GUI M1 实录 | v0.18 全部 44 commit（内核三缝注入 + confirm 缝加宽 35 处迁移 + events.py/webserver.py/webapp + 62 新测试）；SSE 信封跨层缺陷五类功能全废（计划文本自带）与修复（be70a44/a60dd10）+ 契约测试 test_sse_envelope_shape_and_page_unwraps；全仓 25 套 360 全绿；VERSION 未 bump 挂收尾 | 2026-11-20 会话 |

### 8.2 中英术语表

| 英文 | 中文 | 首现 |
|------|------|------|
| tool call | 工具调用 | 1.1 |
| ReAct | 推理-行动循环 | 1.3 |
| Plan-and-Execute | 规划-执行 | 1.3 |
| projection (P) | 状态投影函数 | 1.2 |
| observation (O_t) | 环境反馈 / 观察 | 1.2 |
| closed-loop system | 闭环动态系统 | 1.2 |
| messages | 消息数组 | 3.1 |
| system prompt | 系统提示词 | 2.3 |
| compaction | 上下文压缩 | 5.2 |
| sliding window | 滑动窗口 | 5.2 |
| HITL (Human-in-the-Loop) | 人在回路 | 7.2 |
| prompt injection | 提示注入 | 7.2 |
| MCP (Model Context Protocol) | 模型上下文协议 | 7.3 |
| FTS5 (Full-Text Search 5) | 全文检索第 5 版 | 5.3 |
| frozen snapshot | 冻结快照 | 5.3 |
| blackboard | 黑板模式 | 3.2 |
| extension (Extension API) | 扩展（扩展接口） | 7.6 |
| harness | 智能体骨架（使 LLM 有状态化的运行时框架） | 1.1 |
| router | 范式路由器 | 5.5 |
| provider | 模型适配层（抹平厂商差异的接入层） | 5.6 |
| context window | 上下文窗口（模型单次可处理的最大 token 数） | 5.6 |
| OpenAI-compatible | OpenAI 兼容协议（事实标准接口） | 5.6 |

### 8.3 参考来源（检索于 2026-10-08）

- Hermes Agent 持久记忆官方特性页：
  https://hermes-agent.ai/features/persistent-memory
- Hermes Agent Memory & Sessions 实现解析（DeepWiki）：
  https://deepwiki.com/nousresearch/hermes-agent/4.3-memory-and-sessions
- Hermes Agent 记忆内部机制深读：https://hermes-tutorials.dev/blog/hermes-memory-internals-deep-dive
- Hermes Agent 持久化方法对比（含 8 个外部记忆 provider 对比表）：
  https://www.claudemarket.ai/blog/hermes-agent-persistent-memory-methods
- 四层记忆体系解读：https://hermes.cocoloop.cn/hermes-agent-memory
- 智谱 GLM 编程套餐端点说明（项目内 GLM-API-Key.txt，2026-06-15 存档）：
  通用端点 https://open.bigmodel.cn/api/paas/v4 ；
  Coding 端点 https://open.bigmodel.cn/api/coding/paas/v4
- 智谱模型概览（各模型上下文窗口官方数字，5.6 注册表依据）：
  https://docs.bigmodel.cn/cn/guide/models/model-overview
- Pi（pi.dev）官网与 "What we didn't build" 清单：https://pi.dev/
- Pi Extensions 官方文档（ExtensionAPI / 事件 / 注册接口）：
  https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/extensions.md
- Pi 扩展系统两种能力形态解析（中文）：https://blog.mushroom.cv/blog/pi-agent-extension-design/
- Agent 闭环动态系统五符号模型（S / P / LLM / Tool / δ）文章：用户提供，
  未注明公开出处（2026-10-08）——1.2 全节的母本
- DeepAgents（langchain-ai/deepagents，"The batteries-included agent
  harness"，自述 Inspired by Claude Code）README（2026-10-12）：
  https://github.com/langchain-ai/deepagents
- 腾讯 Octop（TencentCloud/Octop，多用户多 Agent 自托管助手，harness-agent
  / gateway / memory / browser 四组件，内核包装 DeepAgents）README_CN
  （2026-10-12）：https://github.com/TencentCloud/Octop

### 8.4 同项目其他文档

- 本素材库的设计规格：`docs/superpowers/specs/2026-10-08-agent-design-notes-design.md`
  （含需求决策记录：主题式素材库 / Python 开发者读者 / 含完整演进设计）

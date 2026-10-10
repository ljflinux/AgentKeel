# AgentKeel 图书素材库（agent-design-notes.md）设计文档

- 日期：2026-10-08
- 状态：已与用户对齐，待实现
- 交付物：`D:\VibeCoding\AgentKeel\docs\agent-design-notes.md`（单文件）

## 1. 背景与目的

AgentKeel 是一个基于智谱 GLM（zai-sdk）的学习型 Python Agent 项目，包含两种范式：
v0.1 ReAct 循环（`agent-v0.1.py`）与 v0.2 Plan-and-Execute（`agent.py`）。
2026-10-08 的技术会话中完成了：三入口冒烟验证、v0.1/v0.2 代码逻辑解析、
工具执行器机制解析、上下文预算缺陷分析与方案设计、记忆系统缺陷分析与
Hermes Agent 对照设计。

用户计划以本项目为案例编写一本 Agent 设计开发图书。本设计定义一个
**主题式素材库文档**，沉淀本次会话的全部结论，并作为图书的长期素材源。

## 2. 需求决策记录（已与用户确认）

| 决策点 | 结论 |
|--------|------|
| 文档形态 | 主题式素材库（非章节草稿、非时间线笔记） |
| 目标读者 | 会 Python 基础、未做过 LLM 应用的开发者 |
| 内容边界 | 本次讨论全部结论 + 未实现方向的完整演进设计（预算 L1-L4、记忆 M1-M4） |
| 组织结构 | 方案 A 分层递进式，每节以"本节回答的问题"开场（吸收方案 C 的钩子风格） |
| 语言 | 简体中文正文；代码、API 名、术语保留英文；术语首现给中英对照 |
| 后续主题 | 多厂商 API 适配、安全与 HITL、MCP 与 Skills —— 列入第 7 章路线图，后续逐个设计 |

## 3. 文档结构（第 0–8 章大纲）

### 0. 使用说明
- 文件定位：图书素材库，不是教程；怎么检索、怎么取材
- 标签约定：`【写书钩子】`（值得发展为图书观点/金句）、外部引用标记
- 毕业规则：第 7 章主题完成设计后迁入第 5 章

### 1. 全景与心智模型
- 1.1 Agent 最小定义：LLM + 循环 + 工具（87 行可运行实例）
- 1.2 两种范式对比：ReAct vs Plan-and-Execute（"走一步看一步" vs "先列清单再照做"，对比表）
- 1.3 项目文件地图：7 个核心文件的一句话职责
  （须注明：仓库实际含 8 个 .py —— `agent-v0.2.py` 为 `agent.py` 的逐字节副本，
  文件地图要如实说明这一历史遗留，这正是"已知局限"素材）
- 1.4 端到端时序："现在几点了"完整生命周期（用 2026-10-08 真实运行记录，messages 逐轮展开）

### 2. 模块解析
统一模板：职责 → 接口 → 实现要点 → 设计动机 → 已知局限
- 2.1 console.py — Windows UTF-8 控制台（环境工程）
- 2.2 tools.py — 工具层：5 个工具、TOOL_SCHEMA、TOOL_FUNCTIONS、execute_tool
- 2.3 agent-v0.1.py — ReAct 主循环逐段解析（load_config / run_agent / main）
- 2.4 planner.py — 纯推理规划：严格 JSON 输出、prompt 即接口
- 2.5 executor.py — _build_context / execute_subtask 子循环 / synthesize
- 2.6 两个入口：agent.py（v0.2 三阶段流程）与 demo.py（逐轮可视化教学）
  （2.6 须如实记录 agent.py 的死代码：`run_agent` 内部 `_execute_subtask_verbose`
  与 `executor.execute_subtask` 重复实现、`run_plan`/`execute_subtask` 导入未使用 ——
  这是"已知局限"模板的现成素材）

### 3. 数据结构
- 3.1 messages 数组：role 体系（user/assistant/tool/system）、增长模型、
  tool_call_id 配对不变式
- 3.2 plan 清单：`[{id, task, status, output}]` 与状态机 pending → in_progress → done
- 3.3 工具双注册表：schema（给 LLM 的接口文档）与 functions（给执行器的实现）的手动同步契约
- 3.4 配置面：.env 键位表（含 ZAI_BASE_URL coding 端点坑的来龙去脉）

### 4. 核心机制专题
- 4.1 tool call 协议：LLM 只产 JSON 文本，执行器查表调函数，桥梁是工具名字符串
- 4.2 双注册表分发：`TOOL_FUNCTIONS[name](**arguments)` 注册表模式、新增工具三步
- 4.3 容错模型：异常转字符串喂回 LLM —— "错误即反馈"
  （准确表述为"两道防线 + 一次强制转换"：防线一未知工具名查表失败、
  防线二 try 块捕获执行异常含 `str(result)` 强制转换 —— 二者在代码中同属一个
  try 语义域，不要写成三条独立路径）
- 4.4 终止条件：无 tool_calls 即终止、max_iterations 防死循环
- 4.5 上下文即状态：无状态 API 下 messages 滚雪球（引出第 5 章）

### 5. 缺陷分析与演进设计（已完整设计的主题）
- 5.1 缺陷总表：预算缺失、记忆缺失、API 错误穿透崩溃、无 system prompt、
  401→429→coding 端点排查案例（排错过程本身是素材）
- 5.2 上下文预算管理【完整设计】
  - 问题量化：增长来源表（read_file 500 行 / tavily 10×300 字）、溢出行为链（SDK 重试 → 异常穿透 → REPL 崩溃）
  - L1 源头截断 / L2 滑动窗口（必须保持 tool_call_id 配对，成对删或占位符）/ L3 compaction 摘要压缩 / L4 优雅降级
  - 推荐组合（L1+L4+简化 L2）+ 接口签名级伪代码
- 5.3 记忆系统【完整设计】
  - 记忆分层模型：工作记忆（messages）/ 会话持久化 / 长期记忆
  - Hermes Agent 三层架构对照：MEMORY.md(~2,200 chars)+USER.md(~1,375 chars) 热记忆、
    SQLite+FTS5 冷档案（WAL、session_search、~20ms）、技能层（facts vs procedures）
  - 精妙设计点：frozen snapshot 保 prompt cache、超限显式失败逼整理、策展式写入、
    CJK 分词坑（FTS5 trigram / native CJK tokenizer）
  - M1-M4 演进路线：会话延续（messages 落库+resume）→ remember/recall 工具（复用三件套）→
    热记忆注入（补 system prompt）→ 会话结束自动摘要归档
  - SQLite schema 草案：memories 表 + memories_fts(FTS5 trigram)

### 6. 设计原则提炼（写书的观点矿，每条 = 原则 + 项目例证 + 反例）
- 双注册表即依赖注入
- 容错即反馈：把失败变成 LLM 可读的输入
- 检索代替回放：存得全（SQLite 任意容量）+ 取得精（FTS5 按需 top-k）
- 规划显式化：从临场发挥到照单执行
- 沙箱意识：教学项目也要有安全边界
- schema 即 prompt：参数描述质量决定 LLM 传参质量

### 7. 演进路线图（v0.3+ 规划主题，本次只定框架不展开）
每个主题的 stub 统一含四要素（这是本章程的完整交付定义）：
范围界定 / 与现有架构的接口点 / 待 brainstorm 的问题清单 / 素材连接点
**体量上限**：每个 stub ≤ 30 行，问题清单 5-8 条 —— stub 是路标不是半成品设计，
超限即越界（防止膨胀成未评审的设计）。
- 7.1 多厂商大模型 API 适配
  - 接口点：ZAI_BASE_URL 端点坑是天然引子；client 创建点（3 个入口文件）
  - 方向：OpenAI 兼容协议抽象、provider 层、智谱/OpenAI/Anthropic/本地模型
- 7.2 安全与 HITL（人在回路）
  - 接口点：现有 read_file/list_dir 的 AGENT_WORKSPACE 沙箱（tools.py）
  - 方向：工具权限分级、确认门、写操作审批（对照 Hermes write_approval）
- 7.3 MCP 与 Skills 能力设计
  - 接口点：tools.py 双注册表是"硬编码注册表 → 协议化能力接入"的活教材
  - 方向：MCP 协议接入、Skills=程序性知识（对照 Hermes facts vs procedures）
- 7.4 其他预留：评测 eval / 多 Agent 协作 / RAG / 流式输出（仅一行占位）

### 8. 素材元信息
- 代码版本 ↔ 章节对应表（标注"对应 2026-10-08 版本代码"）
- 中英术语表（tool call / Plan-and-Execute / compaction / HITL / MCP…）
- 参考来源：Hermes Agent 检索结果的 URL 列表等

## 4. 编写约定

1. **代码引用**：以 `文件名:函数名` 定位为主（行号随代码漂移）；关键代码段直接摘录
   内嵌并标注版本日期；摘录即图书可用素材
2. **演进设计深度**：接口签名 + 伪代码 + schema 草案级（可指导实现），不写完整实现代码
3. **外部引用**：检索来的内容标注来源 URL 归入第 8 章；正文明确区分"项目事实"与"外部案例"
4. **实证素材来源**（2026-10-08 会话中的运行记录与检索结果未持久化到仓库，
   实现者按以下优先级取材并标注采集日期）：
   a) 可复现项现场重跑（demo.py 输出、管道冒烟、401/429 复现 —— .env 当前有效）
   b) 外部案例重新检索（Hermes Agent 架构细节、URL —— 以检索当日为准）
   c) 无法复现的会话叙述（排查过程的时间线叙事）由实现者依据 spec 与代码现状
      如实重建，不虚构具体数字
5. **真实性**：不美化代码缺陷，"已知局限"如实记录 —— 缺陷分析正是图书价值所在

## 5. 成功标准

1. 单文件 `docs/agent-design-notes.md`，简体中文，第 0–8 章结构齐全（共 9 节，勿漏第 0 章）
2. 覆盖 2026-10-08 会话全部结论：两范式解析、执行器机制、预算方案 L1-L4、
   记忆方案 M1-M4 + Hermes 对照、401/429 排查案例
3. 每节以"本节回答的问题"开场；第 2 章每模块走统一五段模板
4. 第 5 章两个演进设计达到"接口签名 + 伪代码 + schema"深度
5. 第 7 章三个主题 stub 各含四要素；第 8 章含可点开的参考 URL

## 6. 非目标（YAGNI）

- 不写图书章节行文（素材库 ≠ 成稿）
- 不实现任何演进设计代码（预算/记忆/M1-M4 只做设计）
- 不展开第 7 章主题的设计（后续会话逐个 brainstorm）
- 不做英文版、不做多文件拆分（后期需要再拆）

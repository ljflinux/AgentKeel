# AgentKeel SPEC

> 依据《面向 Coding Agent 的 SDD 开发设计指南 V2.0》§26 模板，按 MSS 原则裁剪。
> 范围：v0.1-v0.3 现状 + v0.4 Router 目标。标注【v0.4】的条目尚未实现，是首个
> 按 SPEC 开发的增量。N/A 节保留并写明理由——单进程教学项目的 Risk/Irreversibility
> 低，节略本身就是 MSS 的诚实表达（D_SPEC = f(Risk, Impact, Ambiguity, Irreversibility)）。

**人机责任边界**：Intent / Domain / Invariant / Acceptance 由人持有（Acceptance
Authority）；Design Intent 人机协同；L4 内部接口与 L5 实现授权 AI。

---

## 1. Intent

教学演示 Agent：让会 Python 的读者透过约 1000 行、可全量认知的代码看清 Agent
的本质机制——LLM 无状态、Harness 有状态化（`Agent = LLM + Harness + Tools`，
`S→P→C→LLM→A→Tool→O→δ→S'`）。同时作为图书案例，读者必须能够完整解释整个系统
（Cognitive Ownership 拉满：比生产系统小三个量级，但机制一个不少）。

## 2. Scope

**做**：单进程 Python REPL Agent；ReAct 与 Plan-and-Execute 双内核；配置驱动的
多厂商 provider（OpenAI 兼容协议）；6 个本地工具【v0.4：移除 get_current_time；
v0.5：+write_file/bash，4→6，配权限分级与确认门】；上下文窗口守卫（滑动裁剪 +
fail-fast）；【v0.4】范式路由（入口判断走哪个内核）+ 环境注入（启动时把系统时间
写进 system prompt，替代时间工具）；【v0.6】Soul 文件化 + SubAgent（souls/*.md
配置即角色；delegate 工具派活；工具白名单纵深防御；递归深度硬性 = 1）；
【v0.7】记忆系统（素材库 5.3 M1-M4 + 多角色记忆协调）：remember/recall 工具 +
SQLite 存储层（长期记忆/会话存档/会话摘要三组表，FTS5 trigram 中文检索）+
--resume 会话延续 + 热记忆注入（preference 类进 Lead system prompt）+
退出归档（LLM 摘要）；上下文预算 L1 收口（工具结果统一截断，5.2）；
【v0.8】上下文预算 L3 运行中压缩（5.2）：共享摘要器 summarize_messages +
阈值触发的 maybe_compact（默认 0.9，COMPACTION_THRESHOLD 可配）——三个
消费点收敛到一个模块：react 循环内（单轮工具往返撑爆场景）、main 层每轮
派发前（跨轮复用压缩结果，--resume 长历史同路径覆盖）、退出归档；
【v0.13】Skills 能力（Anthropic 开放标准兼容，2025-10-16 提出、2025-12-18
开放）：skills/ 目录 + SKILL.md 宽容解析 + load_skill 专用工具（渐进式
披露）+ 环境注入"可用技能"段 + installer（--install-skill / /skill
install：本地目录 / zip / git URL，定位"搬运工+扫描器"）+ /skills 报表
+ skills/ 可信只读路径。

**不做**（每项挂演进锚点）：记忆的 forget/编辑（v0.7 只增不改，审计靠
author 列 + 直接查 DB）；压缩的分级摘要（摘要有摘要的金字塔）与 L2
"[结果已省略]"占位符细化（→5.2 后续）；归档摘要接入 recall 检索
（sessions.summary 只落库，recall 只查 memories 表 →后续）；并发/多用户
（N/A 教学项目）；流式输出（→5.6 待解决）；多模态（→5.6 待解决）；prompt 注入
防御与细粒度权限审批（→7.2）；评测体系（→7.7）；写前备份/文件版本管理
（覆盖写是刻意取舍——教学项目最小实现，【审计轮】显式登记）；
【v0.13】Skills 的 marketplace 清单/搜索/版本管理/自动更新（生态分工：
发现与分发是官方市场与 skills.sh 的事，AgentKeel 只接住"标准货币"——
含 SKILL.md 的文件夹，接住即兼容所有渠道产物）；Agent 自主安装（官方
立场"人装、人审计"，不越线）；按 soul 过滤技能与 skill 预算逐出
（元数据几十字/个，全量注入即预算管理；生产做法 = 1% 上下文预算 + LRU
逐出描述，注释留档）。

## 3. Domain

**核心对象**：Agent（循环体）、Message（user / assistant / tool / system 四角色）、
ToolCall、Tool（tavily_search / qweather_now / list_dir / read_file /【v0.5】
write_file / bash /【v0.6】delegate /【v0.7】remember、recall；get_current_time
于【v0.4】移除——时间改由环境注入，见 §4-9）、Plan、Subtask、ProviderConfig、
【v0.4】Decision(mode, reason)、
【v0.6】Soul（name/description/system/allowed_tools，从 souls/*.md 加载）、
SubAgent（Soul 实例化的 run_react 调用，上下文隔离，只回传最终结论）、
【v0.7】Memory（长期记忆条目：content/category/author/created_at）、
Session（会话：QA 骨架 + SubAgent 过程存档 + 退出摘要）、
【v0.13】Skill（name/description 元数据 + 正文 SOP 指令 + 可选捆绑资源，
从 skills/<name>/SKILL.md 加载；name 以 frontmatter 为准、目录名兜底
——审计轮明确：清单与装载都按 frontmatter 名对齐，目录只是落盘位置；
安装态 = 文件夹存在，删文件夹即卸载）。

**领域规则**：
- assistant 消息的每个 tool_call 必须以 tool 消息按 tool_call_id 一一配对回填
- Plan 有序；Subtask 状态单调：pending → in_progress → done（无回退）
- 模型能力（窗口大小）属于模型本身，不属于配置——配置的模型名只是"请求名"
- 【v0.5】工具按危险度三级分类：read（只读）/ write（改世界状态）/
  execute（任意命令执行）；未登记的新工具默认按 execute 对待
- 【v0.6】Agent = Soul + Shared Runtime：同一份循环代码，角色与工具范围由
  Soul 配置决定；SubAgent 的 messages 从零开始（上下文隔离），只回传最终结论
- 【v0.6】SubAgent 的工具表 = 白名单裁剪 **且强制剔除 delegate**（深度 1）；
  白名单两处生效：TOOL_SCHEMA 裁剪（模型看不到）+ execute_tool allowed_tools
  硬校验（幻觉调用被拒）——纵深防御
- 【v0.7】多角色记忆协调（素材库 5.3 末节）：**隔离的是上下文，共享的是知识**
  ——工作记忆（messages）不共享（回传结论是唯一同步点）；会话存档全量落库
  （agent 列标记来源）但**存档 ≠ 回灌**（重放只取 lead 侧 QA 骨架）；长期记忆
  全角色共享一张表（author 列溯源，SubAgent 期间由 delegate 挂 soul 名）
- 【v0.7】记忆工具归 read 级：记忆库是沙箱内私有笔记，不触及外部世界，
  且"记住 X"是用户显式指令——写入质量风险由 soul prompt 约束 + author
  溯源 + recall 可审计兜住（不做审核机制）
- 【v0.7】recall 是字面匹配：FTS trigram 对中文不分词，关键词必须是记忆
  原文中出现的字串，多词取交集——检索代替回放的使用前提
- 【v0.8】压缩是投影不是状态：compaction 的摘要替换只在内存 messages 生效，
  不落库不改存档（I14 的运行时版）——宁可下次 resume 再花一次摘要钱，
  不让有损摘要污染唯一事实源
- 【v0.8】压缩切分点必须落在非 tool 消息上：tool 结果与其携带
  tool_call_id 的 assistant(tool_calls) 同生共死（I1），切在 tool 消息上
  = 一侧留下孤儿（I15）
- 【v0.13】安装态 = 文件系统：skills/ 下出现 <name>/SKILL.md 即已安装，
  删文件夹即卸载——无注册表、无隐藏状态（I21）
- 【v0.13】宽容解析（Claude Code 同款行为）：frontmatter 未知字段静默
  忽略；name 缺省 = 目录名、description 缺省 = 正文首行；单个坏文件
  跳过 + 警告，不拖垮启动与其余 skill（I22）——"能装尽装，坏字段
  不致命"，社区 skill 的格式参差是常态不是异常
- 【v0.13】渐进式披露三级：元数据（几十字/个）常驻 system prompt →
  load_skill 载正文（几千字按需）→ 捆绑资源按需读/跑——与 5.2 预算
  管理同一哲学：上下文是最贵的资源
- 【v0.13】skills/ 是可信只读路径：安装即信任声明（read 级工具放行）；
  执行层信任分级不放松——捆绑脚本照走确认门与危险命令清单（I25），
  "安装放行知识，不放行执行"

## 4. Mechanism

人必须理解（能回答"为什么这样设计 / 失败后发生什么"）的机制清单：

1. messages 全量重放——无状态 LLM 被有状态化的唯一手段（素材库 1.1/1.2）
2. tool_calls 协议——arguments 是 JSON 字符串，finish_reason='tool_calls'（5.6 实测）
3. ReAct 循环（agent-v0.1.py，~30 行核心）与 Plan-Execute 三阶段（planner/executor）
4. 滑动窗口裁剪——连续尾部保留 → 孤儿 tool 消息只可能在开头 → 一行 pop 保配对
5. 窗口三级解析——LLM_CONTEXT_WINDOW > MODEL_REGISTRY > 8192 兜底（注册表诚实原则）
6. fit_context 三路——估算未超→原样返回；超→裁剪+占位；单条超→fail-fast
7. 三级降级 JSON 解析（_parse_plan）——剥代码栅栏→截取中括号→单任务兜底
8. 【v0.4】范式路由 M0 启发式 / M1 LLM 严格 JSON 判别，解析失败兜底 react
9. 【v0.4】环境注入——启动时取系统时间写进 system prompt，替代 get_current_time
   工具调用。**工具 vs 注入的边界判据：答案是否进程内已知且零成本**——日期/
   工作目录是环境事实（进程内已知，注入）；天气/网页是世界事实（进程外，工具）。
   用一次工具调用才知道今天几号，成本差一个数量级（图书素材）
10. 【v0.6】SubAgent 派生——Lead 调 delegate(soul, task)，SubAgent 以独立
   messages 跑同一个 run_react 循环（Agent = Soul + Shared Runtime），只把
   最终结论回传 Lead 的上下文。delegate 经 register() 运行时注册进三张表
   （schema/functions/permission）——7.6 Extensions「向核心注册新能力」的
   原型位。专家花名册注入 Lead 的环境块、不注入 SubAgent（5.4.3
   ContextProjector 最小演示：同一世界，投影不同）
11. 【v0.7】记忆即工具（M2，架构红利最大的一步）：长期记忆 = remember/recall
   两个新工具，循环零改动；因为记忆的接口就是工具接口，多角色协调自动成立
   ——读写权由 ToolScope 白名单裁剪（analyst 只 recall），author 由 delegate
   挂载/还原。**隔离的是上下文，共享的是知识**：长期记忆不在任何角色的
   C_t 里，它在世界里（外部 SQLite），与 bash/read_file 触达世界同构
12. 【v0.7】检索代替回放：存得全（SQLite 任意容量）+ 取得精（recall 按需
   top-k）；常驻注入的只有 preference 类热记忆（M3，字符预算硬限，按行
   截断提示走 recall）——"记住一切"的正确姿势是"能查到一切"
13. 【v0.7】上下文预算 L1 收口：execute_tool 出口统一 clamp_result（全局
   4000 字符，bash 本地更严 2000）——单条工具结果体积有了数学上界，
   10 轮循环的总量上界可计算（5.2"先让溢出不可能"）
14. 【v0.8】预算 L3 阈值压缩（"上下文满了怎么办"）：est 超过
   threshold×budget（与 fit_context 同一把尺子：context_budget +
   estimate_messages_tokens 只此一份）→ 中段历史经共享摘要器压成
   `[历史摘要]` 占位 user 消息，tail（最近 keep_tail=6 条，切分点自动
   回退到非 tool 消息）原样保留。一个 summarizer 三个消费点：react
   循环内（单轮工具往返撑爆）、main 派发前（跨轮复用 + --resume 长历史；
   探针含 system prompt——内核口径是 est(system+history+input)，只看
   est(history) 会差出一个 system 的宽度，历史落在口径差区间时每轮
   重复摘要）、退出归档。历史继续增长再次越线时滚动重摘（旧占位在
   摘要源里标注"此前摘要"）——上下文随会话增长持续收缩的机制。
   阈值取 0.9 的余量数学：budget 已含输出预留，触发点 ≈
   0.88×窗口，摘要调用自身的输入输出都装得下（Claude Code auto-compact
   同量级）；失败降级不压缩（F19），滑窗永远是兜底
15. 【v0.8 patch】输入侧 pre-flight：est(system)+est(input) > budget
   的大粘贴在路由前拒绝（本轮不派发不落库）——四级预算动不了 system
   （I2 保护）与本轮输入（最新一条），条件成立时 fit_context 必然
   fail-fast；提前拒绝省掉一次 M1 判别 API 往返。拒绝线是
   system+input 而非总量：总量超但输入小时压缩/滑窗能腾位，不拒
16. 【v0.13】Skills 渐进式披露（Anthropic 开放标准）："知识胶囊"三级
   加载——元数据（name+description）经 runtime 环境注入常驻 system
   prompt（Lead + SubAgent 统一全量，DeepAgents 的 SkillsMiddleware
   注入位同款）；模型判断任务相关 → load_skill 工具读 SKILL.md 正文；
   正文指引按需读捆绑 reference / 跑捆绑脚本（脚本执行过确认门）。
   专用 load_skill 工具而非裸 read_file 的三个工程理由：① skills/
   在工作区外，工具内部自定位免开沙箱洞 ② 注册进 extensions 三表，
   钩子天然覆盖（"禁用某 skill"将来就是一条 block 规则）③ 命中可
   观测（/skills 报表读进程内装载计数，skills._load_counts——专用
   工具的调用天然可观测，不需要翻工具调用历史）。教学金句："读知识不用
   确认，但装载知识值得留痕"。路线对照：Claude Code 从裸读（2025-10
   工程博客）演进到专用 Skill 工具（现行文档），DeepAgents 仍用裸
   read_file——两条路线都有大厂实证，我们取 B
17. 【v0.13】installer = 搬运工 + 扫描器：生态流通的"标准货币"是含
   SKILL.md 的文件夹，市场（官方 plugin 市场 / skills.sh）只是发现
   与分发渠道，三条安装路径殊途同归到"文件夹落盘"——AgentKeel 接住
   所有渠道产物即兼容整个生态，不自建市场。--install-skill 与 /skill
   install 双入口同一实现：输入自动识别（本地目录 / zip / git URL
   浅克隆）→ 递归扫 SKILL.md → 拷进 skills/ → 打印 name+description
   清单 + 审计提醒 → 重扫元数据下一轮立刻生效（"装进 AgentKeel
   立刻能用"）。半成品防护：先装到临时 staging 再落位，失败清理
   不留残骸（F22）；clone 失败提示换镜像/本地 zip 兜底（国内网络
   现实）

## 5. Architecture（SDD 六问 · 单进程版）

| 六问 | 本项目答案 |
|------|-----------|
| Boundary | tools.py `execute_tool` 唯一收口（未来审批钩子位）；provider.py 唯一 SDK 触点；无网络服务，进程即系统 |
| Time | 全同步阻塞调用；无 MQ/异步（教学清晰度优先） |
| State | 【v0.7 起】messages 在内存（生命周期 = 单轮问答）；跨会话状态在 SQLite（data/agentkeel.db，AGENT_MEMORY_DB 可覆盖）：长期记忆 / 会话 QA 骨架 / 会话摘要三组表。Source of Truth：窗口数字 = 代码内 MODEL_REGISTRY，运行配置 = .env，记忆 = data/ 下 DB 文件 |
| Consistency | 唯一一致性不变量 = tool_call_id 配对（I1）；事务/最终一致 N/A |
| Failure | max_iterations、fit_context fail-fast、三级降级、工具内部异常捕获；LLM 异常翻译为 LLMUnavailableError 入口兜底（F1，v0.5 patch）；压缩失败降级不压缩（F19） |
| Scale | N/A——单进程教学项目，诚实标注而非假装设计 |

## 6. Data

- **运行时唯一状态** = messages 数组（内存，生命周期 = 单次问答）；
  【v0.8】压缩投影（`[历史摘要]` 占位替换中段）也是内存态——活到下一轮
  重建 messages 为止，不落库（见 §3 领域规则）
- **环境数据**【v0.4】= 启动时快照（系统时间等），注入 system prompt，会话内不刷新
- **配置数据** = .env（LLM_* > ZHIPUAI_*/ZAI_BASE_URL）+ MODEL_REGISTRY（只登查证数字）
- **持久化层**【v0.7】= SQLite（默认 data/agentkeel.db，AGENT_MEMORY_DB 可覆盖）：
  - `memories`（content/category/author/created_at）+ `memories_fts`（FTS5
    trigram 外部内容表，手动同步；SQLite < 3.34 跳过建表，recall 降级 LIKE）
  - `messages`（session_id/agent/role/content）——全量存档含 SubAgent 过程，
    重放只取 agent='lead'（存档 ≠ 回灌）
  - `sessions`（session_id/summary）——M4 归档摘要
- **技能资产**【v0.13】= skills/<name>/（SKILL.md + 可选 reference/scripts）：
  文件系统即安装态，无 DB 表；仓库预置示例 skill 与用户安装的 skill 共存
  一目录（示例进 git，用户安装的默认 untracked 由用户自行决定）
- 秘密只在 .env，.gitignore 覆盖 `.env` 与 `*API*Key*.txt`；记忆库 data/ 已 ignore

## 7. Contract

**外部契约（人审，变更需走 SPEC 修订）**：
- TOOL_SCHEMA：9 个工具【v0.5 +v0.7 remember/recall；v0.13 +load_skill】
  的名称/参数/描述（模型可见的"能力说明书"）；
  PLANNER_SYSTEM 中的文字转述工具清单必须与之同步（3.3 手动同步契约）
- 权限分级与确认门【v0.5】：TOOL_PERMISSION（read/write/execute）+
  execute_tool 唯一收口处的确认回调；execute 恒需确认，write 可经
  AGENT_AUTO_APPROVE 免确认；【v0.7】remember/recall 归 read（见 §3 领域规则）
- .env 配置键：LLM_API_KEY / LLM_MODEL / LLM_BASE_URL / LLM_CONTEXT_WINDOW /
  【v0.5】AGENT_AUTO_APPROVE /【v0.7】AGENT_MEMORY_DB
  （旧键 ZHIPUAI_* / ZAI_BASE_URL 兼容读取）；
  【v0.14】命名档案制：LLM_PROFILES（逗号分隔档案名清单，不设 = 单档案
  default 兼容路径）/ LLM_DEFAULT_PROFILE（启动默认档）/
  LLM_<名大写>_{API_KEY,MODEL,BASE_URL,CONTEXT_WINDOW}（每档案键；
  LLM_TIMEOUT 全局共用）
- 【v0.6】Soul 文件契约：souls/<name>.md——YAML 子集 frontmatter
  （description 必填；tools 可选白名单）+ 正文（角色 system prompt）；
  name = 文件名（单一事实源）。 Lead 的环境块注入花名册（name+description）
- 【v0.13】Skill 文件契约：skills/<name>/SKILL.md——YAML frontmatter
  （开放标准 6 字段 name/description/license/compatibility/metadata/
  allowed-tools；name 缺省 = 目录名、description 缺省 = 正文首行；
  未知字段静默忽略，Claude Code 私有字段如 argument-hint 不解析不报错）
  + Markdown 正文（SOP 指令）+ 可选捆绑资源（reference/scripts）。
  与 Soul 解析相反的容错哲学：Soul 是自己人 fail-fast，Skill 是外人
  宽容收
- 【v0.7】CLI 协议：stdin 逐行输入，q/quit/exit 退出；`--resume <session_id>`
  重放历史（react 逐条重放；plan 作为 Planner 参考上下文）；退出时自动归档
  （空会话跳过；归档失败只警告）；【v0.13】`--install-skill <目标>` 管理
  动作不调 LLM（装完打印清单 + 审计提醒；REPL 内等价命令 /skill install）；
  【v0.14】`--model <档案名>` 启动即用指定 LLM 档案（非法档名列出可用
  后退出——静默回退会制造"用对了模型"的假象；REPL 内等价命令 /model）
- 端点假设：OpenAI 兼容协议（/chat/completions + tools 参数）

**内部接口（AI 权限，可重构）**：`(client, cfg, ...)` 签名族、fit_context、
_parse_plan 降级契约、_execute_subtask_verbose。

## 8. Design Intent

- **必须稳定**：messages 结构与四角色语义、双注册表（schema/functions）、
  循环骨架（append→create→tool→append）、provider 抽象面
- **允许变化**：具体厂商与模型（改配置即换）；工具集（注册表新增不改动循环）；
  范式（【v0.4】Router 派发，新增内核不改入口）
- **必须隔离**：SDK 与端点细节锁死在 provider.py（create_client 唯一触点）；
  业务层不得直接 import openai

## 9. Constraints

Python ≥ 3.12（实测 3.14.2）；依赖最小化：openai、httpx、python-dotenv；
Windows 控制台 GBK → setup_utf8_console 统一 UTF-8；全部秘密走 .env。

## 10. State Machine

```
问答循环:  start → [llm_call → (tool_calls? → tool_exec → llm_call)*] → answer → REPL
Subtask:   pending → in_progress → done            （无失败态：超时靠固定文案兜底，见 F3）
【v0.4】Router:  user_input → Decision{react|plan, reason} → 派发对应内核
【v0.6】SubAgent: Lead 循环 --delegate(soul,task)--> 独立 SubAgent 循环（深度 1）
                 --最终结论--> 回填 Lead 的 tool 消息
【v0.7】会话生命周期: start(session_id) --> 每轮 QA 落库(messages 表)
                 --> 退出 --> archive(摘要→sessions 表)；--resume 从
                 messages 表重放 lead 侧 QA 骨架进内核上下文
```

## 11. Failure Model

| # | 故障 | 当前行为 | 演进锚点 |
|---|------|---------|---------|
| F1 | API 429/超时/断连 | 【v0.5 patch 已修】chat_completion 收口：瞬态错误（断连/超时/5xx）重试 3 次，确定性错误（429/401）快速失败；最终翻译为 LLMUnavailableError，入口兜底，REPL 不崩 | 稳定；长生成期间的进度体验靠流式输出（→5.6） |
| F2 | 超上下文窗口 | 【v0.8】两级：先过 L3 阈值压缩（中段→`[历史摘要]`），残余滑动裁剪；单条超窗 fail-fast | 5.2 预算分级 L1-L3 已闭环；裁剪前落 Memory（5.3 已落） |
| F3 | Subtask 达到内部迭代上限 | 返回"[步骤 N] 未完成"文案 | Plan 无失败态，下游 Synthesizer 不知情 |
| F4 | 模型输出非合法 JSON plan | 三级降级 → 单任务 plan | 稳定（防御性代码范本，图书素材） |
| F5 | 工具内部异常 | 广谱 except → 返回错误字符串给模型 | 稳定；可加错误分类 |
| F6 | 达到 max_iterations | 固定失败文案，不静默 | 稳定 |
| F7 | 【v0.5】bash 超时/非零退出 | 错误信息返回给模型（含 exit_code/stderr 截断），由它决定重试或放弃 | 稳定；错误分类可加细 |
| F8 | 【v0.5】用户拒绝确认 | 拒绝文案返回给模型（不抛异常），模型向用户复述或调整方案 | 稳定（HITL 最小形态） |
| F9 | 【审计轮】模型 tool_calls 的 arguments 畸形/被截断（finish_reason=length 高发，长参数任务尤甚） | parse_tool_arguments 解析失败 → 错误以 tool 消息回填，模型自行重试，循环不死 | 稳定（F5 同哲学：错误给模型不给异常） |
| F10 | 【审计轮】模型最终回答为 None/空字符串 | 各内核出口统一占位文案兜底（I7 非空回答） | 稳定 |
| F11 | 【审计轮】REPL 输入流 EOF / Ctrl+C | EOF 优雅退出；任务执行中 Ctrl+C 仅取消本轮，REPL 存活 | 稳定 |
| F12 | 【v0.7】recall 查询不可用（拆词后全 <3 字符 / FTS 语法字符 / 无 FTS 表的老库） | 三道兜底：短词显式提示；词包双引号短语查询语法免疫；OperationalError 或无 FTS 表降级 LIKE（多词 AND 同语义） | 稳定（单测覆盖三路） |
| F13 | 【v0.7】记忆库不可用（DB 文件损坏/磁盘满/锁死） | init_db 失败启动警告不阻断；各工具函数内部 except → 错误文案给模型；落库失败只警告不连累问答与退出 | 稳定（记忆是增值功能，不拦主流程） |
| F14 | 【v0.7】退出归档失败（摘要 LLM 断连/摘要为空） | archive_session 全程 try/except：警告打印、正常退出；空会话跳过不调 LLM | 稳定（单测覆盖失败与空会话两路） |
| F15 | 【v0.7 patch】LLM 断连/超时的报错文案被当作回答落库——失败伪装成 assistant 回答，--resume 时被重放、归档时被摘要污染 | 错误分支打印 + 回提示符，本轮不进历史不落库（与 Ctrl+C 取消同一纪律） | 稳定（代码审查确认；REPL 层人工冒烟） |
| F16 | 【v0.7 patch】--resume 启动校验链上 DB 损坏裸抛（session_exists 无自兜，F13 的"不拦主流程"在下一个调用点失守） | session_exists 自兜异常返回 False（损坏等价"会话不存在"）；load_messages 同款降级 | 稳定（损坏库回归单测） |
| F17 | 【v0.7 patch】单条消息超上下文预算（粘贴长文 / 窗口配置过小）触发 fit_context fail-fast，异常穿顶裸崩 REPL 且归档不执行 | 入口 dispatch 兜住 ContextWindowExceededError：可读提示 + 回提示符（fail-fast 保留在 provider 层，I3 不变）；【v0.8 patch】同场景前移一层——输入侧 pre-flight 在路由前拒绝（机制 15），F17 兜底保留给其余超窗路径（工具结果 / 内部消息） | 稳定（代码审查；REPL 层人工冒烟） |
| F18 | 【v0.7 patch】路由的 M1 LLM 调用窗口按 Ctrl+C——route 站在 dispatch try 之外，KeyboardInterrupt 穿顶崩 REPL | 路由并入本轮任务的同一个 try：断连/Ctrl+C 都只取消本轮（F11 纪律全覆盖） | 稳定（代码审查） |
| F19 | 【v0.8】压缩/恢复/归档三处的摘要 LLM 调用失败（断连/限流/超时重试耗尽）或返回空摘要 | 压缩处降级为"本轮不压缩"（滑窗兜底，压缩是优化不能升级成故障）；空摘要同待遇（拿占位符替换全部历史=销毁历史）；归档处维持 F14 纪律警告退出 | 稳定（单测覆盖断连与空摘要两路） |
| F20 | 【v0.8 patch】退出归档重试等待期的 Ctrl+C——KeyboardInterrupt 属 BaseException，archive_session 的 except Exception 接不住，穿透后裸 traceback 崩出（数据无损：骨架已实时落库） | main 出口 exit_archive 收掉取消信号：打印提示安静退出；F14"归档失败不拦退出"纪律不变 | 稳定（单测：假客户端抛 KeyboardInterrupt，取消提示 + 骨架无损） |
| F21 | 【v0.10 patch】退出归档摘要无输出上限——推理模型（glm-5.3-flash）的思考 token 计入 completion，"200 字以内"软约束压不住：实测归档 completion=3094 tok、耗时 57s，用户感知"/q 又慢又贵"；同时违反 L3 余量数学"输出数百 token"的设计假设 | chat_completion 增加 max_tokens 协议透传（None = 端点默认）；共享摘要器 SUMMARY_MAX_TOKENS=1500 封顶（摘要目标 ~300 tok 的数倍给思考留余量）——一个修复点三个消费点受益；截断/空摘要走既有 F19 降级 | 稳定（单测：透传断言 ×2——摘要调用带 SUMMARY_MAX_TOKENS；chat_completion 传了就到 create、不传就不出现该键） |
| F22 | 【v0.13】install 源不可达/损坏（git clone 断连、zip 损坏、目录里没有 SKILL.md） | staging 先行：下载/解压到临时目录，扫描确认有货后才落位 skills/；失败清理 staging + 显式报错（clone 失败附"可换镜像或用本地 zip 兜底"提示），不留半成品 | 稳定（单测：本地路径 clone 成功路 + 空目录/坏 zip 失败路——git clone 本地路径离线可测） |
| F23 | 【v0.13】skills/ 内单个 SKILL.md 损坏（frontmatter 坏 / 空 / 非 UTF-8） | list_skills 跳过该条 + 警告一行，其余 skill 与启动主流程不受影响（宽容解析 I22）；load_skill 对损坏文件返回错误文案给模型（F5 同哲学） | 稳定（单测：坏文件矩阵——坏 YAML/空文件/非 UTF-8 各一路 + 好邻居不受牵连） |
| F24 | 【v0.13 审计轮】绝对路径内嵌 `..` 的沙箱逃逸——Path 构造不折叠 `..`、relative_to 是纯词法前缀匹配、`_resolve_path` 只对相对路径 resolve：形如 `ws\sub\..\..\secret` 的路径能骗过校验，OS 层 open 时才真正解析（读写双向越界；v0.5 起潜伏，v0.13 的 allow_skills 把攻击面扩到 skills/ 前缀分支） | `_resolve_path` 无条件 `.resolve()`（非严格模式：纯词法折叠 + 符号链接展开）；三个文件工具的沙箱校验前移到存在性检查之前——顺带封死"不存在 vs 越界"报错差异构成的区外布局探针 | 稳定（单测：`..` 逃逸读/写/skills 前缀变体三路全拦 + 检查顺序断言——区外不存在的路径必须报"越界"而非"不存在"） |
| F25 | 【v0.13 审计轮】SKILL.md IO 层不可读（同名目录/权限）裸抛 OSError——解析只接 UnicodeDecodeError，一个名为 SKILL.md 的目录就够让 list_skills 带崩启动；另 Windows 记事本 BOM 使首行变 "﻿---"，frontmatter 检测失明 | OSError 归入 SkillParseError（"永不抛除 SkillParseError"的宽容契约重新成立）；解码改 utf-8-sig 剥 BOM；frontmatter description 设 1024 上限（常驻 system prompt 的内容不吃穿预算） | 稳定（单测：目录冒充 SKILL.md 抛 SkillParseError；BOM 文件 frontmatter 照常识别；0 字节文件合法；desc 截断） |
| F26 | 【v0.13 审计轮】installer 裸异常通道 + --force 半成品窗口：copytree/extractall 的 OSError 直接穿顶；落位是"整树删旧 → 拷新"，中途失败旧技能已毁；根目录即技能的仓库把 .git/ 整个拷进技能目录 | 落位改两步：新内容先拷进 staging 的 .part（ignore 剥 .git）→ 旧内容挪进 staging → 改名归位，归位失败把旧内容搬回（覆盖通道不丢旧）；全部 IO 失败收进 ✗ 报告行（F5）；git 通道补 ssh:///git:// 识别、git 缺失与 stderr 解码处理；可用清单 = 可装载清单（名字非法/超 64 不装也不列） | 稳定（单测：.git 不落位 / force 落位失败旧内容回滚 / 失败无 .part 残骸 / 长名拒装 / ssh 路由 / git 缺失提示） |
| F27 | 【v0.13.1】迭代硬上限对小步任务过紧——live 冒烟：技能学习型任务导航+读文档吃掉 5 轮，cap=10 时真正干活的链在第 10 轮被腰斩（解析脚本写完没来得及跑） | 默认上限 10→20（.env MAX_ITERATIONS 可配不变）；剩 3 轮注入一次 user 角色收尾提示——硬上限只兜底，预算管理靠提醒；小 cap（≤5，单测惯用）不注入，既有用例的 messages 形状不变 | 稳定（单测：注入时点=第 cap-2 轮 / 只注入一次 / 小 cap 豁免 / 三处默认值对齐） |
| F28 | 【v0.13.1】read_file 默认 100 行把 150 行的技能说明书拆成两轮读（"还有 N 行未读取"纯浪费一轮迭代） | 默认 100→400，防误读大文件的 500 硬上限与显式 max_lines 语义不变 | 稳定（单测：说明书一轮读全 / 超 400 拆分提示 / 500 封顶不变） |
| F29 | 【v0.13.1】bash 成功但零输出无任何线索——Windows cmd 吞掉多行 python -c 与嵌套引号参数，模型只看到 exit 0 + 空，只能盲猜改道（live 冒烟 iter9 静默失败烧掉一轮） | exit 0 且 stdout/stderr 全空时追加恢复路径提示（"写脚本文件再执行"）；有输出与非零退出的原路径文案不变；不替模型下结论（mkdir/cp 成功本就静默） | 稳定（单测：空输出带提示 / 有输出不带 / 非零退出不带） |
| F30 | 【v0.13.1】读后外部修改无检测——write_file 盲写会覆盖他人改动（对照 Claude Code 源码同款机制：记录工具调用前文件系统状态，仅针对写操作） | read_file 记录 (mtime_ns, size) 快照；write_file 写前对账，命中变更/删除即拒绝并给恢复路径（重新 read_file 再写）；写入成功刷新快照（二连写不误报）；从没读过的文件不设门槛。已知边界：bash 改文件追踪不到（注释留档） | 稳定（单测：拒绝盲写 / 重读过关 / 写后不误报 / 新文件直写 / 读后被删拒绝） |
| F31 | 【v0.13.1】连续拒绝死循环只靠模型自觉——拒绝文案有引导但无升级机制（对照花叔《源码解析》第 5 章熔断：出问题时优雅降级而不是卡死） | 软熔断：确认门拒绝与危险命令内核拦截连续计数，≥3 次拒绝文案升级为"停止重试同类操作，向用户说明目的并询问"；任何一次放行的执行清零计数。硬熔断（跳过确认门自动拒）明确不做——守住"每次拒绝用户都在场"的 HITL 底线 | 稳定（单测：3 次起升级 / 成功清零 / 内核拦截也计数且不触达确认门） |
| F32 | 【v0.13.2】会话标识不可读且无处可查——8 位随机 uuid 无法记忆，历史会话 id 只能手工 sqlite3 查库，--resume 输错一位静默回退新会话（制造"恢复成功"假象） | sessions 加 alias 列（init_db PRAGMA 检查幂等迁移老库 + UNIQUE 索引防重名，NULL 不去重）；/rename 起名（校验三关/重名报错指出占用者/改名释放）；/sessions 报表（id/别名/时间/消息数/归档状态，当前会话标 *）；--resume 经 resolve_session 认 id 或别名（先精确 id 后别名——别名撞 id 时 id 必赢），未找到显式告知 + /sessions 出口。LLM 自动起标题不做（烧 token 不可预测）；模糊匹配不做 | 稳定（单测：老库迁移 / 校验与重名 / 改名释放 / 首消息前改名不被冲掉 / id 优先 / 列表字段与 limit / 处理器输出 / resolve 注记文案） |
| F33 | 【v0.13.3】启动横幅只报环境不报开关——沙箱/审批/输出/迭代/压缩/技能/扩展七个可变开关的状态散落在 .env 与各命令里，启动时无处核对（用户反馈"启动时候显示开关状态"） | main._print_startup 收拢横幅+面板+警告为可单测单元；面板只收**变量开关**且现场读各自事实源（投影哲学，/sessions 同款）——内核危险命令守卫是常量，刻意不进面板（常量进状态面板制造"它也可调"的错觉）；compaction._threshold 转正公开 threshold()（跨模块取值不翻 _ 前缀私有名），maybe_compact 同名参数改 ratio（参数遮蔽函数后 None() 直接 TypeError——转正时最险的暗礁）；tools.approve_state() 结构化 (档位, 来源) 二元组，与 get_auto_approve 长句分工 | 稳定（单测：七项渲染 / 沙箱未设标记+警告并存 / 审批两来源与多级别拼接 / 别名上横幅 / 空技能目录=0 / approve_state 契约 / threshold 公开名+ratio 签名） |
| F34 | 【v0.13.4 复审】面板测试有环境依赖却自称没有——七项渲染用例断言 压缩=0.9（默认值）但没摘 COMPACTION_THRESHOLD，而 .env 若配了该键，tools 导入时的 load_dotenv 会把它带进 os.environ，用户机器上测试红、代码无辜（与"不依赖开发者机器 .env 现状"的自家声明直接相悖） | test_v13_3 新增 _unset_env 夹具（临时摘键、无条件还原），七项渲染用例显式钉住默认值前提；文档声明自此与测试事实一致 | 稳定（复审确认：断言前提显式化，无新增用例——前提属于既有断言） |
| F35 | 【v0.13.4 复审】main.py 死导入：v0.13.4 拆分后 `import runtime` 在 main 已无使用点（refresh_skills_snapshot 随 /skill 迁去了 commands.py），注释还写着"技能快照刷新"——指向已迁走的职责 | 删除该 import 行（main 对 runtime 的真实依赖只剩 from-import build_system_prompt，分层断言的 import 边不受影响）；拆分类提交的收尾检查项：迁走的函数在原文件留下的 import 要回头扫一遍 | 稳定（复审确认：grep `runtime\.` 在 main 零命中后删除） |
| F36 | 【v0.13.4 复审】附录 C 自称"全量清单"却漏登 3 处——正着登记（写者视角想不全）漏掉 skills.SKILLS_DIR（同 WORKSPACE_ROOT 类：import 捕获、测试直改+还原）、tools._CURRENT_AUTHOR（subagent.delegate 进出写、remember/recall 读）、lineedit._current_watcher（watcher 启停写、suspended() 读） | 反向对账：ast 扫描全部现役模块的模块级赋值（区分真可变状态与初始化后只读的伪常量），拿扫描结果反查登记表——补 18/19/20 三行，"17 处"→"20 处"；复审方法论入 ReleaseNotes：自称全量的清单必须反向对账 | 稳定（复审确认：扫描器二跑零漏登，登记表与代码事实一致） |
| F37 | 【v0.14】LLM_CONTEXT_WINDOW 配非法值 → int() 裸崩 traceback（v0.3 起潜伏）——坏配置得到的是崩栈而非人话 | 窗口解析收敛到 _window_for（单档案与多档案共用），非法值显式告警后按注册表/兜底解析（MAX_ITERATIONS/COMPACTION_THRESHOLD 同款纪律）；档案体系顺延同哲学：非法档案名告警跳过、坏档案警告跳过不拦启动（I16）、全部不可用才 RuntimeError 指路 .env.example | 稳定（单测：单档案非法窗口回退注册表 / 坏档案跳过+警告 / 全坏 RuntimeError / 非法档案名跳过） |
| F38 | 【v0.14 诊断】.env.example 模板的 MiniMax 国内域名写过期值 api.minimaxi.com（第三方旧资料的说法）——用户按模板配 mini 档后 API 调用报错；同页窗口值 196608 也是查证前的印象值（官方实为 204,800）。教训与 F21"验证外部 API 引用"同源：第三方教程会过期，官方文档是唯一可信源。live 排错当日三层连破收官：嵌合域 api.minimaxi.cn（TLS 握手失败）→ 按量 Key 打 M2.7/M3 报 402、打订阅专属 M3.1 报 400 unknown model——最终根因 = key 类型拿错（「接口密钥」页按量 Key ≠「订阅管理」页订阅 Key）；订阅制三关 = 域名 + Key 类型 + 模型白名单 | 查证官方国内文档站 platform.minimax.cn 后同修：模板域名改 `https://api.minimax.cn/v1`（并注明 key 区域锁 + Key 类型 + 模型资格三重提醒）；MODEL_REGISTRY 登记 MiniMax 全系（M2.x=204,800、M3/M3.1=1M——注册表诚实原则的另一面：查证了就该登记，LLM_MINI_CONTEXT_WINDOW 随之可选）；素材库 5.6 实测事实重写 | 稳定（单测：v14 fixture 值同步，211 项双跑全绿；域名与配置类修复无代码路径变化；/model mini 已 live 实测通过） |
| F39 | 【v0.15.2 复审】REPL 退出汇合点不设防——`stop()` 里 taskkill 子进程调用是全函数唯一没捕 `TimeoutExpired` 的 subprocess 调用（两个 `wait(timeout=3)` 都捕了，防线不对称），taskkill 自身挂死（杀软扫描等）即超时穿出 → `manager.shutdown()` 半途中断 → sessions/_routes 永不清空（幂等失效）+ 跳过 session_end 与 Goodbye；main 的 `mcp.shutdown()` 亦是裸调用，任何穿出都同时吞掉告别语。同轮小修：`effective_max_iterations` 对 '-20'/'0' 静默放行——run_react range 空转，零 LLM 调用还报"达到 -20 轮上限"假回答 | taskkill 捕超时回退 `p.kill()` 直杀（与 POSIX 分支 terminate→kill 对称）；单 server 清理失败收拢进 `shutdown()` 返回值、不拦其他 server（与"单 server 启动失败不拦接入"对称），打印归 main（mcp 层无 print）；main 汇合点 try/except 兜底（Ctrl+C pass、Exception 告警）Goodbye 必达；MAX_ITERATIONS 非正整数告警回退 20（F37 同款）；顺带把 VERSION/CLIENT_INFO 双源一致性从注释约束转正为测试 | 稳定（红态实证：新测试先对旧代码证 FAIL 再修转绿——shutdown 幸存 / taskkill 超时回退 / 版本双源 / '-20' 告警；262 项双跑全绿） |

## 12. Invariants

任何实现不得违反；每条附验证方式：

| # | 不变量 | 验证 |
|---|--------|------|
| I1 | assistant.tool_calls 与 tool 消息按 tool_call_id 同生共死；fit_context 裁剪不得拆对 | 单测（已有 T2 覆盖） |
| I2 | fit_context 返回的首消息角色必须与输入首消息一致（system 前缀不可丢） | 单测 T4 |
| I3 | 单条消息超预算必须 fail-fast（ContextWindowExceededError），不得静默截断 | 单测 T3 |
| I4 | 循环终止必产出显式结果：最终回答或"已达最大迭代次数"，不得静默 None | 代码审查 + AC2 |
| I5 | planner 对任何输入返回合法 plan（≥1 子任务） | _parse_plan 单测 |
| I6 | 【v0.4】Router 任何解析失败兜底 mode=react，reason 说明兜底原因（v0.16 精确化：兜底语义只属于 auto 档——/route 或 ROUTE_MODE 固定内核时跳过判别，解析失败/拿不准轮不到兜底） | 单测 |
| I7 | 【v0.4】两内核对任何输入的最终回答必须是非空字符串 | AC6 |
| I8 | 【v0.5】沙箱逃逸不得发生：文件写/执行类操作的目标必须在工作区内（校验失败直接拒绝，不产生部分写入） | 单测（越界路径拒绝） |
| I9 | 【v0.5】危险操作未经确认不得执行：execute 级恒需人工确认，AUTO_APPROVE 对其无效；拒绝路径不得执行、不得抛异常。【v0.10 精确化】（先例同 I12 改写）execute 不可被**静默**免确认——豁免三要件：显式命令（/approve all）+ 醒目警告 + 仅本会话有效（重启回 .env 默认）；.env 白名单永远豁免不了 execute；危险命令清单（内核 check_dangerous）在确认门之前生效、任何档位都拦 | 单测（四态档位矩阵 × read/write/execute；危险命令确认门前拦截、confirm 不触达；/approve all 下 rm -rf / 仍拦） |
| I12 | 【v0.6】递归深度硬性 = 1：SubAgent 的工具表在任何白名单配置下都不含 delegate。【v0.9 改写】深度公式：深度 d 的 Agent 拥有 delegate 当且仅当 d < MAX_SUBAGENT_DEPTH（默认 2，最小钳到 1）；超出深度的白名单声明同样裁掉；白名单双防线（schema 裁剪 + execute_tool 硬校验）同时生效 | 单测（深度矩阵：MAX=1/2 × 各深度；白名单写了也剔除；MAX=1 时与 v0.6 行为一致） |
| I13 | 【v0.7】长期记忆全角色共享一张表，每条必带 author 溯源：Lead 记的 author='lead'，SubAgent 干活期间记的 author='subagent:<名字>'（delegate 挂载/还原） | 单测（author 跟踪切换） |
| I14 | 【v0.7】存档 ≠ 回灌：messages 表全量落库（含 SubAgent 过程，agent 列标记），但 load_messages 只返回 lead 侧 QA 骨架；SubAgent 上下文不自动注入记忆（需要时自己 recall）。【v0.8 精确化 → 存档 ≠ 全量回灌】压缩投影也不回写：compaction 的 `[历史摘要]` 替换只在内存生效，不落库不改存档，下次 resume 从全量重来 | 单测（subagent 消息不出现在重放中 + include_memory 投影 + 压缩后 DB 行数不变） |
| I15 | 【v0.8】压缩切分点必须落在非 tool 消息上：输出序列中每个 tool 结果都能在前方 assistant.tool_calls 找到凭证、每个调用都被应答（I1 在压缩路径的延伸） | 单测（四种 keep_tail 下 _pairing_ok 全过） |
| I16 | 【v0.9】内核存活：扩展的 setup() 或任一事件回调抛出任何异常，内核不得崩溃——setup 失败跳过该扩展并告警；回调异常降级为 notify 并告警一行，原流程继续 | 单测（setup 崩 / callback 崩，工具照常执行、回答照常产出） |
| I17 | 【v0.9】扩展注册原子性：register_tool 成功后 TOOL_SCHEMA / TOOL_FUNCTIONS / TOOL_PERMISSION 三表同见同名工具；permission 缺省 "execute"（默认最严，安全侧失配） | 单测（注册后三表同查同名 + 缺省权限断言） |
| I18 | 【v0.9】block 必须有反馈：ExtensionBlock 的 reason 必须送达该看见的一方——tool_call 拦截 → reason 作为工具结果回模型；before_llm_request 拦截 → reason 作为本轮回答；不得静默吞掉（F8"拦截必须给模型可消化的反馈"的制度化） | 单测（两条 block 路径各自收到 reason 文案） |
| I19 | 【v0.9】recall 结果必须带来源标签：【记忆】与【会话摘要】可分辨，摘要条目含 session_id 与日期——出处不明的检索结果不可采信 | 单测（双来源命中各带标签；无摘要会话不出现） |
| I20 | 【v0.10】会话内 system prompt 前缀稳定：环境块与热记忆快照只采一次（首条请求时刻），此后构建结果逐字相同——中途 remember、跨分钟边界都不得改变前缀（provider 前缀缓存命中的前提）；SubAgent 的 include_memory=False 不读也不写记忆快照（先启动不得把空前缀固化） | 单测（两次构建全等 + reset 后重采到新偏好 + SubAgent 不固化记忆快照） |
| I21 | 【v0.13】skills/ 是唯一安装态：安装清单与目录扫描一一对应，无注册表、无配置残留——删文件夹即卸载，/skills 列表永远反映磁盘事实 | 单测（install 后 list_skills 可见；手删目录后 list_skills 消失，无残留） |
| I22 | 【v0.13】宽容解析不崩：单个 SKILL.md frontmatter 损坏只影响自己（跳过 + 警告），其余 skill 与启动流程照常；未知字段静默忽略；name 缺省 = 目录名、description 缺省 = 正文首行 | 单测（坏文件矩阵 + 好邻居不受牵连 + 缺字段缺省值断言） |
| I23 | 【v0.13】渐进式披露底线：注入 system prompt 的技能段只含 name+description 元数据；SKILL.md 正文必须经 load_skill 显式装载后才进上下文 | 单测（技能段不含任何 skill 正文片段 + load_skill 返回正文） |
| I24 | 【v0.13】load_skill 只出 skills/：name 参数校验（对齐 soul.py 路径注入防护），拒绝空名/`..`/绝对路径/路径分隔符；只返回 skills/<name>/SKILL.md 内容 | 单测（注入攻击矩阵：../、绝对路径、嵌套路径各一路拒绝） |
| I25 | 【v0.13】捆绑脚本无特权：skills/ 内脚本执行必经 bash 确认门与危险命令清单，安装不授予任何执行豁免——"安装放行知识，不放行执行" | 单测（skills/ 路径不出现在任何豁免清单 + 确认回调照触达） |
| I26 | 【v0.13】install 只增不覆盖：目标目录已存在 → 拒绝并提示 --force；--force 是唯一覆盖通道，覆盖前不删除旧内容直至新内容就绪 | 单测（冲突拒绝文案 + --force 覆盖成功） |
| I27 | 【v0.13】skills/ 前缀例外仅限 read 级：_ensure_in_workspace 的放行只作用于 read 级工具；write/execute 类目标路径校验不豁免 | 单测（read_file 读 skills/ 放行 + write_file 写 skills/ 拒绝 + 权限表核对） |
| I28 | 【v0.15】管理面不静默：本版新增的 /mcp 管理命令与连接失败必须有可见输出（对空配置、连接失败的 server、未知名称都返回文案）——循环侧的 I4（终止必产出显式结果）不覆盖管理面，本版补位 | 单测（test_status_report_empty 空配置文案 + test_status_report_lists_failed_server failed 行与未协商详情 + test_status_report_lists_servers_and_tools 内 status_report("ghost") 未知名文案） |


## 13. Acceptance Criteria

人持有验收权；全部固化进可重复执行的冒烟脚本（产 Evidence Package）：

| # | Given | When | Then |
|---|-------|------|------|
| AC1 | 新旧配置键并存 | load_provider_config | LLM_* 优先；窗口三级解析各命中一例（env / registry / 8192） |
| AC2 | 默认配置 | 输入"列出当前目录的文件" | 触发 list_dir；最终回答包含至少一个真实文件名 |
| AC3 | 默认配置 | agent.py 同输入 | Planner/Executor/Synthesizer 三阶段日志齐全；回答非空 |
| AC4 | LLM_BASE_URL=通用端点 | 同 AC2 | 请求以 429/1113 失败（计费边界实证，可随时复现） |
| AC5 | LLM_CONTEXT_WINDOW=250 | 同 AC2 | 横幅显示 250；请求不 crash（服务端真实窗口兜底） |
| AC6 | 【v0.4】计划型输入 / 简单问答 / Router 输出损坏 | 入口派发 | 分别 → plan / react / react 兜底；最终回答非空（I6/I7） |
| AC7 | 【v0.4】任意入口 | 构建首轮 messages | messages[0] 为 system 且含当前日期；TOOL_SCHEMA 中无 get_current_time |
| AC8 | 【v0.5】bash 工具 | 确认 y / 确认 n | y：命令执行，exit_code/stderr 回填模型；n：不执行，拒绝文案返回模型且模型不复述命令原文之外的内容 |
| AC9 | 【v0.5】write_file | 工作区内路径 / 工作区外路径 | 区内：确认后写入成功；区外：直接拒绝（沙箱边界，不经确认环节） |
| AC10 | 【v0.6】注册后 Lead 收到专项任务 | Lead 调 delegate(soul, task) | SubAgent 以独立上下文执行并回传最终结论；Lead 汇总出非空回答；全程一个共享 client |
| AC11 | 【v0.6】带白名单的 Soul | 检查 SubAgent 工具可见性并尝试未授权调用 | schema 只含白名单工具；execute_tool 对白名单外调用返回"无权"文案 |
| AC12 | 【v0.7】默认配置 | 会话内"记住，我的服务器是 Ubuntu 24.04"，退出重启后 --resume 同会话问"我的服务器什么系统" | 重启后 recall 命中该条（含 author 与日期）；resume 横幅显示恢复条数 |
| AC13 | 【v0.7】已有历史会话 | `python main.py --resume <id>`（存在 / 不存在的 id） | 存在：历史 QA 重放进 react/planner 上下文，本轮回答衔接前文；不存在：显式告知并开新会话（不静默假恢复） |
| AC14 | 【v0.7】任意工具返回超长结果（>4000 字符） | execute_tool 收口 | 出口结果含"已截断"标记且长度有界（bash 本地 2000 更严）；10 轮循环体积上界可计算 |
| AC15 | 【v0.8】小窗口 + 长历史（est 超过 threshold×budget）：继续对话 / --resume / 单轮内多次工具往返 / 压缩 LLM 断连 | 各触发点继续执行 | 中段替换为 `[历史摘要]` 占位且最近消息原样保留（tool 配对完整）；模型下次调用看到占位消息；失败轮降级不压缩照常回答；DB 存档行数不变（压缩不落库） |
| AC16 | 【v0.9】extensions/ 目录不存在或为空 | 启动并完成一轮问答 | 启动正常，行为与 v0.8 完全一致（零扩展 = 零开销）；钩子注册表为空 |
| AC17 | 【v0.9】示例扩展 guard.py 已加载 | bash 命令含禁止模式 / 正常命令 | 禁止：命令不执行，模型收到拦截 reason 文案（I18）；正常：照常执行 |
| AC18 | 【v0.9】MAX_SUBAGENT_DEPTH=2 | Lead 派 pm、pm 派 analyst | 三层链路跑通；author 链 = subagent:pm>analyst；analyst（深度 2）工具表无 delegate；MAX=1 时行为与 v0.6 完全一致（回归） |
| AC19 | 【v0.9】已归档会话的摘要含关键词 X | recall("X") | 结果含【会话摘要 session=… 日期】标签命中；无摘要会话不出现；记忆命中带【记忆】标签（I19） |
| AC20 | 【v0.10】同一会话连续两轮对话（跨过分钟边界，中途 remember 过偏好） | 对比两轮请求的 system prompt | 逐字相同（I20 快照）；[llm] 行的 cache= 值随端点命中可见；reset_prompt_cache 后重采到新偏好 |
| AC21 | 【v0.10】REPL 执行 /status | 查看装载状态 | 报出已加载扩展、事件钩子归属、工具名 ← 来源（core/builtin/扩展名）· 权限、souls 花名册与 MAX_SUBAGENT_DEPTH |
| AC22 | 【v0.10】/approve all 生效后执行 bash | 无害命令（echo）/ 危险命令（rm -rf /） | 前者免确认直接执行且本轮内不再弹确认；后者仍被内核危险层拦截（文案带命令原文与命中理由），confirm 回调不触达；重启后档位回 .env 默认 |
| AC23 | 【v0.11】REPL 执行 /quiet on 后跑一轮带工具调用的任务，再 /quiet off | 观察两轮输出 | 安静轮：无工具结果正文与 [iter] 行，只有 `· 工具名(参数摘要) ⏱` 摘要行、[llm] 紧凑对账行与 [done]；详细轮恢复完整观测行（v0.10 行为）；AGENT_QUIET=1 启动则默认安静（仅本会话开关，重启回 .env 默认） |
| AC24 | 【v0.12】有内容的会话 | 执行 /q 计时观察退出 | 瞬时退出（无 LLM 调用），打印"骨架已存档，摘要未生成"提示，sessions 表该会话 summary 为 NULL；随后 --resume 同会话执行 /archive → 摘要落库、recall 可召回 |
| AC25 | 【v0.12】`python main.py "任务"`（及 `echo 任务 \| python main.py`） | 观察执行与退出 | 跑一轮即退不进 REPL；QA 骨架落库；默认无摘要 LLM 调用；--archive 时退出前归档；--resume 与 question 可组合 |
| AC26 | 【v0.12】终端对话模式 | ↑/↓ 翻历史、←→ 编辑回车提交；任务执行中双击 ESC | 历史可回取可编辑（含 --resume 恢复的历史输入）；双击 ESC 触发"本轮任务已取消"，REPL 存活与 Ctrl+C 行为一致；非 TTY 环境自动降级 input() 不崩 |
| AC27 | 【v0.13】skills/ 有示例 skill | 启动构建 Lead 与 SubAgent 的 system prompt | 两者都含"可用技能"段（仅 name+description，无正文片段——I23）；skills/ 为空/不存在时优雅为空不报错 |
| AC28 | 【v0.13】任务匹配某 skill | 模型调 load_skill(name) | 正文进上下文，后续行动有据可依；/skills 报表命中计数 +1；load_skill 调用可被 extensions 钩子观测（走标准三表注册） |
| AC29 | 【v0.13】`--install-skill <本地目录/zip/git URL>`（离线测试用本地路径 clone） | 安装并观察 | skills/<name>/ 落盘；打印 name+description 清单 + "先审计再用"提醒；同一 REPL 会话内下一轮 /skills 即可见（装完重扫元数据）；同名拒绝提示 --force，--force 覆盖成功 |
| AC30 | 【v0.13】skills/ 混入坏文件（坏 YAML/空/非 UTF-8） | 启动 + load_skill 该条 | 启动警告一行，其余 skill 照常注入与加载（I22/F23）；load_skill 对损坏条目返回错误文案不抛异常 |
| AC31 | 【v0.13】模型经 read_file 读 skills/ 下 reference / write_file 写 skills/ / bash 跑 skills/ 内脚本 | 观察三条路径 | read 放行（可信只读路径 I27）；write 直接拒绝（沙箱边界不经确认）；bash 照弹确认门，拒绝即不执行（I25——脚本无特权） |
| AC32 | 【v0.13】load_skill 收到 `../xxx` / 绝对路径 / 空名 / 跨 skill 目录路径 | 调用 | 全部拒绝并返回可消化文案（I24 注入矩阵）；不泄露文件系统结构 |
| AC33 | 【v0.14】.env LLM_PROFILES=glm,mini（各档案键齐备） | /model 无参 / /model mini / /model ghost / `--model ghost` 启动 / 不设 LLM_PROFILES 启动 | 无参列表 * 标当前档（只显模型名，绝不显 key）；/model mini 后下一轮 [done] 尾标 mini、面板模型项同步；ghost 在 REPL 列出可用清单后回提示符、在 CLI 打印后退出（不静默回退）；压缩摘要始终走启动默认档（/model 不改变摘要调用去向）；不设 LLM_PROFILES 时行为与 v0.13 完全一致（单档案 default） |
| AC34 | 【v0.15.1】REPL 中 /banner（先 /quiet on 再调） | 调用 | 输出横幅行 + [switches] 八项 + 沙箱警告（如有），与启动输出同一渲染（startup_panel 单一投影）；输出档显示"安静"——现场投影非启动快照；无开机引导尾行 |
| AC35 | 【v0.15.2】启动观察启动画面（REPL/单发通用） | 启动 | 输出以 STARTUP_LOGO 幕布开头（ANSI Shadow "AGENTKEEL"，6 行大字 + 76 列底边横线），启动信息与横幅/面板全部在其后；/banner 重看不带 LOGO；LOGO 全串 GBK 可编码（回归测试钉住） |
| AC36 | 【v0.16】REPL 中 /route plan 后提交任务 | 调用 | [router] 行 mode=plan 且 reason 标注手动来源；跳过 M0/M1 判别零 LLM 判别开销（哨兵 client 反证）；面板 路由=plan(手动)、hint 提示 /route auto 切自动判别；/route auto 打开自动判别（v0.17 patch 精确化：默认档改 react，auto 不再是恢复目标——未设 ROUTE_MODE 时清挡后生效档为 react(默认)，M0 格式 reason 需显式 ROUTE_MODE=auto）；ROUTE_MODE 坏值回退默认档 react 且面板出警告行 |


## 14. SLO

N/A。单用户教学项目无可靠性目标。自设约束：冒烟套件可重复、单轮 < 60s
（耗时由网络主导）。

## 15. Verification

三层：① 单测（provider 纯函数：fit_context T1-T4、_parse_plan、配置键解析、
【v0.4】Router 判定与兜底、【v0.5 patch】chat_completion 重试与异常翻译——
假客户端注入故障、参数解析防护、【v0.6】Soul 解析/工具过滤/深度 1/delegate
端到端——假客户端剧本、【v0.7】记忆闭环/author 溯源/注入预算与投影/会话
存档重放/归档失败容忍/L1 收口——临时 DB 全离线、【v0.8】共享摘要器形状/
触发与不触发/切分配对（I15）/F19 降级/阈值 env/压缩不落库（I14）/run_react
集成——录制客户端断言"模型实际看到了什么"）；② 冒烟脚本（AC1-AC6，
脚本化产出 Evidence）；
③ 人工 REPL 观察（教学演示本体）。无 CI（本地运行）。

**版本收尾四步**（2026-10-09 审计轮后固化。教训：v0.5 提交时 14 项单测全绿，
线上实测仍连爆 2 个 bug——单测证明代码符合写出的预期，实测才检验预期本身）：
① 全量离线单测通过；② AC 逐条对照执行（live 项人工跑，必须含**默认配置
路径**——.env 原样跑一遍基础问答，白名单/沙箱等配置组合不许只测测试里
set 的那套）；③ 边界自查：本版新增的每个外部交互（网络调用/子进程/确认
交互）逐一过"超时？断连？畸形输入？拒绝？"四问，命中即补 §11 故障表；
④ ReleaseNotes 与 SPEC 同步后再 commit。

## 16. Deployment

N/A 教学项目：git clone → 配 .env → `python main.py` 即部署。两种
用法（v0.12）：无参数进对话 REPL；`python main.py "任务"` /
`echo "任务" | python main.py` 单发一轮即退（`--archive` 显式要摘要、
`--resume <id>` 续会话）。运维面
= .env 分组键（示例全集见 .env.example）：接入四键 LLM_*（v0.3，含 v0.9
LLM_TIMEOUT）；工具密钥 TAVILY_*/QWEATHER_*；循环 MAX_ITERATIONS；安全
AGENT_AUTO_APPROVE / AGENT_WORKSPACE（v0.5；【v0.10】运行中可经 /approve
off|write|all 做会话级覆盖——.env 是默认值不是天花板，豁免 execute 只此
一路且不落盘）；记忆 AGENT_MEMORY_DB
（v0.7）；压缩 COMPACTION_THRESHOLD（v0.8）；派生深度 MAX_SUBAGENT_DEPTH
（v0.9）；输出面 AGENT_QUIET（v0.11，安静模式默认档——运行中 /quiet on|off
会话级覆盖，与 /approve 同款".env 是默认值不是天花板"）。全部键缺省可跑，
显式配置是调优不是门槛。

## 17. Observability

现有全部可观测性：启动横幅（provider/model/context_window）、循环内 print、
冒烟输出。【v0.8】三层上下文观测——常显：chat_completion 收口打印 API 返回
的真实 prompt/completion token（事后真实值，与本地估算对账）；事件：L3 压缩
`[compact]` 行 / L2 滑窗 `[slide]` 行（触发原因 + 条数 + 前后 est，滑窗不再
静默）；按需：REPL 斜杠命令（注册表制，/help 的列表即注册表：/context
分门别类报表 / /q 退出；provider.context_report 纯投影，
分类判据 role+内容前缀，零额外状态；探针口径 system+history 与压缩触发同
视角）。【v0.10】成本与节奏观测——[llm] 行追加 cache=（端点上报的
cached_tokens，缓存命中率的直接对账单，缺省不打印）；iter 行 n/max +
进度条 + 已耗时（分母只有 max_iterations 可预测，不做 ETA）；工具行
⏱ 前缀、react 完成行与 main 每轮 [done] 总耗时（每层独立计时）；
/status 装载状态投影（扩展/钩子归属/工具来源/角色与深度）。
【v0.11】节奏与安静——LLM 调用期间的 Spinner 行内动画（帧轮换 + 已耗时
秒数，非 TTY 自动退化为静态一行）；/quiet 安静模式：折叠的只是屏幕投影
（工具结果正文、iter 行、LLM 调用行），对账行（[llm] token/cache）、
[done]、确认门与错误行永不折叠——事实源（messages）不受影响，模型照样
看到完整工具结果。【v0.12】输入面观测——行编辑器把"正在输入什么"
实时回显（含宽字符光标定位）；双击 ESC 中断打印与 Ctrl+C 同文案的
取消行（同一事件两种触发，观测不区分来源）；退出行明示"骨架已存档，
摘要未生成"（归档状态可观测，不静默省略）。
无 metrics/trace（诚实 N/A）。演进位：【v0.4】Router 的 reason
字段持久化 = 第一个评估数据源（→7.7 评测）。

## 18. Evolution

**顺序**：【v0.4】Router + 时间注入 ✅ → 【v0.5】bash / 文件编辑工具 + 7.2
最小安全门 ✅（bash 是首个危险工具，信任边界跃迁，图书素材）→ 【v0.6】
Soul 文件化 + SubAgent ✅（5.4 落地 Multi Role：souls/*.md 配置即角色，
delegate 派活，深度 1，register() = 7.6 Extensions 原型位；open question
"递归深度"的 v0.6 答案 = 硬性 1，多层团队留给 v0.7+）→ 【v0.7】记忆系统 +
预算 L1 收口 ✅（5.3 M1-M4 + 多角色记忆协调 + 5.2 L1："关掉终端还记得什么"）→
【v0.8】预算 L3 运行中压缩 ✅（5.2 L3："上下文满了怎么办"——共享摘要器
三消费点：react 循环内 / main 派发前含 --resume / 退出归档；阈值 0.9 可配；
失败降级 F19；压缩不落库 I14；记忆 forget 留待后续见 §2 不做清单）→
【v0.9】Extensions 正式化 + 多层 SubAgent + 归档摘要接入 recall ✅
（register() + execute_tool 收口 + confirm 回调注入已是其原型；
"递归深度"重开并以深度公式收官；捎带 LLM_TIMEOUT——详见下方设计定稿，
实现纪要见素材库 7.6；离线单测全仓 88 项全绿）→
【v0.10】成本/观测/环境认知/审批四件套 ✅（cache 快照 I20 + /status +
耗时进度 + 环境纪律 + /approve 与内核危险层 I9 精确化——详见下方设计
定稿；离线单测全仓 105 项全绿）→
【v0.11】输出工程：Spinner + 安静模式 ✅（等待动画 + /quiet 折叠刷屏
——详见下方设计定稿；离线单测全仓 112 项全绿）→
【v0.12】交互工程：退出解耦 + 行编辑 + 双击 ESC + CLI 单发 ✅
（详见下方设计定稿；离线单测全仓 126 项全绿）→
【v0.13】Skills 能力：开放标准兼容 + load_skill 专用工具 + installer
搬运工 ✅（2026-10-13 定稿并当日实现——详见下方设计定稿；同日审计轮
（对抗自查 + 两个独立复审代理）修复 F24-F26；离线单测全仓 10 套
166 项全绿）→
【v0.13.1】观察反馈补丁包 ✅（2026-10-13 当日——weread-skills live
冒烟失败解剖出的五项修复 F27-F31：迭代预算 + 收尾提示 / 读窗口 / 空
输出反馈 / 写前冲突检测 / 拒绝熔断；详见下方设计定稿；离线单测全仓
11 套 177 项全绿）→
【v0.13.2】会话可读性补丁 ✅（2026-10-13 当日——F32 别名 + /sessions
+ /rename + --resume 认别名；详见下方设计定稿；离线单测全仓 13 套
189 项全绿，pytest + standalone 双跑）→
【v0.13.3】启动开关面板 ✅（2026-10-13 设计、10-14 落地——F33 七项变量开关启动
一次看清 + threshold 转正 + approve_state；详见下方设计定稿；离线
单测全仓 14 套 196 项全绿，pytest + standalone 双跑）→
【v0.13.4】结构审计轮 ✅（2026-10-14——依赖方向断言测试 + 可变状态
登记表（SPEC 附 C）+ main.py 拆出 commands.py；详见下方设计定稿；
离线单测全仓 14 套 199 项全绿，pytest + standalone 双跑）→
【v0.14】命名档案制：多 LLM 配置 + /model 运行时切换 ✅（2026-10-14
批准并当日实现——LLM_PROFILES 多组端点 + /model、--model 切换"思考档"
+ 压缩摘要固定启动默认档（家务绑定）+ delegate 轮边界跟随；详见下方
设计定稿；离线单测全仓 16 套 211 项全绿，pytest + standalone 双跑）→
【v0.15】MCP 双代 stdio 客户端：.mcp.json 多 server 工具接入 ✅
（2026-10-15 设计批准并当日实现——探测-回退双代协商 + annotations
映射三级安全门 + /mcp 管理命令 + SubAgent 默认拒绝 MCP 工具；详见
下方设计定稿与设计文档；离线单测全仓 17 套 251 项全绿，pytest +
standalone 双跑）→
【v0.15.1】/banner 随时重看启动面板 ✅（2026-10-16 当日——startup_panel
共享渲染器 + MAX_ITERATIONS 解析收拢 (值,警告) 二元组 + VERSION 单一
事实源迁 commands.py；详见下方设计定稿；离线单测全仓 18 套 256 项
全绿，pytest + standalone 双跑）→
【v0.15.2】启动 LOGO + 退出告别语 + 复审加固 ✅（2026-10-16 当日——
ANSI Shadow "AGENTKEEL" 幕布（仪式与投影分流，/banner 不带大字）+
Goodbye! 三出口汇合告别语 + F39 退出汇合点三层防线（当版复审
Important）；详见下方设计定稿；离线单测全仓 19 套 262 项全绿，
pytest + standalone 双跑）→
【v0.16】/route 路由手动挡：范式选择权交还用户 ✅（2026-10-17 当日——
auto/react/plan 三档 + ROUTE_MODE 环境默认 + 面板第 9 项 + I6 精确化
（兜底只属于 auto 档）+ 附 C 第 26 行；详见下方设计定稿；离线单测
全仓 20 套 270 项全绿，pytest + standalone 双跑）。

【v0.15 设计定稿】✅（2026-10-15 批准并当日实现）：完整设计见
docs/superpowers/specs/2026-10-15-mcp-client-design.md（协议事实
基线 2026-10-15 自官方规范逐条核实，含来源清单）。教学定位与 v0.13
对仗：**Skills 讲知识无限，MCP 讲工具无限**——工具表不再硬编码，
server 进程自己声明工具、client 运行时发现并调用：
- **mcp.py 单模块，组装层 L2**：手写最小客户端不引入官方 SDK（D1，
  协议机制亲手写才讲得清）；load_tools 内部经 extensions.register_tool
  三表原子注册（与 subagent 同款：内置功能走扩展通道），execute_tool
  内核零改动（load_skill 同款先例：表内执行器委托外层）
- **双代 auto 三分支（D2，官方 Inspector 同款）**：每 server 独立协商
  ——探 server/discover（modern 盖章，3s 短超时）→ ①正常响应 =
  modern 会话（此后每请求 _meta 携带 protocolVersion/客户端能力/身份）；
  ②JSON-RPC 错误（规范旧 server 的 -32601）→ 回退 legacy；③超时
  （沉默的旧 server）→ 同②。legacy = initialize 三步握手
  （protocolVersion 报 2025-06-18 → 收 serverInfo/capabilities → 发
  notifications/initialized）；回退路径上迟到的 discover 响应由请求
  id 配对天然丢弃，无需对账
- **annotations 映射三级安全门（D5，从严默认）**：destructiveHint:
  true → execute（恒确认）、readOnlyHint:true → read（自动放行）、
  其余/无标注 → write（默认确认）——hints 不是保证，映射到的是确认
  档位不是信任本身，信任边界永远在 Host 的确认门与沙箱；无标注按
  write 而非未登记工具的缺省 execute：生态工具全不可豁免会废掉白名单
  语义。工具名命名空间化 `mcp__<server>__<tool>`（防撞名 + 模型从
  名字知来源）
- **tools-only 边界（D4）**：Resources / Prompts 不做——知识注入已有
  Skills 承担，Resources 与其重叠；server→client 的全部请求原语
  （sampling/roots/elicitation 等）一律 -32601 回绝
- **/mcp 管理命令 + 管理面不静默（I28 本版新增）**：无参 = server
  列表（协议时代/状态/工具数 + 每工具安全级别）；带名 = 单 server
  详情（握手结果/能力/stderr 环形缓冲尾部）；空配置、失败原因、未知
  名称都返回文案——循环侧 I4 不覆盖管理面，本版补位
- **SubAgent 默认拒绝 MCP 工具**：无白名单 soul 剥离 mcp__*（外部
  server 的工具面不可预知，放权必须显式）；soul 白名单显式写 mcp__
  名才放开（allowed_tools 硬校验天然兼容，幻觉调用照拒）
- **明确不做**：官方 SDK（对照素材不进代码）/ HTTP 传输与 OAuth
  （stdio only）/ Resources-Prompts 原语 / 断线重连（重启会话即可）/
  schema 固定税瘦身（素材库 5.9 挂账）/ server 工具变更跟随
  （tools/list_changed 不订阅）/ 自动分诊路由（v0.14 顺延，仍未排期）

【v0.15.1 设计定稿】✅（2026-10-16 批准并当日实现）：启动横幅被任务输出
冲走后无处核对开关与参数 → /banner 随时重看：
- **共享渲染器**：commands.startup_panel 收拢横幅+[switches]+沙箱警告，
  main._print_startup 变薄壳——/banner 与启动同一投影零漂移（v13_3 的
  八项渲染断言原样继承）；hint=False 省开机引导尾行
- **投影不是快照**：/banner 现场重读全部事实源（/quiet 换档立即反映）
  ——v0.13.3"面板是投影"哲学的直接延伸
- **解析收拢**：MAX_ITERATIONS → effective_max_iterations()（值+坏值警告
  二元组），启动与 /banner 同源；VERSION 单一事实源迁往 commands.py
  （渲染在哪版本在哪），mcp.CLIENT_INFO 注释随改
- **明确不做**：/banner 带参（无筛选需求）/ 面板常驻重绘（REPL 是顺序
  流，无常驻 UI 面）/ 历史快照对比（无快照存储，投影即现在）
- 测试：test_v15_1_offline.py 5 项；全仓 18 套 256 项全绿

【v0.15.2 设计定稿】✅（2026-10-16 批准并当日实现，含同版幕布修订）：启动
画面没有项目标识 → ANSI Shadow 大字 LOGO（用户从三个真实渲染候选中选定
AGENTKEEL 全拼一行版；ANSI Shadow 无小号，"小一点"靠减字母或拆行实现）：
- **仪式与投影分流**：LOGO 是启动仪式（一次性的），面板是状态投影——
  打印点在 main() 入口的 _print_logo（--install-skill 短路后；同版修订：
  用户实测反馈信息行混在大字上方很乱，幕布先挂、别名/extensions/mcp
  等启动信息全部落在其下），/banner 重看不带大字（查状态不是重演仪式）
- **常量含底边横线**：76 列 ─ 程序化生成、与大字等宽（同版修订：手数
  字符实写 72 被形状契约当场咬住——宽度由表达式声明，不靠眼睛），把
  大字与信息区分开
- **纯常量零降级**：全部制表符实测均可 GBK（cp936）编码、GBK 终端原样
  可显（复审更正：只有 ─ 在 strict GB2312 09 区，其余在 GBK A8 扩展区
  ——初版"全在 GB2312 09 区"声明失实），且启动即 setup_utf8_console()
  切 UTF-8——不写运行时编码降级分支；"GBK 可编码"是常量的声明，用
  回归测试钉住而非靠 review 眼睛
- **明确不做**：tagline 标语行（面板首行已有名字+版本）/ "Initializing..."
  假动画行（教学项目不做假进度）/ 单发与 REPL 差异化（两者都显示）
- **复审加固（当版复审，F39）**：退出汇合点三层防线——taskkill 超时
  回退直杀 / 单 server 清理失败不拦其他 server 与退出（失败清单随
  `shutdown()` 返回、main 打印）/ main 兜底 Goodbye 必达；
  MAX_ITERATIONS 非正整数告警回退（F37 同款）；版本双源一致性测试
- 测试：test_v15_2_offline.py 6 项（后三项复审加固）；全仓 19 套 262 项
  全绿

【v0.16 设计定稿】✅（2026-10-17 批准并当日实现，小补丁捷径）：范式选择
完全由 Router 说了算 → /route 手动挡交还选择权（用户按任务性质选：
短任务不付 M1 判别往返，明确多步直接 plan）：
- **三档与会话级**：auto（默认，v0.4 起行为零漂移）/ react / plan；
  /route 无参查看（模式+来源），带参设置，非法值列出合法档且状态不动；
  重启回 ROUTE_MODE/auto（/approve /quiet /model 同款会话级哲学）
- **事实源与优先级**：router._override（手动）> ROUTE_MODE 环境变量
  （环境）> auto（默认），收拢为 effective_route_mode() (模式, 来源,
  坏值警告) 三元组——route() 与启动面板同源消费（面板说 plan(手动)、
  下一轮就真跑 plan 内核，漂移在源头拦住）；set_mode 严格校验
  （react/plan/None 之外 ValueError，"auto" 由处理器映射为 None）
- **挂接零侵入**：route() 开头查生效模式、非 auto 直接返回 Decision
  （reason 标注 手动指定/环境指定）——main.run_turn 零改动，[router]
  行照打；强制挡全程不触 client（M1 判别往返是 auto 的钱）；L0 零新
  依赖（commands→router 合法，L2→L0）
- **面板第 9 项**：路由=自动 / plan(手动) / plan(环境)；hint 尾行
  动态化（固定时提示 /route auto 恢复）；ROUTE_MODE 坏值告警回退 auto
  （F37/F39 同款），警告走沙箱警告同款槽位（router 无 print，展示归
  面板）
- **I6 精确化**：兜底 react 只属于 auto 档——手动挡绕过判别，解析
  失败/拿不准轮不到兜底
- **明确不做**：--route CLI flag（单发用 ROUTE_MODE 环境变量）/
  持久化写盘 / SubAgent 跟随（delegate 直走 react 不经 run_turn）
- 测试：test_v16_offline.py 8 项（红态实证先行）；全仓 20 套 270 项全绿

【v0.17 设计定稿】✅（2026-10-17 批准并当日实现，小补丁捷径）：提示词
面审计——素材库 5.10 七面账本的兑现（面 5 已是强项、面 6 已有实例，
本轮不动）：
- **面 1 工具描述即教程（tools.py）**：bash 描述前移 v0.13.1 环境坑
  （多行 python -c 被吞且 exit 0 → 先 write_file 脚本再执行）；
  read_file 描述教"编辑前必先读"并点名 write_file 写前冲突检测——
  教训从失败后的恢复提示前移到调用前
- **面 2 工作纪律（runtime.py）**：_WORK_DISCIPLINE 3 条环境纪律扩成
  6 条，补开发纪律（改前先 read_file / 收尾总结实际改动 / 不确定先确认）
- **面 4 路由任务类型学（router.py）**：M0 新增 _REACT_VERBS 执行动词
  表——命中否决 plan 短路、降级"拿不准"交 M1（无 client 落 I6 兜底
  react）；plan 甜区零漂移（无执行动词的规划任务仍直判 plan）；M1
  提示词提为模块常量 _ROUTER_SYSTEM：三问判据（硬反馈改写计划→react /
  子任务独立→plan / 成品交付→倾向 plan）+ 类型学两栏 + 4 条 few-shot
  （含序列词陷阱样本）；planner.py 刻意不动（类型学是选择器的知识，
  不是被选者的知识）
- **面 7 摘要提示（compaction.py）**：SUMMARIZER_SYSTEM 补排除项
  （省略对话过程与寒暄；决定/事实 v0.8 起已有）
- **面 3 Soul 三件套（souls/*.md）**：architect（只读架构）/ dev
  （全动作开发，白名单同 sre）/ reviewer（只读评审）——零代码自动
  入花名册，均带 load_skill（v13 工具契约）、均无 delegate（I12）
- **版本**：VERSION v0.17、CLIENT_INFO 0.17、面板代号 Router→Prompts
- **明确不做**：新工具（search_files/project_map 挂账）/ reviewer
  第二次 LLM 调用 / prompt 文件外置（7.4 另立版本）/ planner 提示词
- 测试：test_v17_offline.py 10 项（红态先行：首跑 8 红 2 绿，绿是
  零漂移守卫）；全仓 21 套 280 项全绿（pytest + standalone 双跑）

【v0.14 设计定稿】✅（2026-10-14 批准并当日实现）：用户有 GLM 与 MiniMax
两个 token 计划，要求像 Claude Code 一样 /model 切换。范围决策：**先手动
切换**——自动分诊（复杂任务强模型/简单任务便宜模型）留 v0.15，本轮先
把"多档可切"的机制面立住：
- **命名档案制**：LLM_PROFILES 列档案名（逗号分隔），每档案
  LLM_<名大写>_{API_KEY,MODEL,BASE_URL} 必填、_CONTEXT_WINDOW 可选，
  LLM_TIMEOUT 全局共用；向后兼容是不变量——不设 LLM_PROFILES = 单档案
  default 走既有键，v0.13 的 .env 一行不用改。坏档案警告跳过不拦启动
  （I16），全坏才 RuntimeError 指路 .env.example；LLM_DEFAULT_PROFILE
  无效告警回退第一档（静默回退会让人以为配置生效了）
- **切换语义**：/model（REPL）与 --model（CLI）都只改 provider._CURRENT
  一个字符串；主循环每轮 active() 现取 → 切换在轮边界生效，正在跑的
  轮次不受影响；会话级不落盘（/approve 同款），重启回 LLM_DEFAULT_PROFILE；
  非法档名列出可用清单后退出/回提示符（resolve_resume 同款诚实失败）
- **家务与思考分离**：压缩摘要/归档固定用启动默认档（compaction
  .set_housekeeping 启动绑定一次）——/model 换"思考档"，"流水账档"不动；
  绑定只影响 summarize_messages 内部的 LLM 调用，maybe_compact 的触发
  口径仍按会话档窗口算（口径跟着绑走会把压缩线画到别的模型窗口上）。
  为 v0.15 分诊铺路：先分离，才有"给谁派什么活"
- **delegate 跟随**：main 的 REPL 轮边界 change-detection 调
  subagent.rebind（只换 client/cfg，保留 max_iter/session_id）——
  commands 层禁 import subagent（L2 纪律），跟随点只能放在唯一同时
  认识 provider 与 subagent 的 main
- **状态面纪律**：新增可变全局 3 处全量入册（附 C 21-23 行）——
  provider._PROFILES（启动建表后只读）/ provider._CURRENT（唯一运行时
  切换点，init 前占位 "default" 保面板可渲染）/ compaction._hk_*
  （启动绑定一次）。附录 C 登记表随之 20 处 → 23 处
- **顺带修正（F37）**：LLM_CONTEXT_WINDOW 非法值从 int() 裸崩改为
  告警回退（v0.3 起潜伏）；单档案与档案键的窗口解析收敛到 _window_for
- **明确不做**：自动分诊路由（v0.15）/按档计费统计/流式输出/每档案
  独立超时；MCP 顺延（v0.13 锚点"留 v0.14"让位于本轮 /model，实际
  排期看素材库写作进度）

【v0.13.4 设计定稿】✅（2026-10-14）：回答"复杂度随迭代增长怎么办"
的结构审计轮（提案 A 全做）。核心结论：**要治理的不是行数，是依赖
方向与可变状态面**——tools.py 937 行里 ~290 行是纯数据，读得懂；
真 bug（F24 潜伏 5 版 / 注册表泄漏 / 测试污染）全在组合路径：
- **依赖方向断言**：分层 L0-L3 + 禁向规则 level(dst) ≤ level(src)，
  ast 钉住全部 import 边（tests/test_structure_offline.py）。注册表
  纪律两则：新文件必须显式选层（不登记 = 不许进项目——首轮就抓出
  两个未登记的 scratch）；L3 只许 main。**先立断言再动文件**：拆分
  在断言护航下进行
- **可变状态登记表（SPEC 附 C）**：20 处模块级可变全局全量入册
  （状态/模块/写者/读者/隔离姿势）——登记即审计，登不进表的状态
  就是该收口的状态；v13.3 面板测试要 save/restore 6 处状态是这张表
  的直接动因。同日复审轮反向对账补登 3 处（F36）——自称全量的
  清单必须拿扫描结果反查，正着登记想不全
- **main.py 拆出 commands.py**：处理器群 + COMMANDS + archive_session
  + _current_session 迁出（699→437 / 289 行）——机制与内容分家。
  迁移纪律：注册表所有权跟着测试走（6 个测试套件的 entry.COMMANDS
  全部改指 commands_mod），main 经 `import commands` 前缀引用，
  单向依赖由分层断言永久钉住
- **明确不做**：tools.py 不拆文件（纯数据不是复杂度，拆包破坏
  "一行一文件一概念"的教学文件地图）；lineedit.py 不动（分节清晰）；
  不引入 lint 框架（标准库 ast 手写，守住零依赖纪律）

【v0.13.3 设计定稿】✅（2026-10-13 批准、10-14 实现）：用户反馈"启动时候显示开关
状态"。核心取舍是**面板只收变量，常量不进面板**：
- **七项全部是变量开关**（运行中可被 /approve、/quiet、/skill
  install 改），所以每次启动现场从各自事实源读值——面板是投影不是
  缓存；内核的危险命令守卫是常量，刻意排除：常量放进状态面板只会
  制造"它也可调"的错觉，可检查性被稀释
- **展示单元函数化**：横幅（带会话别名，承接 v0.13.2）+ [switches]
  一行 + 沙箱警告收拢进 main._print_startup——启动展示从此可直接
  单测，不必伪造整个 main() 流程；`沙箱=未设!` 与警告行并存：
  仪表盘给一眼可查的坏状态，说明书解释后果与补救
- **取值过私名是破契约**：面板要显示压缩阈值，顺手把 compaction
  的 _threshold() 转正为公开 threshold()——_ 前缀是模块内的"仅
  内部使用"契约，破例一次就会破例第二次；转正牵出的暗礁是
  maybe_compact 的同名参数（遮蔽函数后 None() 直接 TypeError），
  借机改名 ratio（语义也更准：占预算的比例）
- **结构化与长句分工**：approve_state() 给面板二元组，
  get_auto_approve() 继续给人读的长句——同一事实两种投影，不是
  两份事实

【v0.13.2 设计定稿】✅（2026-10-13）：用户实测痛点"8 位随机 session
id 不好记，历史会话无处可查"。三件套一次交付：
- **别名是句柄不是装饰**：sessions.alias（UNIQUE 索引；SQLite 的
  UNIQUE 不去重 NULL——约束只管起了名的）；--resume 认 id 或别名，
  解析顺序刻意定死**先精确 id 后别名**——别名是自由文本，撞上别人
  id 时显式 id 必须指向它自己
- **报表是投影**：/sessions 每次现查库，消息数用相关子查询（一行一
  会话，量级小不索引）；当前会话标 *；恢复提示句柄优先用别名——
  给人看的提示就该用人记得住的词
- **诚实失败两处**：--resume 解析不到显式告知（附 /sessions 出口）
  而非静默回退新会话制造"恢复成功"假象；set_alias 校验三关（非空
  /≤32 字符/无空白）与重名报错都指出占用者
- **附带一条测试卫生事故**：本套件首版一个用例漏包 _memdb 夹具，
  测试 fixture 写进了真实 data/agentkeel.db（已精确清除）——双保险
  修复：conftest autouse 兜底把所有用例的记忆库指到临时目录 + 全部
  用例显式自包。**教训：返回错误文案而不抛异常的存储 API，测试必须
  对返回值做断言，否则存储层失败被用例静默吞掉，后续断言在错误的
  前提上继续跑**

【v0.13.1 设计定稿】✅（2026-10-13）：背景是 weread-skills 的 live
冒烟——load_skill、渐进披露、确认门、API 调用全链路都通了，任务却
死在第 10 轮：导航+读文档吃 5 轮，多行 python -c 被 Windows cmd 静默
吞掉（exit 0 无输出无线索）烧 2 轮，解析脚本写完没来得及跑。逐轮对账
得出五项修复，共同主题是**让模型看见该看见的**（观察反馈系统的自动
纠错，对照艾书第 7 章 / 花叔第 5 章）：
- **① 预算管理替代硬摔（F27）**：cap 10→20 + 剩 3 轮注入一次收尾
  提示（user 角色，fit_context 之后注入保证本轮不被裁）。Claude Code
  没有硬 cap，靠的就是这种预算提示
- **② 读窗口对齐真实文档（F28）**：100 行默认是 v0.5 直觉值，150 行
  的 shelf.md 拆两轮暴露了它——400 行让技能说明书一类文档一轮读全
- **③ 工具反馈要教恢复（F29）**：零输出不替模型下结论，只给可靠
  替代路径——"设计更好的工具 > 更长的 prompt"（花叔书最高赞结论）
  的微观落地
- **④ 写前冲突检测（F30）**：read 留 (mtime_ns, size) 快照，write
  前对账——mtime+size 而非内容哈希（零额外读取成本，教学够用）；
  拒绝文案必带恢复路径（F5 哲学）；已知边界 bash 改文件追踪不到，
  注释留档
- **⑤ 软熔断（F31）**：连续拒绝只升级话术不硬断——硬熔断要跳过
  确认门，与"每次拒绝用户都在场"的 HITL 底线冲突，明确不做并留档
  理由（对照黄佳书的平衡之道：知道何时不需要更多机制）

【v0.13 设计定稿】✅（2026-10-13 定稿并当日实现）：
- **调研输入**（规格核实纪律全程执行）：三家对照——Claude Code（专用
  Skill 工具 + Skill(name) 权限规则 + 列表 1% 上下文预算 LRU 逐出 +
  /skill-doctor 命中观测）、DeepAgents（SkillsMiddleware 钩子注入 +
  裸 read_file 载正文 + Shell 工具建议 HITL）、Pi（扩展机制接入）。
  安装侧知乎实战文互证：手动拷 / npx skills（skills.sh）/ 官方 plugin
  市场三条路径殊途同归——"skills 目录出现 技能名/SKILL.md 即生效"。
  关键修正：2025-10 工程博客说的"Bash 裸读正文"已被现行 Claude Code
  文档推翻（专用 Skill 工具）——引用第三方机制不核实真的会翻车
- **① 范围**：只做 Skills，MCP 留 v0.14。格式完全跟 Anthropic 开放
  标准，不发明私有格式——设计目标是"直接装社区发布的 skill"
- **② 加载 = 专用 load_skill 工具（B 路线，用户拍板）**：元数据进
  system prompt（runtime 注入位，Lead+SubAgent 统一全量），正文经
  load_skill 装载。不裸 read_file 的三个工程理由：沙箱免开洞 /
  extensions 钩子覆盖 / 命中可观测。教学金句："读知识不用确认，但
  装载知识值得留痕"。Claude Code 的权限规则/预算逐出/压缩后重挂载
  全部 YAGNI，生产做法注释留档
- **③ installer = 搬运工 + 扫描器**：不自建市场——生态标准货币是
  文件夹，接住所有渠道产物（官方市场 / skills.sh / 手动拷贝）即兼容
  整个生态。双入口同实现，输入自动识别（本地目录 / zip / git URL
  浅克隆），递归扫 SKILL.md，同名拒绝 --force，staging 原子落位
  （F22），clone 失败提示镜像，装完重扫元数据下一轮生效
- **④ 目录与可见性**：skills/ 与 souls/ 对称（souls=你是谁，skills=
  这类事怎么做）；仓库预置示例 skill ×2（纯指导型 + 带捆绑脚本，
  演示三级渐进式披露）；Lead+SubAgent 统一全量注入不过滤；skills/
  列为可信只读路径（read 放行 / write 照拒 / 脚本照走确认门）
- **⑤ 解析宽容度**：只认开放标准 6 字段（name/description/license/
  compatibility/metadata/allowed-tools），未知字段静默忽略（Claude
  Code 私有字段如 argument-hint 不解析不报错）；name 缺省 = 目录名、
  description 缺省 = 正文首行（Claude Code 同款）；坏文件跳过 +
  警告不崩。与 Soul 解析相反的容错哲学：Soul 是自己人 fail-fast，
  Skill 是外人宽容收

【v0.12 设计定稿】✅（2026-10-13 定稿并当日实现）：
- **① 退出与归档解耦（/q 快退 + /archive 显式）**：/q 的退出路径上
  挂着一次同步的 LLM 摘要调用（M4 会话归档），F21 封顶后推理模型仍
  要 20-60s——"退出就退出"的本义被绑架。修复 = 预计算改惰性计算：
  摘要的收益只在将来真的 recall 命中时兑现，为可能永远不被检索的
  会话在退出时预付 LLM 调用不划算（Claude Code 同款取舍：退出不
  摘要，/compact 显式）。骨架每轮实时落库，数据无损；/archive 任何
  时刻可做（对话中 / 退出前 / --resume 旧会话后补）。F20 的 Ctrl+C
  收口从出口层搬到 /archive 处理器。
- **② CLI 单发模式**：`python main.py "任务"` 跑一轮即退（stdin
  管道同理）；dispatch 逻辑从 REPL 抽出为 run_turn()（pre-flight →
  压缩 → 路由 → 内核 → 落库），对话/单发共用——同一件事只写一份。
  单发默认不归档（--archive 显式要）：一次性调用不 resume，骨架没
  人看；摘要这次不做就永远没机会——**惰性计算的前提是"将来还有
  时机"，单发模式恰是例外**，故给显式开关而非一刀切。
- **③ 行编辑器（lineedit.py）**：上下键历史（含 --resume 恢复的
  输入）、左右键/Home/End/Delete 编辑，像 shell 一样改行。架构 =
  薄平台层 + 纯语义层：按键事件（K_CHAR/K_LEFT/…）驱动平台无关的
  状态机，单测直接喂事件序列，msvcrt/termios 薄层不进单测。Windows
  getwch 宽字符直读 + VT 序列渲染（开 ENABLE_VIRTUAL_TERMINAL_
  PROCESSING）；POSIX cbreak 只关 ICANON|ECHO **保留 ISIG**（Ctrl+C
  仍是信号不是字节）；UTF-8 增量解码（中文多字节不能按字节切）。
  非 TTY/无 termios/VT 开启失败自动降级 input()（Spinner 非 TTY
  退化同款纪律）。
- **④ 双击 ESC 中断**：执行期后台线程监听按键，两次孤立 ESC 间隔
  ≤0.4s → `_thread.interrupt_main()`——向主线程注入 KeyboardInterrupt，
  与真实 Ctrl+C 走同一条 pending-signal 路径，F11/F18 取消纪律零
  改动。不选 os.kill 自发信号：Windows 上 os.kill(pid, 非 CTRL_*)
  是无条件 TerminateProcess（自杀）、CTRL_C_EVENT 会波及同控制台
  进程组——interrupt_main 是唯一干净路。执行期监听与确认门抢 stdin
  的冲突由 tools.set_interactive_confirm（_approve_override 同款
  模块级注入）解决：确认门是执行期唯一交互时刻，读输入前经
  lineedit.suspended() 让监听让路——只换读输入的姿势，确认语义
  （y/N 默认拒绝）不变，I9 不受影响。

【v0.11 设计定稿】✅（2026-10-13 定稿并当日实现）：
- **① Spinner**：create() 是阻塞调用，动画只能放后台 daemon 线程；
  threading.Event.wait(0.1) 同时承担帧间隔与停止信号；行内刷新用 \r
  （不依赖 ANSI，Windows 传统控制台可用），行尾补空格清残影。两个
  兜底：非 TTY（管道/文件/测试捕获）自动退化为静态一行——\r 动画
  在重定向流里是一屏乱码，日志与测试必须保持确定性；帧集随 stdout
  编码选（utf-8 用 braille 转轮，GBK 等旧编码用 |/-\，否则帧符直接
  UnicodeEncodeError）。诚实边界：spinner 只包住 LLM 调用与工具执行
  的等待期，plan 内核 executor/planner 的静态打印未接入。
- **② /quiet 安静模式**：console 模块级 _verbose 状态位（默认详细——
  教学项目的立身之本是观测行；AGENT_QUIET=1 改默认），react/provider
  各打印点一行 is_verbose() 查询。折叠规则：工具结果正文 → `· 名字(
  参数摘要) ⏱` 一行（_brief_args 取首参数截 40 字，知道在动哪个东西
  即可）；iter 行折叠；LLM 调用行 → spinner 文本。**永不折叠**：
  token/cache 对账行（成本纪律不随安静消失）、[done]、HITL 确认门、
  错误与重试行。设计核心一句话：**折叠的只是屏幕投影，不是事实源**
  ——结果全文仍在 messages 里，模型照样看得见。

【v0.10 设计定稿】✅（2026-10-12 定稿并当日实现）：
- **① cache 快照**：system prompt 是 provider 前缀缓存的最长前缀，
  分钟级时间戳与每 call 现查的热记忆是两大隐形杀手——v0.4 起文档
  承诺的"启动时注入，会话内不刷新"直到本版才在代码层面成立（此前
  每次 build_system_prompt 都重新采集）。环境块与热记忆会话内只采
  一次（I20），[llm] 行打 cached_tokens 对账。诚实边界：L2 滑窗/L3
  压缩必然重置缓存（前缀变了），这是压缩的成本不是缺陷；不做显式
  Context Caching API——端点侧自动前缀缓存已覆盖本项目场景。
- **② /status**：装载状态纯投影——已加载扩展、钩子归属（_hooks 本就
  存 (扩展名, 回调) 元组，零新增状态）、工具来源（新表 _TOOL_ORIGIN：
  core / builtin / 扩展名，register_tool 落笔）、souls 花名册与深度。
  报表是投影不是第二份状态（I14 哲学的观测版）。顺带：斜杠命令
  支持带参（parse_slash 首词 + 剩余），处理器签名统一 +arg。
- **③ 耗时与进度**：每层（Lead / 每个嵌套 SubAgent）独立计时；
  iter 行 n/max + 进度条 + 已耗时，工具行 ⏱ 前缀，react 完成行与
  main 每轮 [done] 总耗时。进度条分母只有 max_iterations——LLM 每轮
  耗时方差太大，不做 ETA（诚实的进度条优于编造的预计时间）。
  无快捷键：input() 阻塞读做不了按键事件（msvcrt 重写不值得，
  /approve 即可），诚实记录取舍。
- **④ 环境认知**：环境块自述 OS/shell（Windows：bash 工具实走
  cmd.exe，POSIX 命令需 wsl bash -c 或 PowerShell 等价物）——平台
  差异属"进程内已知且零成本"的环境事实（§4-9 判据），注入优于让
  模型踩坑（sed 直败实录）。公共工作纪律（先验证目标可达再动手；
  同类失败两次必须换方法）由 runtime 追加到**所有角色**——Soul 的
  system 整体替换 base，纪律放 base 到专家就丢。delegate 的 task
  描述要求写明环境约束。教训：专家不缺领域知识，缺"先确认环境再
  动手"的公共本能（对着不存在的 K8s 集群反复巡检实录）。
- **⑤ /approve（B 案）+ 内核危险层**：off/write/all 三档会话级覆盖
  （tools._approve_override，None = 跟随 .env）；I9 精确化——execute
  不可被**静默**免确认，豁免三要件 = 显式命令 + 醒目警告 + 仅本会话。
  硬约束"免确认后仍要过滤 rm -rf /"由内核级 check_dangerous 承载：
  确认门之前、任何档位都拦——安全底线不住在可卸载的扩展里；guard
  扩展收编共享清单（两层防御一个事实源）。rm 用逐 token 特判替代
  子串匹配：flag 可拆分（-r -f）/长写（--recursive）/带路径前缀，
  目标对灾难名单校验——"rm -rf /tmp/build" 不再被子串口径误杀
  （宁可少拦不可误伤，合法清理命令是高频操作）。

【v0.9 设计定稿】✅（2026-10-12 定稿并当日实现，对照研究 1/2 直接输入）：
- **① Extensions 正式化**：进程内路线（对照研究 brainstorm 第 7 项拍板）。
  形态 A 能力注册：`register_tool(schema, func, permission="execute")`
  三表原子注册（I17）+ `register_command`，subagent.register() 重构为其
  调用者（"内置降格为第一个扩展"的教学叙事）。形态 B 事件钩子最小集 5 个
  （session_start / before_llm_request / tool_call / after_tool_result /
  session_end，每个对应一个内置先例），语义三级 notify / transform /
  block（ExtensionBlock，I18 = F8 制度化）；异常隔离 I16；发现机制 =
  extensions/ 目录按文件名排序 importlib 加载 setup(api)，目录缺失 =
  零扩展零开销（AC16）。诚实边界：钩子只埋 react 内核——plan 内核与
  compaction 摘要器不埋（基础设施不是推理）。示例扩展 guard.py（bash
  危险模式拦截，AC17）。
- **② 多层 SubAgent**：重开"递归深度"——MAX_SUBAGENT_DEPTH 可配默认 2，
  深度公式见 I12 改写；subagent 模块级 _current_depth/_current_chain
  （与 _CURRENT_AUTHOR 同款模式，finally 恢复嵌套安全）；author 链式
  命名 subagent:pm>analyst（I13 延伸）；花名册条件从"是 Lead"改为
  "有 delegate"（PM 也要选人）；新增 souls/pm.md 协调者。防失控靠深度
  上限兜底一切环（pm 派 pm 也会在深度上限停），不做额外环检测。
- **③ 归档摘要接入 recall**：sessions.summary 零消费点消灭——
  recall_memories 扩展 LIKE 扫 sessions.summary（多词 AND 同语义），
  结果带来源标签（I19）。不上 FTS：external-content 表遇到 UPDATE
  同步又是一套坑，会话量级下 LIKE 足够（规模诚实）。
- **捎带 LLM_TIMEOUT**：create_client 传 timeout（env 秒，缺省走 SDK
  默认 600s）——软断网 600×3≈30 分钟挂死变可配；APITimeoutError 已在
  chat_completion 重试清单内，零新增故障路径。

**保留扩展点**：双注册表（加工具不改循环）、provider（换厂商不改业务）、
输入入口（Router/Extensions 钩子位）、execute_tool 收口（审批钩子位）。

---

## 附 A：SPEC ↔ 素材库映射（图书方法论章骨架）

| SPEC 节 | 素材库位置 |
|---------|-----------|
| 1 Intent / 3 Domain / 10 State Machine | 1.1 公式、1.2 闭环模型、1.4 文件地图 |
| 4 Mechanism | 4.1-4.5 机制解析、5.6 provider、2.4 三级降级 |
| 5 六问 / 8 Design Intent | 3.x 模块解剖、5.6 隔离原则 |
| 11 Failure Model | 5.1 排错案例、5.2 预算分级、2.4 降级 |
| 12 Invariants / 13 Acceptance | 本轮新增——图书"SDD 应用章"的核心增量 |
| 18 Evolution | 7 章路线图 |

## 附 B：与手册的差异记录（MSS 裁剪理由）

- 六问中 Consistency/Scale 在单进程下退化为平凡解 → 表格内一句带过
- 部署/K8s/SLO/Observability 全节 N/A → 保留标题 + 一句理由（教学点：
  教学项目的 SPEC 该省哪里，和生产系统的区别本身就是图书内容）
- 手册 §15 System Model 反向生成 → 由素材库 1.5 时序图 + 附 A 承担
- 用户评审修订（2026-10-09）：时间从工具改环境注入（§4-9，点 1 入 v0.4）；
  bash/编辑工具 + 最小安全门排 v0.5；Soul 文件化 + SubAgent 排 v0.6——
  批次依据是依赖顺序（注入机制是 Soul 参数化的前置）

## 附 C：分层结构与可变状态登记表（v0.13.4 结构审计轮建立，v0.14 增补）

复杂度治理的两份常设事实，由 tests/test_structure_offline.py 用 ast
自动钉住——**复杂度增长的教训（F24 潜伏 5 版 / v0.13 注册表泄漏 /
v0.13.2 测试污染）全在组合路径，组合路径的厚度取决于依赖方向与
可变全局的数量**。审计轮的结论：tools.py 的 937 行里 ~290 行是纯
数据（TOOL_SCHEMA/危险清单），真正要治理的不是行数而是下面两样。

### C.1 依赖分层（禁向规则：level(dst) ≤ level(src)，低层不认识高层）

| 层 | 模块 | 语义 |
|----|------|------|
| L0 纯基础设施 | console / lineedit / memory / skills / router | 零本地依赖——终端、存储、技能目录、脚手架 |
| L1 基础能力 | provider / compaction / tools / soul | LLM 触点、预算口径、工具双注册表、角色 |
| L2 组装与编排 | runtime / extensions / commands / react / agent / planner / executor / subagent / mcp | 环境注入、扩展机制、REPL 命令、两范式循环、MCP 工具接入 |
| L3 入口 | main | 组装与启动，依赖所有人，不设禁向 |

断言三则：每个现役 .py 必须显式登记层级（新文件忘登记当场红）；
L3 只许 main 一个文件；任何低层→高层的 import 边即红。历史标本
（agent-v0.1 / agent-v0.2 / demo）与未跟踪 scratch 不参与分层。
同轮实施：main.py 699→437 行，处理器群 + COMMANDS 注册表 +
archive_session + _current_session 拆出 commands.py（289 行）——
机制（注册表派发）与内容（九个处理器）分家，main 回到
"启动 + REPL + 派发收口"单一职责。

### C.2 可变状态登记表（模块级可变全局的全量清单）

登记即审计：**登不进表的状态就是该收口的状态**。统一隔离姿势是
save/restore（tests/test_v13_3_offline.py 的 _capture_startup 是
范例——测一个只读展示函数要摸 6 处状态，正是这张表存在的理由）。

| # | 状态 | 模块 | 写者 | 读者 | 说明 |
|---|------|------|------|------|------|
| 1 | WORKSPACE_ROOT | tools | 无运行时写（env 于 import 时捕获） | 沙箱检查、启动面板 | 测试直改+还原 |
| 2 | AUTO_APPROVE | tools | 无运行时写（.env 于 import 时解析） | approve_state | 同上 |
| 3 | _approve_override | tools | set_auto_approve（/approve） | execute_tool 确认门 | 会话档位，不落盘 |
| 4 | _interactive_confirm | tools | set_interactive_confirm（main 启动时） | 确认门 | 终端感知回调注入 |
| 5 | _CONSECUTIVE_DENIALS | tools | execute_tool（拒绝++/放行清零） | 拒绝文案（软熔断 F31） | conftest 每用例重置 |
| 6 | _READ_SNAPSHOT | tools | read_file/write_file | write_file 冲突检测（F30） | 同上 |
| 7 | _TOOL_ORIGIN | tools | 注册时落笔（core/builtin/扩展名） | /status | 幂等不覆盖 |
| 8 | TOOL_FUNCTIONS/SCHEMA/PERMISSION | tools | extensions.register_tool | 喂 LLM/执行器/权限门 | v0.13 审计轮注册表泄漏即在此类 |
| 9 | _verbose | console | set_verbose（/quiet、env 初始化） | is_verbose 全部打印点 | 测试直改+还原 |
| 10 | _hooks | extensions | register_hook/load_all | emit/transform 分发 | I16：坏扩展只跳过 |
| 11 | _loaded | extensions | load_all | loaded_names（/status/面板） | 测试原地还原（保 list 身份） |
| 12 | _client/_cfg/_max_iterations/_session_id | subagent | set_context（main 启动一次） | delegate | 共享运行时注入 |
| 13 | _current_depth/_current_chain | subagent | delegate 进出 | 深度公式守卫（v0.9） | 派生链追踪 |
| 14 | _warned | skills | list_skills（坏文件警告去重） | 同进程内 | 防重复刷屏 |
| 15 | _load_counts | skills | load_skill_body | /skills 投影 | 装载留痕（v0.13） |
| 16 | _env/_memory/_skills_snapshot | runtime | build_system_prompt / refresh | system prompt 组装 | 快照缓存（I20 刷新语义） |
| 17 | _current_session | commands | main（REPL/单发启动各一写点） | /archive /sessions /rename | v0.13.4 随注册表迁入 |
| 18 | SKILLS_DIR | skills | 无运行时写（import 时从 __file__ 推导） | 技能发现/装载/安装、启动面板技能计数 | 测试直改+还原（F36 复审补登） |
| 19 | _CURRENT_AUTHOR | tools | subagent.delegate（进置 chain_label、finally 还原） | remember/recall 落库的 author 标记 | 单线程"当前是谁"上下文，与 _current_chain 同款（F36 补登） |
| 20 | _current_watcher | lineedit | InterruptWatcher.start/stop | suspended()（确认门让路，None 即 no-op） | stop 自校验身份（is self），单 watcher 假设（F36 补登） |
| 21 | _PROFILES | provider | init_profiles（启动建表，此后只读） | active()/profile_names()/profile_cfg() | 坏档案建表时警告剔除；无 LLM_PROFILES = 单档案 default（v0.14） |
| 22 | _CURRENT | provider | init_profiles（定默认档）/switch_profile（/model、--model） | current_profile()/active()/启动面板/[done] 尾标 | 唯一运行时切档点；init 前占位 "default" 保面板可渲染（v0.14） |
| 23 | _hk_client/_hk_cfg | compaction | set_housekeeping（main 启动绑定一次） | summarize_messages（LLM 调用去向） | 家务绑定：只换摘要调用，不碰触发口径（v0.14） |
| 24 | manager（sessions/_routes） | mcp | load_tools 建 / call_tool 读 / shutdown 清（_reset_for_test 同款收口） | /mcp 投影、tools/call 路由 | 模块级单例 MCPManager（mcp.py:499）；failed server 留册供 /mcp 显示原因（v0.15） |
| 25 | ext_api | mcp | 模块级建一次 ExtensionAPI("mcp")，load_tools 经其 register_tool 落笔三表 | /status 工具来源标签 | 门面与 manager 成对；写的即第 8 行三表（v0.15） |
| 26 | _override | router | set_mode（/route 处理器；"auto" 由处理器映射为 None 清挡） | effective_route_mode()（route() 与启动面板同源消费） | 手动挡：None=未指定（env/默认档决定）；优先级 _override > ROUTE_MODE > react 默认档（v0.16 建立；v0.17 patch 默认档 auto→react，auto 降为显式选择） |
| 27 | _spinner_enabled | console | set_spinner_enabled（webserver 启动时关，Task 8） | Spinner.__enter__ 总闸 | web 模式零行内动画（worker 线程与 uvicorn 日志共用 stdout）；测试直改+还原（v0.18） |


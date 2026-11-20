# AgentKeel

教学演示 Agent：用约 1000 行、可全量认知的 Python 代码，看清 Agent 的本质机制。
既是可运行的项目，也是《Agent 设计开发》图书的配套案例。

核心理念一句话：

> **Agent = LLM + Harness + Tools**
> LLM 是无状态服务；Harness 通过循环、提示词工程、工具调用、观察把它有状态化；
> 你感受到的"有记忆、能自主运行的智能体"，全部是 Harness 制造的。

v0.6 起多角色一句话：

> **SubAgent = Soul + Shared Runtime**
> 专家团队不是造 N 套 Agent，而是同一份 runtime 循环 + `souls/` 下的几份
> markdown——配一份文件就是一位专家，Lead 用 delegate 工具自主派活。

v0.7 起记忆一句话：

> **隔离的是上下文，共享的是知识**
> 工作记忆（messages）按角色隔离；长期记忆（remember/recall）全角色
> 一张表——关掉终端，Agent 还记得你。

v0.13 起技能一句话：

> **Extension 是动词，Skill 是菜谱**
> `souls/` 回答"你是谁"（启动即全量注入），`skills/` 回答"这类事
> 怎么做"（元数据常驻、正文按需装载）——Anthropic 开放标准的
> SKILL.md 文件夹，一条命令接入即用。

v0.14 起多模型一句话：

> **思考档与流水账档分离**
> `LLM_PROFILES` 配多组端点，`/model` 运行时切"思考档"（会话级，
> 像转发邮件一样轻——只改一个字符串）；压缩摘要钉在启动默认档。
> 手动切换先行，"什么活派什么档"的自动分诊顺延待排。

v0.15 起工具一句话：

> **Skills 讲知识无限，MCP 讲工具无限**
> 项目根一份 `.mcp.json` 接入整个 MCP 生态——server 进程自己声明
> 工具，client 运行时发现并调用；`mcp__<server>__<tool>` 命名空间化
> 经三级安全门入表，SubAgent 默认不见、白名单显式放开。

## 快速开始

```bash
# 1. 安装依赖（Python ≥ 3.12）
pip install -r requirements.txt

# 2. 配置 .env（参考 .env.example，至少填一个 API key）
#    LLM_API_KEY=...            # 凡 OpenAI 兼容端点均可（智谱/DeepSeek/Moonshot/Ollama…）
#    LLM_MODEL=glm-5.3-flash
#    LLM_BASE_URL=...           # 可选，默认智谱通用端点
#    TAVILY_API_KEY=...         # 联网搜索工具需要
#    QWEATHER_API_KEY=...       # 天气工具需要

# 3. 跑起来（推荐入口：Router 自动选范式；/route react|plan 可固定内核）
python main.py

# 4. 离线单测（不消耗 API）
python tests/test_v04_offline.py

# 5. 会话延续（v0.7）：退出时自动归档，下次从横幅里抄 session id 恢复
python main.py --resume <session_id>

# 5.5 会话别名（v0.13.2）：id 不好记就起个名，--resume 认 id 也认别名
#   对话里：/sessions 看历史会话列表，/rename <别名> 给当前会话命名
python main.py --resume 我的项目
```

**CLI 单发**（v0.12）：不进对话模式，像 Linux 命令一样一发调用——

```bash
python main.py "列出当前目录的 py 文件并统计行数"   # 单发：回答后即退出
cat error.log | python main.py "分析这段报错的根因"  # 管道：stdin 喂入
python main.py --archive "总结这个项目的技术栈"      # 单发后顺手生成摘要归档
```

单发退出时只存对话骨架（瞬时退出）；事后想补摘要，
`python main.py --resume <session_id>` 进对话模式输 `/archive` 即可。

**审批与换档速查**（免确认 / 模型档，各有三个入口）：

```bash
# ── 免确认三档：off=非 read 全确认 / write=仅写文件免 / all=全免（/approve 切换是会话级；env 只是启动默认档）──
/approve all                            # REPL 内切换，本会话有效
AGENT_AUTO_APPROVE=write python main.py "任务"  # 单发一次性（内联 env 优先于 .env）
# .env 写 AGENT_AUTO_APPROVE=write = 每次启动的默认（面板显示 审批=write(.env)）
# 环境变量白名单按权限级别收集、只认级别名 write——「all」全免是会话级专属
# （显式命令 + 醒目警告 + 仅本会话，I9）；.env 里写 all 不豁免任何级别
# 安全底线：rm -rf / 等危险清单在确认门之前恒拦，任何档位都免不了

# ── 模型档三入口（v0.14 命名档案制）──
python main.py --model mini "任务"      # 单发/REPL 指定启动档，非法档名列出可用档
/model mini                             # REPL 会话内切换，重启回默认
# .env 的 LLM_DEFAULT_PROFILE=mini = 启动默认档
# 压缩摘要/退出归档固定走启动默认档（不跟 --model、/model——"思考档/流水账档"分离）
```

临时环境变量的跨 shell 写法（以单发免确认为例，换档同理替换变量名）：

| Shell | 写法 |
|-------|------|
| cmd.exe | `set "AGENT_AUTO_APPROVE=write" && python main.py "任务"` |
| PowerShell | `$env:AGENT_AUTO_APPROVE='write'; python main.py "任务"` |
| Git Bash / Linux | `AGENT_AUTO_APPROVE=write python main.py "任务"` |

两个坑：① cmd 的 `set VAR=value && …` 会把尾部空格一起存进值里，习惯
`set "VAR=value"` 带引号形式（本项目读取侧已 strip 防御，别处未必）；
② 内联环境变量总是赢过 .env（python-dotenv 默认不覆盖已有变量）。

**安装技能**（v0.13）：从任何渠道拿到"含 SKILL.md 的文件夹"都能装——

```bash
python main.py --install-skill https://github.com/xxx/yyy   # git 仓库（浅克隆，仓库里几个技能装几个）
python main.py --install-skill ./某个技能文件夹              # 本地目录
python main.py --install-skill 打包好的.zip                  # 本地 zip
python main.py --install-skill ./某技能 --force              # 同名冲突时覆盖
```

装完下一轮对话即生效（`/skills` 看清单与装载计数；对话里也可以
`/skill install <来源>`）。技能是指令+代码，首次使用前建议先读一遍
`skills/<名字>/` 的内容确认来源可信。

**接入 MCP server**（v0.15）：Skills 讲"知识无限"，MCP 讲"工具无限"。
项目根放一份 `.mcp.json`（与 Claude Code 配置同构），启动时逐 server
连接（双代协议自动协商）并把工具并入工具表：

```json
{
  "mcpServers": {
    "fetch": { "command": "uvx", "args": ["mcp-server-fetch"] },
    "fs":    { "command": "npx",
               "args": ["-y", "@modelcontextprotocol/server-filesystem", "D:/somewhere"] }
  }
}
```

- 字段：`command`（必填）/ `args` / `env`（追加环境变量，可能写 key）/
  `cwd`（可选）；多 server 是 map，天然支持 N 个
- 无此文件 = MCP 整体关闭，零开销；**`.mcp.json` 已被 `.gitignore`
  覆盖**（env 字段可能写 key，同 `.env` 不入库）
- 工具名命名空间化 `mcp__<server>__<tool>`；server 自报的 annotations
  映射三级安全门（destructiveHint→恒确认 / readOnlyHint→自动放行 /
  其余→默认确认）——hints 不是保证，信任边界在确认门与沙箱
- 单 server 连接失败只跳过不拦启动；对话里 `/mcp` 查看连接状态、协议
  时代（modern/legacy）与工具清单，`/mcp <名>` 看单 server 详情
- **SubAgent 默认不见 MCP 工具**：无白名单 soul 自动剥离 `mcp__*`
  （外部 server 的工具面不可预知，放权必须显式）；soul 白名单显式写
  `mcp__` 名才放开

**Web 模式**（v0.18）：CLI 与 GUI 同内核并存——`--web` 只是换交互面，
装配序列与 REPL 完全一致（档案/记忆/SubAgent/技能/扩展/MCP 全相同），
只是跳过三件终端交互件（启动面板/按键监听/终端确认门，最后这件改注册
浏览器审批模态）：

```bash
python main.py --web          # 终端打印地址，浏览器打开 http://127.0.0.1:8000
```

- SSE 流式打字机、工具卡、计划步骤清单、审批模态（diff 预览 +
  allow/deny/allow_all）、取消按钮、断线重连重放（Last-Event-ID）+
  resync 全量重建；markdown 渲染走 marked CDN，离线降级纯文本不白屏
- 依赖 fastapi/uvicorn（requirements.txt 已含；CLI 用户不需要——不带
  `--web` 不 import fastapi，缺依赖只在 `--web` 时报错并指路安装命令）
- 端口用环境变量 `WEB_PORT` 换（默认 8000，见 .env.example；监听
  127.0.0.1 本机回环）
- Web 输入暂不支持斜杠命令（`/` 开头返回 422，挂账 M2）；审批免确认
  档位与 CLI 同一套规则——.env 的 AGENT_AUTO_APPROVE 有 Web 模式坑，
  见 .env.example 同名键的注释

## 运行入口

| 入口 | 形态 | 用途 |
|------|------|------|
| `main.py` | **v0.4 统一入口** | Router 自动判断走 ReAct 还是 Plan-and-Execute |
| `agent-v0.1.py` | ReAct 独立入口 | 教学对照：没有 Router 时用户自己选范式 |
| `agent.py` | Plan-and-Execute 独立入口 | 教学对照：三阶段流程全貌 |
| `demo.py` | 循环过程演示 | 逐步打印 messages 演化，看懂 ReAct 循环 |

## 文件地图

```
main.py            统一入口：REPL + Router 派发（v0.4）；--resume 会话延续 + 退出归档（v0.7）；
                   每轮派发前过 L3 历史压缩（v0.8）；
                   CLI 单发 + run_turn 派发收口（v0.12）；
                   _print_logo 启动 LOGO 幕布（v0.15.2）+ _print_startup 开关面板（v0.13.3）；
                   MCP 启动接入 + 三出口 shutdown（v0.15 / v0.15.2 复审加固）；
                   --web 分流 Web 模式（v0.18）
commands.py        REPL 命令层（v0.13.4 从 main 拆出）：COMMANDS 注册表 +
                   十二个斜杠命令处理器 + /archive 共用的 archive_session +
                   当前会话状态——机制与内容分家
lineedit.py        终端输入工程（v0.12）：行编辑（↑↓历史/←→光标）+ 双击 ESC
                   中断监听 + suspended() 让路原语；无终端环境降级 input()
events.py          事件总线（v0.18，L0 纯基础设施）：Event{type,seq,ts,data}
                   统一信封 + 发布/订阅 + 重放缓冲（seq = 重连重放与前端
                   去重的唯一凭证；订阅者溢出只丢 message_delta 并置 resync）
webserver.py       Web 服务层（v0.18，L3）：FastAPI + uvicorn——/api/state
                   七键投影 + /api/events SSE 下行 + /api/turn worker +
                   /api/approve 审批回填 + /api/cancel；装配与 REPL 同序列
webapp/            对话页（v0.18）：index.html 单文件零构建——SSE 打字机/
                   工具卡/计划清单/审批模态，CDN 不可达降级纯文本
react.py           ReAct 内核：推理→行动→观察循环（v0.6 起接受 Soul 参数化；
                   v0.8 起循环内先压缩后滑窗；v0.18 起接受 emitter/
                   cancel_check 注入——流式事件 + 协作式取消）
router.py          范式路由器：M0 启发式 / M1 LLM 判别，兜底 react；
                   /route 手动挡（v0.16；v0.17 patch 默认档 react——
                   _override > ROUTE_MODE > react，auto 显式选择）
runtime.py         环境注入：启动快照（日期/工作目录/可用专家/热记忆）写入 system prompt；
                   可用技能元数据段 + refresh_skills_snapshot（v0.13）
memory.py          记忆层（v0.7）：长期记忆 + 会话存档 + 退出归档（纯 sqlite3）
compaction.py      上下文压缩层（v0.8）：预算 L3 阈值压缩——共享摘要器
                   summarize_messages 三消费点（react 循环内 / main 派发前 / 退出归档）
soul.py            Soul 加载与工具过滤（v0.6）：souls/*.md 配置即角色
subagent.py        SubAgent 派生（v0.6）：delegate 工具 + register() 注册
souls/             角色配置：analyst.md（只读研究）/ pm.md（协调）/
                   sre.md（运维）/ dba.md（数据库）/ network.md（网络）/
                   architect.md（架构）/ dev.md（开发）/ reviewer.md（评审）/
                   stocks.md（股票分析，数据驱动：只分析不交易）
extensions.py      能力扩展机制（v0.9）：扩展包注册工具/钩子，三表原子注册 +
                   钩子管线（内核存活 I16）；guard 示例扩展拦危险 bash
console.py         输出工程（v0.11）：Spinner 等待动画（帧集随 stdout 编码
                   选，非 TTY 退化静态行）+ /quiet 安静模式
skills.py          Skills 能力层（v0.13）：SKILL.md 宽容解析 + 渐进式披露
                   （元数据常驻/load_skill 载正文）+ installer（目录/zip/
                   git URL 三通道，staging 原子落位）
mcp.py             MCP 客户端（v0.15）：.mcp.json 双代协商 + 工具注册 + /mcp 投影
skills/            技能库：release-notes（纯指导型 SOP）/
                   loc-report（带捆绑脚本，确定性统计活交给代码）
data/              记忆库 agentkeel.db（运行时生成，已 gitignore）
agent.py           Plan-and-Execute 三阶段流程（Planner→Executor→Synthesizer）
planner.py         规划器：目标 → 子任务 JSON 清单（三级降级解析）
executor.py        执行器/综合器：逐个子任务执行 + 汇总
agent-v0.1.py      ReAct 历史入口（薄壳，内核在 react.py）
agent-v0.2.py      v0.2 历史标本（绑定旧 zai-sdk，保留作教学对照）
provider.py        Provider 层：配置驱动多厂商 + 上下文窗口守卫（唯一 SDK 触点）；
                   预算公共口径（v0.8）+ /context 分类报表 context_report +
                   命名档案制（v0.14）：LLM_PROFILES 多组端点 + /model 切换；
                   chat_completion_stream 流式收口（v0.18，重试收窄至首个可观察片段前）
tools.py           工具双注册表：TOOL_SCHEMA 喂 LLM，TOOL_FUNCTIONS 供执行；
                   另含权限分级表与确认门（v0.5）、L1 结果截断收口（v0.7）、
                   确认回调可注入（v0.12，终端感知确认）；confirm 缝加宽
                   三参 + approval_preview diff 预览（v0.18）
demo.py            messages 演化逐步演示
tests/             离线单测
docs/
  agent-design-notes.md   图书素材库（机制解析 + 演进设计，8 章）
  agentkeel-spec.md       项目 SPEC（SDD V2.0 方法论，含不变量/验收标准）
  architecture.md         执行与调用架构（分层图 + 启动/派发管线 + ReAct 引擎室 + delegate 链）
ReleaseNotes.md    各版本迭代记录（学习者从这里跟踪版本编号）
```

## 版本演进

| 版本 | 一句话 |
|------|--------|
| v0.1 | ReAct 最小循环——30 行核心看懂 Agent 全部本质机制 |
| v0.2 | Plan-and-Execute——先规划后执行，对照两范式代价 |
| v0.3 | Provider 层——配置换厂商，上下文窗口守卫 |
| v0.4 | Router + 环境注入——单一入口自动选范式，日期进 system prompt |
| v0.5 | bash/write_file + 最小安全门——Agent 首次能改世界，信任分级确认 |
| v0.6 | Soul 文件化 + SubAgent——一份 markdown 一个专家，delegate 派活 |
| v0.7 | 记忆系统 + 预算收口——remember/recall 跨会话，--resume 延续，退出归档 |
| v0.8 | 预算 L3 上下文压缩——超阈值把中段历史压成摘要，`[历史摘要]` 占位续聊 |
| v0.9 | Extensions 能力扩展——扩展包注册工具/钩子，多层 SubAgent（深度公式），LLM 超时 |
| v0.10 | 成本/观测/环境认知/审批四件套——cache 快照、/status、耗时进度、/approve 三档 |
| v0.11 | 输出工程——Spinner 等待动画 + /quiet 安静模式 |
| v0.12 | 交互工程——/q 快退 + /archive 显式归档、行编辑、双击 ESC 中断、CLI 单发 |
| v0.13 | Skills 能力——开放标准 SKILL.md 兼容、load_skill 渐进式披露、三通道 installer |
| v0.13.1 | 观察反馈补丁——迭代预算+收尾提示、读窗口 400、空输出反馈、写前冲突检测、拒绝软熔断 |
| v0.13.2 | 会话可读性——/rename 别名、/sessions 列表、--resume 认 id 或别名 |
| v0.13.3 | 启动开关面板——[switches] 七项变量开关（沙箱/审批/输出/迭代/压缩/技能/扩展）启动一次看清 |
| v0.13.4 | 结构审计轮——依赖方向断言（L0-L3 分层）+ 可变状态登记表 + main.py 拆出 commands.py |
| v0.14 | 命名档案制——LLM_PROFILES 多组端点、/model 与 --model 运行时切换、压缩摘要固定启动默认档 |
| v0.15 | MCP 双代 stdio 客户端——.mcp.json 多 server 工具接入、探测-回退双代协商、annotations 三级安全门、/mcp 管理命令 |
| v0.15.1 | /banner 随时重看启动面板——startup_panel 共享渲染器、MAX_ITERATIONS 解析收拢、版本事实源迁 commands.py |
| v0.15.2 | 启动 LOGO——ANSI Shadow "AGENTKEEL" 纯常量（GBK 可编码），仪式与投影分流：/banner 重看不带大字、幕布收边横线、退出告别语 Goodbye!、复审加固退出清理（SPEC F39） |
| v0.16 | /route 路由手动挡——auto/react/plan 三档 + ROUTE_MODE 环境默认 + 面板第 9 项，范式选择权交还用户（I6 精确化：兜底只属于 auto 档） |
| v0.17 | 提示词面审计——工具描述/工作纪律/路由任务类型学（M0 执行动词对冲 + M1 三问判据与 few-shot）/摘要提示 + architect/dev/reviewer 三 Soul；教训写进模型每次都看得到的地方 |
| v0.18 | Web GUI M1——SSE 流式对话页 + FastAPI 服务层 + 内核事件化（emitter/cancel_check/on_fail 三缝注入、confirm 审批缝加宽、协作式取消），CLI 一字不变 |

详细变更与学习要点见 **[ReleaseNotes.md](ReleaseNotes.md)**。

## 配套学习资料

- **机制解析 / 演进设计**：`docs/agent-design-notes.md`（每章标注对应的代码事实）
- **项目 SPEC**：`docs/agentkeel-spec.md`（SDD V2.0 模板：Intent → Domain →
  Architecture 六问 → Invariants → Acceptance Criteria，展示"AI 时代怎么写规格"）

## 声明

- 教学项目：无持久化、无任务级并发、无流式——每处省略都是刻意的
  （v0.18 Web 模式是「无流式」的第一个例外：流式 + 每 turn 一个工作
  线程，CLI 路径仍单线程同步），演进锚点见 SPEC §2/§18
- `.env` 与 `*API*Key*.txt` 已被 `.gitignore` 覆盖，请勿提交密钥
- 欢迎对照 [ReleaseNotes.md](ReleaseNotes.md) 按版本号逐个 checkout 阅读，体会每个设计决策的"为什么"

# Release Notes

学习者跟踪各版本迭代的编年记录。**新版本追加在最上面**；每个版本标注：
变更清单、关键 commit、学习要点（对应素材库 `docs/agent-design-notes.md`
的章节编号）。

版本编号规则：`v0.M` = 里程碑迭代（加法式演进，不破坏教学叙事）；
里程碑内的小修记为该版本的 patch 条目，不单独占号。

---

## v0.18 — Web GUI M1：SSE 流式对话页 + 内核事件化（2026-11-20）

主题一句话：**CLI 与 GUI 同内核并存——`--web` 只是换交互面**。终端
REPL 之外多一块浏览器对话页：SSE 流式打字机、工具卡、计划步骤清单、
审批模态（diff 预览 + allow/deny/allow_all）、协作式取消、断线重连
重放/resync、离线 CDN 降级。完整设计见
`docs/superpowers/specs/2026-11-11-gui-m1-design.md`（14 任务分 4 chunk
全闭环，逐任务执行纪要与挂账在 plan 文档 `docs/superpowers/plans/
2026-11-11-gui-m1.md` 各任务补遗，共 44 个 commit）。

**回答的问题**：流式输出、富卡片、审批模态这些"现代 Agent 体验"要不要
造第二套内核？答案是不造——内核（react/agent/planner/provider/tools/
main.run_turn）加缝不加分叉：三条新缝全部是可选参数默认 None（CLI 路径
零感知），Web 服务层（webserver.py）与 REPL 走同一条装配序列，交互差异
收口在三处可跳过的终端件上（启动面板/按键监听/终端确认门）。

- **内核事件化（react/agent/planner/main）**：run_react/run_plan/run_turn
  新增 emitter(type_, data)（事件上行）/ cancel_check()（协作式取消
  探针）/ on_fail(reason)（失败归类回调）三个可选注入缝；不带 --web
  不 import fastapi（缺依赖只在 --web 时报错指路）——CLI 行为一字不变
- **react 流式双轨（8572160）**：emitter 在场走 provider 新收口
  chat_completion_stream（stream_options include_usage 每档案探测一次，
  端点拒收自动降级并记档）；取消探针逐 chunk 问一次；reasoning 不混入
  答案正文；usage 缺失走估算（budget_update.est=True，宁高勿低口径不变）
- **重试收窄（provider）**：流式重试窗口收窄到首个**可观察**片段前——
  已有任何 content/tool_calls 片段后任何错误立即翻译 LLMUnavailableError，
  不重发（重发 = 屏幕重复文本，宁可失败）；reasoning 不算——不进打字机
  不进气泡，重发没有可见重复文本的代价，reasoning-only 后瞬态错误仍可
  重试（成对专测各钉一半，见素材库 5.10.9）
- **plan 内核粗粒度事件 + 取消检查点（9bf7fb6）**：phase_started/
  plan_created/step_started/step_finished 四事件；取消 = 步骤间/工具
  循环头两处 cancel_check 探针 + 步骤内短路传导（内层取消返回 None
  层层上浮，非独立探针）；被取消的步骤无终态事件是 16 事件表既定
  （前端按 started/finished 差集推导）
- **审批缝加宽（tools，486ae8f，本版唯一破坏性协议改动）**：confirm
  回调契约 description 单参 → (description, name, arguments) 三参——
  web 模态的 diff 预览（write_file 产 unified diff、bash 产命令原文，
  approval_preview）无从构建则缝必须加宽；内置 2 处 + 7 个测试文件
  35 处假回调机械迁移；CLI 打印行为一字不变（diff_preview 是 web 的
  事，CLI 不加行保输出形状 pin）
- **WebConfirm 审批模态服务端半边（78fbf33）**：emit approval_requested
  → Event.wait(600s) → POST /api/approve 回填 allow/deny/allow_all，
  超时从严 = deny；allow_all 走 set_auto_approve("all")（会话档，I9
  三要件语义与 CLI /approve all 同源）；经 set_interactive_confirm
  注册进既有确认链——react/subagent 的 execute_tool 零改动触达
- **协作式取消（8bc2669 + ed5b7f3/27dcae2）**：POST /api/cancel 置
  cancel_flag + 审批挂起中按 deny 决议（取消即停止，被取消的 turn
  不再执行任何工具）；StreamCancelled 在 react 层捕获绝不穿透 worker；
  旗每 turn 在 busy_lock 内重绑（防单次取消毒化后续所有 turn）
- **事件总线（events.py，L0 新模块）**：Event{type,seq,ts,data} 统一
  信封，seq 进程内单调自增 = 重放与去重唯一凭证；订阅者有界队列溢出
  只丢 message_delta（最终全文以 message_done 为准）并置 resync，其余
  事件溢出判死——发布永不阻塞
- **SSE 下行 + 对话页（c3c46ef + be70a44/a60dd10）**：/api/events
  Last-Event-ID 重放、缺口/慢订阅者 resync、15s 注释行 keepalive；
  webapp/index.html 单文件零构建，marked CDN 不可达降级 `<pre>` 纯
  文本不白屏。工具卡与计划清单只在 turn 进行期可见（不入 history，
  收尾随全清消失——计划既定简化，live 验收知悉项不当 bug 报）
- **执行期逮住的跨层缺陷**：计划文本的页面 dispatcher 把 SSE 完整信封
  当载荷直传（fn(JSON.parse(e.data))）——五类前端功能对真实后端全废且
  spec 评审按计划比对天然放行；a60dd10 修复 + 契约测试钉住，教训沉淀
  素材库 5.10.9（跨层契约必须契约测试钉住，字段名核对替代不了）
- **明确不做/挂账 M2**：web 斜杠命令（/ 开头 422）、CLI 接 diff 预览、
  WEB_PORT 非法值友好报错、tool_call_finished 的 ok 前缀归一化、前端
  sanitize（marked→DOMPurify）与 Minor 9 条、信封契约测试的无头浏览器
  形态、审批 wait 循环感知取消旗、WebConfirm 超时竞态残余窗的小锁收口
- **版本**：commands.VERSION / mcp.CLIENT_INFO 未随本版 bump（仍 v0.17）
  ——升版属代码面改动，记入收尾待办
- **测试**：新增 tests/test_v18_offline.py 39 项（事件总线信封/重放/
  溢出纪律、流式拼装、重试收窄、取消、审批缝契约与 approval_preview、
  react/plan 事件序列 pin、run_turn 注入与失败载荷）+ 
  tests/test_v18_web_offline.py 22 项（装配与 /api/state 投影、SSE
  重放/resync/信封形状、turn 生命周期、审批四流、取消三态与不毒化）；
  test_structure_offline.py 新增 1 项（L0-L2 禁 import web 层）+ LAYERS
  登记 events(L0)/webserver(L3)。全仓 **25 套 360 项全绿**（pytest；
  v18 两套件按模块头声明为 pytest 专用、无 standalone 入口，其余 23 套
  沿例可双跑）；live 验收（真实 key：GLM/MiniMax 真流式、审批模态
  全链路、断线重连）挂账待用户配合执行

学习要点（素材库 5.10.9）：协作式取消 = 标志位不靠异常穿透（探针在
内核自选的检查点问一次）；重试收窄 = 重试幂等性以"无可观察输出"为
前提，流式打破前提则重试条件跟着收窄；加宽既有缝先量迁移面（缝是
契约不是参数）；跨层契约要契约测试钉住——计划文本自身可能是缺陷源，
按计划比对的评审有结构性盲区。

---

## v0.17 patch — MCP 握手自愈：uvx 慢启动三连翻车（2026-11-11）

**回答的问题**：用户连开三次程序，fetch server（uvx 拉起的 modern
server）第一次 initialize 超时、第二次被拒（-32022 "connection is
serving the 2026-07-28 protocol"）、第三次成功——同一 server 三种
结局，为什么？

诊断：波动的不是 server 是 uvx 启动耗时（Windows 温启 2-7s、冷启
10-30s）落在 3s 探测窗的哪一侧。根因是 mcp.py docstring 自己预言过的
取舍（"modern server 慢过探测超时会误判 legacy——initialize 必败"），
而"stdio 本地 spawn 3s 极宽裕"的假设被 uvx 打破：**超时窗口的宽度
不是协议属性，是启动链属性**（同窗口对 npx 极宽裕、对 uvx 不够用）。

- **mcp.py DISCOVER_TIMEOUT 3→10**：加长只惩罚沉默 legacy 的超时
  回退路径（-32601 即败回退不变）
- **握手状态机第④转移**：initialize 被拒且 code=-32022（server 亲口
  承认在服务 modern 协议、进程已醒）→ 重发 discover 秒回自愈；非
  -32022 照常上抛（否决面测试钉死）
- **McpRejected 异常**：JSON-RPC error 响应保留结构化 code（握手
  判据用，不嗅探自家错误文案）
- 新夹具 `mcp_slow_modern_server.py`：live 时间线浓缩到测试尺度
  （睡 1.2s 模拟 uvx 启动，拒绝形状照抄实测），红态异常消息与 live
  一字不差
- 测试：红态 ×2（探测窗 pin、自愈路径）+ 否决面守卫 ×1；全仓 23 套
  **298 项全绿**（pytest + standalone 双跑）
- 残余风险记档：uvx 极端冷启动超总窗仍标 failed，重启即愈（uv 缓存
  随跑变热——"第二次或第三次就成功"的体感正是这个机制）

学习要点：失败消息本身是诊断的第一现场（-32022 一句话完成定位）；
docstring 里的"已知取舍"不是免责声明，是等待实证的预测——当初按取舍
写好慢启动夹具，这次红态就是现成的。

## v0.17 patch — 路由默认档 auto→react（2026-11-11）

**回答的问题**：三跑对照的精确版结论（react 是默认、plan 是付费升级）
推到极致——既然 react 永远是更省的先验、M1 判词对多数简单任务是纯
损耗，就不该让每一轮都付判词钱。用户拍板：react 做成默认动作，auto
和 plan 由 /route 设置。

- **router.py**：`effective_route_mode` 未设态返回 (react, "默认")；
  auto 降为显式选择（ROUTE_MODE=auto / /route auto，来源标"环境"），
  M0/M1 判别机器原样保留、只是不再默认上电；坏值告警回退默认档 react
- **顺带修红态逮住的哨兵碰撞**：初版 `getenv("ROUTE_MODE", "react")`
  的 fallback 值撞进 `raw in ("react","plan")` 环境分支，未设态被误标
  "环境"——修法 None 判断前置于清洗。教训：getenv 的 fallback 是哨兵
  不是分支值，必须避开合法值域（v0.16 的 fallback "auto" 恰好不撞，
  换 "react" 就撞了）
- **commands.py**：/route auto 文案"恢复自动"→"打开自动判别"（它不再
  是默认，"恢复"是误导）；面板默认显示 react(默认)；hint 尾行同步
- **诚实代价（记档）**：丢掉"不确定任务自动升级 plan"的保护网——
  三跑对照证明这张网对简单任务收的保费（每轮 M1 判词）大于赔付；
  复杂任务的保护改由用户按需开启。I6 兜底语义不变（本就只属于 auto 档）
- **策略形状（用户补充表述）**：低成本 react 先跑、效果不好再升级
  plan 重跑——失败升级梯，与项目自身分层哲学同构（M0→M1、解析三级
  递减、模型档案手动档）；升级信号由人给出，看交付质量比 M1 看输入
  形状预判更准
- 测试：红态实证 ×3（默认档 pin、默认直达、清挡回默认）先证 FAIL 再
  修；v04/v15.1/v16/v17 四套旧 pin 点同步（M0/I6 机器测试统一显式
  ROUTE_MODE=auto 进档）；全仓 23 套 295 项全绿（pytest + standalone 双跑）

学习要点：改默认值是最便宜的"决策制度化"，但默认值是产品哲学的显影
——自动化的出路不是更聪明，是可越过（v0.16 哲学往前一步：默认就该
越过）；改 fallback 哨兵时先问"它会流进哪个分支"。

## v0.17 patch — plan 内核复跑验证 + 两提示词提速补丁（2026-11-10）

**回答的问题**：三修后复跑同一任务交付完整（22m48s，零乱码零幻觉）但
太慢——95 次 LLM 调用 × M3.1 强制 thinking（单轮 3-9k completion tok）
叠加三处纯浪费：60 轮触顶零产出、同一解析做三遍、cmd.exe 适配坑每个
子任务冷启动重踩（素材库 5.10.8 复跑段）。

- **runtime.py `_collect_env`**：Windows 行点名 head/tail 并给具体替代
  （分页用 more、复杂文本处理写脚本文件）——旧文案只点 sed/grep/awk，
  head 靠"等"字类推没压住，5 个子任务各踩一次报错（fresh 子任务不继承
  适配经验，纪律 #3 的"对照平台说明"也没得对照）
- **planner.py `PLANNER_SYSTEM` 第 4 条**：粒度宁粗勿细——同主题多问
  （查询+核验、酒店+报价）合并为一步，附冷启动代价说明；实测 5 步拆出
  两两重叠的串联
- **顺带修潜伏测试缺陷**：test_v08 est_sys 边界断言在全套运行时拿到
  前序测试缓存的 prompt 快照（`_fresh_db` 只换库不重置 runtime 快照，
  顺序依赖）——补 `runtime.reset_prompt_cache()`；环境块加行只是把
  潜伏缺陷顶出水面，不是新引入
- 测试：红态实证 ×2（环境块 head/more 点名、Planner 合并指引）先证
  FAIL 再修；全仓 23 套 294 项全绿（pytest + standalone 双跑）
- 第三跑收尾（素材库 5.10.8 三跑对照）：glm + --resume + react 复核
  同任务 1m37s 交付——三变量混跑不可单归因给范式，同条件范式税是
  1.3 实测的 2 倍调用；精确边界=react 是默认、plan 是付费升级
- 结构性优化挂账不做：触顶半成品传递、子任务并行、工具结果缓存——
  等下次 live 信号

学习要点：速度账的大头常是模型 thinking（换档是零代码最大杠杆）；
提示词面的坑要点名具体命令而非靠"等"字类推；fresh 子任务不继承适配
经验，环境块是唯一每步都注入的通道——它说什么，每一步就省什么。

## v0.17 patch — plan 内核预算链三修：多内核修复传播漏网（2026-11-10）

**回答的问题**：live 冒烟「石家庄→保定出差火车+酒店查询」在 plan 内核
四个子任务全部 5 轮触顶零交付（3m39s），Synthesizer 在无工具纯文本阶段
幻觉 delegate、M3.1 原生格式泄漏成乱码——react 吃到的每项预算修复，plan
内核一样都没吃到（素材库 5.10.8）。

- **main.py**：run_turn 的 plan 分支补传 `max_iter`——此前只有 react
  分支传，executor 硬编码 5 轮。一行漏传 + 两处硬编码（agent.py/
  executor.py）= 同一条预算链上的三个病灶
- **agent.py / executor.py**：两执行器默认 cap 5→20（对齐 react 入口
  默认）；循环内"剩 3 轮注入一次收尾提示"补课，守卫与 react 一致
  （小 cap 豁免、只注入一次）
- **react.py**：收尾提示文案提为 `BUDGET_NUDGE` 共享常量——单一事实源，
  两内核文案不漂移（v0.4 prompt 漂移问题的预防针）；react 注入处改引
  常量，文案不变
- **executor.py SYNTHESIZER_SYSTEM 第四条**：步骤未完成时如实转达、
  不编造数据补齐、不调不存在的工具（综合阶段没有工具）——直指 live
  实测的幻觉 delegate
- **配套发现**：plan 内核自 v0.2 起零测试覆盖——286 项全绿但绿得没有
  根据，cap=5 因此潜伏至今
- 测试：新增 tests/test_plan_kernel_offline.py（plan 内核第一份覆盖，
  6 测试：预算链行为+签名 pin / 零漂移守卫 / 综合器提示 / 注入行为 /
  常量共享）；红态实证（首跑 4 failed / 2 passed，4 红正是三修目标）；
  全仓 23 套 292 项全绿

学习要点：多内核架构下每个横切修复必须问一句"另一个内核吃到没有"——
横切关切没有单点收口，漏网点随内核数量线性增殖；"全绿"的可信度以
覆盖面为界。

## v0.17 patch — 诚实失败信号包：stocks 冒烟四修（2026-10-27）

**回答的问题**：首次 live 冒烟双双触顶、零最终答案（5m42s）烧出的四个
问题怎么修——文案对人撒谎、软提示压不住写脚本、Lead 无说明重做全程、
scratch 污染仓库根（素材库 5.10.7）。

- **react.py**：失败占位提为 `BUDGET_EXHAUSTED` 常量；收尾提示从抽象的
  "不要大动作"改为点名具体禁止动词（写文件/跑脚本/新检索）+"宁可结论
  简短，不要半途而废"——抽象范畴压不住 12k-token 的脚本写作
- **subagent.py**：delegate 控制台文案按回传事实分流——触顶打
  「未完成（达迭代上限）」，不再谎报「完成…结论已回传」。I4 本来就
  如实（Lead 模型一直拿得到失败文案），撒谎的只是屏幕投影，骗的是人
  不是模型
- **runtime.py 纪律 #7**：子任务回传失败或未完成声明时，先向用户如实
  转达状态与已落盘产物，再决定收窄重派还是亲自接手——本次 Lead 默默
  重做全程，时长 token 双倍、同一堵墙撞两次（上下文隔离的代价现场）
- **runtime.py 纪律 #8（复跑后推广）**：临时脚本与中间产物放专门子目录
  不落仓库根——stocks 实测 6 个 scratch 顶红结构测试，dev/sre/dba/
  network 共用同一套 bash+write 运行时是同一失败面；分层：本能进纪律
  （通用），领域目录进 soul（stocks 的 analysis/）
- **souls/stocks.md 工作区卫生**：脚本与中间产物一律放 analysis/ 子
  目录——本次 6 个 scratch .py 落仓库根，结构测试被顶红
- **顺带**：.env 的 `MAX_ITERATIONS=10` 覆盖（v0.13.1 之前的旧默认）
  改回 20——配置漂移不报错，只以任务失败的形式现形
- **冒烟复跑验证（cap=20，同日）**：交付闭环达成（完整报告 +
  reports/601888/ 落盘 + 根目录零污染）；三项修复 live 原文验证
  （「未完成（达迭代上限）」文案 / 工作区卫生 / Lead 侦察→重做→披露）。
  SubAgent 仍触顶——M3.1 强制 thinking 单轮 15k tok + 全量取数策略本身
  是 25+ 轮的活，交付由 Lead 兜底完成。顺带补 soul 两句：报告落
  reports/（两代产物位置对齐）+ 分阶段交付策略（先落骨架再充实，触顶
  也留半成品）
- 测试：红态实证 ×4（delegate 未完成文案 / 纪律 7 条 / stocks 卫生句 /
  收尾提示动词）先证 FAIL 再修；全仓 22 套 285 项全绿（复跑补充丁后
  286 项）

学习要点：失败路径上的三条纪律——屏幕投影不得比回传事实乐观；点名
动词的提示强于抽象范畴；隔离省 token 的前提是子任务有结论可回传。

## v0.17 patch — stocks soul：股票分析员角色（2026-10-27）

**回答的问题**：数据强时效领域（行情）的角色怎么配——模型记忆里的
价格必然过时，分析员角色的一切价值建立在"数据必须工具现取"上。

- **souls/stocks.md（数据驱动型）**：白名单 = sre/dev 全动作面 +
  tavily_search；两条 soul 级红线——严禁交易操作（只分析不操作资金）、
  严禁凭记忆报行情数字（凭记忆报价 = 编造）；数据获取约定 = bash +
  urllib 拉公开接口（东财 push2 / 新浪 hq，零第三方依赖）+ tavily
  资讯研报 + 报告 write_file 落盘（文件名带日期与代码）
- **零代码**：花名册自动发现（v0.6 机制）；tests/test_souls_stocks_
  offline.py 3 项 pin（roster+解析健康 / 白名单语义含 I12+v13 契约 /
  正文双红线）——红态实证先行（soul 解析 fail-fast，pin 挡在启动前）
- 测试：全仓 22 套 283 项全绿

学习要点：强时效数据领域的提示词面——"数字必须来自工具实时获取"
比任何分析框架都重要（对照 5.10.6 词典效应：模型的"知道"来自训练
冻结，行情是流数据）。

## v0.17 patch — 失败纪律类分：write/execute 失败禁变招（2026-10-27）

**回答的问题**：确认门守住了"第一次动手"，谁来守"失败后的第二次变着
花样动手"？/approve all 场景下一次写失败后模型自主换姿势重写，全程无
第二道确认；v0.13.1 软熔断只数拒绝（denials）不数执行失败（failures），
失败这条路没有熔断。

- **纪律 #2 类分（runtime.py）**：read/研究类失败"两次换法"不变——
  这条纪律的出生场景（sre 连不上集群换 wsl）里换法恰恰正确；write/
  execute 类一旦失败不得换方法重试，立即停下如实报告失败经过并请用户
  确认下一步（失败后的变招可能放大破坏）。灵感来自 WorkBuddy 对照
  分析的"执行失败后严禁变通重试"铁律（素材库 5.11 对照研究 3）
- **红态实证**：新断言（纪律含"写文件与执行命令"类分）先对旧文案证
  FAIL，改文案转绿
- **顺带（test_structure_offline.py）**：复跑全仓抓出 demo_bug 靶子未
  登记层级（10-17 落盘后全仓套件未再跑过，红潜伏了十天）——_SCRATCH
  名单分化两类：一次性 scratch（只减不增）与常驻测试靶子（长期在盘）
- 测试：全仓 21 套 280 项全绿（v17 套件新增 1 断言）

## v0.17 — 提示词面审计 + 路由任务类型学 + Soul 三件套（2026-10-17）

主题一句话：**提示词是源代码——CC 换模型不降智的秘密是把智力从权重
搬进上下文组装（素材库 5.10）；本版把七面账本兑现成代码里的文案**。

**回答的问题**：① 如何靠优化提示词内容让 AgentKeel 更聪明（不是加
机制，是把教训写进模型每次都能看到的地方）；② 编程/诊断类任务为何总
被路由进 plan——序列词信号把"有先后"误当成"计划可冻结"。

- **面 1 工具描述即教程（tools.py）**：bash 描述前移 v0.13.1 的环境坑
  教训——多行脚本（跨行 python -c）在某些 shell 下被静默吞掉且退出码
  0，先 write_file 脚本文件再执行；read_file 描述教"编辑前必先读"并
  点名 write_file 写前冲突检测的后果——教训从"失败后的恢复提示"前移
  到"调用前就知道"
- **面 2 工作纪律扩容（runtime.py）**：_WORK_DISCIPLINE 三条环境纪律
  扩成六条，补开发纪律——改前先 read_file / 多步任务收尾总结实际改动 /
  不确定先确认不靠猜；所有角色统一追加的通道不变（soul 整体替换 base
  也带得上）
- **面 4 路由任务类型学（router.py）**：M0 新增执行动词表 _REACT_VERBS
  （写/改/修/调试/排查/重构/实现/部署/安装/报错/异常）——命中时否决
  plan 短路、降级"拿不准"交 M1 复判（无 client 自然落 I6 兜底 react）；
  plan 甜区零漂移（无执行动词的调研/流水线仍直判 plan，不多付 M1）；
  M1 提示词提为模块常量 _ROUTER_SYSTEM 并按三问判据重写（硬反馈改写
  计划→react / 子任务独立→plan / 成品交付→倾向 plan）+ 两栏典型任务
  类型 + 四条 few-shot（含序列词陷阱样本"先读 config 再改路由然后跑
  测试"→react）；planner.py 刻意不动——类型学是选择器的知识，不是
  被选者的知识
- **面 7 摘要提示（compaction.py）**：SUMMARIZER_SYSTEM 补排除项——
  省略对话过程与寒暄，只留对继续任务有用的信息（决定与环境事实 v0.8
  起已有，红态钉的是"不是过程"）
- **面 3 Soul 三件套（souls/*.md）**：architect（只读架构：读代码识
  结构、权衡方案给推荐）/ dev（全动作开发：小步修改每步验证，白名单
  同 sre）/ reviewer（只读评审：Critical/Important/Nit 分级、意见必须
  可执行）——list_souls 自动发现零代码；三者均带 load_skill（v13 工具
  契约）、均无 delegate（I12）
- **版本**：VERSION v0.17、CLIENT_INFO 0.17、面板代号 Router→Prompts
- **明确不做**：不加新工具（search_files/project_map 留挂账）/ 不做
  reviewer 第二次 LLM 调用（harness 纪律层）/ 不做 prompt 文件外置
  （7.4 资产化另立版本）/ planner 提示词不动（选择器/被选者分界）
- **测试**：tests/test_v17_offline.py 10 项，红态先行（首跑 8 红 2 绿
  ——两个绿是零漂移守卫，恰好证明未触碰路径真的没动）；全仓 **21 套
  280 项全绿**（pytest + standalone 双跑）
- **学习要点（素材库 5.5/5.10）**：分野不是步骤多少，是反馈是否改写
  计划——序列词只说明有先后；提示词优化的正确姿势是逐面审计（这个面
  有没有教会模型一个它本来会做错的决定），不是给 system prompt 堆形容
  词；教训入 schema 在本项目有 v0.7（recall 查询语义）/v0.13.1（bash
  空输出恢复提示）先例，本版是推广不是从零建

## v0.16 — /route 路由手动挡：范式选择权交还用户（2026-10-17）

主题一句话：**路由器替人判断是便利，不是垄断——auto 是默认，手动是例外**。

**回答的问题**：范式选择完全由 Router 说了算（M0 启发式 → 拿不准升级
M1 LLM 判别），用户想按任务性质自己选：短任务不想付 M1 的判别往返，
明确的多步任务想直接走 plan。

- **变更**：① `/route` 命令（/model 同款交互）——无参查看当前模式与
  来源，`/route auto|react|plan` 三档设置（react/plan 固定内核跳过判别、
  auto 恢复自动），非法值列出合法档且现状态不动；会话级，重启回
  ROUTE_MODE/auto（/approve /quiet 同款）；② 手动挡事实源在 router
  （L0 零新依赖）：模块级 `_override` > `ROUTE_MODE` 环境变量 > auto，
  收拢为 `effective_route_mode() -> (模式, 来源, 坏值警告)` 三元组；
  `route()` 开头查生效模式、非 auto 直接返回 Decision——**main.run_turn
  零改动**，`[router] mode=... | 手动指定（/route），跳过判别直达 plan
  内核` 照打，强制挡全程不触 client（M1 判别往返是 auto 的钱，手动挡
  一分不付）；③ 面板第 9 项 `路由=自动 / plan(手动) / plan(环境)`——
  与 route() 同源（面板说 plan(手动)、下一轮就真跑 plan 内核）；hint
  尾行动态化（固定时提示 /route auto 恢复）；ROUTE_MODE 坏值告警回退
  auto（F37/F39 同款），警告走沙箱警告同款槽位；④ .env.example 登记
  ROUTE_MODE（注释档，默认 auto = 现行为零漂移）
- **I6 精确化**：兜底 react 的语义只属于 auto 档——手动挡本就绕过
  路由判别，解析失败/拿不准轮不到它说话
- **明确不做**：`--route` CLI flag（单发用 ROUTE_MODE 环境变量）/
  持久化写盘（重启回 env 默认，与全部会话级开关一致）/ SubAgent 跟随
  （delegate 直走 react 不经 run_turn，路由只管 Lead 的范式选择）
- **测试**：tests/test_v16_offline.py 8 项（手动挡契约含哨兵 client
  反证零触碰 / auto 零漂移 / 三元组优先级与坏值 / set_mode 严格校验 /
  命令四态 / 面板第 9 项 + hint 动态 + 坏值警告槽位；红态实证：首跑
  `router has no attribute '_override'` 后转绿）；全仓 **20 套 270 项
  全绿**（pytest + standalone 双跑）
- **学习要点（素材库 5.5）**：自动化与手动控制的分界——默认自动化
  （省心），随时可手动（可控），手动挡的实现成本可以低到"查一个变量
  提前 return"（router.py 40 行，main 零改动）；开关进面板不进文档
  ——投影哲学的第 9 个受益者

## v0.15.2 — 启动 LOGO：ANSI Shadow "AGENTKEEL"（2026-10-16）

主题一句话：**启动画面有龙骨的仪式感，面板保持状态投影的本分**。

**回答的问题**：启动画面没有项目标识，看起来像随手一个脚本，不像一个
被认真对待的"作品"。

- **变更**：① `commands.STARTUP_LOGO` 纯常量——ANSI Shadow "AGENTKEEL"
  全拼一行版（6 行大字 + 76 列底边横线；ANSI Shadow 无小号，用户从
  三个真实渲染候选中选定全拼；横线程序化生成与大字等宽——手数字符
  实测写过 72，被形状契约当场咬住）；② `main._print_logo` 幕布打印点
  在 main() 入口（--install-skill 短路之后）——别名/extensions/mcp
  等启动信息**全部落在幕布之下而非之上**（同版修订：用户实测反馈
  信息行混在大字上方很乱）；LOGO 是启动仪式（一次性），面板是状态
  投影，**/banner 重看不带大字**（查状态不是重演仪式，startup_panel
  不感知 LOGO）；③ VERSION / mcp.CLIENT_INFO 随升 0.15.2，v15_1
  版本 pin 与薄壳等价测试随契约事件同步；④ 退出告别语 `Goodbye!`
  （同版修订②，对齐 Claude Code 的退出体验）——REPL 三出口（/q /
  EOF / Ctrl+C）汇合点的最后一行，单发等提前 return 的路径（单发 /
  管道空输入 / --model 非法档名）不打（一次性 CLI 调用无告别仪式）；
  一行 print 无逻辑分支，诚实边界 = 无单测靠 live 验证；⑤ **复审加固
  （当版复审 Important，SPEC F39）**：REPL 退出汇合点不设防——`stop()`
  的 taskkill 子进程调用裸 `TimeoutExpired`（两个 `wait` 都捕了、唯独
  它没捕，防线不对称），穿出即中断 `manager.shutdown()`，sessions 永不
  清空 + 跳过 session_end/Goodbye。修法三层：超时回退 `p.kill()` 直杀
  （与 POSIX 分支 terminate→kill 对称）；单 server 清理失败收拢进
  `shutdown()` 返回值、不拦其他 server（与"单 server 启动失败不拦
  接入"对称）；main 汇合点 try/except 兜底（Goodbye 必达）。同轮
  小修：`MAX_ITERATIONS` 非正整数（'-20'/'0'）与坏字符串同待遇告警
  回退——旧实现静默放行，run_react 零轮假回答
- **编码安全（实验证实，非声明）**：LOGO 全部制表符（█ ╗ ╔ ═ ╝ ╚ ║
  ─）实测均可 GBK（cp936）编码，GBK 终端原样可显——其中只有 ─ 在
  strict GB2312 09 区，其余在 GBK A8 扩展区（复审更正：初版声明
  "全在 GB2312 09 区"失实）；且启动即 setup_utf8_console() 切 UTF-8
  ——零运行时降级分支，"GBK 可编码"用回归测试钉住（未来改字混入
  不可编码字符当场红）
- **测试**：tests/test_v15_2_offline.py 6 项（形状与 GBK 契约 / 幕布
  打印 / /banner 轻量 / 清理健壮性 / taskkill 超时回退 / 版本双源——
  后三项复审加固，红态实证后转绿）；全仓 **19 套 262 项全绿**
  （pytest + standalone 双跑）
- **学习要点（素材库 5.7）**：仪式与投影分离——大字打一次，开关面板
  随查随在；想清楚"屏幕上什么是恒定的、什么是活的"，两类渲染就互不
  污染

## v0.15.1 — /banner：随时重看启动面板（2026-10-16）

主题一句话：**启动横幅会被任务输出冲走，/banner 让它随查随在**。

**回答的问题**：跑长任务后想核对当前开关与参数，只能翻屏或重启。

- **变更**：① `commands.startup_panel` 共享渲染器——横幅 + [switches]
  八项 + 沙箱警告收拢一处，`main._print_startup` 变薄壳，/banner 与启动
  **同一投影零漂移**（薄壳等价测试钉死）；② `/banner` 命令——现场重读
  事实源（投影不是快照：/quiet 换档后立刻反映），省开机引导尾行；③
  `effective_max_iterations()`——MAX_ITERATIONS 解析收拢为 (值, 坏值警告)
  二元组（switch_profile 同款），启动与 /banner 同一事实源；④ VERSION
  单一事实源迁往 commands.py（渲染在哪版本在哪），mcp.CLIENT_INFO 随升
  0.15.1；v08 注册表 pin、v13_1 默认上限 pin 随契约事件同步搬家
- **测试**：tests/test_v15_1_offline.py 5 项（注册 / 渲染无引导尾行 /
  投影活性 / 解析契约 / 薄壳等价——首版实现多打一个空行被等式当场咬住）
  ；全仓 **18 套 256 项全绿**（pytest + standalone 双跑）
- **学习要点（素材库 5.7）**："观测是投影，不是第二份状态"的延伸——
  投影做成纯函数、多消费点共用，"随时重看"天然反映现在而非快照

## v0.15 — MCP 双代 stdio 客户端：工具无限（2026-10-15）

主题一句话：**MCP 双代 stdio 客户端——工具无限，与 Skills 的"知识无限"
对仗**。工具表不再硬编码：server 进程自己声明工具，client 运行时发现
并调用。v0.13 拍板"只做 Skills（MCP 顺延）"、v0.14 让位于 /model，
本版立项并当日实现。不引入官方 SDK，mcp.py 单模块手写最小客户端；
协议事实基线自官方规范逐条核实，完整设计见
`docs/superpowers/specs/2026-10-15-mcp-client-design.md`。

### 变更
- **① `.mcp.json` 配置多 server**：项目根一份配置（与 Claude Code
  同构），字段 command（必填）/ args / env / cwd；多 server 是 map
  天然支持 N 个；无此文件 = MCP 整体关闭零开销（等价 v0.14 行为）；
  单 server 连接失败跳过不拦启动，原因在 /mcp 可见；.gitignore 已含
  .mcp.json（env 字段可能写 key）
- **② 双代 auto 协商（官方 Inspector 同款）**：每 server 独立——探
  server/discover（modern 盖章，3s 短超时），正常响应 = modern 会话
  （此后每请求 _meta 携带 protocolVersion/客户端能力/身份）；JSON-RPC
  错误或超时（沉默的旧 server）回退 legacy initialize 三步握手；迟到
  的 discover 响应由请求 id 配对天然丢弃。stdio 传输显式 UTF-8，
  server 的 stderr 进环形缓冲不刷屏（/mcp 详情可看）
- **③ annotations 映射三级安全门（从严默认）**：destructiveHint:true→
  execute（恒确认）、readOnlyHint:true→read（自动放行）、其余/无标注
  →write（默认确认）——hints 不是保证，映射到的是确认档位不是信任
  本身；工具名命名空间化 `mcp__<server>__<tool>` 经
  extensions.register_tool 三表注册（mcp.py 是 L2 组装层，
  execute_tool 内核零改动）
- **④ /mcp 管理命令**：无参 = server 列表（协议时代/状态/工具数 +
  每工具安全级别）；带名 = 单 server 详情（握手结果/能力/stderr
  尾部）；空配置、失败原因、未知名称都返回文案——管理面不静默
  （SPEC 新增不变量 I28）
- **⑤ SubAgent 默认拒绝 MCP 工具**：无白名单 soul 自动剥离 mcp__*
  （外部 server 的工具面不可预知，放权必须显式）；soul 白名单显式写
  mcp__ 名才放开；main 三个出口统一 mcp.shutdown() 树杀子进程
- **⑥ 测试**：tests/test_mcp_offline.py 40 项，含终审修复回归 1 项（配置解析/双代握手
  三分支/超时/notification 跳过/annotations 映射/命名空间注册/
  tools_for_soul 剥离与白名单放开/status_report 三态/tools/call
  错误回填），配自写双代夹具 server（tests/fixtures/ ×2，真 spawn
  真 stdio 管道，零网络零 Node 依赖）；全仓 **17 套 251 项全绿**
  （pytest + standalone 双跑）

### 学习要点（素材库 7.3）
- **探测-回退是协议时代协商的最小解**：不确定对端说哪代方言，先发
  便宜的探测再按响应形态选会话；超时不是故障是信号——规范的 server
  对未知方法回 -32601，沉默的 legacy server 靠超时识别（官方 Inspector
  默认 legacy 同因）
- **信任边界永远在 Host（宿主 CLI，即本 Agent）**：server 自报的
  annotations 只是"hint 不是保证"，映射到的是确认档位不是信任本身；
  无标注从严 write、SubAgent 默认拒绝是同一哲学——放权必须显式
- **Windows 管道阻塞 IO 的现实**：没有 select 就用线程+队列（读线程
  塞行、请求方按 id 配对取）；.cmd shim 坑两则——spawn 前 shutil.which
  解析全路径，退出 taskkill /T /F 树杀（孤儿孙进程握着 stdout 写端能
  让 stop() 挂死）

---

## v0.14 — 命名档案制：多 LLM 配置 + /model 切换（2026-10-14）

用户之问：有 GLM 与 MiniMax 两个 token 计划，能不能像 Claude Code 一样
配置多个 LLM、/model 运行时切换？范围决策：**先手动切换**——自动分诊
（复杂任务强模型/简单任务便宜模型）留 v0.15，本轮先把"多档可切"的
机制面立住。

### 变更
- **① 命名档案制（provider.py）**：`.env` 里 `LLM_PROFILES=glm,mini`
  列档案名，每档案 `LLM_<名大写>_{API_KEY,MODEL,BASE_URL}` 必填、
  `_CONTEXT_WINDOW` 可选，`LLM_TIMEOUT` 全局共用。**向后兼容是不变量**：
  不设 LLM_PROFILES = 单档案 default 走既有 LLM_* 键，v0.13 的 .env
  一行不用改。坏档案警告跳过不拦启动（I16），全部不可用才 RuntimeError
  指路 .env.example；LLM_DEFAULT_PROFILE 无效告警回退第一档
- **② /model + --model 切换**：REPL `/model`（无参列表 * 标当前，
  只显模型名绝不显 key）与 CLI `--model <名>`（单发/REPL 通用，非法
  档名列出可用后退出）都只改 provider._CURRENT 一个字符串；主循环
  每轮 active() 现取 → 切换在轮边界生效，正在跑的轮次不受影响；
  会话级不落盘（/approve 同款），重启回 LLM_DEFAULT_PROFILE
- **③ 家务与思考分离**：压缩摘要/归档固定走启动默认档（compaction
  .set_housekeeping 启动绑定一次），/model 换"思考档"、"流水账档"
  不动；绑定只影响 summarize_messages 内部的 LLM 调用，maybe_compact
  的触发口径仍按会话档窗口算——口径跟着绑走会把压缩线画到别的模型
  窗口上。为 v0.15 分诊铺路：先分离，才有"给谁派什么活"
- **④ delegate 跟随**：main 的 REPL 轮边界 change-detection 调
  subagent.rebind（只换 client/cfg，保留 max_iter/session_id）——
  commands 层禁 import subagent（L2 纪律），跟随点只能放在唯一同时
  认识 provider 与 subagent 的 main
- **⑤ 可观测性**：启动面板 [switches] 增第八项 `模型=档名(模型名)`
  （七项 → 八项，仍是变量开关投影）；[done] 行尾标注本轮所用档案
  （混用多档时每轮开销可归因）
- **⑥ 顺带修正（F37）**：LLM_CONTEXT_WINDOW 非法值从 int() 裸崩
  （v0.3 起潜伏）改为告警回退；单档案与档案键的窗口解析收敛到
  _window_for 共用
- **⑦ 测试**：tests/test_v14_offline.py 12 项（多档案解析/坏档案跳过/
  全坏报错/默认档回退/向后兼容/切换语义/家务绑定不污染触发口径/
  rebind 保留上下文//model 处理器契约/--model 与面板）；v08 注册表
  集合断言随 /model 入表更新（该测试的存在意义就是逼你看见契约变更）。
  全仓 **16 套 211 项全绿**（pytest + standalone 双跑，真实库零污染）

### 学习要点
- **切一个模型 = 改一个字符串**：档案表启动建好后只读，_CURRENT 是
  唯一运行时切换点——状态面最小化让"切换在轮边界生效"不需要任何
  同步机制（单线程 REPL 下，顺序即一致性）
- **家务绑定是分诊的前置课**：摘要器如果跟着 /model 走，压缩产物的
  长度与开销都会随思考档漂移；把"流水账"钉在默认档上，v0.15 才谈
  得上"什么活派什么档"
- **测试写挂两次都是夹具课**：直调 init_profiles 的用例不还原模块
  状态 → 泄漏打红后面的面板用例（顺序耦合）；还原夹具把"断言搬进
  块内"变成必须——依赖状态的断言读的是还原前的世界。谁改状态谁还原，
  还原后别在块外读状态

---

## v0.13.4 — 结构审计轮（2026-10-14）

用户之问："随着版本和功能迭代，代码复杂度快速增长，出错概率同步增长，
怎么办？"审计轮用项目自己的故障史作答（F24 潜伏 5 版 / v0.13 注册表
泄漏 / v0.13.2 测试污染——真 bug 全在组合路径），结论：**要治理的不是
行数，是依赖方向与可变状态面**。

### 变更
- **① 依赖方向断言测试**：tests/test_structure_offline.py 用标准库 ast
  钉住分层规则（L0 纯基础设施 / L1 基础能力 / L2 组装与编排 / L3 入口，
  禁向 = level(dst) ≤ level(src)，低层不认识高层）。注册表纪律两则：
  每个现役 .py 必须显式登记层级（不登记 = 不许进项目——首轮就抓出
  两个未登记的 scratch 脚本）；L3 只许 main 一个文件
- **② 可变状态登记表（SPEC 附 C）**：全仓 20 处模块级可变全局全量入册
  （状态 / 模块 / 写者 / 读者 / 隔离姿势）。登记即审计：登不进表的
  状态就是该收口的状态——v0.13.3 面板测试要 save/restore 6 处状态，
  是这张表的直接动因（同日复审轮反向对账补登 3 处，见下）
- **③ main.py 拆出 commands.py**：处理器群（九个 handler）+ COMMANDS
  注册表 + archive_session + _current_session + context_probe 迁出，
  main.py 699→437 行、commands.py 289 行——机制（注册表派发）与内容
  （处理器）分家，main 回到"启动 + REPL + 派发收口"单一职责
- **④ 测试跟随所有权**：6 个测试套件的 entry.COMMANDS / _current_session
  / parse_slash / archive_session 引用全部改指 commands_mod——注册表
  归谁，测试就 import 谁；迁移后全仓 **14 套 199 项全绿**（pytest +
  standalone 双跑，真实库零污染）
- **⑤ 明确不做**（审计轮的另一半产出）：tools.py 不拆文件——937 行里
  ~290 行是纯数据（TOOL_SCHEMA 200 行 + 危险清单 90 行），数据读得懂，
  拆包反而打碎"一行一文件一概念"的教学文件地图；lineedit.py 不动
  （Win/POSIX/状态机已分节清晰）；不引入 lint 框架（标准库 ast 手写，
  守住零依赖纪律）

### 学习要点
- **复杂度的单位不是行数，是组合路径**：单函数都对、连起来才错的 bug
  （F24），治法是给"连起来"立规矩——依赖方向断言让坏边写进去就红，
  状态登记表让每处可变全局都有名字、有写者、有隔离姿势
- **先立断言，再做重构**：拆分动文件之前先让断言测试绿（钉住现状），
  之后每一步迁移都有护航——这是审计轮与普通重构的顺序差别
- **"不做"要写下来**：tools.py 为什么不拆的理由（数据 ≠ 复杂度、
  文件地图的教学叙事）与拆的理由同样有价值，半年后不用重新争论

### 复审轮（2026-10-14 同日 patch）

用户要求对 v0.13.3 + v0.13.4 两轮改动做全面 Review（"这几次改动较多，
再做一遍全面的Review"）。方法 = 两提交全量 diff 通读 + 三路独立对账：
拆分零丢失（删行与 commands.py 逐函数比对）、模块级状态反查附录 C
（ast 扫描全部模块级赋值，区分真可变状态与初始化后只读的伪常量）、
文档数字一致性（README/SPEC/ReleaseNotes 互查）。确认三处发现全部
修复，无一改运行行为：

- **F34 面板测试有环境依赖却自称没有**：七项渲染用例断言 压缩=0.9
  （默认值）但没摘 COMPACTION_THRESHOLD——.env 配了该键的机器上
  load_dotenv（tools 导入时执行）会把它带进 os.environ，测试红而
  代码无辜。修：_unset_env 夹具钉住默认值前提
- **F35 main.py 死导入**：拆分后 `import runtime` 在 main 已无使用
  点，注释还指向已迁走的"技能快照刷新"。修：删除
- **F36 附录 C 漏登 3 处**：skills.SKILLS_DIR（import 捕获、测试
  直改+还原）/ tools._CURRENT_AUTHOR（delegate 进出写）/ 
  lineedit._current_watcher（watcher 启停写、suspended() 读）。
  修：补 18/19/20 三行，"17 处"→"20 处"
- 复审确认零问题的部分：commands.py 与原实现逐函数一致（仅
  context_probe 文档指称、_print_help 参数名两处刻意改名）；分层
  断言语义完备（`tops == ["main"]` 全等、scratch 名单只减不增）；
  7 个测试套件的 commands_mod 迁移零残留引用；SPEC/README 演进
  数字（196/199、14 套）与测试事实一致

复审轮的学习要点：**自称"全量"的清单要反向对账**——正着登记是
写者视角，容易想不全；拿扫描结果反查清单才兜得住。"登记即审计"
的完整含义是两半：登记时想全，复审时反查。

---

## v0.13.3 — 启动开关面板（2026-10-13 设计、10-14 落地）

用户反馈："启动时候显示开关状态"。此前横幅只报环境（provider/model/
session），沙箱、审批档位、安静模式这些**运行中会变的开关**散落在
.env 与各命令里，启动时无处核对——Agent 的可检查性从启动第一屏做起。

### 变更
- **① [switches] 七项面板（F33）**：沙箱 / 审批 / 输出 / 迭代 / 压缩 /
  技能 / 扩展一行看清（`[switches] 沙箱=D:\box | 审批=write(.env) |
  输出=详细 | 迭代=20轮 | 压缩=0.9 | 技能=3 | 扩展=0`）。七项全部是
  变量开关，现场读各自事实源——面板是投影不是缓存；**内核的危险命令
  守卫是常量，刻意不进面板**：常量放进状态面板只会制造"它也可调"的
  错觉
- **② 横幅升级**：会话别名上横幅 `session=ab12cd34(我的项目)`（承接
  v0.13.2 的句柄）；沙箱未设时面板标 `沙箱=未设!` 并保留警告行——
  仪表盘给一眼可查的坏状态，说明书解释后果与补救，职责不同不互替
- **③ 展示单元函数化**：横幅+面板+警告收拢进 `main._print_startup`
  ——启动展示从此可直接单测，不必伪造整个 main() 流程
- **④ threshold 转正**：compaction 的 `_threshold()` → 公开
  `threshold()`——面板跨模块取值不翻 _ 前缀私有名（_ 是"仅内部使用"
  契约，破例一次就会破例第二次）。转正牵出的暗礁：maybe_compact 的
  同名参数遮蔽函数（`None()` 直接 TypeError），借机改名 `ratio`
  （语义也更准：占预算的比例）
- **⑤ approve_state()**：tools 新增结构化 `(档位, 来源)` 二元组供
  面板使用，与 `get_auto_approve()` 的长句分工——同一事实两种投影，
  不是两份事实
- **⑥ 测试**：tests/test_v13_3_offline.py 7 项（七项渲染 / 沙箱未设
  标记+警告 / 审批两来源与多级别拼接 / 别名上横幅 / 空技能目录=0 /
  approve_state 契约 / threshold 公开名+ratio 签名）；面板用例全部
  显式传五个事实源状态，不依赖开发者机器 .env 现状；离线单测全仓
  **14 套 196 项全绿**（pytest + standalone 双跑，真实库零污染复查通过）

### 学习要点
- **状态面板的边界是"变量"，不是"重要性"**：危险命令守卫比七项开关
  都重要，但它不进面板——面板的本质是**可调事物的仪表盘**，把常量
  摆上去，读者会去"调"它，或者误以为别的项也能调
- **公开化私有名是语义事件，不是重命名**：跨模块要读的值就该有公开
  名；转正的成本在暗处——同名参数遮蔽、调用点批量更新，转正后由
  单测钉住公开名与签名（`not hasattr(_threshold)` + ratio 参数断言）
- **投影哲学贯彻到启动屏**：面板、/sessions、/status 同一纪律——
  现场读事实源，不维护第二份状态；事实源（tools.WORKSPACE_ROOT、
  compaction.threshold()、skills.SKILLS_DIR…）各归其主

---

## v0.13.2 — 会话可读性补丁（2026-10-13 当日）

用户实测痛点："8 位随机 session id 不好记，历史会话无处可查"。v0.13.1
冒烟通过后顺势补上会话层的人机接口——id 是给机器对账的，**人和
`--resume` 需要的是记得住的句柄**。

### 变更
- **① sessions.alias 列（F32）**：init_db 幂等迁移老库（PRAGMA 检查 +
  ALTER TABLE，老数据原地升级）+ UNIQUE 索引防重名——SQLite 的
  UNIQUE 不去重 NULL，未命名的会话互不冲突，约束只管起了名的
- **② /rename <别名>**：给当前会话起/改名。校验三关（非空 / ≤32 字符 /
  无空白——`--resume` 按单参数解析）；重名拒绝并**指出占用者**；改名
  自动释放旧别名；首条消息之前改名也可（存储层补行，后续落库不冲掉）
- **③ /sessions 报表**：历史会话列表（id / 别名 / 建档时间 / 消息数 /
  归档状态），当前会话标 `*`，可带条数参数。报表是投影——每次现查
  sessions 表，不维护第二份状态
- **④ --resume 认 id 或别名**：resolve_session 先精确 id 后别名（别名
  撞上别人 id 时显式 id 必赢）；解析不到**显式告知 + /sessions 出口**，
  不再静默回退新会话制造"恢复成功"假象；别名命中打印映射提示
- **⑤ 连带润色**：recall 的会话摘要来源标签带别名（`session=xxx
  alias=yyy`——报出来的句柄能直接喂给 --resume）；退出提示的恢复
  句柄优先用别名；--help 文案更新；VERSION → v0.13.2
- **⑥ 测试**：tests/test_v13_2_offline.py 12 项（老库迁移 / 校验与
  重名 / 改名释放 / 首消息前改名 / id 优先 / 列表与 limit / 两个
  处理器 / resolve 注记文案）；v08 的命令注册表契约随 /sessions
  /rename 显式更新；离线单测全仓 **13 套 189 项全绿**（pytest +
  standalone 双跑）

### 学习要点
- **测试卫生事故一起（写书的反面教材）**：本套件首版一个用例漏包
  `_memdb` 夹具，测试 fixture 直接写进了真实 `data/agentkeel.db`——
  双保险修复：conftest autouse 兜底（所有用例的记忆库指临时目录）+
  全部用例显式自包。根因教训：**返回错误文案而不抛异常的存储 API，
  测试必须对返回值做断言**——set_alias 写失败没被察觉，后续断言在
  错误前提上继续跑，炸出来的表象（列表顺序"不对"）离真实病因
  （写进了别人的库）隔了两层
- **解析顺序是语义**：id 优先还是别名优先不是实现细节——别名是自由
  文本，撞上真实 id 时两个候选都"匹配"，定死顺序才能给出无歧义的
  语义（显式 id 永远指向它自己）
- **迁移写在 init_db 而不是启动脚本**：PRAGMA 检查 + ALTER TABLE
  幂等迁移让老库原地升级，"重启即迁移"，用户无感（v0.7 的 FTS
  rebuild 回填是同一位置的同款纪律）

---

## v0.13.1 — 观察反馈补丁包（2026-10-13 当日）

本版是 **weread-skills live 冒烟失败解剖**的直接产物：第三方 skill 的
完整链路（load_skill → 渐进披露读文档 → 确认门 → curl 拿到书架数据）
全部走通了，任务却死在第 10 轮——导航+读文档吃掉 5 轮，多行
`python -c` 被 Windows cmd 静默吞掉（exit 0 零输出无线索）又烧 2 轮，
解析脚本写完没来得及跑就被 cap 腰斩。逐轮对账出五项修复，共同主题：
**让模型看见该看见的**——观察反馈系统的自动纠错（对照艾书第 7 章、
花叔第 5 章；三本 Claude Code 原理书互证清单的落地首战）。

### 变更
- **① 迭代预算：cap 10→20 + 剩 3 轮收尾提示（F27）**：硬上限只兜底，
  预算管理靠提醒——react 在剩 3 轮时注入一次 user 角色提示（"汇总已有
  信息，直接给出最终回答"），放在 fit_context 之后保证本轮不被裁；
  小 cap（≤5，单测惯用）不注入。Claude Code 没有硬 cap，靠的正是
  这种预算提示
- **② read_file 默认窗口 100→400（F28）**：100 行是 v0.5 的直觉值，
  150 行的 shelf.md 拆两轮暴露了它；400 行让技能说明书一类文档一轮
  读全，500 硬上限与显式 max_lines 语义不变
- **③ bash 零输出的观察反馈（F29）**：exit 0 且 stdout/stderr 全空时
  追加恢复路径提示（Windows cmd 吞多行 python -c / 嵌套引号 → 建议
  写脚本文件再执行）；不替模型下结论（mkdir/cp 成功本就静默）——
  **工具反馈要教恢复方式**，"设计更好的工具 > 更长的 prompt"的
  微观落地
- **④ 写前冲突检测（F30）**：read_file 记录 (mtime_ns, size) 快照，
  write_file 写前对账——读后被外部修改/删除的文件拒绝盲写，拒绝文案
  带恢复路径（重新读取再写）；写入成功刷新快照（二连写不误报）；
  从没读过的文件不设门槛。对照 Claude Code 源码同款机制（艾书：
  "记录工具调用前文件系统状态，仅针对写操作工具生效"）；已知边界：
  bash 改文件追踪不到，注释留档
- **⑤ 连续拒绝软熔断（F31）**：确认门拒绝与危险命令内核拦截连续
  计数，≥3 次拒绝文案升级为"停止重试同类操作，向用户说明目的"；
  任何一次放行的执行清零计数。硬熔断（跳过确认门自动拒）**明确
  不做**——守住"每次拒绝用户都在场"的 HITL 底线（对照黄佳书的
  平衡之道：知道何时不需要更多机制）
- **⑥ 测试基建**：新增 tests/conftest.py（新模块级状态
  _READ_SNAPSHOT / _CONSECUTIVE_DENIALS 的用例间隔离，独立跑入口
  同款纪律）；tests/test_v13_1_offline.py 11 项（注入时点/一次性/
  小 cap 豁免、读窗口、空输出三分支、冲突检测五路、熔断三路）；
  离线单测全仓 **11 套 177 项全绿**（pytest 双跑 + 独立跑）

### 学习要点（素材库 5.8.5 候选）
- **Harness 细节决定成败的活案例**：同一个模型同一个任务，改 5 个
  harness 细节，失败变成功——三本书互证的"Harness > 模型"在日常
  尺度的样子
- **模型的自主适应值得记录**：冒烟里模型自己发明了 `curl -d @file`
  绕 Windows 引号、被静默失败逼着改走脚本路线——好 harness 让这些
  适应少走弯路（反馈教恢复），而不是让模型每次重新摸索
- **"不做"也是设计**：软熔断不做硬熔断的理由（HITL 底线）与 F30
  不做内容哈希的理由（成本/收益）都进了注释——审计轮教训"注释里的
  安全声明要用实验复核"的反面：边界声明要连理由一起写

---

## v0.13 — Skills 能力：开放标准兼容的知识胶囊（2026-10-13）

本版回答的问题："`souls/` 是启动即定型的'你是谁'，那**可变的'这类事
怎么做'（SOP）放哪？**生态里已发布的 Skills（官方市场 / skills.sh 等）
怎么一条命令接入 AgentKeel？"设计输入 = 三家实现调研 + Anthropic 开放
标准（agentskills.io，2025-10-16 推出、2025-12-18 开放规范）：Claude
Code 用专用 Skill 工具 + 元数据列表 1% 上下文预算（溢出 LRU 逐出）；
DeepAgents 用 SkillsMiddleware 钩子 + 裸 read_file 载正文；Pi 经扩展
机制接入。定位一句话：**不自建市场——市场只是发现与分发渠道，生态
流通的"标准货币"是一个含 SKILL.md 的文件夹，接住文件夹即兼容所有
渠道**（官方市场 / skills.sh / 手动拷贝的产物殊途同归）。

### 变更
- **① skills.py 新模块（知识胶囊层）**：宽容解析——只认开放标准 6
  字段（name/description/license/compatibility/metadata/allowed-tools），
  未知字段（含 Claude Code 私有字段 argument-hint 等）静默忽略；
  name 缺省 = 目录名、description 缺省 = 正文首行（截 100 字）；单个
  坏文件（非 UTF-8）跳过 + 警告一次，不拖垮启动。与 soul.py 相反的
  容错哲学：**Soul 是自己人 fail-fast，Skill 是外人宽容收**——社区
  skill 的格式参差是常态不是异常
- **② 渐进式披露三级**：元数据（name+description 几十字）常驻 system
  prompt → `load_skill` 按需载正文（几千字）→ 捆绑资源按需 read_file /
  bash。与 5.2 预算管理同一哲学：上下文是最贵的资源。注入位在
  runtime（`injection_block()`），Lead 与 SubAgent 统一全量（元数据
  几十字/个，全量注入即预算管理，不做按 soul 过滤）
- **③ load_skill 专用工具（B 路线，工具 9 上架）**：不裸 read_file 的
  三个工程理由——skills/ 在工作区外，专用工具自定位免开沙箱洞；
  注册进三张表则 extensions 钩子天然覆盖；调用天然可观测（装载计数
  → /skills 报表）。名字走与 soul.load_soul 同款字符白名单（I24：
  `../`、盘符、绝对路径在进门处就拒）；查找基于扫描结果而非拼路径
  （frontmatter name 与目录名不一致时以 frontmatter 为准）。教学金句：
  **"读知识不用确认，但装载知识值得留痕"**。权限归 read（I25：
  安装放行知识，不放行执行——捆绑脚本仍走 bash 确认门与危险命令层）
- **④ installer = 搬运工 + 扫描器**：双入口同实现——CLI
  `--install-skill SOURCE [--force]` 与 REPL `/skill install`；输入
  自动识别三通道（本地目录 / 本地 zip / git URL 浅克隆，clone 失败
  提示 gitee 镜像兜底）；递归扫 SKILL.md（一个仓库拖 N 个技能全装），
  摊平到 `skills/<name>/` 一层；一切先进临时 staging，扫描确认有货、
  逐个拷贝成功才碰 skills/，任何失败清理现场无半成品（F22）；同名
  冲突拒绝，`--force` 是唯一覆盖通道且旧内容在新内容就绪后才删（I26）
- **⑤ 安装态 = 文件系统（I21）**：`skills/<name>/SKILL.md` 存在即安装，
  删文件夹即卸载，无注册表无隐藏状态；/skills 报表每次现扫（"报表是
  投影不是缓存"）；卸载不做命令——文件系统已经是卸载命令
- **⑥ I20 与"立刻能用"的和解**：runtime 新增独立 `_skills_snapshot`
  （与 `_memory_snapshot` 同款模块级快照），**管理动作显式刷新**
  （install 成功后 `refresh_skills_snapshot()`，下一轮对话即生效），
  无人干预的磁盘变化（clock/remember 同理）不自动换前缀——缓存
  友好与新鲜度的责任分界：例外只能由管理动作触发
- **⑦ skills/ = 可信只读路径（I27）**：`_ensure_in_workspace` 加
  `allow_skills` 参数，仅 read 级（read_file/list_dir）放行 skills/
  前缀——安装即信任声明，捆绑的 reference 模型要能读；write_file
  不传该参数，写 skills/ 照拒。例外只此一条前缀，不构成第二个工作区
- **⑧ 两个随库示例**：release-notes（纯指导型——SOP 正文就是全部）；
  loc-report（带捆绑脚本 scripts/loc.py——行数统计这类确定性活交给
  代码执行，不把源码读进上下文烧 token，Anthropic Skills 工程论点
  的最小演示）

### SPEC 同步
§2 做/不做、§3 Skill 领域对象与 4 条规则、§4 机制 16/17、§7 工具 9 +
Skill 文件契约 + CLI 参数、§11 F22/F23、§12 I21-I27、§13 AC27-AC32、
§18 演进顺序 + 【v0.13 设计定稿】（调研输入与 ①-⑤ 决策）。

### 测试
- 新增 tests/test_v13_offline.py **20 项**：解析矩阵（标准 frontmatter /
  无 frontmatter 缺省 / 未知字段忽略 / 未闭合容忍 / 非 UTF-8 硬失败）、
  坏文件跳过 + 警告一次 + 好邻居照常、空目录与目录不存在优雅空清单、
  装载正文 + 计数留痕、技能名注入攻击矩阵、可用清单自纠文案、正文
  片段不进元数据段（I23）、Lead+SubAgent 统一注入（AC27）、快照两次
  逐字相同 + refresh 后可见（I20）、本地目录安装 / git 本地仓库浅克隆
  全链路 / 同名冲突拒绝 + --force 覆盖不残留（I26）/ 无 SKILL.md 与
  坏 zip 失败无残留（F22）、沙箱 read 放行 + write 拒绝 + 区外照拒
  （I27）、三表契约同步（TOOL_SCHEMA 9 / 权限 read / PLANNER_SYSTEM /
  5 个 soul 白名单）、CLI 参数与 /skill /skills 注册
- **顺手修了 5 处测试卫生债（本版意外收获）**：v06/v09/v10/v12 多处
  "先 `register()` 后快照"的套路把 delegate / v12_probe 永久漏进三张
  全局注册表——各套件单跑全绿、合跑才被工具数契约断言掀出。统一
  改为**快照先于注册**；v09 的 pm 白名单用例更是潜伏依赖：此前靠 v06
  泄漏的 delegate 才通过（tools_for_soul 会裁掉不在 TOOL_SCHEMA 里的
  白名单项），修正为自注册 + 还原
- 全仓 10 套 **146 项离线单测全绿**（pytest 与裸脚本双可跑），无回归
  （同日审计轮后增至 166 项，见下节）

### 学习要点（素材库 5.8 / 7.3）
- **"接住文件夹"是最小生态兼容面**：协议、市场、CLI 都是分发渠道，
  终局产物一致——设计安装器时先问"生态的标准货币是什么"，接住货币
  即接入生态，不必复刻渠道
- **宽容度按亲疏分级**：Soul fail-fast（自己人，坏了要当场吵），
  Skill 宽容收（外人，参差是常态）——同一项目两种容错哲学并存是
  有意设计，不是不一致
- **前缀稳定的例外只能由管理动作显式触发**：prompt cache 友好（I20）
  与"装完立刻能用"的和解 = 独立快照 + 显式 refresh；无人干预的
  文件系统变化不自动进 prompt
- **全局注册表是测试卫生的坟场**："先快照后注册"顺序反了，泄漏就
  变成隐形依赖（pm 用例靠 v06 的泄漏才绿）——单跑全绿 ≠ 合跑全绿，
  契约断言（数量/集合）是掀出这类泄漏的探针

### 审计轮（2026-10-13 同日 patch）

用户建议对当日实现做一次全面 Review（"过程中看到不少犯错……有可能
还有没发现的错误"）。方法 = 对抗式自查 + 两个独立复审代理（一个专查
代码缺陷、一个专查测试质量与文档一致性）+ 关键疑点实验验证（zipfile
净化、copytree 异常路径、.git 是否随装）。确认的代码发现全部修复：

- **F24 沙箱逃逸（最重，v0.5 起潜伏）**：绝对路径内嵌 `..`——Path
  构造不折叠、`relative_to` 是纯词法前缀匹配、`_resolve_path` 只对
  相对路径 resolve → `ws\sub\..\..\secret` 骗过校验、OS 层 open 时才
  真正解析（读写双向越界；v0.13 的 allow_skills 又把攻击面扩到
  skills/ 分支）。修复：无条件 `.resolve()` + 沙箱校验前移到存在性
  检查之前（顺带封死"不存在 vs 越界"报错差异构成的区外布局探针）
- **F26 installer 加固**：落位改两步——新内容先拷进 staging 的
  `.part`（ignore 剥 .git）→ 旧内容挪进 staging → 改名归位，归位
  失败把旧内容搬回，"旧内容在新内容就绪后才删"从注释口号变成机制；
  copytree/extractall 的 OSError 收进 ✗ 报告行；git 通道补
  ssh:///git:// 识别、git 未安装提示、stderr 替换解码；安装报告
  兜底 catch-all，任何单技能落位失败只记 ✗ 不带崩安装
- **F25 解析健壮性**：OSError 归入 SkillParseError（一个名为
  SKILL.md 的目录此前就够带崩启动）；utf-8-sig 剥记事本 BOM；
  frontmatter description 设 1024 上限；死常量 STANDARD_FIELDS 移除
- **可用清单 = 可装载清单**：名字非法/超 64 字符的目录不进元数据
  清单（此前模型按清单 load_skill 会被白名单拒之门外）；installer
  同标准拒装。审计中还揪出目录通道把源目录改名 "src" 的 bug——
  无 frontmatter 的技能装出来全叫 "src"
- **main.py `/skill install` 的 --force 改整词识别**：此前
  `str.replace("--force", "")` 会把恰好含该子串的路径静默改写；
  解析抽成纯函数 `_parse_skill_install_arg` 可单测
- 测试：v13 套件 20 → **40 项**（`..` 逃逸读/写/skills 变体、检查
  顺序防存在性探针、BOM/不可读/空文件、zip 成功路、多技能仓库、
  .git 剥离、force 落位失败旧内容回滚、ssh 路由、git 缺失提示、
  参数解析契约…）；v06/v09/v10/v12 的全局表快照补第 4 张
  `_TOOL_ORIGIN`（又一处同类卫生债）；裸脚本 runner 从只接
  AssertionError 改接 Exception；临时目录泄漏清理
- 全仓 **10 套 166 项**全绿（pytest 与裸脚本双可跑）

审计轮的学习要点：**注释里的安全声明要用实验复核**——zipfile 自带
路径净化的注释声明经 5 向量实验证实为真，而".git 不会进技能目录"
"旧内容就绪后才删"两句注释声明被实验证伪；注释是意图的记录，不是
事实的保证。

### v0.13 诚实边界
frontmatter 解析是手写的 `key: value` 单行提取（教学复杂度），不支持
多行数组与嵌套 metadata；zip 解压依赖 stdlib zipfile 自带路径净化，
不加第二道；git clone 超时 300s 一次性、无断点续传；无 /skill
uninstall（删文件夹即卸载）；技能元数据无 1% 预算 / LRU 逐出（技能
数量大的部署应照 Claude Code 方案裁剪，生产做法注释留档在
skills.py）；installer 不校验来源签名——信任模型是"安装即信任声明"，
审计提醒写在安装报告里。

---

## v0.12 — 交互工程：退出解耦 / 行编辑 / 双击 ESC / CLI 单发（2026-10-13）

本版回答的问题："**/q 为什么不能马上退？输入为什么不能像 shell 一样
改？执行中除了 Ctrl+C 有别的'放弃'键吗？能不能不进对话模式直接一条
命令用完就走？**"四问同源：REPL 的交互工程欠账。设计输入 = 用户实
际使用反馈 + Linux CLI 惯例。

### 变更
- **① /q 快速退出 + /archive 显式归档**：v0.7 起 /q 的退出路径上挂着
  一次同步的 LLM 摘要调用（M4 会话归档），F21 封顶后推理模型仍要
  20-60s。修复 = **预计算改惰性计算**：摘要的收益只在将来真的 recall
  命中时兑现，为可能永远不被检索的会话在退出时预付 LLM 调用不划算
  （Claude Code 同款取舍：退出不摘要，/compact 显式）。QA 骨架每轮
  实时落库（数据无损），/archive 任何时刻可做——对话中、退出前、
  `--resume` 旧会话后补。退出时明示"骨架已存档；摘要未生成（--resume
  后 /archive 可补）"。F20 的 Ctrl+C 收口从出口层搬到 /archive 处理器
- **② CLI 单发模式**：`python main.py "任务"` 跑一轮即退；stdin 管道
  同理（`echo "任务" | python main.py`——Linux CLI 惯例，顺带取代了
  旧的"管道进 REPL"行为）。dispatch 逻辑从 REPL 抽出为 **run_turn()**
  （pre-flight → 压缩 → 路由 → 内核 → 打印 → 落库），对话/单发共用
  ——压缩结果经返回值跨轮回传（历史上"独立复审抓的口径缺陷"的通道
  保留）。单发默认不归档、`--archive` 显式要：一次性调用不会 resume，
  骨架没人看；但摘要这次不做就永远没机会——**惰性计算的前提是"将来
  还有时机"，单发恰是例外**，故给显式开关而非一刀切
- **③ 行编辑器（lineedit.py，新模块）**：↑/↓ 翻历史（含 --resume 恢复
  的历史输入，连续重复去重——shell 惯例）、←→/Home/End/Delete 编辑、
  光标任意位置插字。架构 = **薄平台层 + 纯语义层**：按键事件
  （K_CHAR/K_LEFT/…）驱动平台无关的状态机，单测直接喂事件序列；
  Windows getwch 宽字符直读（中文一键一字）+ VT 序列渲染（宽字符
  显示宽度换算光标回移量）；POSIX cbreak 只关 ICANON|ECHO、**保留
  ISIG**（Ctrl+C 仍是信号不是字节）；UTF-8 增量解码（中文多字节不能
  按字节切）+ 转义序列 pending 拼装（序列跨 read 批次到达）。非 TTY/
  无 termios/VT 开启失败自动降级 input()（Spinner 非 TTY 退化同款）
- **④ 双击 ESC 中断**：任务执行期后台线程监听按键，两次孤立 ESC
  间隔 ≤0.4s → `_thread.interrupt_main()` 向主线程注入
  KeyboardInterrupt——与真实 Ctrl+C 同一条 pending-signal 路径，
  F11/F18"取消本轮不崩 REPL"零改动。不选 os.kill 自发信号：Windows
  上 `os.kill(pid, 非 CTRL_*)` 是无条件 TerminateProcess（自杀）、
  CTRL_C_EVENT 波及同控制台进程组——interrupt_main 是唯一干净路。
  执行期监听与确认门抢 stdin 的冲突由 **tools.set_interactive_confirm**
  （`_approve_override` 同款模块级注入）收口：确认门是执行期唯一
  交互时刻，读输入前经 `lineedit.suspended()` 让监听让路——只换读
  输入的姿势，确认语义（y/N 默认拒绝）不变，I9 不受影响

### SPEC 同步
§13 AC24-AC26；§16 双用法；§17 输入面观测；§18 演进顺序 + 设计定稿。

### 测试
- 新增 tests/test_v12_offline.py **14 项**：/archive 入册与 /q 信号、
  空会话零 LLM 调用、归档落 sessions.summary、run_turn 成功落库 +
  history 通道、三类失败（断连/超窗/取消）返回 None 不落库、
  argparse 组合、_repl_confirm 默认拒绝 + EOF 拒绝、确认回调优先级
  （显式参数 > 钩子 > 默认，I9 不变）、行编辑插入/退格/光标/历史
  浏览带草稿、push 去重、双击判定纯函数（**浮点边界教训**：0.4 在
  浮点下是 0.4000…04，恰边界断言取 0.25 整数倍）、宽字符宽度、
  watcher 启停对称
- 更新 test_v08_offline.py 2 项（命令表 + /archive；F20 Ctrl+C 测试
  搬家到 /archive 处理器）
- 全仓 10 套 **126 项离线单测全绿**（pytest 与裸脚本双可跑），无回归

### 学习要点（素材库 2.x / 5.7）
- **预计算 vs 惰性计算的判据是"将来还有没有时机"**：REPL 退出后有
  （--resume 可补）→ 惰性；单发退出后没有 → 留显式开关。一刀切
  不是一致性，是偷懒
- **终端输入 = 薄平台层 + 纯语义层**：平台差异（msvcrt/termios/
  VT/编码）全部按进读键薄层，事件驱动的编辑状态机保持平台无关
  ——单测喂事件序列就能测编辑逻辑，不碰终端
- **跨线程中断只有一条干净路**：`_thread.interrupt_main()`（pending
  -signal）；os.kill 在 Windows 上是 TerminateProcess 或波及进程组
- **两套 stdin 读者必须有个会合点**：执行期监听线程 × 确认门，
  让路原语（suspended）+ 模块级注入（set_interactive_confirm）
  把协调收在编排层，内核不知道监听的存在

### v0.12 诚实边界
双击 ESC 在"调用间隙"之外也能打断阻塞中的 LLM 调用（同 Ctrl+C 的
pending-signal 机制），但打断的是**本轮**——已发出的 API 请求费用
照付；执行期敲的其他按键被监听线程消费丢弃（从终端缓冲消失）；
多行粘贴按换行逐行提交（未实现 bracketed paste）；行编辑器在
Git Bash/mintty 等非控制台 stdin 环境自动降级 input()（无历史无
编辑）；Windows Ctrl+Z 不作 EOF（退出用 /q）。

---

## v0.11 — 输出工程：Spinner 等待动画 + /quiet 安静模式（2026-10-13）

本版回答的问题："**执行时刷出几十页工具结果，能不能像 Claude Code 那样
只看到正在做什么 + 转圈的 Thinking？想要细节时有开关吗？**"用户原话
驱动（观测行做完 v0.10 的加法，本版做减法——安静模式）。设计输入 =
素材库 console.py 模块节（跨平台终端工程）的自然延伸。

### 变更
- **① Spinner（console.py）**：`with Spinner("思考中"):` 包住阻塞调用，
  后台 daemon 线程每 0.1s 重写一行「帧符 + 文本 + (Ns)」。实现要点：
  `threading.Event.wait(0.1)` 同时承担帧间隔与停止信号；行内刷新用
  `\r`（不依赖 ANSI 转义，Windows 传统控制台可用），行尾补空格清残影，
  退出清行把光标留给完成行。两个兜底：**非 TTY 自动退化**（isatty()
  判定——管道/文件/测试捕获里 \r 动画是一屏乱码，此时进入打一次静态
  行、退出零输出，测试保持确定性）；**帧集随 stdout 编码选**（utf-8
  用 braille 转轮 ⠋⠙⠹…，GBK 等旧编码退 `|/-\`——否则帧符直接
  UnicodeEncodeError）。接入点：provider 的 LLM 调用（详细模式标签
  `[llm] {model} 思考中（第 n/3 次）`，安静模式 `思考中`）
- **② /quiet 安静模式**：console 模块级 `_verbose` 状态位（与
  tools._approve_override 同款模式），`.env` 用 `AGENT_QUIET=1` 改
  默认（默认**详细**——教学项目的立身之本是观测行，安静是日常选项）。
  `/quiet on|off` 会话级切换，无参显示当前模式。折叠规则：
  - 工具结果正文 → `· 名字(参数摘要) ⏱` 一行（`_brief_args` 取首参数
    压行截 40 字——目的是"知道在动哪个东西"，不是可复制性）
  - iter 行折叠；LLM 调用行 → spinner 文本
  - **永不折叠**：token/cache 对账行（安静格式 `[llm] 3.2s · prompt=
    … completion=…`，成本纪律不随安静消失）、[done]、HITL 确认门、
    错误与重试行
  - 设计核心一句话：**折叠的只是屏幕投影，不是事实源**——工具结果
    全文仍在 messages 里，模型照样看得见

### SPEC 同步
§13 AC23；§17 观测面 v0.11 段；§18 演进顺序 + 设计定稿；
§16 AGENT_QUIET 注释。

### 测试
- 新增 tests/test_v11_offline.py **6 项**：Spinner 非 TTY 静态退化
  （无 \r、恰好一行）、TTY 仿真动画（帧轮换 ≥3 帧 + (0s) 计时 + 退出
  清行——用 isatty()=True 的仿真流把线程路径钉住）、verbose 状态位
  roundtrip、安静模式 react 工具行（`· list_dir(.)` 摘要、无 `->`
  正文、无 [iter]、[done] 保留 + 详细模式对照）、安静模式 [llm] 完成
  行（紧凑格式 + token/cache 仍在 + 详细模式全格式）、/quiet 命令
  （显示/切换/未知参数不动状态）
- 更新 test_v08_offline.py 1 项（命令表新增 /quiet）
- 全仓 9 套 **112 项离线单测全绿**（pytest 与裸脚本双可跑），无回归

### 学习要点（素材库 2.1 / 5.2）
- **后台线程是阻塞调用的唯一动画方案**：create() 不返回，主线程没法
  既等它又画动画——daemon 线程 + Event.wait 一石二鸟（间隔即停止信号）
- **输出层要认"自己在往哪写"**：isatty() 判定是屏幕工程与日志工程的
  分界线——\r 动画只在屏幕上有意义，重定向流里是乱码；测试的确定性
  由此免费获得（非 TTY 路径零线程零时序）
- **安静模式折投影不折事实**：UI 层的省略永远不该影响模型看到什么
  （messages 全量保留）——把"屏幕"和"事实源"分开，安静模式才敢删
- **编码兜底在帧集选择处**：GBK 控制台打印 braille 直接崩，兜底不是
  try/except 包住 print，而是在源头选 ASCII 帧集

### v0.11 诚实边界
Spinner 只包 LLM 调用与工具执行的等待期；plan 内核 executor/planner
的静态打印未接入 verbose（plan 内核是教学对照物，保持原样）；安静
模式只折屏幕投影——bash 产生的文件、记忆写入等真实副作用照旧；非
TTY 下无动画（这是特性：日志里每行调用一条静态记录，可 grep）。

---

## v0.10 — 成本 / 观测 / 环境认知 / 审批四件套（2026-10-12）

本版回答的问题："**为什么我的 bill 这么贵、黑盒跑起来像什么样子、
专家为什么对着不存在的 K8s 反复巡检、能否少按几次 y 又不出事？**"
四个问题同日定稿同日实现。设计输入 = 素材库对照研究 3（prompt
cache 前缀稳定性 / 观测行设计 / 平台事实注入 / HITL 档位化）；
SPEC I9 精确化（先例：I12 的 v0.9 改写）。

### 变更
- **① cache 快照（I20）**：system prompt 是 provider 前缀缓存的最长
  前缀，两大隐形杀手——分钟级时间戳（每次变化）与热记忆现查（每次
  build_system_prompt 都打库）。修复：环境块与热记忆会话内只采一次
  （模块级 `_env_snapshot`/`_memory_snapshot`），`reset_prompt_cache()`
  供测试换库后强制重采；SubAgent（include_memory=False）既不读也不
  写快照——否则 SubAgent 先启动会把空前缀冻结成会话前缀；
  `[llm]` 行打 `cache=<cached_tokens>` 对账（端点没给就不打印，
  不编造）。诚实边界：L2 滑窗 / L3 压缩必然重置缓存（前缀变了），
  这是压缩的成本不是缺陷；不做显式 Context Caching API——端点侧
  自动前缀缓存已覆盖本项目场景
- **② /status**：装载状态**纯投影**（I14 哲学的观测版——报表不造
  第二份状态）：已加载扩展（`loaded_names()`）、钩子归属（`_hooks`
  本就存 (扩展名, 回调) 元组，零新增状态）、工具来源（新表
  `_TOOL_ORIGIN`：core / builtin / 扩展名，register_tool 落笔，幂等
  重注册不覆盖）、souls 花名册 + MAX_SUBAGENT_DEPTH。顺带：斜杠命令
  支持带参（`parse_slash` 首词 + 剩余；/quit /exit 归一 /q），
  处理器签名统一 `(client, cfg, history, arg="")`
- **③ 耗时与进度**：`time.monotonic()` 每层独立计时（Lead 与每个
  嵌套 SubAgent 各自的表）；iter 行 `[iter n/max · 耗时 ▕进度条▏]`，
  工具行 ⏱ 前缀，react 两条出口与 main 每轮 `[done] 总耗时`。
  进度条分母只有 max_iterations——LLM 每轮耗时方差太大，**不做
  ETA**（诚实的进度条优于编造的预计时间）。无快捷键：input() 阻塞
  读做不了按键事件，/approve 即可（取舍记录在案）
- **④ 环境认知**：环境块自述 OS（`platform.system()` + release）与
  shell（Windows：bash 工具实走 cmd.exe——sed/grep 等 POSIX 命令需
  `wsl bash -c "…"` 或 PowerShell 等价物；POSIX：直接用）。公共
  工作纪律三条（先验证目标可达再动手；同类失败两次必须换方法；写
  命令前先看平台/shell 说明）由 **runtime 追加到所有角色**——Soul
  的 system 整体替换 base，纪律放 AGENT_BASE_PROMPT 到专家就丢
  （本次修复的核心动机：sed 直败、对不存在的 K8s 反复巡检实录）。
  delegate 的 task 描述要求写明环境约束——专家只看得到 task 字符串
- **⑤ /approve（B 案）+ 内核危险层（I9 精确化）**：会话级三档覆盖
  `off`（一切要确认）/`write`（写豁免、execute 仍确认）/`all`
  （全豁免），`tools._approve_override`，None = 跟随 .env 默认；
  仅本会话生效（重启回 .env），all 档设置时打印醒目警告。
  I9 从"execute 一律确认"精确化为"execute 不可被**静默**免确认"
  ——豁免三要件：显式命令 + 醒目警告 + 仅本会话。硬约束"免确认后
  仍要过滤 rm -rf /"由**内核级** `check_dangerous` 承载：确认门
  之前、任何档位都拦——**安全底线不住在可卸载的扩展里**；guard
  扩展收编为委托同一份清单（两层防御一个事实源）。rm 用逐 token
  特判（`_check_rm`）替代子串匹配：flag 可拆分（`-r -f`）/长写
  （`--recursive`）/带路径前缀（`/usr/bin/rm`），目标对灾难名单
  （`/`、`~`、`/*` 等）校验——`rm -rf /tmp/build` 不再误杀
  （宁可少拦不可误伤，合法清理是高频操作）

### SPEC 同步
§12 I9 精确化改写 + I20；§13 AC20-AC22；§16 AGENT_AUTO_APPROVE 注
"/approve 会话级覆盖"；§17 观测面 v0.10 段；§18 演进顺序 + 设计定稿。

### 测试
- 新增 tests/test_v10_offline.py **17 项**：快照稳定（中途 remember
  不变 / reset 重采）、平台 shell 自述（按 platform 实测断言）、
  纪律达全角色（Lead + SubAgent）、cached_tokens 有则打印无则缺省、
  delegate schema 环境约束、_TOOL_ORIGIN 登记与幂等不覆盖、/status
  投影全字段（经 COMMANDS 注册表走 REPL 同路径）、parse_slash 带参
  与别名、fmt_elapsed 三刻度、react 进度行（单轮无 iter / 工具轮
  n/max + 进度条 + ⏱）、四态判定矩阵 × 三级别（记录型 confirm
  断言门开没开）、set_auto_approve 校验、get_auto_approve 展示口径、
  危险命令内核层（10 反例 confirm 不触达 + 命令原文入文案；6 正例
  含 `rm -rf /tmp/build` 走正常门）、approve all 不关危险层、guard
  共享清单、/approve 命令展示与警告
- 更新 test_v07_offline.py 1 项（换库后 reset_prompt_cache）、
  test_v08_offline.py 1 项（命令表新增 /status /approve）、
  test_v09_offline.py 1 项（guard 用例改用真根目录目标——v0.10
  精确口径下 /tmp 子路径是合法清理）
- 全仓 8 套 **105 项离线单测全绿**（pytest 与裸脚本双可跑），无回归

### 学习要点（素材库 3 / 5.2 / 5.4）
- **前缀缓存是"不要动前缀"的纪律**：最贵的 bug 是每条请求悄悄改
  system prompt（时间戳、现查记忆）——缓存杀手从不报错，只是默默
  全价计费。快照语义 = 会话内注入内容不可变
- **观测不造第二份状态**：报表是事实源的投影（I14 观测版）——
  /status 全部现算，缓存表必然漂移说谎
- **诚实的进度条**：分母只有可预测的（max_iterations）；ETA 编造
  不如不显示。无法观测的（input() 阻塞读）明说做不到，不装
- **平台差异是零成本环境事实**：进程内 `platform.system()` 就知道
  的事不该让模型用两次失败去试出来——注入优于踩坑
- **安全底线的位置**：可卸载的扩展装不下不可绕过的底线；两道闸
  可以共享一份事实源（内核层拦"绝不可跑"，扩展层演示"如何表态"）
- **权限设计防"静默降级"**：I9 精确化的本质是"豁免必须显式"——
  三要件缺一，免确认就从便利滑向隐患

### v0.10 诚实边界
缓存快照是会话级不是进程级（新会话重新采集，这是正确语义）；
L2/L3 触发即缓存重置（无显式 Context Caching API 对接）；进度条
无 ETA 无热键（input() 阻塞读的平台限制）；危险清单是黑名单思路，
挡得住 rm -rf / 挡不住所有花样（演示防线非安全产品）；/approve
覆盖不落盘（重启回 .env 默认——这是特性不是缺陷）。

### v0.10 patch — 新增 souls/dba.md 数据库专家（2026-10-12）
v0.6 的"配置即角色"再加一员：选型对比（Oracle / MySQL / PostgreSQL /
Redis / MongoDB / ClickHouse / 时序库）、SQL 评审调优、事务与一致性
诊断。白名单 [bash, write_file, read_file, list_dir, remember, recall]
（叶专家，无 delegate）；system prompt 自带**数据库版危险命令纪律**
——不带 WHERE 的 UPDATE/DELETE 不许跑、不可逆变更备份先行（内核
危险层拦系统命令，SQL 层的危险靠角色纪律 + 确认门，两层各管各的）。
零内核改动：`list_souls()` 自动发现，花名册 analyst/dba/devops/pm。

### v0.10 patch — 新增 souls/network.md 网络专家（2026-10-12）
同一配方第二味：TCP/IP 协议栈逐层分析（握手/挥手/TIME_WAIT/拥塞
控制/重传策略）、路由（OSPF/BGP/IS-IS）与交换（VLAN/STP）、承载网
（MPLS/SR/VPN）、SDN 与 Overlay（VXLAN/Geneve/云网络 VPC）、DNS
与 TLS。**排障方法论四步**：分层定位 → 双向视角 → 抓包终审
（BPF 收敛范围 + 字段级证据）→ 变更一次只动一处。网络版危险纪律：
防火墙/路由变更先给影响范围与回滚命令（防把自己踢下线）、生产设备
不可达时输出命令清单带回分析。花名册 analyst/dba/devops/network/pm。

### v0.10 patch — F21 退出归档摘要封顶（2026-10-12）
用户实测："会话长了 /q 退出又慢又贵"——归档摘要 completion=3094 tok、
57 秒。根因：推理模型的**思考 token 计入 completion**，提示词里
"200 字以内"是软约束压不住；且违反 L3 余量数学"输出数百 token"的
设计假设。修复：`chat_completion` 增加 `max_tokens` 协议透传（OpenAI
标准字段，None = 端点默认），共享摘要器 `SUMMARY_MAX_TOKENS=1500`
封顶（摘要目标 ~300 tok 的数倍给思考留余量）——一个修复点三个
消费点（运行中压缩 / resume / 退出归档）同时受益；截断或思考吃满
按既有 F19 降级。学习点：**软性长度约束必须配硬上限**，生成成本
的方差从不来自你希望它写多少，来自模型决定写多少。测试 +2
（透传 ×2），全仓 106 项全绿。

### v0.10 patch — devops → sre 更名与能力扩充（2026-10-12）
`souls/devops.md` 经 `git mv` 更名 `souls/sre.md`（name=文件名，单一
事实源），system prompt 从"K8s + Linux 运维"扩为完整 SRE：新增
**SRE 方法论**（SLI/SLO/错误预算、四黄金指标、止血优先于根因的
事故响应、无指责 postmortem、容量规划与渐进发布）与运维工具链
（systemd/journalctl、进程内存磁盘网络四板斧、cgroups/namespaces、
docker/containerd、nginx、grep/awk/sed/jq）；K8s 从"kubectl get"扩为
调度与资源模型、探针三件套、Service/Ingress、HPA/NetworkPolicy、
Helm/Kustomize 取舍。引用全量同步：tests v06/v07、代码注释
（memory/tools/runtime）、README、素材库；ReleaseNotes 历史条目
按改名先例保留原貌。花名册 analyst/dba/network/pm/sre。

---

## v0.9 — Extensions 正式化 + 多层 SubAgent + 归档摘要接入 recall（2026-10-12）

本版回答的问题："**怎么加能力而不改内核？一个专家能不能再派专家？
退出后的会话记忆能不能被查回来？**" 三个问题一个版本收口。设计直接
输入 = 素材库对照研究 1/2（Pi Extension / Claude Code Hooks /
DeepAgents-Octop 三极哲学）；当日定稿、当日实现、当日全绿。

### 变更
- **extensions.py（新模块，~150 行）**——两种扩展形态 + 三级事件语义：
  - 形态 A 能力注册：`register_tool(schema, func, permission="execute")`
    三表原子注册（I17，缺省权限最严）+ `register_command`（挂进 REPL
    命令注册表——扩展可加斜杠命令）
  - 形态 B 事件钩子：最小集 5 个（session_start / before_llm_request /
    tool_call / after_tool_result / session_end），每个钩子位都对应
    一个内置先例；语义三级 notify（返回 None）/ transform（返回新值，
    按注册顺序链式）/ block（抛 ExtensionBlock 短路）
  - **I16 内核存活**：setup 崩 → 跳过该扩展照常启动；回调崩 → 降级
    notify 告警一行——扩展是客人，不能把主人赶走
  - **I18 block 必须反馈**：reason 送达该看见的一方——tool_call 拦截
    → 工具结果回模型（I1 配对不破）；before_llm_request 拦截 → 本轮
    回答（F8"拦截必须给模型可消化的反馈"的制度化）
  - 发现机制：extensions/ 目录按文件名序 importlib 加载 setup(api)；
    目录缺失 = 零扩展零开销（AC16）
- **subagent.py 重构——"内置降格为第一个扩展"**：v0.6 的 register()
  自己搬三张表（Extensions 原型位），v0.9 起改调
  `extensions.builtin.register_tool`——delegate 与第三方 guard 在内核
  眼里没有区别，"内核不做决定"从口号变成代码结构
- **多层 SubAgent**：I12 从"硬性深度 1"改写为深度公式——深度 d 拥有
  delegate ⟺ d < MAX_SUBAGENT_DEPTH（默认 2，最小钳 1，MAX=1 精确
  退回 v0.6 行为并有回归测试）；模块级 _current_depth/_current_chain
  （与 _CURRENT_AUTHOR 同款模式，finally 恢复嵌套安全）；author 链式
  命名 `subagent:pm>analyst` 落进存档与记忆；花名册条件从"是 Lead"
  改为"有 delegate"（PM 也要选人）；新增 souls/pm.md 协调者。防失控
  只靠深度上限兜底一切环（pm 派 pm 也在深度上限停），不做环检测
- **memory.py**：recall_memories 扩展 LIKE 扫 sessions.summary（多词
  AND 同语义，复用 _escape_like；NULL/空摘要跳过），结果带来源标签
  【记忆】/【会话摘要 session=xxx 日期】（I19）——sessions.summary
  的零消费点消灭。不上 FTS：external-content 表的 UPDATE 同步又是一套
  坑，会话量级下 LIKE 足够（规模诚实）
- **provider.py 捎带 LLM_TIMEOUT**：ProviderConfig.timeout →
  create_client 传给 SDK——软断网下 600s×3≈30 分钟挂死变可配；
  APITimeoutError 本就在重试清单，零新增故障路径；非法值告警回退
- **extensions/guard.py（示例扩展，~40 行）**：bash 危险模式拦截——
  模型发起危险命令 → guard 抛 ExtensionBlock → reason 作为工具结果
  回模型 → 模型改口。模式清单示意性的（子串匹配可绕过），重点是
  机制：安全策略长在扩展里，不长在内核里

### SPEC 同步
§12 I12 改写 + I16-I19；§13 AC16-AC19；§16 运维面从"四键"扩为分组键
全集；§18 演进顺序打勾 + 设计定稿标 ✅。

### 测试
- 新增 tests/test_v09_offline.py **20 项**：注册原子性/幂等/缺省权限
  （I17）、命令注册与未挂载容忍、transform 链序与 block 短路、回调
  异常降级（I16）、未知事件 setup 期拒绝（fail-fast）、目录缺失/空
  （AC16）、setup 崩跳过坏扩展保好扩展（I16）、真实 guard 加载与
  拦截/放行（AC17 单元面）、before_llm_request 拦截零 LLM 调用 +
  tool_call 拦截 reason 回填模型（I18 双路径，后者 AC17 端到端，假
  客户端记录 kwargs 断言模型实际看到什么）、深度 env 解析矩阵（缺省/
  合法/非法/钳位）、三层链路端到端 + author 链落库（AC18）、嵌套后
  深度/链/记录者三态精确还原、pm.md 白名单 × 深度裁剪、recall 命中
  摘要带标签 + 多词 AND 双源一致 + 短词保护 + 空结果提示（AC19/I19）、
  LLM_TIMEOUT 解析与 client.timeout 透传
- 更新 test_v06_offline.py 2 项适配深度公式（MAX=1 分支保留 = v0.6
  精确回归；MAX=2 分支钉深度矩阵）——测试随不变量改写而改写，但
  v0.6 的行为承诺以"MAX=1"的形式永久保留
- 全仓 7 套 **88 项离线单测全绿**（pytest 与裸脚本双可跑），无回归

### 学习要点（素材库 5.4 / 7.6 / 5.3）
- **"加能力"的三个层次**：改内核源码（v0.1-v0.5 的做法）→ 运行时注册
  （v0.6 register 原型位）→ 统一扩展通道（v0.9，内置与第三方同权）。
  演进次序不是设计出来的，是被需求逼出来的——原型位先于正式机制
- **深度上限兜底一切环**：递归安全的充分条件不是"检测环"而是"有界"——
  深度公式让任何派生图（含 pm 派 pm 的自环）都有限深度终止。简单
  机制压倒聪明机制
- **拦截的伦理**（I18）：拦得下不等于完事——reason 必须送达能据此
  行动的一方（模型或用户）。静默拦截是比不拦截更糟的失败（模型以为
  成功了）
- **存档闭环**：M4 归档（v0.7）只解决了"摘要存下来"，v0.9 recall 接入
  才解决"存下来的能查回来"——落库不是终点，可检索才是

### v0.9 诚实边界
钩子只埋 react 内核——plan 内核与 compaction 摘要器不埋（基础设施
不是推理）；扩展不沙箱（进程内全信任，Pi 同款）；guard 模式清单可
绕过（演示机制非安全产品）；不做扩展间依赖管理（装两个会打架的
扩展是用户的责任）。

---

## v0.8 — 预算 L3：运行中上下文压缩（2026-10-10）

本版回答的问题："**上下文满了怎么办？**" v0.3 的滑动窗口（L2）只会
"扔"——被裁掉的信息永久消失。L3 补上"压缩后回收"：估算用量超过阈值
（默认 0.9，`COMPACTION_THRESHOLD` 可配）时，把中段历史交给 LLM 压成
一段摘要，以 `[历史摘要]` 占位 user 消息替换——信息还在（粗粒度），
预算腾出来了。至此素材库 5.2 预算四级（L1 截断 / L2 滑窗 / L3 压缩 /
L4 降级）全部闭环。

### 变更
- **compaction.py（新模块，~200 行）**：
  - `summarize_messages` 共享摘要器——一个函数收敛三个消费点，
    摘要提示词只写一份（prompt 漂移教训的第三次应用）
  - `maybe_compact` 阈值压缩入口——切分点自动回退到非 tool 消息
    （I15：tool 结果与 assistant(tool_calls) 同生共死，切在 tool 上
    = 一侧孤儿）；tail（最近 6 条）原样保留且对象身份不破坏
  - 摘要失败/空摘要 → 降级"本轮不压缩"，滑窗兜底（F19——压缩是
    优化，优化失败不能升级成故障）；中段只剩上次摘要占位时拒绝
    再摘要（"摘要的摘要"是复合失真）
  - **压缩只在内存生效不落库**（I14 精确化为"存档 ≠ 全量回灌"）：
    宁可下次 resume 再花一次摘要钱，不让有损摘要污染事实源
- **provider.py**：预算口径公共化——`context_budget()` +
  `estimate_messages_tokens()`，压缩与滑窗量同一把尺子（两套估算
  必然漂移）；`_get` 公开为 `message_field`（"消息长什么样"的知识
  属于 provider 层，压缩器不另抄一份）
- **react.py**：循环内 fit_context 之前插 `maybe_compact`——次序
  不能反，先滑窗会把本该进摘要的历史直接扔掉。SubAgent 同享（专家
  跑长调研一样撑爆自己的上下文）
- **main.py**：每轮派发前对 history 过压缩（压缩结果跨轮复用，避免
  内核每轮重建 messages 时重复摘要；`--resume` 超长历史被同一检查点
  天然覆盖）；退出归档改调共享摘要器（v0.7 归档注释里埋的"与 L3
  共享技术"兑现，内嵌提示词与 ARCHIVE_SOURCE_LIMIT 删除）
- **阈值 0.9 的依据**：budget 已含输出预留，触发点 ≈0.88×窗口，摘要
  调用自身的输入输出都装得下；Claude Code auto-compact 同量级

### SPEC 同步
§2 范围与不做清单（分级摘要 / L2 占位符细化 / recall 查 summary 列入
不做）；§3 领域规则两条（压缩是投影不是状态；切分点非 tool）；§4
机制 14；§6 数据（压缩投影内存态）；§11 F2 更新 + F19；§12 I14 精确化
+ I15；§13 AC15；§15 验证清单；§18 演进路线。

### 独立复审修复（双保险的第二道，1 Important + 2 Minor）
- **【Important】两个触发点口径差 → 口径差区间内每轮重复摘要**：main
  层判 est(history)、react 内核判 est(system+history+input)，差出一个
  system prompt 的宽度（千级 token）——历史落在区间内时 main 不压、
  react 每轮对同一段历史重新摘要（复审用三个自建探针实验实证）。
  修复 = main 侧 `compact_history` 用**探针**（system + history）判断，
  与内核完全同 view，压完剥掉探针的 system 副本；配组合回归测试钉死
  （"main 压过之后 react 不得再摘要"——旧实现下第一条断言即红）
- **【Minor】NaN 穿透阈值夹取**：`COMPACTION_THRESHOLD=nan` 合法解析
  且与任何数比较均为 False，穿透 min/max 夹取 → "est ≤ nan" 恒假 →
  每次调用都判定超阈值。加 NaN 守卫 + 测试用例
- **【Minor】旧占位在摘要源中被误标为"用户"**：滚动压缩时上一轮的
  `[历史摘要]` 占位混进中段，被摘要模型当成用户发言（实质性误导）。
  特判标注为"此前摘要" + 测试
- 复审同时确认干净：I1/I15 切分算法、I2、I3 不被压缩路径绕过、I14
  （--resume 后归档对象仍是全量）、F19 三路降级、消息形状混合、改名
  无残留、plan/SubAgent 路径、测试无永真项。归档等价性核查通过（唯一
  漂移：assistant 角色标签从"Agent:"变为"助手:"，不影响摘要质量）

### 测试
- 新增 tests/test_v08_offline.py **24 项**（16 项压缩 + 8 项观测性
  /防御补丁）：摘要器形状与混合消息、源文本上限保尾、触发/不触发
  两路、四种 keep_tail 下配对完整（I15）、F19 断连与空摘要降级、
  禁再摘要、阈值 env 解析/夹取/NaN/生效、压缩不落库（I14 回归）、
  run_react 集成、双触发点组合回归（口径差钉子）、滑窗 [slide]
  留痕/未触发静默、usage 打印与缺失容忍、context_report 分类归并/
  budget 分母/探针口径、命令注册表与 /help 自动列表、pre-flight
  精确边界（贴线放行/超一字即拒）、出口归档 Ctrl+C 体面取消
  （骨架无损断言）
- 全仓 6 套 **68 项离线单测全绿**，无回归

### 实测证据
- live 压缩冒烟（react 内核路径）：小窗口 + 20 条长历史，
  `est 3703/1125 超阈值 → 压缩 15 条中段 → 22 条变 8 条，
  est 3703→1417`，模型凭压缩后上下文跨轮综合出正确结论（9 号机房
  磁盘 69% 最优先）
- live 冒烟（main 侧探针路径）：10 条历史探针触发，`est 2283→1685`，
  摘要事实保留完好；历史再增长后滚动重摘生效（`1704→1543`，旧占位
  标注"此前摘要"）
- 归档冒烟：管道会话退出 → `已归档（2 条问答 → 摘要存库）`——共享
  摘要器在归档路径真实端点跑通

### 学习要点（素材库 5.2）
- 预算分级的完整弧线：L1 让单条有上界 → L2 让失败体面 → L3 让历史
  可回收。"先让溢出不可能，再让失败体面，最后才追求聪明"
- **同一把尺子要量到触发点**：估算口径统一（context_budget）只解决
  了一半——两个触发点看的数据不同（一个带 system 一个不带）照样
  漂移。让两处对"同一个世界"做判断（探针法），而不是让两处用同一个
  函数各看各的数据
- **压缩是投影不是状态**：C_t = P(S_t) 的又一实例——有损压缩属于
  投影层，事实源（DB 存档）保持全量，投影坏了可以重来；滚动重摘
  （旧占位+新消息一起压）是上下文随会话增长持续收缩的机制
- **优化的失败不能是故障**：压缩挂了就退回滑窗，功能降级 ≠ 流程
  崩溃（与 F13"记忆库不可用不拦主流程"同一纪律）

### v0.8 patch — 观测性补线（2026-10-10）

复审后追问"运行时如何知道上下文用了多少"，暴露两处哑点，一并补齐；
追问要不要为此建一个常驻的上下文数据结构，答案是**不建**——messages
列表本身就是那个结构（素材库 1.2：S_t = messages），常驻追踪器等于
第二事实源，每次消息变动都要双写同步，漏一次报表就撒谎。Claude Code
的 /context 同样不是追踪器，是按需从当前请求现算的分类报表。于是：
- **L2 滑窗不再静默**：`fit_context` 裁剪时打印 `[slide]` 行（触发
  原因/裁剪条数/前后 est）——此前历史被扔用户毫无感知，模型有占位
  消息而屏幕没有，违反"错误即反馈"同一条原则两次
- **真实 usage 对账**：`chat_completion` 收口打印 API 返回的
  `prompt/completion` 真实 token 数——本地估算是"事前守卫"（宁高勿低），
  usage 是"事后真实值"，两者每轮同屏，估算偏差可见；端点不返回 usage
  时只报耗时（部分流式/本地部署没有）
- **REPL `/context` 命令**：`provider.context_report` 纯投影函数按
  role+内容前缀把当前上下文分成六类（system prompt / 压缩占位 / 滑窗
  占位 / 工具往返 / 本轮输入 / 历史问答），带 budget 百分比与进度条，
  空类目隐藏——"压缩是投影不是状态"（I14）的观测版，报表随时从
  messages 重算、永不失真。**探针口径**：报表对 system+history 计算
  （main.context_probe），与压缩触发同一视角——不带 system 的报表
  数字会比触发线低一个 system 宽度，Important-1 口径差的报表翻版
- **REPL 命令注册表制**：q/quit/exit 三个裸词退出改为斜杠命令
  （/q，/quit /exit 为别名），新增 `/help`——帮助文本即 COMMANDS
  注册表（名字 → 说明 + 统一签名 (client, cfg, history) 的处理器，
  返回 "quit" 表示退出），加命令 = 注册表加一行，列表自动跟上，
  不需要记得改第二处
- **输入侧 pre-flight**：est(system)+est(input) 超预算的大粘贴在
  路由**前**拒绝——四级预算动不了 system（I2）与本轮输入（最新
  一条），这个条件成立时 fit_context 必然 fail-fast；与其走过路由
  （大粘贴常触发 M1 判别，白花一次 API 往返）再收失败，不如在零
  成本时刻拒绝并给出 est/budget/窗口三个数字。拒绝线是 system+input
  而非总量：总量超但输入小时压缩/滑窗能腾位，不拒（F17 兜底保留给
  其余超窗路径）
- **退出归档的 Ctrl+C 兜底（F20）**：软断网时 `/q` 后归档重试可挂到
  分钟级，此刻 Ctrl+C 属 BaseException——archive_session 的
  `except Exception` 接不住，裸 traceback 崩出（数据无损但不体面）。
  main 出口新增 `exit_archive` 收掉取消信号：打印"归档已取消，退出"，
  与 F11/F18"Ctrl+C 只取消当前动作"同一纪律，出口动作不再例外

运行时至此三层观测：`[llm]` 真实 usage（常显）→ `[compact]`/`[slide]`
事件行（触发时）→ `/context` 明细报表（按需），对应 Claude Code 的
usage 提示 / auto-compact 提示 / /context 三件套。

### 项目更名 AgentClaw → AgentKeel（龙骨，2026-10-10）

定名语义：**铺龙骨（laying the keel）是造船的第一步**——现在是学习
项目；**一根龙骨承载未来所有上层建筑**——后续要完善为各种 AI 应用
系统的 Core Agent。此刻改名成本最低（书未动笔、零外部依赖）；git
mv 保留全部历史。顺手修掉横幅陈旧版本号：`VERSION` 常量收进 main.py
单一事实源（升版要动两处的老问题，同 prompt 漂移教训）。记忆库文件
同步更名为 `data/agentkeel.db`。

---

## v0.7 patch — 审计轮修复（2026-10-10）

用户要求对 v0.7 做完整复审（"再 review 一遍，我有点怕了"😂）——
**对抗式自查 + 独立复审双保险**。自查逐行验算了多个怀疑点（LIKE 转
义链的反斜杠顺序、注入预算的逐行计数、FTS 外部内容表手动同步、author
挂载/还原路径），多数确认干净、抓出 6 项；独立复审用离线探针实证剩余
交互面，又抓出 1 个必修 + 3 个应修。全部修复均有测试或验算背书。

### 修复（bug）
- **F15 LLM 报错文案污染历史**：LLMUnavailableError 的兜底此前把错误
  文案赋给 answer 走统一落库——失败被伪装成一条 assistant 回答进
  messages 表，--resume 时被当上下文重放、归档时被摘要。改为打印 +
  回提示符，本轮不进历史不落库（与 Ctrl+C 取消同一纪律）
- **F16 --resume 校验路径炸崩启动**：session_exists 此前是裸调用——
  init_db 兜住的"DB 损坏不拦主流程"（F13）在下一个调用点原样失守。
  改为自兜异常返回 False（损坏等价"会话不存在"）；新增损坏库回归单测
- **F17 长文粘贴崩穿 REPL**：单条消息超窗时 fit_context 按设计
  fail-fast（I3），但入口没有兜底——默认配置下粘贴约 5700 字以上的
  文本即 ContextWindowExceededError 裸崩（traceback、归档不执行）。
  入口 dispatch 补兜底：可读提示 + 回提示符（fail-fast 保留在
  provider 层，I3 不变）
- **F18 路由窗口 Ctrl+C 崩穿**：route() 站在 dispatch try 之外——M1
  升级的一次真实 LLM 调用期间按 Ctrl+C 会穿透顶层。路由并入本轮任务
  的同一个 try，F11"只取消本轮"纪律全覆盖

### 加固
- **FTS 索引升级回填**：老 SQLite 建的库（无 FTS 表）跨版本升级后，
  补建出的是空索引——旧记忆在 FTS 路径下永久失明且无警告（查询不报
  错、结果为空，LIKE 兜底永不触发）。修复用官方 rebuild 命令；检测
  索引空不空必须查 `%_docsize` 影子表——external-content 模式下直接
  COUNT(*) FTS 表量的是内容表，空索引也返回非零（修复第一版就栽在这，
  离线探针抓出来的）
- **历史截断改保尾弃头**：Planner 参考上下文与归档原文此前 [:6000]
  保留的是最旧轮次，裁掉的恰是最相关的尾部（接续上下文/未完成事项）
  ——改 [-6000:]
- **连接显式关闭**：sqlite3 的 `with conn` 只管事务不管关闭——此前靠
  CPython 引用计数兜底，Windows 上句柄/锁的释放时机不确定。新增
  `_db()` 上下文管理器（事务 + 关闭两层），全部业务函数收口走它
- **Planner 历史拼接截断**：--resume 的历史此前无界拼进 user 消息
  （react 有 fit_context 兜底，Planner 这条单消息没有）——加
  PLANNER_HISTORY_LIMIT = 6000 上限
- **remember 的 category 加 enum**：模型传了建议值之外的类别会永远
  进不了热记忆注入（静默失效）——enum 把契约显式化（schema 自解释）
- **归档对象 = 重放对象**：archive_session 改按 lead 侧问答判断空会话
  （此前按消息总数——会话里只有 SubAgent 过程的极端场景会拿空原文去
  调摘要 LLM）
- **杂项**：banner 显示 memdb 路径；MAX_ITERATIONS 配成非数字给警告
  而不是裸崩；router 的裸 SDK 调用补豁免注释（全项目唯一收口例外，
  理由：判别消息短小固定、失败应立刻兜底而非重试等待）

### 测试补强（test_v07 11 → 14 项）
- **delegate 端到端**：SubAgent 消息带 agent 标签落库 + remember 的
  author 经真实挂载路径成为 subagent:<名字>（I13 此前只测了手改全局
  变量的短路版）+ 结束还原 + 结论原样回传
- **FTS 护栏**：把 LIKE 降级桩成必炸，健康库检索仍命中——FTS 路径
  写坏不再可能被静默降级掩盖
- **升级回填回归**：手工构造"老版本库"（无 FTS、有记忆）→ init_db
  → 旧记忆可检索

### SPEC 同步
- 故障表 F15-F18；§2 不做清单补登：归档摘要暂不接入 recall 检索
  （sessions.summary 只落库，recall 只查 memories 表 →下版）

### 学习要点
- 复审的怀疑点多数验算后是干净的——"怕"的解药不是全部重写，而是逐条
  怀疑 + 逐条验算，让每个区域要么有测试、要么有验算结论
- 真 bug 全在**组合路径**上：单看每个函数都对（错误兜底、存在性校验、
  fail-fast 设计），连起来才出错（错误文案 × 落库点、自兜 × 调用链、
  fail-fast × 入口无兜底）——集成 bug 不会在任何单个函数的视野里出现，
  这正是单测全绿仍要过一遍交互面的原因
- 独立复审的价值在**不同的怀疑方向**：自查盯着"我写的新代码"，复审
  盯着"新旧代码的交界"——超窗异常是 v0.3 的设计、入口缺口是 v0.4
  留下的，v0.7 的预算主题让它们变成了必修题

---

## v0.7 — 记忆系统 + 上下文预算收口（2026-10-10）

**本版回答的问题**：关掉终端，Agent 还记得什么？——从"会话内有状态"
走到"跨会话有生命"，这是"Harness 把无状态 LLM 有状态化"（素材库 1.1）
的最后一章。

### 新增
- **`memory.py` 记忆层**（纯 sqlite3，零第三方依赖、零项目内依赖——
  被 tools/runtime/main/subagent 任意导入不成环）：
  - **长期记忆**（M2）：`remember` / `recall` 两个新工具——"记忆即工具"，
    agent 循环零改动。FTS5 trigram 中文检索（unicode61 对中文无效，
    Hermes 踩坑同款）；SQLite < 3.34 自动降级 LIKE
  - **会话存档**（M1）：每轮问答落 `messages` 表（agent 列标记
    lead / subagent:<名字>）；`--resume <session_id>` 重放历史——
    react 逐条重放，plan 作为 Planner 参考上下文
  - **热记忆注入**（M3）：preference 类记忆随启动进 Lead 的 system
    prompt，字符预算 2000 硬限（超预算按行丢弃并提示走 recall）
  - **退出归档**（M4）：REPL 结束时一次 LLM 调用压成摘要存 `sessions`
    表——与 5.2 L3 compaction 共享技术；失败只警告，绝不拦退出
- **多角色记忆协调**（5.3 末节设计落地）：
  - **隔离的是上下文，共享的是知识**——工作记忆不共享（回传结论是
    唯一同步点），长期记忆全角色一张表
  - `author` 列溯源：SubAgent 干活期间 remember 的记录者是
    `subagent:<名字>`（delegate 挂载/还原）——recall 结果带来源，
    Lead 能掂量"analyst 记的"与"devops 记的"可信度
  - soul 白名单延伸到记忆维度：analyst 只给 recall（能查不能写），
    devops 读写都给——零新机制，白名单一行配置
- **L1 源头截断收口**（5.2）：`clamp_result` 成为全项目唯一截断实现
  ——execute_tool 出口全局兜底 4000 字符，bash 本地更严 2000。
  单条工具结果有了数学上界，10 轮循环体积可计算
- `tests/test_v07_offline.py`：10 项离线单测（临时 DB，不耗 API）——
  记忆闭环、author 跟踪、注入预算与投影、存档重放、归档失败容忍、收口截断

### 设计决策
- **recall 是字面匹配**：FTS trigram 对中文不分词，关键词必须是记忆
  原文中的字串、多词取交集——schema 描述直接告知模型这个使用前提。
  单测第一版就栽在这里（query"服务器 系统"整串当 phrase 匹配不到
  "服务器是"）——测试抓出的是设计语义错误，不是实现笔误
- **记忆工具归 read 级**（自动放行）：记忆库是沙箱内私有笔记不触及
  外部世界，且"记住 X"是用户显式指令，再弹确认纯属摩擦；写入质量
  风险由 soul prompt 约束 + author 溯源 + recall 可审计兜住
- **落库范围 = QA 骨架**：只落 user/assistant，不落中间 tool 往返
  ——意外红利：--resume 重放的消息里没有 tool_call_id，v0.3 担心的
  "重映射"问题从根上不存在（渐进式落库的免费午餐）
- **存档 ≠ 回灌**（不变量 I14）：落库全量（含 SubAgent 过程，供调试/
  审计/将来蒸馏），重放只取 lead 侧；SubAgent 不自动注入记忆，
  需要时自己 recall——检索制按需取，自动灌入是回到"烧预算"老路

### SPEC 同步
- I13（author 溯源共享表）/ I14（存档不回灌）；AC12（跨会话记忆）/
  AC13（--resume）/ AC14（L1 收口）；F12-F14（FTS 三道兜底 / DB 不可用
  降级 / 归档失败容忍）；§4 机制 11-13；§6 持久化层；§7 CLI 与配置键；
  §18 v0.7 勾选

### 修复
- **F1 收口漏网**：agent.py 的 `_execute_subtask_verbose` 还有一个裸
  `client.chat.completions.create`（v0.5 patch 漏了这处）——独立入口跑
  长任务仍会崩穿。统一走 chat_completion

### 学习要点
- **"记忆即工具"是多角色协调的免费午餐**（5.3 末节）：记忆的接口是
  工具接口 → ToolScope 白名单自动给出读写权语义，零新机制。
  **好架构的标志：新需求到来时，答案早已在其中**
- **检索代替回放**：存得全（SQLite 任意容量）+ 取得精（top-k 注入）；
  常驻注入的必须最小（preference + 预算硬限），其余按需 recall
- **trigram 的字面匹配哲学**：中文 FTS 不分词 → 检索词必须是原文子串
  ——能力边界写进 schema 描述，比让模型碰壁后自己悟便宜得多
- 离线单测三连抓：phrase 语义错、预算边界算错、短词兜底缺失——
  假 DB 也能出真 bug，测试价值不在数据真假在断言对不对

---

## v0.6 — Soul 文件化 + SubAgent（2026-10-09）

**本版回答的问题**：从"一个 Agent"长成"专家团队"，一定要写 N 套代码吗？
换角色、加专家，能不能只动配置不动代码？

### 新增
- **`souls/*.md`——配置即角色**（7.4 Prompt 资产化落地）：frontmatter
  （description 简历 + tools 白名单）+ 正文（角色 system prompt）。
  新增一位专家 = 新建一份 markdown，零代码。示例：`analyst.md`（只读
  研究员：搜索/读文件）、`devops.md`（运维专家：bash/写文件）
- `soul.py`：Soul 加载/解析/工具过滤。frontmatter 只用 YAML 极小子集手写
  解析——不引 pyyaml（依赖最小化），解析器本身是教学素材。name = 文件名
  （单一事实源，防 prompt 漂移的老教训）；路径注入防护
- **`delegate(soul, task)` 工具**：Lead 自主决定派谁、干什么（5.4.4 Lead
  路由）。SubAgent 以**独立 messages** 跑同一个 run_react 循环，只把最终
  结论回传——专家的搜索结果/命令输出不污染 Lead 上下文（5.4.3，
  省 Token 是表，判断质量是里）
- `subagent.register()`：运行时原子注册三张表（schema/functions/permission）
  ——**7.6 Extensions「向核心注册新能力」的原型位**。soul 参数用 enum
  列出合法角色名，能力说明书自解释
- `tests/test_v06_offline.py`：9 项离线单测（Soul 解析、工具过滤、深度 1
  双防线、register 幂等、delegate 端到端——假客户端剧本）

### 变更
- `react.run_react` 参数化接受 `soul=None`——**Agent = Soul + Shared
  Runtime** 的落地点：同一份循环代码，大脑（system prompt）与手脚
  （工具表）由 Soul 决定，runtime 零复制
- 工具白名单**纵深防御**两处生效：TOOL_SCHEMA 裁剪（模型看不到）+
  `execute_tool` 新增 allowed_tools 硬校验（幻觉调用被拒）
- 环境块注入专家花名册（Lead 选人依据）；SubAgent 不注入——
  `build_system_prompt(include_experts=)` 是 5.4.3 ContextProjector 的
  最小演示：同一世界，投影不同

### 设计决策
- **递归深度硬性 = 1**（SPEC open question 的 v0.6 答案）：SubAgent 工具表
  强制剔除 delegate——白名单不写、显式写了、不限工具，三种情况都拿不到
  （不变量 I12）。防派生失控；多层团队（Lead→PM→专家）留给 v0.7+ 重开决策
- 示例专家没有 pm：协调职能 v0.6 由 Lead 承担（5.4.4），恰好是深度 1 的
  自然推论——需要"派活的专家"之日，就是重开递归深度之时

### SPEC 同步
- I12（深度 1 双防线）、AC10（delegate 端到端）/AC11（白名单可见性）；
  §3 领域规则（Soul/SubAgent/深度 1）、§4 机制 10、§7 Soul 文件契约、
  §10 SubAgent 状态机、§18 勾选

### 学习要点
- 反模式警告（5.4.2）：不要做成 N 套完整 Agent——共享身体（runtime/
  world model/工具集），不同大脑（Soul）；否则为了管理 N 个 Agent 又得
  开发"管理 Agent 的 Agent"
- 最小权限的配置化：`tools:` 一行就是 ToolScope，专家只拿自己领域的工具
- 运行时注册 = 扩展系统的种子：register() 三张表原子写入，幂等可重入

### Patch（2026-10-09）
- planner.py 文字版工具清单补列 delegate——v0.5 立的 3.3 手动同步契约
  在 v0.6 漏了这一处：Planner 看不到 delegate，就规划不出"派专家"类子任务
  （清单与真实工具表漂移的又一次现身，同一课上了两遍）

---

## v0.5 — bash / 写文件工具 + 最小安全门（2026-10-09）

**本版回答的问题**：Agent 只会读不会写，能干的事太有限；但一旦能写、能执行
命令，谁来拦住它？

### 新增
- `write_file` 工具：覆盖写文件（工作区内）。设计取舍：**不做 diff 编辑器**
  ——编辑 = LLM 自己的 read_file → 改 → write_file 循环，编辑能力是模型行为
  而非工具复杂度；父目录必须已存在（不递归 mkdir，保持"最小惊喜"）
- `bash` 工具：执行 shell 命令。cwd 固定工作区、30 秒超时杀进程、
  **输出截断 2000 字符**（工具结果无长度预算会烧穿上下文窗口——修掉 v0.1
  已知局限）、非零退出码/超时作为错误信息返回给模型（F5 风格：错误给模型
  而非崩掉循环）
- **7.2 最小安全门（HITL）**：工具按危险度三级分类——read（自动放行）/
  write（默认确认，`AGENT_AUTO_APPROVE=write` 可免）/ execute（**恒需确认**，
  白名单对它无效）。确认门在 `execute_tool` 唯一收口处实现，confirm 回调
  可注入（单测的假回调即测试替身；此处也是 7.6 Extensions approval 钩子的原型位）
- 拒绝路径设计：用户拒绝**不抛异常**，拒绝文案返回给模型——实测模型会
  向用户复述"命令被拒绝了"而不是卡死或原样重试（F8）
- `tests/test_v05_offline.py`：离线单测 8 项（AC8 允许/拒绝双路径、AC9
  沙箱边界、I8 沙箱逃逸、I9 execute 恒确认、白名单生效面、截断）

### 变更
- 工具 4 → 6；`TOOL_PERMISSION` 权限表建立，**未登记的新工具默认按最严的
  execute 对待**（安全侧失配好过事故）
- list_dir / read_file / write_file 三份手抄沙箱校验收拢为
  `_ensure_in_workspace`（prompt 漂移教训的代码版：同一约束只写一份）
- `planner.py` 文字版工具清单同步（3.3 契约）；新工具描述里预先告知
  模型"需要确认"——让 Planner 能预见执行摩擦

### SPEC 同步
- I8（沙箱逃逸不得发生）/ I9（危险操作未经确认不得执行）两条新不变量；
  AC8/AC9 两条新验收；F7（bash 超时/非零退出）/ F8（用户拒绝）两行故障模型

### Patch（2026-10-09 线上实测修复）
- **F1 修复（API 异常崩穿 REPL）**：LLM 调用收口到 `provider.chat_completion`
  ——每次调用打印进度与耗时（此前长生成静默 1-2 分钟像死机）；瞬态错误
  （断连/超时/5xx）自动重试 3 次；429/401 等确定性错误快速失败不重试；
  所有 SDK 异常翻译为领域异常 `LLMUnavailableError`（openai 异常类型不出
  provider 层，SPEC §8 隔离原则），main.py 兜底打印报错、REPL 继续活着
- **read 级误确认修复**：`execute_tool` 判定写反——白名单为空（默认配置）时
  连 list_dir 都要按 y，违反 SPEC §7"read 自动放行"；修正为 read 无条件
  放行，并补回归单测
- `tests/test_provider_retry.py`：假客户端注入故障的离线单测 3 项（重试后
  恢复 / 重试耗尽翻译 / 429 快速失败）
- **教学点**：提交时 14 项单测全绿，线上冒烟仍连爆两个 bug——确认门逻辑
  只在"白名单为空"的默认配置下暴露，网络故障只有真实长任务才触发。
  单测证明代码符合写出来的预期，实测才检验预期本身对不对

### Patch 2（2026-10-09 审计轮——全量代码排查）
用户追问"是否还有没发现的 bug"，系统性审查后又抓出 4 个：
- **畸形工具参数崩穿（F9）**：react/executor/agent 三处
  `json.loads(tool_call.function.arguments)` 裸调——模型参数 JSON 畸形或被
  `finish_reason=length` 截断时崩 REPL，**与 F1 同族且在长参数任务（正是
  用户那个 K8s 脚本任务）高发**。修复：`tools.parse_tool_arguments` 统一
  防护，解析失败以 tool 消息回填让模型重试
- **空回答违反 I7（F10）**：模型返回 content=None 时打印 "Agent: None"。
  各内核出口统一占位文案兜底
- **REPL 裸崩（F11）**：管道喂入结束 EOF 直接 traceback；Ctrl+C 在 LLM
  调用中也是裸崩。修复：EOF 优雅退出；任务中 Ctrl+C 仅取消本轮
- **无沙箱静默放行（B4）**：AGENT_WORKSPACE 未设置时 write_file 可写任意
  路径且无任何提示——启动横幅加显式警告
- 两个设计风险显式入 SPEC：**沙箱 ≠ 沙盒**（bash 可触达沙箱外一切，安全
  边界只有确认门）入 §3 领域规则；**覆盖写无备份**入 §2 不做清单
- 离线单测 20 项（新增参数解析四象限 + 畸形参数不崩循环 + I7 兜底）；
  SPEC §11 故障表扩到 F1-F11；**§15 固化"版本收尾四步"**（单测 → AC 逐条
  含默认配置 → 边界四问自查 → 文档同步）
- **教学点**：这类 bug 全躲在"模型不是理想 JSON 机器"的边界上——单测
  的假数据太乖，真实模型的输出（截断/畸形/None）才是最该注入的测试数据

### 学习要点
- **信任边界跃迁**：只读 → 写 → 执行，每跨一级加一道闸；为什么 bash 永不豁免
- HITL 权限分级的"最小实现"：一张权限表 + 一处收口 + 一个回调
- 工具结果长度预算：截断发生在工具侧（fit_context 的前哨），而不是等窗口爆了再裁
- 拒绝也是反馈：HITL 的输出是给模型的信息，不是异常

---

## v0.4 — Router 范式路由 + 环境注入（2026-10-09，da06bea）

**本版回答的问题**：两范式各有代价，能否单一入口自动选对？模型不知道
今天几号，非要花一次工具调用，值得吗？

### 新增
- `router.py`：范式路由器。`Decision(mode, reason)` 数据类；M0 启发式
  （序列连接词 / 交付物名词 / 输入长度打分）先行零成本，拿不准升级 M1
  LLM 严格 JSON 判别（temperature=0）；**任何解析失败兜底 react**（不变量 I6）
- `main.py`：统一入口。每轮打印 `[router] mode=... | reason=...`——reason
  是未来路由准确率评测的标注素材（素材库 5.5 / 7.7）
- `runtime.py`：环境注入。启动时把系统日期/星期/工作目录快照写进 system
  prompt；`build_system_prompt(base)` 供所有阶段复用
- `react.py`：ReAct 内核从 agent-v0.1.py 抽出为可导入模块（v0.6
  Soul/runtime 分离的第一步）；agent-v0.1.py 降级为薄壳入口（教学对照保留）
- `tests/test_v04_offline.py`：离线单测 6 项（AC7 / I5 / I6 / 工具表契约）
- `docs/agentkeel-spec.md`：项目 SPEC（SDD V2.0 方法论，18 节，I1-I7
  不变量 + AC1-AC7 验收标准 + MSS 裁剪的 N/A 诚实标注）

### 变更
- get_current_time 工具移除，日期改由环境注入——**工具 vs 注入的边界判据：
  进程内已知且零成本 → 注入；世界事实 → 工具**（素材库 §4-9）
- 全部入口的 system prompt 统一走 `build_system_prompt`（角色 + 环境块）
- `planner.py` 文字版工具清单同步移除时间工具（3.3 手动同步契约）

### 修复
- **prompt 漂移**：agent.py verbose 执行路径的弱化手抄 system prompt
  （丢了全部规则）→ 复用 `executor.EXECUTOR_SYSTEM`
- `requirements.txt` 过期（还写着 zai-sdk）→ 更新为 openai/httpx/python-dotenv

### 学习要点
- 素材库 5.5 范式路由（M0/M1 两级、兜底默认 react 的理由）
- System prompt 七类成分：本版补上「环境信息」类；工具与注入的分工
- SDD V2.0 实践：SPEC → AI 实现 → 人验收（AC6/AC7 可直接复跑验证）

---

## v0.3 — Provider 层：配置驱动多厂商 + 上下文窗口守卫（2026-10-08，374b480）

**本版回答的问题**：换个 LLM 厂商要改多少代码？上下文快满了中国怎么办？

### 新增
- `provider.py`（约 200 行）：唯一的 SDK 触点——openai SDK 当协议层，
  凡 OpenAI 兼容端点（智谱/DeepSeek/Moonshot/Ollama/vLLM）通用
- **窗口三级解析**：`LLM_CONTEXT_WINDOW` > `MODEL_REGISTRY`（只登查证过
  的官方数字）> 保守兜底 8192
- `fit_context` 滑动窗口裁剪：连续尾部保留 → 孤儿 tool 消息只可能在开头 →
  一行 pop 保 tool_call_id 配对（不变量 I1）；单条超窗 fail-fast
  （`ContextWindowExceededError`）
- 配置键 `LLM_*`（新）> `ZHIPUAI_*` / `ZAI_BASE_URL`（旧，兼容）

### 变更
- 三个入口（agent-v0.1.py / agent.py / demo.py）全部收口到 provider 层，
  签名统一为 `(client, cfg, ...)`；不再绑定 zai-sdk

### 实测事实（写进素材库 5.6 的硬素材）
- openai SDK × 智谱 coding 端点零适配（tool_calls 结构逐字段一致）
- GLM Coding 端点把非 GLM-5.3 请求统一路由到 GLM-5.3-Flash（200K）——
  配置的模型名只是"请求名"
- 计费边界藏在端点里：同 key 指向通用端点 → 429/1113「余额不足」

### Patch
- `7a8f867` 注册 glm-5.3 / glm-5.3-flash（200K）——配置该模型名不再落到 8192 兜底
- `b009c7c` **glm-5.3 本体实为 1M 窗口**（用户实测纠正；教训：系列号外推
  不算查证，每个型号单独确认——已记入素材库 5.6 注册表诚实原则）

### 学习要点
- 素材库 5.6 Provider 层全节；1.2 模型的 B（Budget）约束落地
- 依赖注入雏形：schema 表 / 函数表 / 配置三者分离

---

## v0.2 — Plan-and-Execute：规划-执行两段式（早期，agent.py）

**本版回答的问题**：ReAct"边想边做"容易绕路，先想清楚再做会怎样？

### 新增
- `planner.py`：目标 → 3-7 个子任务 JSON 清单；**三级降级解析**
  （剥代码围栏 → 截取中括号 → 单任务兜底）——全项目最值得图书展开的
  防御性代码（素材库 2.4）
- `executor.py`：执行器（逐个子任务，带已完成步骤摘要的上下文）+
  综合器（汇总所有子任务输出为最终回答）
- `agent.py`：三阶段编排入口，每阶段带角色 system prompt
  （PLANNER/EXECUTOR/SYNTHESIZER_SYSTEM）

### 实测对比（素材库 1.3）
- 简单任务走 Plan 多付约一倍 LLM 调用（"规划税"）——这个代价直接催生了
  v0.4 的 Router

### 学习要点
- 两范式对照：ReAct 规划在脑子里（隐式），Plan 把计划显式生成出来
- temperature 分级：规划 0.3（求稳定结构）/ 执行 0（默认）/ 综合 0.5（求流畅）

---

## v0.1 — ReAct 最小循环（最早，agent-v0.1.py）

**本版回答的问题**：Agent 的全部本质机制，最少需要多少行代码？

### 内容
- 约 30 行核心循环：接收输入 → 调 LLM → 有 tool_calls 就执行工具并以
  tool 角色回填 → 重复 → 无 tool_calls 即最终回答
- `tools.py` 双注册表（TOOL_SCHEMA / TOOL_FUNCTIONS）+ AGENT_WORKSPACE
  沙箱（list_dir / read_file 只读边界）
- `demo.py`：逐步打印 messages 演化，把循环内部暴露给读者

### 已知局限（当时即登记，后续版本逐个消化）
- 无 system prompt（v0.4 补环境注入，其余七类缺口沿 SPEC §18 演进）
- 无跨问题记忆（5.3 M1-M4 演进位）；API 异常崩穿 REPL（F1 待修）

### 学习要点
- 素材库 1.1（Agent = LLM + Harness + Tools）、1.2（五符号闭环模型）、
  4.1-4.5（循环逐段机制解析）、2.3（本文件逐行解剖）
- messages 全量重放 = 无状态 LLM 有状态化的唯一手段

---

## 维护约定

1. 新版本条目追加在最上面，版本号递增
2. 每个版本必须含：回答的问题 / 变更清单 / commit 参照 / 学习要点
3. 学习要点一律标注素材库章节编号——版本号 ↔ 教学内容编号互相可追溯

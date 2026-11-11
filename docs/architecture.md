# AgentKeel 执行与调用架构

> 状态：对应 v0.17（2026-10-17）。文中行号以该版本为准，后续版本以函数名锚点为准。
>
> 分层与依赖方向的**权威事实源**是 `tests/test_structure_offline.py`：
> LAYERS 登记表（:47-57）给每个文件显式选层，`test_dependency_direction`
> （:88-100）自动断言唯一铁律——**低层永远不 import 高层**（`dst_lv > src_lv` 即违规）。
> 同层互依合法（L2 注释明写「层内互依合法，禁 import 入口层」）。
> 改动结构后跑 `python tests/test_structure_offline.py` 验证，本文同步更新。

## 一、分层总览（谁依赖谁）

```
────────────────────── L3 入口（全项目唯一） ──────────────────────
  main.py        → L2 全体 + L1 全体（组装车间：启动/REPL/run_turn/三出口退出）

───────────── L2 编排与内核（层内互依合法，禁 import main） ─────────────
  commands.py    → router provider soul runtime extensions mcp skills
                   memory compaction tools console
  react.py       → provider tools soul runtime compaction console extensions
  subagent.py    → soul react extensions tools memory
  agent.py       → planner executor provider runtime tools console
  planner.py     → provider runtime
  executor.py    → provider runtime tools
  runtime.py     → memory skills soul
  extensions.py  → tools          （extensions/guard.py → extensions tools）
  mcp.py         → extensions tools

────────────────── L1 基础能力（只许依赖 L0 及同层） ──────────────────
  provider.py    → console             ← 全项目唯一 SDK 触点
  tools.py       → memory skills
  soul.py        → tools
  compaction.py  → provider

────────────────────── L0 纯基础设施（零本地依赖） ────────────────────
  console.py   lineedit.py   memory.py   skills.py   router.py*
      * router 需要的 LLM 客户端由 main 以参数注入 route(client=...)（router.py:97），
        所以它零 import 也能做 M1 判别；router.py:189 是全项目唯一
        provider 收口之外的裸 SDK 调用（豁免理由有注释：失败直接兜底
        react，不让用户干等重试）
```

**读法**：箭头（→）= import 依赖，只许从上往下。L2 内部互相调用
（react→runtime、subagent→react、agent→planner）全是合法同层互依。

## 二、启动时序（main.py 从双击到就绪）

```
python main.py [--resume X] [--model mini] ["单发任务"]
  │
  ① _print_logo()            ANSI Shadow 大字幕布 + 收边横线（v0.15.2）
  ② load_dotenv              .env 进环境（provider.py，内联 env 恒赢 .env）
  ③ mcp 接入                 读 .mcp.json 逐 server 连接，双代协商，
  │                          单 server 失败只跳过不拦启动；工具入 extensions 三表
  ④ init_profiles            provider 读 LLM_PROFILES 建档案（v0.14）
  ⑤ housekeeping 绑定        压缩摘要/退出归档在此钉死「启动默认档」
  │                          （main.py:286-291，先于 --model 生效——家务档分离）
  ⑥ _print_startup()         [switches] 九项开关面板（v0.13.3 起）
  │
  ├─ --resume <id/别名> ──► memory 恢复会话骨架
  ├─ 命令行带任务串 ──────► CLI 单发：run_turn 一次 → 落库 → 退出
  └─ 都没有 ─────────────► 进 REPL 循环
```

## 三、每轮派发管线（REPL 一圈）

```
用户输入（lineedit：↑↓历史/←→光标/双击ESC 置中断标志）
  ▼
main.run_turn(input)                     ← v0.12 派发收口
  │
  ├─ "/" 开头 ──► commands.handle        15 命令注册表（commands.py:448）
  │               元操作不惊动 LLM：/help /model /approve /route /mcp
  │               /context(provider 报表) /status /skills /sessions …
  │               注意：没有 /agent——派活是 Lead 的工具，自然语言点名即可
  │
  └─ 普通输入
      ▼
      compaction.maybe_compact           ← 派发前 L3 预算压缩（消费点②）
      ▼
      router.route(input, client, cfg)
        ├─ 默认档 react（v0.17 patch）：直达 react 内核，零判别开销；
        │   M0/M1 判别仅在显式 auto 档上电（ROUTE_MODE=auto / /route auto）
        ├─ 手动挡（v0.16）：/route 覆盖 > ROUTE_MODE 环境指定 > react 默认
        ├─ M0 启发式（auto 档）：短输入直判 react；
        │   v0.17 执行动词对冲——「先…再…最后…」不再盲判 plan
        └─ M1 LLM 判别（auto 档）：真规划类 → plan；其余/判别失败兜底 → react
      ▼
  ┌─ react.run_react ──────────── 或 ── agent.run_plan_flow ──────────┐
  │  （见下节引擎室）                 │ planner.py  目标→子任务 JSON   │
  │                                  │             （三级降级解析）    │
  │                                  │ executor.py 逐子任务执行+综合   │
  └──────────────────────────────────┴────────────────────────────────┘
      ▼
      对话落库 memory（会话存档；退出/`/archive` 时补摘要）
```

## 四、ReAct 引擎室（react.run_react 每一圈）

```
  ① runtime.build_system_prompt    环境快照每轮重建：日期/工作目录/
  │                                Lead 花名册/热记忆 Top N/可用技能元数据
  ② provider.chat_completion       唯一 SDK 触点；上下文窗口守卫；
  │                                当前会话档（--model 或 /model 切的）
  ③ 回包无 tool_calls？──是──► 输出终稿，本轮结束
  ④ 有 → tools.parse_tool_arguments 解析参数
  ⑤ tools.execute_tool 过四道门：
       权限分级表（read 类自动放行）
       → guard 扩展钩子（extensions 管线拦危险 bash）
       → 确认门（/approve 三档 + AGENT_AUTO_APPROVE；rm -rf 等
          恒拦清单在确认门之前，任何档位免不了）
       → 执行 → L1 结果截断收口
  ⑥ 观察以 tool role 回填 messages
  ⑦ compaction.maybe_compact       ← 循环内先压缩后滑窗（消费点①）
  ⑧ 迭代预算未到顶 ──► 回到 ②
  （等待期 console.Spinner 转；双击 ESC 中断随时可插入）
```

## 五、delegate 子代理链（一位专家 = 一份 markdown + 同一循环）

```
Lead 的 ② 里出现 delegate 工具调用
  ▼
subagent.delegate(soul, task)          subagent.py:132
  ├─ soul.load_soul                    souls/dev.md → 人设+纪律+工具白名单
  ├─ soul.tools_for_soul               按白名单裁工具面；
  │                                    MCP mcp__* 默认剥离（放权须显式）
  ├─ 深度公式（v0.9）                  当前深度+1 < 上限才许再生 SubAgent
  └─ 递归 react.run_react ──────┐
       │                        │  同一份内核循环、不同 system prompt、
       │                        │  不同工具面——这就是 SubAgent 的全部
       │  边界（live 双证）：    │
       │  · 不注入热记忆（v0.7） │
       │  · 长期记忆共享一张表   │  → dev 收尾 remember，Lead 下轮 recall 得到
       ▼                        │
  结论文本以 tool role 回传 Lead messages → Lead 继续推理
```

## 六、模块速查表

| 文件 | 层 | 一句话职责 | 主要被谁调 |
|------|----|-----------|-----------|
| main.py | L3 | 唯一入口：启动时序/REPL/run_turn 收口/三出口退出归档 | 你 |
| commands.py | L2 | 15 个斜杠命令处理器，元操作与对话分家 | main |
| react.py | L2 | ReAct 内核：推理→行动→观察循环 | main, subagent |
| subagent.py | L2 | delegate 工具 + SubAgent 注册与深度公式 | Lead 的工具表 |
| agent.py | L2 | Plan-and-Execute 三阶段编排 | main（router 判 plan 时） |
| planner.py | L2 | 目标 → 子任务 JSON（三级降级解析） | agent |
| executor.py | L2 | 逐子任务执行 + 综合汇总 | agent |
| runtime.py | L2 | 环境注入：快照+热记忆+技能元数据进 system prompt | react, main, agent |
| extensions.py | L2 | 扩展包三表原子注册 + 钩子管线；guard 示例拦危险 bash | react, mcp, subagent |
| mcp.py | L2 | .mcp.json 双代 stdio 客户端 + /mcp 投影 | main |
| provider.py | L1 | 唯一 SDK 触点：多厂商/窗口守卫/LLM_PROFILES 档案 | 几乎所有上层 |
| tools.py | L1 | 工具双注册表 + 权限分级 + 确认门 + 截断收口 | react |
| soul.py | L1 | souls/*.md 加载 + tools_for_soul 工具过滤 | react, subagent, runtime |
| compaction.py | L1 | L3 预算压缩，summarize_messages 三消费点 | main, react |
| console.py | L0 | Spinner 等待动画 + /quiet（帧集随 stdout 编码选） | provider 等 |
| lineedit.py | L0 | 行编辑 + 双击 ESC 中断 + suspended() 让路 | main |
| memory.py | L0 | 长期记忆+会话存档+退出归档（纯 sqlite3） | tools, runtime, main |
| skills.py | L0 | SKILL.md 宽容解析+渐进披露+三通道 installer | runtime, tools, main |
| router.py | L0 | M0/M1 范式路由，LLM 能力靠参数注入 | main, commands |

**三个教学对照物不在此图**：agent-v0.1.py / agent-v0.2.py / demo.py 是
`_EXHIBITS` 冻结标本，不参与分层断言（test_structure_offline.py:40）。

## 七、一眼能看出的两个结构事实

1. **provider 是全系统唯一摸 SDK 的文件**——换厂商只动一处，
   其余全部模块对 LLM 的认知只有 `chat_completion` 一个函数名。
2. **react 是唯一被递归调用的模块**——Lead 和 SubAgent 跑的是同一个循环，
   多智能体不是 N 套 Agent，是同一循环的多份参数化
   （人设/纪律/工具白名单来自 soul，环境快照来自 runtime）。

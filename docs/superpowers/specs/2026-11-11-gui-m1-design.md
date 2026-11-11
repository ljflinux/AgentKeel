# AgentKeel v0.18：GUI M1 最小闭环设计（流式 + 事件化 + 审批模态 + 对话页）

- 日期：2026-11-11
- 状态：设计已逐节过目确认（brainstorming 产出，待评审循环 → 用户过目 → 转 implementation plan）
- 前置：v0.17 patch 路由默认档 react + MCP 握手自愈（85494c2）之后；GUI 升级差距分析与分期建议（M1/M2/M3）已与用户对齐

---

## 1. 背景与目标

AgentKeel 至今只有 CLI 一种交互形式。内核资产九成可复用（react/planner 双内核、
tools 三级安全门、memory 落库、soul/skills/router），缺的是交互壳层。本版补 GUI
**最小闭环**：浏览器对话页 + LLM 流式打字机 + 工具调用卡片 + 审批模态 + 取消。

硬骨头三处：流式（provider 无 stream/delta）、事件化（内核输出与终端 print 耦合）、
审批线程化（确认门是 REPL 阻塞 input，web 下要跨线程回填）。

分期（已与用户对齐，M1 是本 spec 全部范围）：
- **M1 最小闭环**（本 spec）：流式 + 事件化 + 审批模态 + 最丑但能用的对话页
- **M2 观感补齐**（挂账）：会话侧栏、状态栏、markdown/高亮渲染打磨
- **M3 可选**（挂账）：Tauri 套壳出桌面 exe + 开机引导

## 2. 已拍板决策清单

| 决策点 | 拍板 | 否决的备选 |
|---|---|---|
| 服务层依赖 | **FastAPI + uvicorn**（用户拍板） | Flask（原生不支持 SSE/async 双形态）、纯 asyncio（生态孤岛） |
| 前端形态 | **无构建单文件页**（用户拍板）：HTML + vanilla JS + CDN marked，零 node 链 | Vite+框架（build 链与教学定位相悖） |
| 进程模型 | **A 单进程同体**（用户拍板「按你推进，A + SSE」）：uvicorn 与内核同进程，worker 线程跑 run_turn | B 内核子进程（多一层 IPC，M1 不值） |
| 传输 | **SSE（下行）+ 普通 POST（上行）** | WebSocket（双向能力 M1 用不上，重连语义复杂） |
| 并发 | **单活跃 turn**，busy 时 POST /api/turn 返回 409 | 多 turn 并行（与 CLI 会话语义相悖，挂账） |

## 3. 总架构

```
main.py --web ──> webserver.serve()          # L3 新模块，uvicorn 127.0.0.1:8000（WEB_PORT 可覆盖）
                    │
     ┌──────────────┼──────────────────┐
     │   webapp/index.html（静态单文件页）  │   # GET / 直接吐
     │                                    │
  worker 线程（每 turn 一个）               │   # 复用 main.run_turn 轮次收口缝
     │  emit(type, data)                  │
     ▼                                    ▼
  events.EventBus（L0 新模块）──> 各 SSE 连接的 Queue(maxsize=1000) ──> /api/events
```

### 3.1 模块与 LAYERS

| 模块 | 层 | 职责 |
|---|---|---|
| `events.py` | **L0 新建** | EventBus：统一信封、seq 分配、重放缓冲、订阅者队列扇出。仅依赖标准库（queue/threading/collections/time） |
| `provider.py` | L1 扩 | `chat_completion_stream` + `StreamCancelled` 异常 + 瞬态分类助手抽取 |
| `react.py` | L2 扩 | `emitter/cancel_check` 注入参数；流式路径；工具/预算事件 |
| `planner.py`/`executor.py`/`agent.py` | L2 扩 | plan 内核粗粒度事件（phase/plan/step），不流式 |
| `tools.py` | L1 扩 | confirm 缝加宽（见 §5.1）+ `approval_preview(name, arguments)` diff 构建器 |
| `main.py` | L3 扩 | `--web` 入口分流；run_turn 线程化参数透传 |
| `webserver.py` | **L3 新建** | FastAPI app：端点 + AppState + worker + SSE pump；不装内核逻辑 |
| `webapp/index.html` | 静态 | 对话页单文件 |

**新纪律**：L0-L2 禁 import webserver / fastapi（test_structure_offline.py 断言）。
依赖方向：webserver → main.run_turn → react → provider/events；事件只上行，
内核不感知任何订阅者。

### 3.2 关键复用：run_turn 轮次收口缝已存在

main.py:135 `run_turn(user_input, client, cfg, session_id, history, max_iter)
-> (answer, history)` 已收口压缩、路由派发、失败分支、落库——**web worker 直接
复用，不新抽函数**。扩展三个可选注入参数（与 execute_tool 的 confirm 缝同哲学，
不传 = 行为与今天一字不差）：

- `emitter=None`：内核内部事件出口（delta/工具/审批/phase/step/budget）
- `cancel_check=None`：协作式取消探针，react 在检查点问询（见 §6）
- `on_fail=None`：失败原因回调 `(reason: str) -> None`。返回值形状
  `(answer, history)` 不变——CLI 两个调用点零改动；webserver 用它把失败
  翻译成 turn_error 事件

**turn 生命周期事件归 webserver**（turn_started/done/error/interrupted），
**turn 内部事件归内核**（delta/tool/approval/phase/step/budget）——分层清晰，
不双记账。

### 3.3 web 进程的会话装配

启动时执行与 REPL 相同的最小初始化子集：`memory.init_db()` + `provider.init_profiles()`
+ 新建 session_id + 空 history。**进程内 history 列表是单一事实源**（run_turn
负责落 db），`GET /api/state` 直接投影它，不回读 db。reload 页面不重启进程，
历史天然在。M1 不做 --resume（挂账 M2）。

## 4. 事件协议

### 4.1 统一信封

```python
Event = {"type": str, "seq": int, "ts": str, "data": dict}
```
`seq` 由 EventBus 在 publish 时分配，进程内 1 起单调递增——重连重放与前端
去重都只认它。`ts` ISO 时间戳，纯观测。

### 4.2 事件类型（15 种）

| type | 发射方 | data 载荷 |
|---|---|---|
| `turn_started` | webserver | `{turn_id, message}` |
| `turn_done` | webserver | `{turn_id}` |
| `turn_error` | webserver（经 on_fail） | `{turn_id, reason}` |
| `turn_interrupted` | webserver | `{turn_id}` |
| `message_delta` | react（流式） | `{turn_id, text}`（增量片段） |
| `message_done` | react | `{turn_id, text}`（全文；中断标记在此） |
| `tool_call_started` | react / executor | `{turn_id, call_index, name, arguments}` |
| `tool_call_finished` | react / executor | `{turn_id, call_index, name, ok, duration_ms, result}` |
| `approval_requested` | tools.WebConfirm | `{turn_id, req_id, name, arguments, diff_preview, description}` |
| `approval_resolved` | tools.WebConfirm | `{req_id, decision}`：allow/deny/allow_all/timeout |
| `phase_started` | plan 内核 | `{turn_id, phase: planning\|synthesizing}` |
| `plan_created` | planner | `{turn_id, steps: [{id, task}]}` |
| `step_started` | agent plan 循环 | `{turn_id, id, task}` |
| `step_finished` | agent plan 循环 | `{turn_id, id, status}` |
| `budget_update` | react | `{turn_id, prompt, cached, completion, cum_prompt, cum_completion, est}` |

- `budget_update`：usage 有则真值（`est=False`），流式 usage 缺失则
  `provider.estimate_messages_tokens` 估算（`est=True`）——宁高勿低口径不变。
  家务调用（compaction 摘要）不发预算事件。
- **落库不变量**：`message_done` 全文进 history/db；`message_delta` 永不落库。
  中断时有部分输出 → message_done 带全文 + `（用户中断）` 标记照常落库；
  零输出 → 不发 message_done 不落库（「失败不伪装成回答」F15 的延伸）。

### 4.3 扇出与慢订阅者

每个 SSE 连接注册一个 `Queue(maxsize=1000)`；publish 非阻塞 put。溢出策略：
**只丢 `message_delta`**（丢中间 delta 无损——最终全文以 message_done 为准）
并给该订阅者置 resync 标记；其余事件溢出视为订阅者已死，标记断开。M1 单用户
单页，这只在断网重连风暴时触发，但纪律现在就立。

### 4.4 断线重连

- SSE `id:` 字段 = seq；浏览器 EventSource 原生带 `Last-Event-ID` 自动重连。
- 服务端持 `deque(maxlen=2000)` 重放缓冲：从 `last_seq` 之后逐条补发再转 live。
- 请求的 seq 早于缓冲最旧（有缺口）→ 先发一条 `resync` 事件，前端据此
  `GET /api/state` 全量重建后再继续收 live 流——与「投影/事实源」哲学同源。

## 5. 审批流

### 5.1 confirm 缝加宽（本版唯一的破坏性协议改动）

现状：`execute_tool` 的 confirm 回调契约是 `checker(description: str) -> bool`，
且 description 里 args 每值截断 60 字符——**完整 (name, arguments) 过不来，
web 模态的 diff_preview 无从构建**，缝必须加宽：

```python
checker(description: str, name: str, arguments: dict) -> bool
```

波及面（已勘定，机械改动）：内置 2 处（`tools._default_confirm`、
`main._repl_confirm`——签名加参，**CLI 打印行为一字不变**，diff_preview 是
web 模态的事，CLI 不加 diff 行以保输出形状 pin）；测试假回调 35 处（7 个
test 文件）。webserver 注册实现走既有 `tools.set_interactive_confirm`（v0.12
终端感知钩子同位）——web 进程不注册 CLI 版，注册 WebConfirm。

### 5.2 WebConfirm 实现（跨线程回填）

```python
class WebConfirm:
    def __call__(self, description, name, arguments) -> bool:
        req_id = uuid4().hex[:8]
        emit("approval_requested", {req_id, name, arguments,
             diff_preview: tools.approval_preview(name, arguments),
             description})
        decided = self._event.wait(timeout=600)   # threading.Event，worker 线程在此阻塞
        if not decided:
            self._resolve("timeout")              # 超时从严 = deny
        return self._decision == "allow" or (self._decision == "allow_all" 后续直接放行)
```

- **单 pending**：同一时刻至多一个审批在途（worker 串行保证，M1 无并发 turn）
- **三决定**：`POST /api/approve/{req_id}` `{decision: allow|deny|allow_all}`；
  `allow_all` 复用既有 `set_auto_approve("all")`（I9 语义原样，会话级）
- **超时 10 分钟自动 deny**（从严；`approval_resolved{decision:"timeout"}` 照发）
- **diff_preview 两端共用**：`tools.approval_preview(name, arguments) -> str`——
  `write_file` 产出 unified diff（difflib，旧内容现场读文件），`bash` 产出
  命令原文，其余工具产出参数 JSON。M1 只 web 模态消费；CLI 接入挂账。
- **断线重连重投影**：`GET /api/state` 带 pending 的 req_id + name + arguments +
  diff_preview，前端模态原样重现——审批状态在服务端，页面是投影。

## 6. 取消语义

- **协作式**：线程杀不得。`POST /api/cancel` 置 `threading.Event` 取消标志，
  内核在检查点问询 `cancel_check()`。
- **检查点**：① LLM 流式逐 chunk（provider 层，True 则关流抛
  `StreamCancelled`）；② 下一工具调用前（react 循环）。**工具执行中不可打断**
  （工具是原子的，半途杀会留脏状态）。
- **取消 ≠ 回滚**：已完成的工具调用照常落库进 history；有部分回答则
  message_done 带全文 + `（用户中断）` 标记落库；零输出仅 turn_interrupted
  不落库。plan 内核检查点粗一档：步骤之间。
- CLI 不传 cancel_check，行为不变。

## 7. provider 流式改造

**新函数 `chat_completion_stream`，既有 `chat_completion` 不动**。两函数各自
可读；把「哪些异常算瞬态、如何翻译成 LLMUnavailableError」抽成共享小助手
（`_is_transient(e)` / `_translate(e)`），重试语义不漂移。

```python
chat_completion_stream(client, cfg, messages, tools=None, temperature=None,
                       max_tokens=None, on_delta=None, should_cancel=None)
```
返回与 `chat_completion` 同形状对象（`.choices[0].message` 已拼装完整 +
`.usage`）——react 下游消费代码零改动。

四个机制：

1. **delta 三通道累积**：`content` → 打字机（逐 chunk `on_delta(text)`）；
   `reasoning_content`（GLM/MiniMax 扩展，getattr 容缺失）独立累积**不混入**；
   `tool_calls` 按 `index` 增量拼接（id/name 首片，arguments 碎片流），结束拼回
   标准 message 形状。
2. **重试收窄**：首 delta 到达前，瞬态错误照旧 3 次线性退避；首 delta 之后
   任何错误立即翻译为 LLMUnavailableError 不重试——重试 = 重发 delta = 屏幕
   重复文本。
3. **usage 探测降级**：请求带 `stream_options={"include_usage": True}`；端点在
   create 阶段回 400（GLM 兼容性未知坑）→ 同次尝试内去参重建，并把
   `ProviderConfig.stream_usage`（新字段，默认 True）置 False——**每档案每进程
   只探测一次**。流式 usage 仍缺失 → `.usage = None`，预算回退估算。
4. **取消检查点**：每 chunk 消费前问 `should_cancel()`，True 则关流抛
   `StreamCancelled`（provider 层新领域异常，L1 定义、react import，不倒层）。

**接入面**：react 内 emitter 非空 → 流式 + 逐 delta emit；None → 既有
`chat_completion`（CLI 一字不差）。**plan 内核不流式**——答案一次性
message_done，phase/plan/step 事件照发。

**假流夹具 8 例**（fake client 返回手工构造 chunk 迭代器）：content 顺序累积 /
reasoning 不混入 / tool_calls 碎片按 index 拼回 / 首 token 前重试成功 /
首 token 后错误不重试 / should_cancel 中途触发 / usage 有无两分支 /
include_usage 探测降级。

## 8. Web API 与前端页

### 8.1 端点清单（webserver.py）

| 端点 | 方法 | 作用 |
|---|---|---|
| `/` | GET | 静态页 webapp/index.html |
| `/api/turn` | POST | `{message}` → 202 `{turn_id}`；busy 409；`/` 开头 422（M1 不透传斜杠命令，挂账 M2） |
| `/api/events` | GET | SSE 流：`id: seq` + `event: type` + `data: 信封JSON`；Last-Event-ID 重放；resync 兜底 |
| `/api/approve/{req_id}` | POST | `{decision: allow\|deny\|allow_all}`；无此 req 404；已决议 409 |
| `/api/cancel` | POST | 置取消标志；无活跃 turn 409 |
| `/api/state` | GET | 全量投影：busy / pending_approval（req_id+name+arguments+diff_preview）/ history / route_mode / profile / 累计 token |

SSE 只手写格式（`StreamingResponse` 5 行），**不引 sse-starlette**——新依赖
仅 fastapi + uvicorn 两个（requirements.txt 更新，.env.example 加 WEB_PORT）。

### 8.2 前端页（webapp/index.html 单文件，零构建）

- 布局四块：顶栏（route/档案徽章 + 累计 token）；消息流（滚动主区）；输入框
  （textarea + 发送/取消按钮）；审批模态（遮罩层：工具名 + 参数 JSON +
  diff_preview + 三按钮 允许/拒绝/本会话全允许）
- `EventSource("/api/events")` 原生自动重连带 Last-Event-ID；收到 resync →
  拉 /api/state 重建
- assistant 气泡逐 delta 追加；turn_done 后 marked 渲染 markdown；
  **CDN 不可达降级 `<pre>` 纯文本**（离线可用不白屏）
- 工具调用 = 可折叠卡片（`<details>`：名称/参数/结果/耗时/状态）；plan 步骤 =
  清单勾选
- busy 时输入禁用 + 显示取消按钮；审批模态出现阻塞输入
- 页面加载：先 `GET /api/state` 重建历史，再开 SSE

### 8.3 入口

`python main.py --web` → `webserver.serve()`（阻塞 uvicorn.run，
`127.0.0.1:8000`，`WEB_PORT` 覆盖），打印 URL 不自动开浏览器。

## 9. 测试策略

沿用 vX 离线约定，GUI = v0.18。红态纪律照旧：新测试先证 FAIL 再实现。

- **tests/test_v18_offline.py**（无 socket）：
  - EventBus：seq 单调 / 多订阅者独立 / 有界队列溢出丢 delta 置 resync /
    重放缓冲与缺口 resync
  - provider 假流 8 例（§7 清单）
  - confirm 缝加宽：3 参契约两内置实现 + 假回调收到 name/arguments
  - react 注入缝：emitter 事件序列 pin（turn 内事件全集一次跑通）；
    emitter=None 时零事件、零流式（CLI 形状 pin）
- **tests/test_v18_web_offline.py**（FastAPI TestClient，假内核 monkeypatch
  run_turn）：happy path SSE 序列 / busy 409 / `/` 前缀 422 / 审批三决定 +
  超时 deny（timeout 参数注入缩短）/ cancel → turn_interrupted /
  /api/state 形状 / 静态页可达 / Last-Event-ID 重放
- **tests/test_structure_offline.py**：LAYERS 表加 events.py→L0、
  webserver.py→L3；断言 L0-L2 禁 import webserver/fastapi

**live 验收点**（离线测不了的真实验证，M1 完成后手动过）：
1. GLM 真流式：打字机可见、**thinking 不混入答案正文**（M3.1 坑实证）、usage 行
2. MiniMax 同上
3. 审批 E2E：write_file diff 正确显示；deny 拦下；allow_all 后续静默
4. 流式中途取消：打字机停、`（用户中断）` 标记、已完成工具保留
5. turn 进行中 reload：历史与流恢复
6. CLI 回归：`python main.py` REPL 输出形状 pin 全绿

## 10. 已知风险与对策（设计期自查）

| # | 坑 | 对策 |
|---|---|---|
| 1 | 流式与重试冲突（重发 delta = 屏幕重复） | 重试收窄至首 delta 前（§7.2） |
| 2 | M3.1 thinking 混入答案正文 | reasoning_content/content 分通道累积；GLM/MiniMax live 验证为 M1 验收点 1/2 |
| 3 | GLM `stream_options include_usage` 兼容性未知 | create 阶段 400 → 同尝试去参重建 + cfg.stream_usage 记忆，每档案只探测一次（§7.3） |
| 4 | web 模式 Spinner 干扰（Spinner 是 TTY 行内动画，进了 worker 线程会乱终端） | web 模式强制 quiet（Spinner/对账行不发 stdout，改 budget_update 事件） |
| — | sqlite 多线程 | **已验证无坑**：memory `_db()` 每次现场开连接用完即关，无常驻连接跨线程 |

## 11. M1 明确不做（防范围漂移）

- 多会话 / 多 turn 并发（单活跃 turn，409）
- 会话侧栏、markdown 打磨、代码高亮、状态栏（M2）
- plan 内核流式打字机（plan 档一次性 message_done）
- web 输入透传斜杠命令（/route 等仍属 CLI；web 改路由挂账 M2）
- 图片/文件附件、认证多用户（绑 127.0.0.1）、--resume 历史会话选择
- Tauri 套壳（M3 可选）
- CLI 侧 diff 展示（approval_preview 只供 web 模态，CLI 接入挂账）

## 12. M1 验收标准

1. `python main.py --web` 起服务，浏览器开 `127.0.0.1:8000` 能对话
2. react 档回答流式打字机呈现；plan 档答案一次性出现但步骤清单实时勾选
3. 需确认的工具弹模态，三决定行为正确，diff_preview 正确
4. 流式中途可取消，语义符合 §6
5. 断网/刷新恢复：Last-Event-ID 重放或 state 重建，不丢账
6. 全套离线单测绿（含新增两个 v18 文件 + LAYERS 断言）
7. CLI 形状 pin 全绿（回归安全带）
8. live 验收点 1-2（GLM/MiniMax thinking 分通道）通过

## 13. 挂账（M2/M3，本 spec 不做）

M2：会话侧栏与多会话、web 输入斜杠命令透传（/route /model 等）、markdown
打磨 + 代码高亮、--resume、状态栏观感、CLI diff 展示接入。
M3：Tauri 套壳桌面 exe、开机引导（WorkBuddy BOOTSTRAP 翻正）。

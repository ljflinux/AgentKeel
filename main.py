"""AgentKeel 统一入口（v0.4 建立，v0.7 加记忆与会话延续）。

统一 REPL + Router 自动派发双内核：每条输入先过 Router 判断范式
（react / plan），再派发给对应内核——用户只管提问，不关心执行范式。

v0.7 变化（素材库 5.3 记忆系统 M1-M4 + 多角色记忆协调）：
- 会话延续（M1）：每轮问答落库，--resume <session_id> 重放历史进
  react / planner 的上下文——messages 全量重放机制天然支持跨会话
- 热记忆注入（M3）：偏好类长期记忆随启动进 system prompt（runtime 层）
- 退出归档（M4）：REPL 结束时一次 LLM 调用把对话压成摘要存库——
  与 5.2 的 L3 compaction 共享技术
- 存档 ≠ 回灌（多角色协调不变量）：落库是全量的（含 SubAgent 过程，
  agent 列标记来源），重放只取 lead 侧 QA 骨架

v0.8 变化（素材库 5.2 预算 L3：运行中上下文压缩）：
- 每轮派发前对 history 过 L3 阈值压缩（超预算 → 摘要占位 + 最近几条），
  压缩结果跨轮复用，--resume 的超长历史回放被同一检查点天然覆盖
- 退出归档改调 compaction.summarize_messages——与运行中压缩共享
  同一个摘要器（v0.7 归档注释里埋的"与 L3 共享技术"在此兑现）
- REPL 斜杠命令注册表制：/help 列命令 / /context 上下文报表 / /q 退出
  （原 q/quit/exit 改为斜杠命令）——help 的列表即注册表，加命令 =
  COMMANDS 加一行；报表是投影，探针口径与压缩触发同一视角
- 输入侧 pre-flight：est(system)+est(input) 超预算的大粘贴在路由前
  拒绝（四级预算都动不了 system 与本轮输入，注定 fail-fast 的场景
  在零成本时刻失败，省一次 M1 判别往返）

可观测性（SPEC §17）：每轮打印路由决策（mode + reason）——reason 是
未来路由准确率评测的标注素材。

v0.14 变化（命名档案制：多 LLM 配置 + /model 运行时切换）：
- provider 层一次解析 LLM_PROFILES 多组端点；REPL /model 与 CLI --model
  切换"思考档"（会话级，重启回 LLM_DEFAULT_PROFILE），切换在轮边界生效
- 家务绑定：压缩摘要固定走启动默认档（compaction.set_housekeeping）——
  思考与流水账分离，切档不改变压缩产物的长度与开销
- delegate 跟随当前档：REPL 轮边界 change-detection 调 subagent.rebind
  （main 是唯一同时认识 provider 与 subagent 的层，commands 禁 import
  subagent——跟随点不能放命令处理器里）

历史入口保留：agent-v0.1.py / agent.py 仍可独立运行，用于教学对照。
"""
import argparse
import os
import sys
import time
import uuid

# 必须在所有 print 之前调用
from console import setup_utf8_console
setup_utf8_console()

from agent import run_agent as run_plan_flow     # Plan-and-Execute 三阶段
import commands                                  # v0.13.4：REPL 命令注册表（从本文件拆出）
import compaction                                # v0.8：预算 L3 上下文压缩
import console                                   # v0.11：Spinner 与安静模式
import extensions                                # v0.9：扩展机制
import lineedit                                  # v0.12：行编辑 + 双击 ESC
import mcp                                       # v0.15：MCP 客户端（.mcp.json 多 server 工具接入）
import memory                                    # v0.7：记忆层
import provider                                  # v0.14：命名档案制（/model 运行时换档）
import skills                                    # v0.13：Skills 能力层（发现/装载/安装器）
import subagent                                  # SubAgent 派生（v0.6/v0.9 多层）
import tools                                     # v0.10：/status 的工具视图
from react import fmt_elapsed, run_react         # ReAct 推理-行动循环
from router import route
from runtime import build_system_prompt

# 版本单一事实源：横幅从这里取。改名时发现横幅还印着 v0.7——升版要动
# 两处的老问题（同 prompt 漂移教训：同一件事只写一份）
VERSION = "v0.15"


def compact_history(client, cfg, history: list) -> list:
    """每轮派发前压 history（v0.8 L3 的 main 侧检查点）。

    判断时探针带上 system prompt——react 内核的触发口径是
    est(system + history + 本轮输入)，若这里只看 est(history)，两处
    差出一个 system prompt 的宽度（环境块+花名册+热记忆，千级 token）
    ：历史落在口径差区间时 main 不压、react 每轮压——同一段历史
    每轮重新摘要一遍（独立复审实证的缺陷）。探针法让两处量同一把
    尺子；压完剥掉探针的 system 副本，history 仍是纯问答序列。
    残余的窄口径差（一条本轮输入的宽度）由 react 内的"禁再摘要"
    防护与滑窗兜底。压缩只在内存生效（不落库），存档不受污染。
    """
    if not history:
        return history
    probe = [{"role": "system", "content": build_system_prompt()}] + history
    compacted = compaction.maybe_compact(client, cfg, probe)
    return history if compacted is probe else compacted[1:]


def input_overflow(user_input: str, cfg) -> str | None:
    """输入侧 pre-flight（v0.8 patch）：单条输入注定装不下时提前拒绝。

    "注定"的条件 = est(system) + est(input) > budget——四级预算谁都
    救不了这个场景：L3 压缩只能压历史、L2 滑窗只能裁历史，system 受
    I2 保护、本轮输入是最新一条，两者都动不了；条件成立时 fit_context
    的 kept 必为空，走 L4 fail-fast。与其先走过路由（大粘贴常触发
    M1 判别，白花一次 API 往返）再收 fail-fast，不如在零成本时刻
    拒绝并给出关键数字。

    拒绝线用 system+input 而非总量：总量超但输入本身小时，压缩/滑窗
    能为输入腾出地方，不该拒。估算宁高勿低，边缘粘贴可能被误拒——
    与守卫口径一致（宁可有界误拒，不可放过注定失败的大粘贴）。
    返回提示文案；None = 放行派发。
    """
    budget = provider.context_budget(cfg)
    system_est = provider.estimate_messages_tokens(
        [{"role": "system", "content": build_system_prompt()}])
    input_est = provider.estimate_messages_tokens(
        [{"role": "user", "content": user_input}])
    if system_est + input_est <= budget:
        return None
    return (f"[Agent] 本次输入约 {input_est} tok，加 system prompt"
            f"（约 {system_est} tok）超过输入预算 {budget} tok"
            f"（窗口 {cfg.context_window}）——本轮不派发。"
            f"请缩短或分段粘贴，或在 .env 调大 LLM_CONTEXT_WINDOW。")


def _repl_confirm(description: str) -> bool:
    """终端感知的交互确认门（v0.12，注册到 tools.set_interactive_confirm）。

    确认语义与 tools._default_confirm 一致（y/N，默认拒绝——安全侧失配）；
    唯一差异是读输入前进入 lineedit.suspended()：任务执行期的双击 ESC
    监听线程占着终端（Windows 抢控制台缓冲 / POSIX cbreak 无行缓冲），
    不让路的话用户敲的 y/Enter 会被监听线程吞掉。确认门是执行期唯一的
    交互时刻，这是两套 stdin 读者的会合点。EOF 视为拒绝（安全侧）。"""
    print(f"\n[confirm] Agent 请求执行：{description}")
    with lineedit.suspended():
        try:
            answer = input("           允许吗? (y/N) ").strip().lower()
        except EOFError:
            answer = ""
    return answer in {"y", "yes"}


def run_turn(user_input: str, client, cfg, session_id: str,
             history: list, max_iter: int) -> tuple[str | None, list]:
    """一轮任务的完整派发（v0.12 从 REPL 抽出）——对话模式与 CLI 单发
    模式共用的收口：pre-flight → L3 压缩 → 路由 → 内核 → 打印 → 落库。

    返回 (answer, history)：answer None = 本轮失败/取消/超窗（原因已
    打印，不落库——F15 纪律：失败不伪装成回答）；history 是压缩后的
    最新版——压缩发生在内核派发前，结果必须带回调用方跨轮复用，否则
    同一段历史每轮重新摘要（独立复审实证过的口径缺陷）。
    执行窗口包着 InterruptWatcher：双击 ESC = KeyboardInterrupt =
    取消本轮（与 Ctrl+C 同路径，F11/F18 纪律零改动）。
    """
    round_started = time.monotonic()
    watcher = lineedit.InterruptWatcher()
    watcher.start()
    try:
        # v0.8 patch 输入侧 pre-flight：注定超窗的大粘贴在零成本时刻拒绝
        #（先于路由——大粘贴常触发 M1 判别，不拦就是白花一次 API 往返）
        overflow = input_overflow(user_input, cfg)
        if overflow:
            print(overflow)
            return None, history
        # v0.8 L3：历史超阈值先压缩（结果经返回值跨轮复用——见 docstring）
        history = compact_history(client, cfg, history)
        decision = route(user_input, client, cfg)
        print(f"[router] mode={decision.mode} | {decision.reason}")
        if decision.mode == "plan":
            answer = run_plan_flow(user_input, client, cfg, history=history)
        else:
            answer = run_react(user_input, client, cfg, max_iter,
                               history=history)
    except provider.LLMUnavailableError as e:
        # F1/F15：断连重试耗尽——报错文案不是回答，不落库不进历史
        print(f"\n[Agent] 本轮失败：{e}")
        return None, history
    except provider.ContextWindowExceededError as e:
        # F17：单条消息超窗 fail-fast（I3）在此转成可读提示回提示符
        print(f"\n[Agent] 本轮失败：{e}\n"
              f"可缩短输入，或调大 LLM_CONTEXT_WINDOW 后重试。")
        return None, history
    except KeyboardInterrupt:
        # Ctrl+C / 双击 ESC = 取消本轮，不是退出；半截对话不落库
        print("\n[Agent] 本轮任务已取消（Ctrl+C / 双击 ESC）。")
        return None, history
    finally:
        watcher.stop()

    print(f"\nAgent: {answer}\n")
    # v0.10：本轮总耗时（含路由判别、历史压缩与全部工具往返）；
    # v0.14：尾部标注本轮用的档案——混用多档时每轮开销可归因
    print(f"[done] 本轮总耗时 {fmt_elapsed(time.monotonic() - round_started)}"
          f"（{provider.current_profile()}）")

    # M1 落库：问答骨架逐条进 messages 表（agent='lead'）。取消的轮次
    # 走不到这里——存档里只有完整问答
    try:
        memory.log_message(session_id, "lead", "user", user_input)
        memory.log_message(session_id, "lead", "assistant", answer)
    except Exception as e:
        print(f"[警告] 会话落库失败：{e}")
    return answer, history


def resolve_resume(key: str) -> tuple[str | None, str]:
    """--resume 的会话标识解析（v0.13.2 抽出供单测，_parse_skill_install_arg
    同款纯函数纪律）：接受 8 位短 id 或别名。

    返回 (session_id, note)：None = 没找到（note 说明原因与 /sessions
    出口——静默回退新会话会制造"恢复成功"的假象，显式告知才是诚实
    失败）；经别名命中时 note 是映射提示（打印出来，用户知道自己刚
    才敲的词落到了哪个 id 上）；直接命中 id 时 note 为空。
    """
    resolved = memory.resolve_session(key)
    if resolved is None:
        return None, (f"未找到会话 '{key}'（id 或别名都不匹配；"
                      f"若记忆库损坏也会显示此提示）。"
                      f"REPL 里 /sessions 可查历史会话。")
    if resolved == key:
        return resolved, ""
    return resolved, f"别名 '{key}' → 会话 {resolved}。"


def build_parser() -> argparse.ArgumentParser:
    """命令行参数（v0.12 抽出供单测）：无 question 进对话 REPL；
    带 question 单发一轮即退（Linux CLI 惯例）。"""
    parser = argparse.ArgumentParser(
        description="AgentKeel 统一入口（无参数进对话模式）")
    parser.add_argument("--resume", metavar="SESSION_ID", default=None,
                        help="恢复指定会话（8 位 id 或 /rename 起的别名；"
                             "重放历史问答后继续对话）")
    parser.add_argument("--model", metavar="PROFILE", default=None,
                        help="启动即用指定 LLM 档案（.env LLM_PROFILES 定义的"
                             "档名；单发与对话模式通用，REPL 内 /model 可再切；"
                             "非法档名打印可用列表后退出）")
    parser.add_argument("question", nargs="?", default=None,
                        help="一次性任务：直接执行并退出（stdin 管道同理："
                             "echo 问题 | python main.py）")
    parser.add_argument("--archive", action="store_true",
                        help="单发结束前生成会话摘要归档（默认省略——"
                             "骨架总是落库，摘要可 --resume 后 /archive 补）")
    parser.add_argument("--install-skill", metavar="SOURCE", default=None,
                        help="安装技能后退出（管理动作，不启动 Agent）。"
                             "SOURCE 支持本地目录 / 本地 .zip / git URL；"
                             "同名已装时加 --force 覆盖")
    parser.add_argument("--force", action="store_true",
                        help="配合 --install-skill：覆盖同名已装技能")
    return parser


def _print_startup(cfg, session_id: str, max_iter: int) -> None:
    """启动横幅 + 开关状态面板（v0.13.3 建立，v0.14 增第八项"模型"）。

    面板八项全部是**变量开关**（运行中可能被改：/model 换档、/approve
    换审批、/quiet 切输出、/skill install 加技能…），所以每次启动现场
    从各自事实源读值——面板是投影不是缓存，与 /sessions、/status 同一
    哲学。内核的危险命令守卫是常量，刻意不进面板：常量放进状态面板
    只会制造"它也可调"的错觉（可检查性被稀释）。

    沙箱=未设! 与警告行并存：面板给你一眼可查的坏状态，警告行解释
    后果与补救——前者是仪表盘，后者是说明书，职责不同不互替。

    抽成函数的动机：横幅+面板是启动展示的完整单元，单测可以直接
    调它断言八项渲染，不必伪造整个 main() 流程。模型项读
    provider.current_profile()——init_profiles 之前是占位 "default"，
    未初始化也能安全渲染。
    """
    alias = memory.session_alias(session_id)
    session_tag = f"{session_id}({alias})" if alias else session_id
    print(f"[AgentKeel {VERSION} — Router] provider={cfg.provider} | model={cfg.model} "
          f"| context_window={cfg.context_window} | timeout={cfg.timeout or 600}s "
          f"| session={session_tag} "
          f"| memdb={memory.db_path()}")

    ws = tools.WORKSPACE_ROOT
    approve, source = tools.approve_state()
    print(f"[switches] 沙箱={ws or '未设!'}"
          f" | 模型={provider.current_profile()}({cfg.model})"
          f" | 审批={approve}({source})"
          f" | 输出={'详细' if console.is_verbose() else '安静'}"
          f" | 迭代={max_iter}轮"
          f" | 压缩={compaction.threshold():g}"
          f" | 技能={len(skills.list_skills())}"
          f" | 扩展={len(extensions.loaded_names())}")
    if not ws:
        # 沙箱缺失警告：write_file 将可写任意路径（tools.py 的
        # _ensure_in_workspace 在 WORKSPACE_ROOT 为空时直接放行）
        print("[警告] 未设置 AGENT_WORKSPACE：文件工具没有沙箱边界，"
              "建议在 .env 中配置（示例见 .env.example）。")
    print("[Agent] 输入任务开始；/help 查看命令，/q 退出。范式由 Router 自动选择。\n")


def main():
    parser = build_parser()
    args = parser.parse_args()

    # v0.13：--install-skill 管理动作短路——搬运工 + 扫描器，不建
    # client 不进会话（装完即退，像 pip install 一样是一次性命令）
    if args.install_skill:
        report, ok = skills.install_skill(args.install_skill, force=args.force)
        print(report)
        sys.exit(0 if ok else 1)

    # v0.14：档案表替代单配置——无 LLM_PROFILES = 单档案 default，
    # 走既有 LLM_* 键（v0.13 的 .env 一行不用改，向后兼容是不变量）
    provider.init_profiles()
    client, cfg = provider.active()
    # v0.14 家务绑定：压缩摘要/归档固定用启动默认档（不跟 --model /
    # /model 切换——"思考档"与"流水账档"分离）。必须在任何切档之前
    # 绑定，此刻 active() 就是启动默认档
    compaction.set_housekeeping(client, cfg)
    try:
        # v0.13.1：默认 10→20——live 冒烟教训：学习型任务导航+读文档吃掉
        # 5 轮后，真正干活的链在 cap 前被腰斩；配合 react 的剩 3 轮收尾
        # 提示（预算管理），硬上限只兜底不再常规致命
        max_iter = int(os.getenv("MAX_ITERATIONS", "20"))
    except ValueError:
        print(f"[警告] MAX_ITERATIONS='{os.getenv('MAX_ITERATIONS')}' "
              f"不是数字，用默认 20。")
        max_iter = 20

    # v0.7：记忆库初始化（幂等建表）。失败只警告不阻断——记忆是增值
    # 功能，remember/recall 各自的 try/except 会把后续失败转为工具文案
    try:
        memory.init_db()
    except Exception as e:
        print(f"[警告] 记忆库初始化失败（{e}），本会话记忆功能不可用。")

    # 会话标识：新建用短 uuid；--resume 接受 id 或别名（v0.13.2）——
    # 8 位随机 id 不可记，别名（/rename）是给人和 --resume 用的可读
    # 句柄。解析不到显式告知再回退新会话（静默接受会制造"恢复成功"
    # 的假象）；resolve_session 内部自兜异常（DB 损坏返回 None）——
    # 与 init_db 的"警告不阻断"同一纪律，校验路径不得绕过它重新炸崩
    # 启动（F13/F16）
    if args.resume:
        session_id, note = resolve_resume(args.resume)
        if session_id is None:
            print(f"[Agent] {note}将开启新会话。")
            session_id = uuid.uuid4().hex[:8]
        elif note:
            print(f"[Agent] {note}")
    else:
        session_id = uuid.uuid4().hex[:8]

    # v0.14：--model 指定启动档（单发/REPL 通用）。非法档名打印可用
    # 列表后退出而非静默回退——静默会制造"用对了模型"的假象
    # （resolve_resume 同款诚实失败）。放在 subagent.set_context 之前：
    # SubAgent 共享运行时拿到的就是切档后的 client/cfg
    if args.model:
        ok, note = provider.switch_profile(args.model)
        print(f"[model] {note}")
        if not ok:
            return
        client, cfg = provider.active()

    # v0.6：SubAgent 共享运行时注入 + delegate 工具注册（幂等）。
    # v0.7：session_id 一并注入——delegate 据此把 SubAgent 过程落库存档
    subagent.set_context(client, cfg, max_iter, session_id=session_id)
    subagent.register()

    # v0.9：扩展发现与加载。COMMANDS 传入供 register_command 挂载
    # （REPL 命令注册表是扩展的合法落点）；I16 保证坏扩展只跳过不拦启动
    extensions.load_all(commands=commands.COMMANDS)

    # v0.15：MCP server 接入——扩展装载后、启动横幅前；失败 server 不拦
    # 启动（/mcp 可见原因）；无 .mcp.json = 零开销（一行都不打）
    mcp_tools = mcp.load_tools()
    if mcp_tools:
        n_servers = sum(1 for s in mcp.manager.sessions.values() if not s.error)
        print(f"[mcp] 已接入 {n_servers} 个 server，{len(mcp_tools)} 个工具"
              f"并入工具表（/mcp 查看详情）")

    _print_startup(cfg, session_id, max_iter)

    # M1 会话延续：--resume 时把历史 QA 重放进内核上下文。react 逐条
    # 重放；plan 作为 Planner 的参考上下文（见 agent.run_agent）
    history = memory.load_messages(session_id) if args.resume else []
    if history:
        print(f"[Agent] 已恢复会话 {session_id}（{len(history)} 条历史消息）。\n")

    # v0.12：确认门注册终端感知实现——执行期按键监听与 input() 抢终端，
    # 确认门前要让监听让路（语义不变：y/N 默认拒绝，I9 不受影响）
    tools.set_interactive_confirm(_repl_confirm)

    # ── CLI 单发模式（v0.12）：带 question 参数 / stdin 管道 → 跑一轮
    # 即退，不进 REPL。"像 Linux 命令一样用"——
    #   python main.py "列出当前目录"
    #   echo "查天气" | python main.py
    #   python main.py --resume abc "接着刚才继续"
    # 归档默认省略（与 /q 快退一致：一次性调用不为摘要等 20-60s），
    # --archive 显式要；骨架总是落库，session id 在横幅里可 --resume
    if args.question is None and not sys.stdin.isatty():
        # 管道输入：整个 stdin 作为一个任务（Linux CLI 惯例）
        args.question = sys.stdin.read().strip()
        if not args.question:
            print("[Agent] 管道输入为空，未执行任何任务。")
            mcp.shutdown()                   # v0.15：MCP 子进程随会话退场
            return
    if args.question is not None:
        commands._current_session = session_id
        try:
            # v0.9：session_start 钩子（与 REPL 同语义：启动完成后 emit）
            extensions.emit("session_start")
            answer, _ = run_turn(args.question, client, cfg, session_id,
                                 history, max_iter)
            if answer is not None and args.archive:
                commands.archive_session(client, cfg, session_id)
        finally:
            mcp.shutdown()                   # v0.15：MCP 子进程随会话退场
            # 出口钩子的取消信号只取消动作（F20 同款纪律）
            try:
                extensions.emit("session_end")
            except KeyboardInterrupt:
                pass
        return

    # ── 对话模式（REPL）──
    # v0.12 行编辑：上下键历史（含 --resume 恢复的历史输入）、左右键
    # 编辑；非 TTY 等环境自动降级 input()（lineedit 内部判定）
    editor = lineedit.LineEditor(
        history=[m.get("content", "") for m in history
                 if m.get("role") == "user"])
    commands._current_session = session_id
    last_profile = provider.current_profile()   # v0.14：换档跟随的基准

    # v0.9：session_start 钩子——启动注入全部完成后、REPL 开始前。
    # 扩展在此做一次性准备（建目录/读配置/打招呼），notify 语义
    extensions.emit("session_start")

    while True:
        try:
            user_input = editor.read("你: ").strip()
        except EOFError:
            # 管道喂入结束（printf ... | python main.py）不再裸 traceback
            print("\n[Agent] 输入结束，退出。")
            break
        except KeyboardInterrupt:
            print("\n[Agent] 收到 Ctrl+C，退出。")
            break
        if not user_input:
            continue
        editor.push(user_input)          # 提交行进历史（↑ 键可回取）

        # v0.14：每轮现取当前档——/model 的切换在轮边界生效，正在跑的
        # 轮次不受影响；命令处理器（/context 等）也看到切档后的档。
        # delegate 跟随换档同点完成：main 是唯一同时认识 provider 与
        # subagent 的层（commands 禁 import subagent），跟随点不能放
        # 命令处理器里——Lead 换了脑子，它派出去的专家用同一颗
        client, cfg = provider.active()
        if provider.current_profile() != last_profile:
            subagent.rebind(client, cfg)
            last_profile = provider.current_profile()

        # ── REPL 斜杠命令：查注册表派发——元操作，不进历史、不派发
        # 内核（报表是投影：按需从 messages 现算，零额外状态）；
        # v0.10 起支持带参命令，解析收口在 commands.parse_slash ──
        key, arg = commands.parse_slash(user_input)
        if key in commands.COMMANDS:
            if commands.COMMANDS[key][1](client, cfg, history, arg) == "quit":
                break                        # EOF / Ctrl+C 外的显式出口
            continue
        if key.startswith("/"):
            print(f"[Agent] 未知命令 {key}，/help 查看可用命令。")
            continue

        # 一轮任务的派发收口在 run_turn（对话/单发共用；watcher 与
        # 异常兜底都在里面）。answer None = 失败/取消——不追加历史
        answer, history = run_turn(user_input, client, cfg, session_id,
                                   history, max_iter)
        if answer is not None:
            # 本轮问答并入 history——同会话内后续轮次立刻可见（不必等重启）
            history = history + [
                {"role": "user", "content": user_input},
                {"role": "assistant", "content": answer},
            ]

    # M4（v0.12 改）：退出不再自动归档——/q 的本义是"退出就退出"。
    # QA 骨架在每轮成功后已实时落库，摘要（recall 跨会话召回的原料）
    # 改由 /archive 按需生成：为可能永远不被检索的会话在退出时预付
    # 一次 20-60s 的 LLM 调用不划算（预计算 → 惰性计算）。
    # 三个出口（EOF / /q / Ctrl+C）汇合于此；空会话不打扰。
    # 提示里的恢复句柄优先用别名（v0.13.2）——给人记的提示就该用人
    # 记得住的词，id 在横幅和 /sessions 里都能查到
    if memory.load_messages(session_id):
        resume_key = memory.session_alias(session_id) or session_id
        print(f"[Agent] 会话 {session_id} 骨架已存档；摘要未生成"
              f"（--resume {resume_key} 后 /archive 可补）。")
    # v0.15：MCP 子进程随会话退场（terminate→kill 兜底，幂等）
    mcp.shutdown()
    # v0.9：session_end 钩子——扩展看到的是最终完整状态。
    # Ctrl+C 纪律与 F20 同款：出口动作的取消信号只取消动作，不裸崩
    try:
        extensions.emit("session_end")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

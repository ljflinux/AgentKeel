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

历史入口保留：agent-v0.1.py / agent.py 仍可独立运行，用于教学对照。
"""
import argparse
import os
import time
import uuid

# 必须在所有 print 之前调用
from console import setup_utf8_console
setup_utf8_console()

from agent import run_agent as run_plan_flow     # Plan-and-Execute 三阶段
import compaction                                # v0.8：预算 L3 上下文压缩
import console                                   # v0.11：Spinner 与安静模式
import extensions                                # v0.9：扩展机制
import memory                                    # v0.7：记忆层
import subagent                                  # SubAgent 派生（v0.6/v0.9 多层）
import tools                                     # v0.10：/status 的工具视图
from provider import (ContextWindowExceededError, LLMUnavailableError,
                      context_budget, context_report, create_client,
                      estimate_messages_tokens, load_provider_config)
from react import fmt_elapsed, run_react         # ReAct 推理-行动循环
from router import route
from runtime import build_system_prompt
from soul import list_souls, load_soul, max_subagent_depth   # v0.10：角色视图

# 版本单一事实源：横幅从这里取。改名时发现横幅还印着 v0.7——升版要动
# 两处的老问题（同 prompt 漂移教训：同一件事只写一份）
VERSION = "v0.11"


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


def context_probe(history: list) -> list:
    """/context 报表的探针（v0.8 观测性）：system + history。

    与 compact_history 的触发口径同一视角——不带 system 的报表数字
    会比触发线"凭空"低一个 system prompt 的宽度（环境块+花名册+热
    记忆，千级 token），报表看着很宽裕、下一轮却触发压缩。Important-1
    口径差教训在报表上的翻版：投影也要和触发点看同一个世界。
    """
    return [{"role": "system", "content": build_system_prompt()}] + history


def _print_help(commands) -> None:
    """/help 处理器：遍历注册表打印全部命令——帮助文本即注册表，
    新增命令自动出现在列表里，不需要记得改第二处（prompt 漂移
    教训的 REPL 版：同一件事只写一份）。"""
    print("[Agent] 可用命令（元操作：不进历史、不派发内核）：")
    for name, (desc, _) in commands.items():
        print(f"  {name:<12}{desc}")


def _print_status() -> None:
    """/status 处理器（v0.10）：内核装载状态的纯投影——扩展、工具、角色
    三个视图全部从事实源现算（_hooks / 三张表 / souls 目录），不维护
    第二份状态（与 /context 报表同一哲学：报表是投影，不是缓存）。"""
    loaded = extensions.loaded_names()
    print(f"[status] extensions（{len(loaded)}）：{', '.join(loaded) or '（无）'}")
    hooks = extensions.hook_owners()
    for ev in sorted(hooks):
        print(f"  hooks.{ev}: {', '.join(hooks[ev])}")
    print(f"[status] tools（{len(tools.TOOL_FUNCTIONS)} 个）—— 名字 ← 来源 · 权限：")
    for name in tools.TOOL_FUNCTIONS:
        print(f"  {name:<14}← {tools._TOOL_ORIGIN.get(name, '?'):<8}"
              f"{tools.TOOL_PERMISSION.get(name, 'execute')}")
    depth = max_subagent_depth()
    print(f"[status] souls（MAX_SUBAGENT_DEPTH={depth}，深度 <{depth} 可再派生）：")
    for n in list_souls():
        print(f"  {n:<10}{load_soul(n).description}")


def parse_slash(user_input: str) -> tuple[str, str]:
    """/命令行解析（v0.10）：首词（小写化）为命令名，剩余为参数——
    /approve all 这类带参元命令的入口。别名归一（/quit、/exit → /q）
    也在这里，派发循环只认归一后的键。"""
    parts = user_input.split(None, 1)
    key = parts[0].lower() if parts else ""
    if key in {"/quit", "/exit"}:
        key = "/q"                       # 退出命令的别名
    return key, (parts[1].strip() if len(parts) > 1 else "")


def _print_approve(client, cfg, history, arg: str = "") -> None:
    """/approve 处理器（v0.10）：无参显示当前档位；带 off/write/all 设置
    会话级免确认档位。all 档的醒目警告 + 仅本会话有效是 I9"显式豁免"
    要件的承载点（.env 白名单永远豁免不了 execute——静默豁免不存在）。"""
    arg = arg.strip().lower()
    if not arg:
        print(f"[approve] 当前档位：{tools.get_auto_approve()}")
        print("         档位说明：off=全部确认 | write=写文件免确认 | "
              "all=含 bash 在内全免（仅本会话）")
        return
    if arg not in tools._APPROVE_LEVELS:
        print(f"[approve] 未知档位 '{arg}'，可用：off | write | all")
        return
    tools.set_auto_approve(arg)
    print(f"[approve] 已切换到档位：{arg}（仅本会话有效，重启回到 .env 默认）")
    if arg == "all":
        print("[approve] ⚠ bash 等执行级工具将不再弹出确认——请确认你清楚"
              "当前环境里正在发生什么。危险命令清单（如 rm -rf /）仍在"
              "确认之前拦截，但那是最后一道闸。")


def _print_quiet(client, cfg, history, arg: str = "") -> None:
    """/quiet 处理器（v0.11）：无参显示当前模式；on/off 切换安静模式。

    安静模式折叠的是"屏幕投影"——工具结果正文、iter 行、LLM 调用行；
    [done] 耗时、确认门、错误与重试行永不折叠（对账与 HITL 不安静）。
    与 /approve 同款：会话级，重启回到 .env 的 AGENT_QUIET 默认。"""
    arg = arg.strip().lower()
    if arg in {"on", "1", "true"}:
        console.set_verbose(False)
    elif arg in {"off", "0", "false"}:
        console.set_verbose(True)
    elif arg:
        print("[quiet] 未知参数，可用：on | off")
        return
    if console.is_verbose():
        print("[quiet] 当前：详细模式（/quiet on 进入安静模式——"
              "执行中只见 spinner 动画与每工具一行的摘要）")
    else:
        print("[quiet] 当前：安静模式（/quiet off 切回详细；仅本会话有效，"
              ".env 用 AGENT_QUIET=1 改默认）")


# REPL 斜杠命令注册表：名字 → (一句话说明, 处理器)。
# 处理器签名统一 (client, cfg, history, arg="")——arg 是命令名之后的
# 剩余文本（v0.10 起支持带参命令）；返回 "quit" 表示退出 REPL。
# /help 遍历本表生成帮助文本——加命令只需在这里加一行。
COMMANDS = {
    "/help": ("显示所有可用命令",
              lambda c, g, h, a="": _print_help(COMMANDS)),
    "/context": ("查看当前上下文分类用量报表",
                 lambda c, g, h, a="": print(context_report(context_probe(h), g))),
    "/status": ("查看扩展/工具/角色的装载状态",
                lambda c, g, h, a="": _print_status()),
    "/approve": ("查看/设置免确认档位：/approve off|write|all",
                 _print_approve),
    "/quiet": ("切换安静模式：/quiet on|off（安静=spinner+每工具一行摘要）",
               _print_quiet),
    "/q": ("退出（/quit、/exit 同义）",
           lambda c, g, h, a="": "quit"),
}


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
    budget = context_budget(cfg)
    system_est = estimate_messages_tokens(
        [{"role": "system", "content": build_system_prompt()}])
    input_est = estimate_messages_tokens(
        [{"role": "user", "content": user_input}])
    if system_est + input_est <= budget:
        return None
    return (f"[Agent] 本次输入约 {input_est} tok，加 system prompt"
            f"（约 {system_est} tok）超过输入预算 {budget} tok"
            f"（窗口 {cfg.context_window}）——本轮不派发。"
            f"请缩短或分段粘贴，或在 .env 调大 LLM_CONTEXT_WINDOW。")


def archive_session(client, cfg, session_id: str) -> None:
    """把本会话的问答压缩成摘要存库（M4 会话归档）。

    v0.8 起摘要器收敛到 compaction.summarize_messages——归档与运行中
    压缩共用同一份提示词、同一个输入上限（保尾弃头），提示词漂移的
    老教训不再有第三个温床。归档是增值功能：任何失败（LLM 断连、
    DB 写坏）只打印警告，绝不影响退出流程。
    """
    try:
        # 归档对象 = 重放对象（lead 侧 QA 骨架）：按 load_messages 的结果
        # 判断空不空，而不是按消息总数——极端场景下会话可能只有 SubAgent
        # 过程（lead 轮次中途崩掉没落库），按总数判断会拿空原文调摘要 LLM
        history = memory.load_messages(session_id)
        if not history:
            return   # 空会话（启动就退出 / 无 lead 侧内容）不值得一次 LLM 调用
        n = len(history)
        summary = compaction.summarize_messages(client, cfg, history)
        if summary:
            memory.save_summary(session_id, summary)
            print(f"[Agent] 会话 {session_id} 已归档（{n} 条问答 → 摘要存库）。")
    except Exception as e:
        print(f"[Agent] 会话归档失败（不影响退出）：{e}")


def exit_archive(client, cfg, session_id: str) -> None:
    """进程出口的归档兜底（M4 最后一层，v0.8 patch）。

    archive_session 的 except Exception 接不住 Ctrl+C——
    KeyboardInterrupt 属于 BaseException。软断网时归档重试可挂到
    分钟级（3 次重试 × SDK 600s 读超时），此刻 Ctrl+C 会穿透
    archive_session 裸 traceback 崩出：数据无损（QA 骨架早已实时
    落库），缺的只是体面。出口处收掉取消信号，安静退出——与 F11
    /F18"Ctrl+C 只取消当前动作"同一纪律，出口动作不该例外。
    """
    try:
        archive_session(client, cfg, session_id)
    except KeyboardInterrupt:
        print("\n[Agent] 归档已取消（Ctrl+C），退出。")


def main():
    parser = argparse.ArgumentParser(description="AgentKeel 统一入口")
    parser.add_argument("--resume", metavar="SESSION_ID", default=None,
                        help="恢复指定会话（重放历史问答后继续对话）")
    args = parser.parse_args()

    cfg = load_provider_config()
    client = create_client(cfg)
    try:
        max_iter = int(os.getenv("MAX_ITERATIONS", "10"))
    except ValueError:
        print(f"[警告] MAX_ITERATIONS='{os.getenv('MAX_ITERATIONS')}' "
              f"不是数字，用默认 10。")
        max_iter = 10

    # v0.7：记忆库初始化（幂等建表）。失败只警告不阻断——记忆是增值
    # 功能，remember/recall 各自的 try/except 会把后续失败转为工具文案
    try:
        memory.init_db()
    except Exception as e:
        print(f"[警告] 记忆库初始化失败（{e}），本会话记忆功能不可用。")

    # 会话标识：新建用短 uuid；--resume 校验存在性，不存在的 id 回退新会话
    #（静默接受会制造"恢复成功"的假象——显式告知才是诚实失败）。
    # session_exists 内部自兜异常（DB 损坏返回 False）——与 init_db 的
    # "警告不阻断"同一纪律，校验路径不得绕过它重新炸崩启动（F13）
    if args.resume:
        if memory.session_exists(args.resume):
            session_id = args.resume
        else:
            print(f"[Agent] 未找到会话 {args.resume}（若记忆库损坏也会显示此提示），"
                  f"将开启新会话。")
            session_id = uuid.uuid4().hex[:8]
    else:
        session_id = uuid.uuid4().hex[:8]

    # v0.6：SubAgent 共享运行时注入 + delegate 工具注册（幂等）。
    # v0.7：session_id 一并注入——delegate 据此把 SubAgent 过程落库存档
    subagent.set_context(client, cfg, max_iter, session_id=session_id)
    subagent.register()

    # v0.9：扩展发现与加载。COMMANDS 传入供 register_command 挂载
    # （REPL 命令注册表是扩展的合法落点）；I16 保证坏扩展只跳过不拦启动
    extensions.load_all(commands=COMMANDS)

    print(f"[AgentKeel {VERSION} — Router] provider={cfg.provider} | model={cfg.model} "
          f"| context_window={cfg.context_window} | timeout={cfg.timeout or 600}s "
          f"| session={session_id} "
          f"| memdb={memory.db_path()}")
    if not os.getenv("AGENT_WORKSPACE"):
        # 沙箱缺失警告：write_file 将可写任意路径（tools.py 的
        # _ensure_in_workspace 在 WORKSPACE_ROOT 为空时直接放行）
        print("[警告] 未设置 AGENT_WORKSPACE：文件工具没有沙箱边界，"
              "建议在 .env 中配置（示例见 .env.example）。")
    print("[Agent] 输入任务开始；/help 查看命令，/q 退出。范式由 Router 自动选择。\n")

    # M1 会话延续：--resume 时把历史 QA 重放进内核上下文。react 逐条
    # 重放；plan 作为 Planner 的参考上下文（见 agent.run_agent）
    history = memory.load_messages(session_id) if args.resume else []
    if history:
        print(f"[Agent] 已恢复会话 {session_id}（{len(history)} 条历史消息）。\n")

    # v0.9：session_start 钩子——启动注入全部完成后、REPL 开始前。
    # 扩展在此做一次性准备（建目录/读配置/打招呼），notify 语义
    extensions.emit("session_start")

    while True:
        try:
            user_input = input("你: ").strip()
        except EOFError:
            # 管道喂入结束（printf ... | python main.py）不再裸 traceback
            print("\n[Agent] 输入结束，退出。")
            break
        except KeyboardInterrupt:
            print("\n[Agent] 收到 Ctrl+C，退出。")
            break
        if not user_input:
            continue

        # ── REPL 斜杠命令：查注册表派发——元操作，不进历史、不派发
        # 内核（报表是投影：按需从 messages 现算，零额外状态）；
        # v0.10 起支持带参命令，解析收口在 parse_slash ──
        key, arg = parse_slash(user_input)
        if key in COMMANDS:
            if COMMANDS[key][1](client, cfg, history, arg) == "quit":
                break                        # EOF / Ctrl+C 外的显式出口
            continue
        if key.startswith("/"):
            print(f"[Agent] 未知命令 {key}，/help 查看可用命令。")
            continue

        # ── 路由 + 派发：整个"本轮任务"在一个 try 里 ──
        # F1 修复：LLM 断连/超时多次重试仍失败时，provider 层抛
        # LLMUnavailableError——在这里兜住，打印报错并回到提示符，
        # REPL 继续活着（此前异常会直接崩穿整个程序）
        # F18 修复：路由也在这个 try 里——M1 升级含一次真实 LLM 调用，
        # 同样属于"本轮任务"，此刻的 Ctrl+C 也要只取消本轮不崩 REPL
        # round_started（v0.10）：本轮总计时起点——与 react 内层的分轮
        # 耗时互补：内层答"循环烧了多久"，这里答"这轮从回车到回答等了多久"
        round_started = time.monotonic()
        try:
            # v0.8 patch 输入侧 pre-flight：注定超窗的大粘贴在零成本
            # 时刻拒绝（先于路由——大粘贴常触发 M1 判别，不拦就是白花
            # 一次 API 往返再收 fail-fast）
            overflow = input_overflow(user_input, cfg)
            if overflow:
                print(overflow)
                continue
            # v0.8 L3：历史超阈值先压缩（摘要占位 + 最近几条）。放在
            # main 层而非只在内核里压，压缩结果才能跨轮复用——否则
            # 内核每轮从 history 重建 messages，同一段历史每轮重新
            # 摘要一遍。--resume 的超长历史回放被这同一检查点覆盖
            history = compact_history(client, cfg, history)
            decision = route(user_input, client, cfg)
            print(f"[router] mode={decision.mode} | {decision.reason}")
            if decision.mode == "plan":
                answer = run_plan_flow(user_input, client, cfg, history=history)
            else:
                answer = run_react(user_input, client, cfg, max_iter,
                                   history=history)
        except LLMUnavailableError as e:
            # F15：LLM 报错文案不是 Agent 的回答——此前 answer=str(e) 会把
            # 失败伪装成一条 assistant 回答落库，--resume 时被当上下文重放、
            # 归档时被摘要污染。打印后回提示符，本轮不进历史不落库
            print(f"\n[Agent] 本轮失败：{e}")
            continue
        except ContextWindowExceededError as e:
            # F17：单条消息超窗时 fit_context 按设计 fail-fast（I3，不允许
            # 静默截断）——但入口必须兜住转成可读提示，否则粘贴一篇长文
            # 就让 REPL 裸崩（traceback 且归档不执行）
            print(f"\n[Agent] 本轮失败：{e}\n"
                  f"可缩短输入，或调大 LLM_CONTEXT_WINDOW 后重试。")
            continue
        except KeyboardInterrupt:
            # 任务执行中的 Ctrl+C = 取消本轮，不是退出整个 REPL；
            # 半截对话不落库（落库点在下面的成功路径上）
            print("\n[Agent] 本轮任务已取消（Ctrl+C）。")
            continue

        print(f"\nAgent: {answer}\n")
        # v0.10：本轮总耗时（含路由判别、历史压缩与全部工具往返）
        print(f"[done] 本轮总耗时 {fmt_elapsed(time.monotonic() - round_started)}")

        # M1 落库：问答骨架逐条进 messages 表（agent='lead'）。
        # Ctrl+C 取消的轮次走不到这里——存档里只有完整问答
        try:
            memory.log_message(session_id, "lead", "user", user_input)
            memory.log_message(session_id, "lead", "assistant", answer)
        except Exception as e:
            print(f"[警告] 会话落库失败：{e}")

        # 本轮问答并入 history——同会话内后续轮次立刻可见（不必等重启）
        history = history + [
            {"role": "user", "content": user_input},
            {"role": "assistant", "content": answer},
        ]

    # M4：退出前归档（EOF / /q / Ctrl+C 三个出口汇合于此）
    exit_archive(client, cfg, session_id)
    # v0.9：session_end 钩子——归档之后（扩展看到的是最终完整状态）。
    # Ctrl+C 纪律与 F20 同款：出口动作的取消信号只取消动作，不裸崩
    try:
        extensions.emit("session_end")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

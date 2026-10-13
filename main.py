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
import sys
import time
import uuid

# 必须在所有 print 之前调用
from console import setup_utf8_console
setup_utf8_console()

from agent import run_agent as run_plan_flow     # Plan-and-Execute 三阶段
import compaction                                # v0.8：预算 L3 上下文压缩
import console                                   # v0.11：Spinner 与安静模式
import extensions                                # v0.9：扩展机制
import lineedit                                  # v0.12：行编辑 + 双击 ESC
import memory                                    # v0.7：记忆层
import runtime                                   # v0.13：技能快照刷新（install 后立刻可用）
import skills                                    # v0.13：Skills 能力层（发现/装载/安装器）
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
VERSION = "v0.13.3"

# 当前 REPL 会话 id（v0.12）：/archive 处理器要拿它读骨架——命令处理器
# 统一签名 (client, cfg, history, arg) 不含会话状态，模块级变量是
# tools._approve_override 同款传递方式（REPL 单会话进程，"当前会话"
# 只有一个事实源，不值得一根参数线穿到每个处理器）
_current_session: str | None = None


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


def _run_archive(client, cfg, history, arg: str = "") -> None:
    """/archive 处理器（v0.12）：显式把当前会话摘要归档。

    v0.12 起 /q 退出不再自动归档（惰性计算：摘要的收益只在将来真的
    recall 命中时兑现，为可能永远不被检索的会话在退出时预付 20-60s
    的 LLM 调用不划算）——摘要改由本命令按需生成。任何时刻可做：
    对话中、退出前、乃至 --resume 旧会话后补。归档是增值功能：失败
    只警告，不影响会话（骨架已实时落库）。"""
    if not _current_session:
        print("[archive] 没有活动会话。")
        return
    try:
        archive_session(client, cfg, _current_session)
    except KeyboardInterrupt:
        print("\n[archive] 归档已取消（Ctrl+C / 双击 ESC），骨架不受影响。")


def _parse_skill_install_arg(arg: str) -> tuple[str, bool, str]:
    """解析 /skill install 的参数（审计轮抽出的纯函数，可单测）。

    返回 (source, force, error)。error 非空表示用法错误（source/force 无效）。
    --force 按**整词 token** 识别——此前用 str.replace("--force", "") 做剔除，
    路径里恰好含该子串（如 D:\\tmp\\--forced\\）会被静默篡改。"""
    parts = arg.split(None, 1)
    if len(parts) < 2 or parts[0].lower() != "install":
        return "", False, "用法：/skill install <本地目录|zip|git URL> [--force]"
    tokens = parts[1].split()
    force = "--force" in tokens
    source = " ".join(t for t in tokens if t != "--force")
    if not source:
        return "", force, "安装源为空——请在 install 后给出目录、zip 或 git URL。"
    return source, force, ""


def _run_skill(client, cfg, history, arg: str = "") -> None:
    """/skill 处理器（v0.13）：安装技能（REPL 内等价于 --install-skill）。
    用法：/skill install <本地目录|zip|git URL> [--force]。装完刷新
    技能元数据快照——下一轮对话立刻可用（"装进 AgentKeel 立刻能用"）；
    快照刷新只影响技能段，环境/热记忆前缀不动（I20 不回归）。"""
    source, force, error = _parse_skill_install_arg(arg)
    if error:
        print(f"[skill] {error}")
        return
    report, ok = skills.install_skill(source, force=force)
    print(report)
    if ok:
        runtime.refresh_skills_snapshot()
        print("[skill] 已刷新技能目录——下一轮对话即可使用。")


def _print_skills(client, cfg, history, arg: str = "") -> None:
    """/skills 处理器（v0.13）：已装技能清单 + 本会话装载次数。
    报表是投影不是缓存——清单每次现扫 skills/ 目录（I21：列表永远
    反映磁盘事实），装载次数来自 load_skill 的调用计数（"装载知识
    值得留痕"的最小可观测形态，Claude Code /skill-doctor 的极简版）。"""
    items = skills.list_skills()
    if not items:
        print("[skills] 未安装任何技能（skills/ 目录为空）。"
              "用 /skill install <目录|zip|git URL> 安装。")
        return
    print(f"[skills] 已安装 {len(items)} 个：")
    for s in items:
        hits = skills.load_count(s.name)
        tail = f"  [本会话已装载 {hits} 次]" if hits else ""
        print(f"  {s.name:<20}{s.description[:60]}{'…' if len(s.description) > 60 else ''}{tail}")


def _print_sessions(client, cfg, history, arg: str = "") -> None:
    """/sessions 处理器（v0.13.2）：历史会话列表——id 之外还有别名、
    建档时间、消息数与摘要状态，解决"8 位随机 id 无处可查"的问题。
    报表是投影：每次现查 sessions 表，不维护第二份状态。arg 可指定
    条数（默认 20）；当前会话标 *。"""
    try:
        limit = int(arg) if arg.strip() else 20
    except ValueError:
        print("[sessions] 参数应是条数（如 /sessions 50）。")
        return
    rows = memory.list_sessions(limit=max(1, limit))
    if not rows:
        print("[sessions] 记忆库里还没有会话。")
        return
    print(f"[sessions] 最近 {len(rows)} 个会话（新→旧；* = 当前会话）：")
    for r in rows:
        mark = "*" if r["session_id"] == _current_session else " "
        name = r["alias"] or "（未命名）"
        state = "已归档" if r["summary"] else "未归档"
        print(f" {mark} {r['session_id']}  {name}  "
              f"{r['created_at'][:16]}  {r['n_messages']} 条消息  {state}")
    print("  恢复：python main.py --resume <id或别名>")


def _run_rename(client, cfg, history, arg: str = "") -> None:
    """/rename 处理器（v0.13.2）：给当前会话起/改别名。无参显示当前
    别名与用法；带参走 memory.set_alias（校验与重名检查在存储层，
    错误文案直接打印——诚实失败不打折）。"""
    if not _current_session:
        print("[rename] 没有活动会话。")
        return
    alias = arg.strip()
    if not alias:
        current = memory.session_alias(_current_session)
        named = f"'{current}'" if current else "未命名"
        print(f"[rename] 当前会话 {_current_session}：{named}。"
              f"用法：/rename <别名>")
        return
    print("[rename] " + memory.set_alias(_current_session, alias))


# REPL 斜杠命令注册表：名字 → (一句话说明, 处理器)。
# 处理器签名统一 (client, cfg, history, arg="")——arg 是命令名之后的
# 剩余文本（v0.10 起支持带参命令）；返回 "quit" 表示退出 REPL。
# /help 遍历本表生成帮助文本——加命令只需在这里加一行。
COMMANDS = {
    "/help": ("显示所有可用命令",
              lambda c, g, h, a="": _print_help(COMMANDS)),
    "/archive": ("把当前会话摘要归档（recall 跨会话召回的原料）",
                 _run_archive),
    "/context": ("查看当前上下文分类用量报表",
                 lambda c, g, h, a="": print(context_report(context_probe(h), g))),
    "/status": ("查看扩展/工具/角色的装载状态",
                lambda c, g, h, a="": _print_status()),
    "/approve": ("查看/设置免确认档位：/approve off|write|all",
                 _print_approve),
    "/quiet": ("切换安静模式：/quiet on|off（安静=spinner+每工具一行摘要）",
               _print_quiet),
    "/skill": ("安装技能：/skill install <目录|zip|git URL>（--force 覆盖）",
               _run_skill),
    "/skills": ("查看已装技能清单与本会话装载次数",
                _print_skills),
    "/sessions": ("查看历史会话列表（id/别名/时间，可带条数）",
                  _print_sessions),
    "/rename": ("给当前会话起别名：/rename <别名>（--resume 认别名）",
                _run_rename),
    "/q": ("快速退出（骨架已存档；要摘要先 /archive）",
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
    except LLMUnavailableError as e:
        # F1/F15：断连重试耗尽——报错文案不是回答，不落库不进历史
        print(f"\n[Agent] 本轮失败：{e}")
        return None, history
    except ContextWindowExceededError as e:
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
    # v0.10：本轮总耗时（含路由判别、历史压缩与全部工具往返）
    print(f"[done] 本轮总耗时 {fmt_elapsed(time.monotonic() - round_started)}")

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
    """启动横幅 + 开关状态面板（v0.13.3）。

    面板七项全部是**变量开关**（运行中可能被改：/approve 换档、/quiet
    切输出、/skill install 加技能…），所以每次启动现场从各自事实源
    读值——面板是投影不是缓存，与 /sessions、/status 同一哲学。内核的
    危险命令守卫是常量，刻意不进面板：常量放进状态面板只会制造
    "它也可调"的错觉（可检查性被稀释）。

    沙箱=未设! 与警告行并存：面板给你一眼可查的坏状态，警告行解释
    后果与补救——前者是仪表盘，后者是说明书，职责不同不互替。

    抽成函数的动机：横幅+面板是启动展示的完整单元，单测可以直接
    调它断言七项渲染，不必伪造整个 main() 流程。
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

    cfg = load_provider_config()
    client = create_client(cfg)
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

    # v0.6：SubAgent 共享运行时注入 + delegate 工具注册（幂等）。
    # v0.7：session_id 一并注入——delegate 据此把 SubAgent 过程落库存档
    subagent.set_context(client, cfg, max_iter, session_id=session_id)
    subagent.register()

    # v0.9：扩展发现与加载。COMMANDS 传入供 register_command 挂载
    # （REPL 命令注册表是扩展的合法落点）；I16 保证坏扩展只跳过不拦启动
    extensions.load_all(commands=COMMANDS)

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
            return
    if args.question is not None:
        global _current_session
        _current_session = session_id
        try:
            # v0.9：session_start 钩子（与 REPL 同语义：启动完成后 emit）
            extensions.emit("session_start")
            answer, _ = run_turn(args.question, client, cfg, session_id,
                                 history, max_iter)
            if answer is not None and args.archive:
                archive_session(client, cfg, session_id)
        finally:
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
    _current_session = session_id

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
    # v0.9：session_end 钩子——扩展看到的是最终完整状态。
    # Ctrl+C 纪律与 F20 同款：出口动作的取消信号只取消动作，不裸崩
    try:
        extensions.emit("session_end")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

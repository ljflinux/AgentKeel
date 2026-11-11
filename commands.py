"""REPL 命令层（v0.13.4 从 main.py 拆出）——斜杠命令注册表 + 命令族
共享的服务函数。

定位：main 是"启动 + REPL 循环 + 派发收口"，命令处理器是注册表机制
挂载的内容——机制与内容分家，main.py 回到单一职责（结构审计轮：
main.py 699 行里 ~230 行是处理器群，它们与启动流程唯一的交点是
COMMANDS 注册表本身）。

分层（tests/test_structure_offline.py 钉住）：本模块属组装层（L2），
向下只 import 基础层（memory/tools/skills/console/soul/provider/
compaction）与同层的 runtime/extensions/mcp（/status 与技能快照的投影源）；
**禁 import 内核循环（react/agent/planner/executor/subagent）与入口
（main）**——命令是元操作，只读投影、写开关，不派发内核。

当前 REPL 会话 id（v0.12 引入）：/archive、/sessions、/rename 要拿它
——命令处理器统一签名 (client, cfg, history, arg) 不含会话状态，
模块级变量是 tools._approve_override 同款传递方式（REPL 单会话进程，
"当前会话"只有一个事实源，不值得一根参数线穿到每个处理器）。main
在 REPL/单发启动时对它赋值。
"""
import os

import memory
import tools
import console
import router     # v0.16：/route 的生效模式查询与手动挡设置（router 属纯基础层）
import skills
import runtime
import extensions
import mcp
import compaction
import provider   # v0.14：/model 的档案查询与切换（provider 属基础层）
from provider import context_report
from soul import list_souls, load_soul, max_subagent_depth

# 当前 REPL 会话 id（v0.12）：main 在启动时赋值（commands._current_session
# = session_id）——唯一写点在入口，读点全在本模块的处理器里
_current_session: str | None = None

# 版本单一事实源（v0.15.1 从 main 迁入）：横幅渲染在下面的 startup_panel，
# 版本跟着展示走——升版只改这一处（改名轮发现横幅还印着 v0.7 的老问题：
# 同一件事只写一份）。mcp.CLIENT_INFO 的 semver 与它双源，升版一并动
VERSION = "v0.17"

# 启动 LOGO（v0.15.2）：ANSI Shadow 字体 "AGENTKEEL"，6 行大字 + 76 列
# 底边横线（"幕布"一个整体：横线是大字的收边，也把大字与下面的信息区
# 分开）。编码安全性已实验证实：全部制表符（█ ╗ ╔ ═ ╝ ╚ ║ ─）均可
# GBK（cp936）编码，GBK 终端原样可显——其中只有 ─ 在 GB2312 09 区，
# 其余在 GBK A8 扩展区（不在 strict GB2312，复审更正）；且 main 启动即
# setup_utf8_console() 切 UTF-8——纯常量，刻意不写任何运行时编码降级
# 分支（test_v15_2 用回归测试钉住"GBK 可编码"，防止未来改字时混入
# 不可编码字符）。
# LOGO 是启动仪式，面板是状态投影：只有启动这一刻打印它，/banner 重看
# 时不带（重看是为了查状态，76 列大字重打是刷屏）——打印点在 main()
# 入口（install-skill 短路之后），别名/extensions/mcp 等启动信息全部
# 落在幕布之下而非之上，startup_panel 本身不感知 LOGO。
STARTUP_LOGO = """\
 █████╗  ██████╗ ███████╗███╗   ██╗████████╗██╗  ██╗███████╗███████╗██╗
██╔══██╗██╔════╝ ██╔════╝████╗  ██║╚══██╔══╝██║ ██╔╝██╔════╝██╔════╝██║
███████║██║  ███╗█████╗  ██╔██╗ ██║   ██║   █████╔╝ █████╗  █████╗  ██║
██╔══██║██║   ██║██╔══╝  ██║╚██╗██║   ██║   ██╔═██╗ ██╔══╝  ██╔══╝  ██║
██║  ██║╚██████╔╝███████╗██║ ╚████║   ██║   ██║  ██╗███████╗███████╗███████╗
╚═╝  ╚═╝ ╚═════╝ ╚══════╝╚═╝  ╚═══╝   ╚═╝   ╚═╝  ╚═╝╚══════╝╚══════╝╚══════╝
""" + "─" * 76    # 底边横线程序化生成：与大字等宽由表达式声明（手数字符必错，实测写过 72）


def context_probe(history: list) -> list:
    """/context 报表的探针（v0.8 观测性）：system + history。

    与 main.compact_history 的触发口径同一视角——不带 system 的报表
    数字会比触发线"凭空"低一个 system prompt 的宽度（环境块+花名册+
    热记忆，千级 token），报表看着很宽裕、下一轮却触发压缩。
    Important-1 口径差教训在报表上的翻版：投影也要和触发点看同一个
    世界。
    """
    return [{"role": "system", "content": runtime.build_system_prompt()}] + history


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


def parse_slash(user_input: str) -> tuple[str, str]:
    """/命令行解析（v0.10）：首词（小写化）为命令名，剩余为参数——
    /approve all 这类带参元命令的入口。别名归一（/quit、/exit → /q）
    也在这里，派发循环只认归一后的键。"""
    parts = user_input.split(None, 1)
    key = parts[0].lower() if parts else ""
    if key in {"/quit", "/exit"}:
        key = "/q"                       # 退出命令的别名
    return key, (parts[1].strip() if len(parts) > 1 else "")


def _print_help(registry) -> None:
    """/help 处理器：遍历注册表打印全部命令——帮助文本即注册表，
    新增命令自动出现在列表里，不需要记得改第二处（prompt 漂移
    教训的 REPL 版：同一件事只写一份）。"""
    print("[Agent] 可用命令（元操作：不进历史、不派发内核）：")
    for name, (desc, _) in registry.items():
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


def _run_model(client, cfg, history, arg: str = "") -> None:
    """/model 处理器（v0.14）：无参列出档案（* 标当前），带参切换。

    列表只显示档案名与模型名，绝不显示 API key；切换文案由
    provider.switch_profile 返回（(成功?, 文案) 二元组），失败时顺带
    列出可用档案。注意：本处理器只改 provider._CURRENT——delegate 的
    跟随（subagent.rebind）在 main 的 REPL 轮边界做（本层禁 import
    subagent），切换在下一轮 run_turn 生效。"""
    name = arg.strip()
    if not name:
        cur = provider.current_profile()
        print("[model] 可用档案（.env LLM_PROFILES）：")
        for n in provider.profile_names():
            mark = "*" if n == cur else " "
            pc = provider.profile_cfg(n)
            print(f" {mark} {n}  ({pc.model if pc else '?'})")
        print("  切换：/model <名>（会话级，重启回默认档）")
        return
    ok, note = provider.switch_profile(name)
    print(f"[model] {note}")


def _run_mcp(client, cfg, history, arg: str = ""):
    """/mcp 处理器（v0.15）：无参 = server 列表 + 工具清单；带名 = 单 server 详情。"""
    print(mcp.status_report(arg.strip()))


def _run_route(client, cfg, history, arg: str = ""):
    """/route 处理器（v0.16）：路由模式手动挡——无参查看，带参设置。

    auto|react|plan 三档（/model 同款交互）：react/plan 固定内核跳过
    Router 判别（下一轮 run_turn 生效），auto 打开每轮自动判别；非法值
    列出合法档、现状态不动。会话级——重启回 ROUTE_MODE 环境变量/react
    默认档（v0.17 patch：默认档从 auto 改 react，auto 降为显式选择），
    与 /model /approve 同款。事实源在 router（_override + env），本处
    理器只做参数校验与转述。"""
    val = arg.strip().lower()
    if not val:
        mode, source, _warn = router.effective_route_mode()
        print(f"[route] 当前 {mode}（{source}）"
              f" | 设置：/route auto|react|plan（会话级，重启回默认）")
        return
    if val == "auto":
        router.set_mode(None)
        print("[route] 已打开自动判别——Router 每轮判别范式"
              "（默认档是 react，/route react 回默认档）。")
        return
    if val in ("react", "plan"):
        router.set_mode(val)
        print(f"[route] 已固定 {val}——后续任务全部走 {val} 内核，"
              f"/route auto 切自动判别，/route react 回默认档。")
        return
    print(f"[route] 未知模式 '{arg.strip()}'；可用：auto（自动判别，非默认）/ "
          f"react（固定 ReAct，默认档）/ plan（固定 Plan-and-Execute）。")


def effective_max_iterations() -> tuple[int, str | None]:
    """MAX_ITERATIONS 解析收拢（v0.15.1）：返回 (轮数, 坏值警告|None)。

    启动（main）与 /banner 两个消费点共用同一份解析——入口默认上限与
    面板显示必须同源，否则"面板说 20 轮、实际跑 7 轮"这类漂移没有人拦
    得住。警告文案全项目只有这一份；main 负责在启动时打印，/banner 不
    重复打（警告在启动时已经见过）。
    """
    raw = os.getenv("MAX_ITERATIONS", "20")
    try:
        n = int(raw)
    except ValueError:
        return 20, (f"[警告] MAX_ITERATIONS='{os.getenv('MAX_ITERATIONS')}' "
                    f"不是数字，用默认 20。")
    if n <= 0:
        # 复审加固（F37 同款）：'-20'/'0' 若放行，run_react range 空转
        # ——零 LLM 调用还报"达到 -20 轮上限"假回答。
        return 20, (f"[警告] MAX_ITERATIONS='{raw}' 不是正整数，用默认 20。")
    return n, None


def startup_panel(cfg, session_id, max_iter: int, *, hint: bool = True) -> str:
    """启动横幅 + 开关状态面板渲染（v0.13.3 建立于 main._print_startup，
    v0.15.1 收拢到本模块——/banner 与启动共用同一投影，改一处两处同步）。

    面板九项全部是**变量开关**（运行中可能被改：/model 换档、/approve
    换审批、/quiet 切输出、/route 固定内核、/skill install 加技能…），
    所以每次渲染现场
    从各自事实源读值——面板是投影不是缓存，与 /sessions、/status 同一
    哲学。/banner 的价值正在这里：屏幕被冲掉之后，重打的面板反映的是
    **现在**的开关状态，不是启动那一刻的快照。

    内核的危险命令守卫是常量，刻意不进面板：常量放进状态面板只会制造
    "它也可调"的错觉（可检查性被稀释）。

    沙箱=未设! 与警告行并存：面板给你一眼可查的坏状态，警告行解释后果
    与补救——前者是仪表盘，后者是说明书，职责不同不互替。hint=False 供
    /banner 使用：尾行"输入任务开始"是开机引导，重看时是噪音。

    独立成函数的动机（v0.13.3 起）：单测直接调它断言九项渲染，不必伪造
    整个 main() 流程。模型项读 provider.current_profile()——init_profiles
    之前是占位 "default"，未初始化也能安全渲染。

    返回值不含末行终止符（调用方 print 负责补）；hint=True 时多带一个
    换行（启动版式的空行分隔）。新行终止符若放这里，print 再补一个就
    多出空行——薄壳等价测试钉的就是这个坑。
    """
    alias = memory.session_alias(session_id)
    session_tag = f"{session_id}({alias})" if alias else session_id
    lines = [f"[AgentKeel {VERSION} — Prompts] provider={cfg.provider} | model={cfg.model} "
             f"| context_window={cfg.context_window} | timeout={cfg.timeout or 600}s "
             f"| session={session_tag} "
             f"| memdb={memory.db_path()}"]

    ws = tools.WORKSPACE_ROOT
    approve, source = tools.approve_state()
    # v0.16：路由模式上面板（第 9 项）——与 run_turn 的 route() 同一
    # 事实源（router.effective_route_mode），面板说 plan(手动)、下一轮
    # 就真跑 plan 内核
    route_mode, route_source, route_warn = router.effective_route_mode()
    route_label = "自动" if route_mode == "auto" else f"{route_mode}({route_source})"
    lines.append(f"[switches] 沙箱={ws or '未设!'}"
                 f" | 模型={provider.current_profile()}({cfg.model})"
                 f" | 审批={approve}({source})"
                 f" | 输出={'详细' if console.is_verbose() else '安静'}"
                 f" | 迭代={max_iter}轮"
                 f" | 压缩={compaction.threshold():g}"
                 f" | 技能={len(skills.list_skills())}"
                 f" | 扩展={len(extensions.loaded_names())}"
                 f" | 路由={route_label}")
    if not ws:
        # 沙箱缺失警告：write_file 将可写任意路径（tools.py 的
        # _ensure_in_workspace 在 WORKSPACE_ROOT 为空时直接放行）
        lines.append("[警告] 未设置 AGENT_WORKSPACE：文件工具没有沙箱边界，"
                     "建议在 .env 中配置（示例见 .env.example）。")
    if route_warn:
        # ROUTE_MODE 坏值警告（v0.16）：回退默认档已生效，这里解释后果
        lines.append(route_warn)
    if hint:
        if route_mode == "auto":
            tail = "范式由 Router 自动选择。"
        else:
            tail = f"范式已固定为 {route_mode}（/route auto 切自动判别）。"
        lines.append(f"[Agent] 输入任务开始；/help 查看命令，/q 退出。{tail}")
        return "\n".join(lines) + "\n"
    return "\n".join(lines)


def _run_banner(client, cfg, history, arg: str = ""):
    """/banner 处理器（v0.15.1）：随时重看启动面板——屏幕被任务输出冲掉
    之后，横幅与八项开关要随查随在。现场重读事实源（投影不是快照），
    尾行开机引导省略。"""
    max_iter, _warn = effective_max_iterations()
    print(startup_panel(cfg, _current_session, max_iter, hint=False))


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
    "/banner": ("随时重看启动横幅与开关面板（反映当前状态，非启动快照）",
                _run_banner),
    "/approve": ("查看/设置免确认档位：/approve off|write|all",
                 _print_approve),
    "/quiet": ("切换安静模式：/quiet on|off（安静=spinner+每工具一行摘要）",
               _print_quiet),
    "/model": ("查看/切换 LLM 档案：/model <名>（.env LLM_PROFILES 定义）",
               _run_model),
    "/skill": ("安装技能：/skill install <目录|zip|git URL>（--force 覆盖）",
               _run_skill),
    "/skills": ("查看已装技能清单与本会话装载次数",
                _print_skills),
    "/sessions": ("查看历史会话列表（id/别名/时间，可带条数）",
                  _print_sessions),
    "/rename": ("给当前会话起别名：/rename <别名>（--resume 认别名）",
                _run_rename),
    "/mcp": ("查看 MCP server 连接状态与工具清单", _run_mcp),
    "/route": ("查看/设置路由模式：/route auto|react|plan（自动判别或固定内核）",
               _run_route),
    "/q": ("快速退出（骨架已存档；要摘要先 /archive）",
           lambda c, g, h, a="": "quit"),
}

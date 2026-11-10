"""ReAct 内核——"推理→行动→观察"循环（v0.4 起从 agent-v0.1.py 抽出为模块）。

为什么抽成模块：v0.1/v0.2 时代两个范式是两个独立脚本入口（文件名带连字符，
Python 无法 import）；v0.4 引入统一入口 main.py 后，内核必须可导入才能被
Router 派发。这也是 v0.6 Soul 文件化的第一步——本文件是纯 runtime：
不含任何角色设定，角色由 runtime.build_system_prompt 注入。

循环机制（对应素材库 4.1-4.5 的逐段解析）：
    1. 构建首轮 messages：system（角色+环境注入）+ user（用户输入）
    2. 调 LLM：模型看到全部历史，决定"调工具"还是"直接回答"
    3. 有 tool_calls → 逐个执行工具，结果以 tool 角色按 tool_call_id 回填
    4. 无 tool_calls → content 就是最终回答，循环结束
    5. 达到 max_iterations 仍没回答 → 返回显式失败文案（不变量 I4：不静默）

ReAct = Reason + Act：每次调用 LLM 都是它"重新想一遍"的时刻——规划不落在
纸面上（对照 plan 内核），而在一次次临时决策中隐式展开。
"""

import time

from compaction import maybe_compact
from console import is_verbose
from provider import chat_completion, fit_context
from runtime import build_system_prompt
from soul import Soul, max_subagent_depth, tools_for_soul
from tools import TOOL_FUNCTIONS, TOOL_SCHEMA, execute_tool, parse_tool_arguments
import extensions


def fmt_elapsed(seconds: float) -> str:
    """耗时格式化（v0.10）：45s / 3m12s / 1h02m——人眼友好，任务尺度下
    毫秒没有信息量。react 与 subagent 的耗时显示共用（同一件事只写一份）。"""
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m{s % 60:02d}s"
    return f"{s // 3600}h{(s % 3600) // 60:02d}m"


def _brief_args(args: dict, width: int = 40) -> str:
    """安静模式工具行的参数摘要（v0.11）：取第一个参数的值截到 width
    ——目的只是"知道在动哪个东西"（read_file(.env)、bash(kubectl get…)），
    不是可复制性（那是详细模式的事）。换行压成空格防多行刷屏。"""
    for v in (args or {}).values():
        s = " ".join(str(v).split())
        return s if len(s) <= width else s[:width] + "…"
    return ""


def _progress_bar(done: int, total: int, width: int = 10) -> str:
    """迭代进度条（v0.10）：分母是 max_iterations——循环次数是唯一
    可预测的维度，LLM 每轮耗时方差太大，不做 ETA（诚实的进度条优于
    编造的预计时间）。"""
    if total <= 0:
        return "█" * width
    filled = min(width, round(width * done / total))
    return "█" * filled + "·" * (width - filled)


# 兜底出口的显式失败占位（I4：不静默）。提为常量供 delegate 分流文案——
# subagent 需要区分"真结论"与"触顶占位"，屏幕投影不许比回传事实更乐观
BUDGET_EXHAUSTED = "已达最大迭代次数，Agent 未给出最终回答。"

# 收尾提示文案的单一事实源（v0.17 patch，素材库 5.10.8）：v0.13.1 此文案
# 只活在 react 循环内联字符串里，plan 内核 executor 没吃到——四个子任务
# 全部"写完脚本没来得及跑"式腰斩后提为常量，react 与 executor 共享，
# 两内核文案不漂移（v0.4 prompt 漂移问题的预防针）
BUDGET_NUDGE = ("〔预算提示〕迭代预算只剩 3 轮（每一步都可能是"
                "最后一步）：不要再写文件、不要再跑新脚本、不要"
                "开启新检索；把已获取的信息直接整理成文字结论"
                "输出——宁可结论简短，不要半途而废。")


def run_react(user_input: str, client, cfg, max_iterations: int,
              soul: Soul | None = None,
              history: list[dict] | None = None,
              depth: int = 0) -> str:
    """运行 ReAct 循环，返回最终回答文本。

    参数：
        user_input     用户本轮输入
        client         provider 层创建的 OpenAI 兼容客户端
        cfg            ProviderConfig（模型名 / 上下文窗口等）
        max_iterations 循环上限——防模型"工具调用停不下来"的硬闸（兜底 F6）
        soul           角色配置（v0.6）：None = 默认主 Agent（全部工具）；
                       传入 Soul = SubAgent——system prompt 与工具表都由
                       Soul 决定（Agent = Soul + Shared Runtime 的落地点）
        history        （v0.7）--resume 恢复的历史问答（user/assistant），
                       重放在 system 之后、本轮输入之前——messages 全量
                       重放机制因此天然支持跨会话延续（素材库 5.3 M1）
        depth          （v0.9）当前 Agent 的派生深度：Lead = 0，SubAgent
                       由 delegate 按"父深度 + 1"传入。深度决定两件事——
                       工具表里有没有 delegate（I12 深度公式）、以及
                       花名册注不注入（有 delegate 才需要选人）
    """
    # Soul 参数化：同一份循环代码，不同的大脑与工具范围。
    # SubAgent 的 allowed_tools 在两处生效——schema 裁剪（模型看不到）
    # 与 execute_tool 的 allowed_tools 硬校验（幻觉调用也被拒）
    if soul is not None:
        tool_schema, tool_functions = tools_for_soul(soul, depth=depth)
        base_prompt = soul.system
    else:
        tool_schema, tool_functions = TOOL_SCHEMA, TOOL_FUNCTIONS
        base_prompt = None
    # 花名册条件（v0.9 改写）：从"是 Lead"改为"有 delegate"——PM 这类
    # 中层协调者同样要看花名册才能选人；深度到顶的专家没有 delegate，
    # 看花名册纯属干扰（ContextProjector：同一世界，因角色而异的投影）
    can_delegate = depth < max_subagent_depth()

    # 首轮 messages：system 永远排第一（fit_context 的 I2 保证裁剪不丢它），
    # 环境注入（今天的日期/工作目录）就住在这里——模型因此不需要时间工具。
    # SubAgent 不注入专家花名册与热记忆（花名册是 Lead 的选人依据；偏好
    # 记忆需要时 SubAgent 自己 recall）——投影因角色而异（5.4.3）
    messages = [
        {"role": "system",
         "content": build_system_prompt(base_prompt,
                                        include_experts=can_delegate,
                                        include_memory=soul is None)},
        *(history or []),          # --resume：历史问答原样重放（M1 会话延续）
        {"role": "user", "content": user_input},
    ]

    # v0.10 任务计时：本轮循环的起点。每层（Lead / 每个嵌套 SubAgent）
    # 独立计时——嵌套派生时子层有自己的 started，不与父层混算
    started = time.monotonic()
    nudged = False   # v0.13.1 预算提示只注入一次

    for iteration in range(1, max_iterations + 1):
        # L3 压缩先行（v0.8）：估算用量超阈值时把中段历史摘要化——
        # 这是"单轮工具往返撑爆上下文"的经典场景（几十次工具调用的
        # 观察全在 messages 里）。压缩失败自动降级不压缩（F19），
        # SubAgent 同享此机制：专家跑长调研一样会撑爆自己的上下文
        messages = maybe_compact(client, cfg, messages)

        # L2 守卫随后：处理"压缩后仍超"的残余（tail 巨大/单条消息
        # 过大 → fail-fast I3）。L3 管信息回收，L2 管硬性裁剪，次序
        # 不能反——先滑窗会先把本该进摘要的历史直接扔掉
        messages = fit_context(cfg, messages)

        # v0.13.1 预算管理：剩 3 轮时注入一次收尾提示（user 角色，只注入
        # 一次）。硬上限是"摔死"，预算提示是"提醒收尾"——live 冒烟教训：
        # 学习型任务导航+读文档能吃掉 5 轮，真正干活的链在 cap 前一轮被
        # 腰斩（写完脚本没来得及跑）。放在 fit_context 之后注入，保证
        # 本轮不被裁掉。只对 >=6 的真实预算生效——单测惯用的 3/5 轮小
        # cap 不注入，免得改写全部既有用例的 messages 形状
        # v0.17 patch（stocks 冒烟实测）：抽象的"不要大动作"压不住 12k-token
        # 的脚本写作——必须点名具体禁止动词（写文件/跑脚本/新检索）
        if (not nudged and max_iterations > 5
                and max_iterations - iteration + 1 <= 3):
            messages.append({
                "role": "user",
                "content": BUDGET_NUDGE,
            })
            nudged = True
            print("  [budget] 迭代预算剩 3 轮，已注入收尾提示")

        # LLM 调用统一走 provider 收口（进度打印/重试/异常翻译都在那里）；
        # 本层不再直接触碰 SDK。断连多次失败会抛 LLMUnavailableError，
        # 由入口 main.py 兜底——循环本体不负责网络恢复策略（SPEC F1）
        # before_llm_request 钩子（v0.9）：transform 可整体替换 messages，
        # block 短路本轮——reason 作为最终回答返回（I18：拦截必须有反馈，
        # 走正常返回路径才能被打印、落库、被用户看见）
        try:
            messages = extensions.transform("before_llm_request", messages)
        except extensions.ExtensionBlock as e:
            return f"[扩展拦截] {e.reason}"
        response = chat_completion(client, cfg, messages, tools=tool_schema)
        message = response.choices[0].message

        # 关键一步：把 assistant 消息原样追加进历史。
        # 若它是工具调用决策，后续 tool 消息要靠它携带的 tool_call_id 配对（I1）
        messages.append(message)

        # 没有工具调用 = 模型认为信息够了，给出最终回答 → 循环出口。
        # content 兜底：部分模型会返回 content=None（违反 I7 非空回答），
        # 给占位文案而不是把 None 一路传到打印层
        if not message.tool_calls:
            # v0.10 完成总结：几轮迭代、烧了多久——观测性的出口侧对账
            print(f"  [done] {iteration} 轮迭代 · "
                  f"耗时 {fmt_elapsed(time.monotonic() - started)}")
            return message.content or "（模型本次返回了空回答，请重试或换个问法。）"

        # v0.10 进度显示：n/max + 已耗时 + 进度条（分母 max_iterations，
        # 见 _progress_bar 的说明）。安静模式（v0.11）整行折叠——每轮
        # 的节奏信息由 Spinner 动画与 [done] 行承载，iter 行是详细模式
        # 的教学观测面
        if is_verbose():
            print(f"  [iter {iteration}/{max_iterations} · "
                  f"{fmt_elapsed(time.monotonic() - started)} "
                  f"{_progress_bar(iteration, max_iterations)}] tool_calls: "
                  f"{[tc.function.name for tc in message.tool_calls]}")

        # 逐个执行工具并以 tool 角色回填。
        # tool_call_id 是调用与结果的配对凭证——顺序可以乱，配对不能断（I1）
        for tool_call in message.tool_calls:
            # 参数解析防护：畸形/截断的 JSON 不崩循环，作为 tool 结果反馈给模型
            args, parse_error = parse_tool_arguments(tool_call.function.arguments)
            if parse_error:
                result = parse_error
            else:
                name = tool_call.function.name
                # tool_call / after_tool_result 钩子（v0.9）：确认门**之前**
                # 给扩展拦截/改写入参的机会（被 block 的操作不弹确认框）；
                # 结果在 L1 截断**之后**再过一道扩展（脱敏/审计/改写）。
                # ExtensionBlock 的 reason 作为工具结果回模型（I18——F8
                # 同款：错误给模型不给异常），工具配对（I1）不受影响
                try:
                    args = extensions.transform("tool_call", args, name)
                    result = execute_tool(name, args,
                                          allowed_tools=set(tool_functions))
                    result = extensions.transform("after_tool_result",
                                                  result, name)
                except extensions.ExtensionBlock as e:
                    result = f"[扩展拦截] {e.reason}"
            # 工具结果行（v0.11 分叉）：详细模式 = 完整参数 + 结果全文
            #（教学观测面——"模型看到了什么"一屏可见）；安静模式 = 只打
            # 工具名 + 参数摘要 + 耗时，**结果正文不上屏**——几十页的
            # 搜索结果正是用户抱怨的刷屏源头，正文始终在 messages 里，
            # 模型照样看得见（折叠的只是屏幕投影，不是事实源）
            if is_verbose():
                print(f"    -> {tool_call.function.name}{args} = {result}"
                      f"  ⏱ {fmt_elapsed(time.monotonic() - started)}")
            else:
                print(f"    · {tool_call.function.name}({_brief_args(args)})"
                      f"  ⏱ {fmt_elapsed(time.monotonic() - started)}")
            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": result,
            })

    # 兜底出口：给显式失败文案而不是静默返回 None（不变量 I4）
    print(f"  [done] 达到 {max_iterations} 轮上限 · "
          f"耗时 {fmt_elapsed(time.monotonic() - started)}")
    return BUDGET_EXHAUSTED

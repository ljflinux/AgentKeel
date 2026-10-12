"""运行时环境注入（v0.4 新增）——把"进程内已知的环境事实"在启动时写进 system prompt。

核心机制（SPEC §4-9）：工具 vs 注入的边界判据是"答案是否进程内已知且零成本"。
- 环境事实（今天几号、工作目录在哪）：进程启动时就知道，注入 system prompt，
  零工具调用成本。get_current_time 工具因此移除——用一次工具调用才能知道
  今天几号，成本差一个数量级。
- 世界事实（网页内容、天气）：进程外，只能靠工具查询。

v0.6 已落地：角色可由 souls/*.md 配置（Agent = Soul + Shared Runtime），
AGENT_BASE_PROMPT 只是"没有指定角色时的默认 Soul"。环境块新增"可用专家"
清单——Lead 选人需要的信息同样是进程内已知事实；SubAgent 不注入
（include_experts=False），它是 5.4.3 ContextProjector 的最小演示：
同一个世界，不同角色看到不同的投影。

v0.7 已落地：热记忆注入（M3）——偏好类长期记忆随启动渲染进 Lead 的
system prompt（include_memory 参数，字符预算硬限在 memory.injection_block）。
SubAgent 不注入（多角色记忆协调设计：需要时自己 recall，按需检索优于
自动灌入）。专家清单与热记忆都是"同一世界、因角色而异的投影"。
"""
import os
from datetime import datetime

import memory
from soul import list_souls, load_soul

# %A 在 Windows 上输出英文星期名，自己映射成中文
_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

# Agent 的基础角色设定（七类 system prompt 中的：①角色 ②使命 ③规则 ⑤输出约定）。
#刻意保持简短——这是"最小可用集"，5.3 M3 补记忆、7.2 补安全后再逐类扩充。
AGENT_BASE_PROMPT = """你是 AgentKeel，一个通过调用工具来完成用户任务的智能体。

工作规则：
1. 优先调用工具获取真实数据，再回答——不要凭记忆编造事实
2. 每次只做一件事：要么调用工具，要么给出最终回答（不再调工具）
3. 基于工具返回的结果回答；同一查询不要无意义地重复调用
4. 用中文回答，简洁直接

能力边界：
- 【环境信息】是你启动时就已知道的事实，直接使用，不要用工具去查
- 网页、天气等进程外的世界信息，用工具查询"""


def snapshot_env() -> str:
    """采集启动时刻的环境事实，格式化成注入 system prompt 的文本块。

    返回示例：
        - 今天是 2026-10-09 周四 17:30（启动时注入，会话内不刷新）
        - 工作目录：D:\\VibeCoding\\AgentKeel

    为什么"会话内不刷新"也要写明：让模型知道这个日期的保鲜度，
    避免它把注入日期当成实时时钟（长会话中可能过时）。
    """
    now = datetime.now()
    date_str = f"{now.strftime('%Y-%m-%d %H:%M')} {_WEEKDAYS[now.weekday()]}"
    workspace = os.getenv("AGENT_WORKSPACE") or os.getcwd()
    return (f"【环境信息】\n"
            f"- 今天是 {date_str}（启动时注入，会话内不刷新）\n"
            f"- 工作目录：{workspace}")


def _experts_block() -> str:
    """把 souls/ 目录的专家清单格式化成 Lead 的"花名册"（5.4.4 选人依据）。

    每个专家一行"名字: 简历"——Lead 靠 description 决定派谁，
    而不是靠猜。目录为空返回空串（环境块相应少一节）。
    """
    names = list_souls()
    if not names:
        return ""
    lines = ["- 可用专家（用 delegate 工具派活，soul 参数取名字）："]
    for n in names:
        lines.append(f"  * {n}: {load_soul(n).description}")
    return "\n".join(lines)


def build_system_prompt(base: str | None = None,
                        include_experts: bool = True,
                        include_memory: bool = True) -> str:
    """构建带环境注入的 system prompt。

    base 为空时用默认角色（AGENT_BASE_PROMPT，即"主 Agent"）；各阶段
    （planner/executor/synthesizer）传入自己的角色 prompt，环境块统一追加
    ——保证"任意入口的首条消息都是 system 且含当前日期"（不变量 I2/AC7）。

    include_experts（v0.6 引入，v0.9 改写条件）：专家花名册只注入
    **有 delegate 的角色**——调用方传入 can_delegate（深度公式 d < MAX，
    见 soul.max_subagent_depth）。 Lead 恒真；可继续派生的中层（如 pm）
    同样要看花名册选人；深度到顶的专家没有 delegate，看花名册纯属干扰
    （ContextProjector：同一世界，因角色而异的投影）。
    include_memory（v0.7）：SubAgent 传 False——偏好记忆是"用户的偏好"，
    SubAgent 是干专项活的，需要历史知识时自己 recall（检索制按需取），
    不自动灌入。同一环境，投影不同（ContextProjector 的最小演示）。
    """
    env = snapshot_env()
    if include_experts:
        experts = _experts_block()
        if experts:
            env += "\n" + experts
    if include_memory:
        mem = memory.injection_block()
        if mem:
            env += "\n" + mem
    return f"{base or AGENT_BASE_PROMPT}\n\n{env}"

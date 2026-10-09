"""运行时环境注入（v0.4 新增）——把"进程内已知的环境事实"在启动时写进 system prompt。

核心机制（SPEC §4-9）：工具 vs 注入的边界判据是"答案是否进程内已知且零成本"。
- 环境事实（今天几号、工作目录在哪）：进程启动时就知道，注入 system prompt，
  零工具调用成本。get_current_time 工具因此移除——用一次工具调用才能知道
  今天几号，成本差一个数量级。
- 世界事实（网页内容、天气）：进程外，只能靠工具查询。

v0.6 演进位：本模块就是未来 Soul 文件化的落点——届时角色设定（现在硬编码在
AGENT_BASE_PROMPT）与环境注入（这里）都将由 soul/*.md 配置文件参数化，
runtime 不再认识任何具体角色。
"""
import os
from datetime import datetime

# %A 在 Windows 上输出英文星期名，自己映射成中文
_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

# Agent 的基础角色设定（七类 system prompt 中的：①角色 ②使命 ③规则 ⑤输出约定）。
#刻意保持简短——这是"最小可用集"，5.3 M3 补记忆、7.2 补安全后再逐类扩充。
AGENT_BASE_PROMPT = """你是 AgentClaw，一个通过调用工具来完成用户任务的智能体。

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
        - 工作目录：D:\\VibeCoding\\AgentClaw

    为什么"会话内不刷新"也要写明：让模型知道这个日期的保鲜度，
    避免它把注入日期当成实时时钟（长会话中可能过时）。
    """
    now = datetime.now()
    date_str = f"{now.strftime('%Y-%m-%d %H:%M')} {_WEEKDAYS[now.weekday()]}"
    workspace = os.getenv("AGENT_WORKSPACE") or os.getcwd()
    return (f"【环境信息】\n"
            f"- 今天是 {date_str}（启动时注入，会话内不刷新）\n"
            f"- 工作目录：{workspace}")


def build_system_prompt(base: str | None = None) -> str:
    """构建带环境注入的 system prompt。

    base 为空时用 Agent 基础角色设定；各阶段（planner/executor/synthesizer）
    传入自己的角色 prompt，环境块统一追加——保证"任意入口的首条消息都是
    system 且含当前日期"（SPEC 不变量 I2 / 验收 AC7）。
    """
    return f"{base or AGENT_BASE_PROMPT}\n\n{snapshot_env()}"

"""SubAgent 派生（v0.6）——Lead 通过 delegate 工具创建专家实例。

这是素材库 5.4「Multi Role」的最简实现：Lead（默认主 Agent）看到 delegate
工具后自主决定"派谁、干什么"（5.4.4 Lead 路由）；专家是 Soul 文件实例化
出的 SubAgent，干完活只把最终结论交回来。

两个设计决策值得展开（图书素材）：

1. register() 是 7.6 Extensions「向核心注册新能力」的原型位：
   新增一个工具 = 调一个函数，原子注册三张表（schema 喂模型 / functions
   供执行 / permission 定权限），不改任何既有代码。

2. 上下文隔离（5.4.3 Context Projection 的收益面）：SubAgent 的 messages
   从零开始，只把最终结论字符串回传 Lead——专家的中间过程（搜索结果、
   命令输出）不进入 Lead 的上下文。省 Token 是表，判断质量是里。

递归深度：SubAgent 的工具表强制剔除 delegate（见 soul.tools_for_soul
的深度 1 硬约束 + execute_tool 的 allowed_tools 校验，双保险）。
"""
from soul import list_souls, load_soul, tools_for_soul
from react import run_react
import tools


# 模块级运行时上下文：client/cfg 由入口启动时注入（set_context）。
# 教学点：所有 SubAgent 共享同一个 client——Shared Runtime 的直观体现，
# "一套环境，多种认知角色"（5.4），而不是每个专家各自连一套 API。
_client = None
_cfg = None
_max_iterations = 10


def set_context(client, cfg, max_iterations: int) -> None:
    """入口启动时注入共享运行时（main.py 调一次）。"""
    global _client, _cfg, _max_iterations
    _client, _cfg, _max_iterations = client, cfg, max_iterations


def delegate(soul: str, task: str) -> str:
    """派生一个 SubAgent 执行 task，返回它的最终结论（工具语义：read——
    派活本身不改世界状态；SubAgent 内部的写/执行操作照走确认门）。"""
    if _client is None:
        return "错误：delegate 尚未初始化（入口未调用 set_context）"

    try:
        s = load_soul(soul)   # 不存在/名字非法 → 错误文案给模型（F5 哲学）
    except ValueError as e:
        return f"错误：{e}"

    print(f"  [delegate] 派出 SubAgent<{s.name}>：{task[:60]}"
          f"{'…' if len(task) > 60 else ''}")
    # 上下文隔离：全新 messages（react.py 内部构建），不用 Lead 的历史
    answer = run_react(task, _client, _cfg, _max_iterations, soul=s)
    print(f"  [delegate] SubAgent<{s.name}> 完成，结论已回传 Lead")
    return answer


def register() -> None:
    """把 delegate 工具原子注册进全局三张表（幂等，可重复调用）。

    soul 参数用 enum 限定为当前 souls/ 目录下的角色名——模型在 schema 里
    直接看到合法值，选错名字的概率大幅下降（能力说明书自解释）。
    """
    if any(t["function"]["name"] == "delegate" for t in tools.TOOL_SCHEMA):
        return   # 已注册（重入保护）

    tools.TOOL_SCHEMA.append({
        "type": "function",
        "function": {
            "name": "delegate",
            "description": "把一个专项任务派给对应的专家 SubAgent 执行，"
                           "返回专家的最终结论。适合需要专业领域处理的子任务；"
                           "简单问题自己直接回答即可，不要凡事都派活。",
            "parameters": {
                "type": "object",
                "properties": {
                    "soul": {
                        "type": "string",
                        "enum": list_souls(),
                        "description": "专家角色名（souls/ 目录下的配置）",
                    },
                    "task": {
                        "type": "string",
                        "description": "交给专家的完整任务描述——要自包含，"
                                       "专家看不到你们之前的对话",
                    },
                },
                "required": ["soul", "task"],
            },
        },
    })
    tools.TOOL_FUNCTIONS["delegate"] = delegate
    # read：派活本身零风险；风险在 SubAgent 内部，那里有自己的确认门
    tools.TOOL_PERMISSION["delegate"] = "read"

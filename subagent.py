"""SubAgent 派生（v0.6 建立，v0.9 重构为扩展注册）——Lead 通过 delegate 工具创建专家实例。

这是素材库 5.4「Multi Role」的实现：Lead（默认主 Agent）看到 delegate
工具后自主决定"派谁、干什么"（5.4.4 Lead 路由）；专家是 Soul 文件实例化
出的 SubAgent，干完活只把最终结论交回来。

核心设计决策（图书素材）：

1. register() 经 extensions.builtin 注册（v0.9 重构）：新增一个工具 =
   调一次 register_tool，原子注册三张表。v0.6 时本模块自己搬三张表
   （Extensions 的"原型位"），v0.9 起正式降格为"第一个扩展"——内置
   功能与第三方扩展走完全相同的注册通道，机制的正确性由同一个实现保证。

2. 上下文隔离（5.4.3 Context Projection 的收益面）：SubAgent 的 messages
   从零开始，只把最终结论字符串回传 Lead——专家的中间过程（搜索结果、
   命令输出）不进入 Lead 的上下文。省 Token 是表，判断质量是里。

递归深度：SubAgent 的工具表强制剔除 delegate（见 soul.tools_for_soul
的深度 1 硬约束 + execute_tool 的 allowed_tools 校验，双保险）。
"""
from soul import list_souls, load_soul
from react import run_react
import extensions
import memory
import tools


# 模块级运行时上下文：client/cfg 由入口启动时注入（set_context）。
# 教学点：所有 SubAgent 共享同一个 client——Shared Runtime 的直观体现，
# "一套环境，多种认知角色"（5.4），而不是每个专家各自连一套 API。
_client = None
_cfg = None
_max_iterations = 10
_session_id = None   # v0.7：SubAgent 消息落库时的会话归属


def set_context(client, cfg, max_iterations: int,
                session_id: str | None = None) -> None:
    """入口启动时注入共享运行时（main.py 调一次）。session_id 供
    delegate 把 SubAgent 的任务与结论落进会话存档（agent 列标记来源）。"""
    global _client, _cfg, _max_iterations, _session_id
    _client, _cfg, _max_iterations = client, cfg, max_iterations
    _session_id = session_id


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
    # SubAgent 期间 remember 的记录者挂成 soul 名（会话结束还原）——
    # 长期记忆的 author 列因此能区分"analyst 记的"与"devops 记的"
    prev_author = tools._CURRENT_AUTHOR
    tools._CURRENT_AUTHOR = f"subagent:{s.name}"
    try:
        # 上下文隔离：全新 messages（react.py 内部构建），不用 Lead 的历史
        answer = run_react(task, _client, _cfg, _max_iterations, soul=s)
    finally:
        tools._CURRENT_AUTHOR = prev_author

    # 会话存档（存档 ≠ 回灌）：任务与结论落库、打上 agent 标签——
    # 供调试/审计，永不自动回进 Lead 上下文（回传结论是唯一同步点）。
    # 落库失败绝不能连累结论回传（活不能白干）——降级为警告，
    # 让 execute_tool 的收口拿到正常结论而不是"工具执行失败"
    if _session_id:
        try:
            memory.log_message(_session_id, f"subagent:{s.name}", "user", task)
            memory.log_message(_session_id, f"subagent:{s.name}", "assistant", answer)
        except Exception as e:
            print(f"  [delegate] 警告：SubAgent 过程落库失败（{e}），结论照常回传")

    print(f"  [delegate] SubAgent<{s.name}> 完成，结论已回传 Lead")
    return answer


def _delegate_schema() -> dict:
    """构建 delegate 工具的 schema。soul 参数用 enum 限定为当前 souls/
    目录下的角色名——模型在 schema 里直接看到合法值，选错名字的概率
    大幅下降（能力说明书自解释）。每次注册现扫目录（注册发生在启动时，
    目录内容此后不变）。"""
    return {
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
    }


def register() -> None:
    """把 delegate 工具经 extensions.builtin 注册进全局三张表（幂等）。

    v0.6 时本函数自己搬三张表——那是 7.6 Extensions 的"原型位"；v0.9
    Extensions 正式化后，它降格为 register_tool 的第一个调用者：重入
    保护、三表原子性（I17）都由 extensions 层的同一份实现保证，本函数
    只负责"内置功能也走扩展通道"这件事本身。
    """
    extensions.builtin.register_tool(_delegate_schema(), delegate,
                                     permission="read")

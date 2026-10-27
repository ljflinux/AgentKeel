"""SubAgent 派生（v0.6 建立，v0.9 多层化）——Lead 通过 delegate 工具创建专家实例。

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

3. 深度与派生链（v0.9 多层化）：模块级 _current_depth / _current_chain
   跟踪"当前是谁在派活"（与 tools._CURRENT_AUTHOR 同款模式——单线程
   REPL 下的会话级上下文，finally 恢复保证嵌套安全）。深度公式（I12）：
   深度 d 的 Agent 有 delegate ⟺ d < MAX_SUBAGENT_DEPTH，由 react 调
   tools_for_soul(soul, depth) 落实；本模块负责把子代深度算对（父深度
   +1）并传下去。author 链式命名 subagent:pm>analyst——记忆与存档可
   溯源到完整派生路径。
"""
from soul import list_souls, load_soul
from react import BUDGET_EXHAUSTED, fmt_elapsed, run_react
import extensions
import memory
import time
import tools


# 模块级运行时上下文：client/cfg 由入口启动时注入（set_context）。
# 教学点：所有 SubAgent 共享同一个 client——Shared Runtime 的直观体现，
# "一套环境，多种认知角色"（5.4），而不是每个专家各自连一套 API。
_client = None
_cfg = None
_max_iterations = 20   # v0.13.1 与入口默认对齐（实际由 set_context 覆盖）
_session_id = None   # v0.7：SubAgent 消息落库时的会话归属

# v0.9 多层化：当前派生深度与派生链。Lead 恒为 (0, [])；delegate 进入
# 子代前改写、finally 恢复——嵌套派生时内层先还原，外层继续用旧值
_current_depth = 0
_current_chain: list[str] = []


def set_context(client, cfg, max_iterations: int,
                session_id: str | None = None) -> None:
    """入口启动时注入共享运行时（main.py 调一次）。session_id 供
    delegate 把 SubAgent 的任务与结论落进会话存档（agent 列标记来源）。"""
    global _client, _cfg, _max_iterations, _session_id
    _client, _cfg, _max_iterations = client, cfg, max_iterations
    _session_id = session_id


def rebind(client, cfg) -> None:
    """/model 切换后的 delegate 跟随（v0.14）：只换 client/cfg，
    set_context 注入的 max_iter/session_id 原样保留。

    跟随点在 main 的 REPL 轮边界（change-detection），不在 commands
    的处理器里——commands 层禁 import subagent（L2 纪律），而 main 是
    唯一同时认识 provider 与 subagent 的层。专家派活跟随会话当前档：
    Lead 换了脑子，它派出去的专家用同一颗。"""
    global _client, _cfg
    _client, _cfg = client, cfg


def delegate(soul: str, task: str) -> str:
    """派生一个 SubAgent 执行 task，返回它的最终结论（工具语义：read——
    派活本身不改世界状态；SubAgent 内部的写/执行操作照走确认门）。"""
    global _current_depth, _current_chain   # 声明须在首次使用之前（py 语法）
    if _client is None:
        return "错误：delegate 尚未初始化（入口未调用 set_context）"

    try:
        s = load_soul(soul)   # 不存在/名字非法 → 错误文案给模型（F5 哲学）
    except ValueError as e:
        return f"错误：{e}"

    # 子代深度 = 当前深度 + 1；派生链追加自己的名字（在改写全局状态
    # **之前**先算好——此刻 _current_depth/_current_chain 还是父代的值）
    child_depth = _current_depth + 1
    chain = _current_chain + [s.name]
    chain_label = "subagent:" + ">".join(chain)

    print(f"  [delegate] 派出 SubAgent<{s.name}>（深度 {child_depth}）："
          f"{task[:60]}{'…' if len(task) > 60 else ''}")
    # 干活期间的记录者挂上完整派生链（会话结束还原）——长期记忆与存档
    # 的 author 列因此能区分"analyst 记的"与"pm 之下 analyst 记的"
    prev_author = tools._CURRENT_AUTHOR
    tools._CURRENT_AUTHOR = chain_label
    prev_state = (_current_depth, _current_chain)
    _current_depth, _current_chain = child_depth, chain
    try:
        # 上下文隔离：全新 messages（react.py 内部构建），不用 Lead 的历史；
        # depth 传给 react——它决定工具表里有没有 delegate（I12 深度公式）。
        # sub_started（v0.10）：本子任务的耗时——与内层 react 的循环耗时
        # 独立成行，嵌套时每层报各层的账
        sub_started = time.monotonic()
        answer = run_react(task, _client, _cfg, _max_iterations,
                           soul=s, depth=child_depth)
    finally:
        tools._CURRENT_AUTHOR = prev_author
        _current_depth, _current_chain = prev_state

    # 会话存档（存档 ≠ 回灌）：任务与结论落库、打上完整派生链标签——
    # 供调试/审计，永不自动回进 Lead 上下文（回传结论是唯一同步点）。
    # 落库失败绝不能连累结论回传（活不能白干）——降级为警告，
    # 让 execute_tool 的收口拿到正常结论而不是"工具执行失败"
    if _session_id:
        try:
            memory.log_message(_session_id, chain_label, "user", task)
            memory.log_message(_session_id, chain_label, "assistant", answer)
        except Exception as e:
            print(f"  [delegate] 警告：SubAgent 过程落库失败（{e}），结论照常回传")

    # v0.17 patch（stocks 冒烟实测）：文案按回传事实分流——触顶占位不是
    # "结论"，屏幕投影不得比事实更乐观（I4 的投影面）
    if answer == BUDGET_EXHAUSTED:
        print(f"  [delegate] SubAgent<{s.name}> 未完成（达迭代上限，"
              f"子任务耗时 {fmt_elapsed(time.monotonic() - sub_started)}），"
              f"失败状态已回传上层的{'>'.join(_current_chain) or 'Lead'}")
    else:
        print(f"  [delegate] SubAgent<{s.name}> 完成"
              f"（子任务耗时 {fmt_elapsed(time.monotonic() - sub_started)}），"
              f"结论已回传上层的{'>'.join(_current_chain) or 'Lead'}")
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
                                       "专家看不到你们之前的对话；目标系统"
                                       "（服务器/集群/仓库等）是什么、是否"
                                       "可达等环境约束要写明，专家无法从"
                                       "对话上下文自行得知",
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

"""执行器（Executor）。

按 plan 顺序执行每个子任务，最后综合所有输出。

执行模型（每个子任务内部）：
1. 构建 system 消息：包含总目标 + 当前任务 + 已完成步骤摘要
2. 进入子循环（最多 max_internal_iter 轮），用 LLM + tools 完成任务
3. 子任务结束条件：LLM 返回无 tool_calls 的纯文本回答

最后再调用一次 LLM，把所有子任务的输出综合成最终回答。
"""

from provider import chat_completion, fit_context
from runtime import build_system_prompt
from tools import TOOL_SCHEMA, execute_tool, parse_tool_arguments


EXECUTOR_SYSTEM = """你是任务执行器。专注于完成当前子任务，可以调用工具辅助。

规则：
- 严格围绕"当前子任务"展开，不要跑题
- 优先用工具获取真实数据，再下结论
- 最终用纯文本回答（不调工具时表示任务完成）
- 子任务完成时，输出应当：简洁、可直接复用、尽量带关键数据
"""


SYNTHESIZER_SYSTEM = """你是综合器。把多个子任务的结果整合成对用户的最终回答。

要求：
- 直接回答用户最初的问题，不要复述"我做了哪些步骤"
- 保留关键数据（数字、URL、文件名等）
- 用中文，结构清晰
"""


def _build_context(goal: str, plan: list[dict], current_id: int) -> str:
    """构造每个子任务的上下文：总目标 + 当前任务 + 已完成步骤摘要。"""
    current = next(t for t in plan if t["id"] == current_id)
    completed = [t for t in plan if t["status"] == "done"]
    pending = [t for t in plan if t["status"] == "pending"]

    ctx = f"【总目标】{goal}\n\n"
    ctx += f"【当前子任务（第 {current_id} / {len(plan)} 步）】{current['task']}\n\n"
    if completed:
        ctx += "【已完成步骤】\n"
        for t in completed:
            output_preview = t.get("output", "(无输出)")[:300]
            ctx += f"  ✓ 步骤 {t['id']}: {t['task']}\n"
            ctx += f"    结果: {output_preview}\n"
    if pending:
        ctx += f"\n【待办步骤】{[t['id'] for t in pending]}（你只需关心当前步骤）\n"
    return ctx


def execute_subtask(
    client,
    cfg,
    goal: str,
    plan: list[dict],
    current_id: int,
    max_internal_iter: int = 5,
) -> str:
    """执行单个子任务，返回该步骤的产出文本。"""
    current = next(t for t in plan if t["id"] == current_id)
    context = _build_context(goal, plan, current_id)

    messages = [
        # build_system_prompt：执行器角色 + 环境注入（日期/工作目录），与
        # agent.py 的 verbose 执行路径共用同一份 EXECUTOR_SYSTEM（修 prompt 漂移）
        {"role": "system", "content": build_system_prompt(EXECUTOR_SYSTEM)},
        {"role": "user", "content": context},
    ]

    for iteration in range(1, max_internal_iter + 1):
        messages = fit_context(cfg, messages)   # 超窗守卫
        response = chat_completion(client, cfg, messages, tools=TOOL_SCHEMA)
        message = response.choices[0].message
        messages.append(message)

        if not message.tool_calls:
            # 空内容兜底：违反 I7（非空回答）的占位文案，标注未完成的步骤号
            return message.content or f"[步骤 {current_id}] 模型返回了空内容"

        # 有工具调用：执行并回填（参数解析防护同 react.py——畸形 JSON
        # 反馈给模型重试，不崩子循环）
        for tool_call in message.tool_calls:
            args, parse_error = parse_tool_arguments(tool_call.function.arguments)
            result = parse_error or execute_tool(tool_call.function.name, args)
            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": result,
            })

    return f"[步骤 {current_id}] 未完成：达到最大内部迭代 {max_internal_iter}"


def synthesize(client, cfg, goal: str, plan: list[dict]) -> str:
    """把所有子任务的输出综合成最终回答。"""
    context = f"用户目标：{goal}\n\n子任务结果汇总：\n"
    for t in plan:
        context += f"\n■ 步骤 {t['id']}: {t['task']}\n"
        context += f"  {t.get('output', '(无输出)')}\n"

    messages = [
        {"role": "system", "content": build_system_prompt(SYNTHESIZER_SYSTEM)},
        {"role": "user", "content": context},
    ]
    messages = fit_context(cfg, messages)   # 超窗守卫
    response = chat_completion(client, cfg, messages, temperature=0.5)
    return response.choices[0].message.content or "（综合器返回了空内容，请重试。）"


def run_plan(client, cfg, goal: str, plan: list[dict]) -> str:
    """按顺序执行 plan 中所有子任务，最后综合。"""
    for subtask in plan:
        subtask["status"] = "in_progress"
        subtask["output"] = execute_subtask(client, cfg, goal, plan, subtask["id"])
        subtask["status"] = "done"
    return synthesize(client, cfg, goal, plan)
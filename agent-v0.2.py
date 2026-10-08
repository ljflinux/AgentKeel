"""Plan-and-Execute Agent（v0.2）。

流程：
1. Planner 把用户目标拆成 3-7 个子任务
2. Executor 逐个执行子任务（每个子任务内部可用工具）
3. Synthesizer 综合所有子任务输出，得到最终回答

和 v0.1 (ReAct) 的区别：
- v0.1：每次 LLM 调用临时决定下一步，规划在脑子里
- v0.2：先把完整计划显式生成出来，再按计划执行
"""
import os

# 必须在所有 print 之前调用
from console import setup_utf8_console
setup_utf8_console()

from dotenv import load_dotenv
from zai import ZhipuAiClient

from planner import create_plan
from executor import run_plan


def load_config():
    load_dotenv()
    api_key = os.getenv("ZHIPUAI_API_KEY")
    model = os.getenv("ZHIPUAI_MODEL", "glm-4-flash")
    if not api_key or api_key == "your-api-key-here":
        raise RuntimeError("请在 .env 中设置 ZHIPUAI_API_KEY（参考 .env.example）")
    return api_key, model


def hr(title: str) -> None:
    print()
    print("─" * 70)
    print(f"  {title}")
    print("─" * 70)


def run_agent(user_input: str, client: ZhipuAiClient, model: str) -> str:
    """Plan-and-Execute 主流程。"""
    hr(f"用户目标: {user_input}")

    # ─── 阶段 1：规划 ───
    hr("阶段 1: Planner — 把目标拆成子任务")
    plan = create_plan(client, model, user_input)
    for t in plan:
        t["status"] = "pending"
        t["output"] = ""
    print(f"  生成 {len(plan)} 个子任务：")
    for t in plan:
        print(f"    {t['id']}. {t['task']}")

    # ─── 阶段 2：执行 ───
    hr("阶段 2: Executor — 按顺序执行每个子任务")
    for subtask in plan:
        print(f"\n>>> 步骤 {subtask['id']}/{len(plan)}: {subtask['task']}")
        subtask["status"] = "in_progress"
        # 直接复用 executor 内部循环
        from executor import execute_subtask, _build_context
        # 这里复用 executor 的实现，但打印更详细
        subtask["output"] = _execute_subtask_verbose(
            client, model, user_input, plan, subtask["id"]
        )
        subtask["status"] = "done"
        output_preview = subtask["output"][:150].replace("\n", " ")
        print(f"    输出: {output_preview}{'...' if len(subtask['output']) > 150 else ''}")

    # ─── 阶段 3：综合 ───
    hr("阶段 3: Synthesizer — 综合所有子任务结果")
    from executor import synthesize
    final = synthesize(client, model, user_input, plan)
    return final


def _execute_subtask_verbose(client, model, goal, plan, current_id, max_iter=5):
    """执行单个子任务，带详细打印。"""
    from executor import _build_context
    from tools import TOOL_SCHEMA, execute_tool

    import json
    context = _build_context(goal, plan, current_id)
    messages = [
        {"role": "system", "content": "你是任务执行器。完成当前子任务，可用工具辅助。"},
        {"role": "user", "content": context},
    ]

    for it in range(1, max_iter + 1):
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=TOOL_SCHEMA,
        )
        message = response.choices[0].message
        messages.append(message)

        if not message.tool_calls:
            return message.content or ""

        for tc in message.tool_calls:
            args = json.loads(tc.function.arguments or "{}")
            print(f"      [iter {it}] tool: {tc.function.name}({args})")
            result = execute_tool(tc.function.name, args)
            print(f"        -> {result[:100]}{'...' if len(result) > 100 else ''}")
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result,
            })

    return f"[步骤 {current_id}] 未完成"


def main():
    api_key, model = load_config()
    client = ZhipuAiClient(api_key=api_key)

    print(f"\n[Agent v0.2 — Plan-and-Execute] model={model}")
    print("[Agent] 输入目标开始，输入 q 退出。\n")

    while True:
        user_input = input("你: ").strip()
        if user_input.lower() in {"q", "quit", "exit"}:
            break
        if not user_input:
            continue

        answer = run_agent(user_input, client, model)
        print(f"\n>>> 最终回答:\n{answer}\n")


if __name__ == "__main__":
    main()
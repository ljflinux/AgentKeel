"""演示 Agent 内部循环：逐步打印 messages 数组、LLM 决策、工具执行。

适合用来理解 agent 的工作流程：
- 每次循环把 assistant 消息追加进 messages
- 有 tool_calls 就执行并以 tool 角色回填
- 没有 tool_calls 就返回 content 作为最终回答
"""
from console import setup_utf8_console
setup_utf8_console()

import json

from provider import create_client, load_provider_config
from tools import TOOL_SCHEMA, execute_tool


def hr(title: str) -> None:
    print()
    print("─" * 70)
    print(f"  {title}")
    print("─" * 70)


def show_messages(messages: list, highlight_last: bool = True) -> None:
    """把 messages 数组格式化打印，便于看清结构。"""
    print(f"  messages 长度 = {len(messages)}")
    start = len(messages) - 1 if highlight_last else 0
    for i, m in enumerate(messages):
        marker = " ← 新增" if i == start and highlight_last else ""

        # 兼容 dict（tool 消息）和 SDK 对象（assistant 消息）
        role = m.get("role") if isinstance(m, dict) else getattr(m, "role", None)
        content = m.get("content") if isinstance(m, dict) else getattr(m, "content", None)
        tool_calls = m.get("tool_calls") if isinstance(m, dict) else getattr(m, "tool_calls", None)
        tool_call_id = m.get("tool_call_id") if isinstance(m, dict) else None

        if role == "tool":
            print(f"  [{i}] role=tool, tool_call_id={(tool_call_id or '')[:18]}..., "
                  f"content={content!r}{marker}")
        elif tool_calls:
            names = [tc.function.name for tc in tool_calls]
            args = [json.loads(tc.function.arguments or "{}") for tc in tool_calls]
            print(f"  [{i}] role={role}, tool_calls={list(zip(names, args))}{marker}")
        else:
            preview = (content[:60] + "…") if content and len(content) > 60 else content
            print(f"  [{i}] role={role}, content={preview!r}{marker}")


def run_agent_traced(user_input: str, client, cfg, max_iterations: int) -> str:
    """与 agent-v0.1.py 同样的循环，但每一步都打印状态。

    教学演示不做窗口裁剪（不调 fit_context），保持 messages 演化完整可见。
    """
    hr(f"用户输入: {user_input!r}")
    messages = [{"role": "user", "content": user_input}]

    show_messages(messages, highlight_last=False)

    for iteration in range(1, max_iterations + 1):
        hr(f"循环第 {iteration} 轮：调用 LLM")
        response = client.chat.completions.create(
            model=cfg.model,
            messages=messages,
            tools=TOOL_SCHEMA,
        )
        message = response.choices[0].message

        print(f"  LLM 返回 finish_reason={response.choices[0].finish_reason}")
        if message.tool_calls:
            for tc in message.tool_calls:
                print(f"    -> 想调用工具: {tc.function.name}"
                      f"{json.loads(tc.function.arguments or '{}')}")
        else:
            preview = (message.content[:80] + "…") if message.content and len(message.content) > 80 else message.content
            print(f"    -> 直接给出回答: {preview!r}")

        # 把 assistant 消息（含 tool_calls 或 content）追加进历史
        messages.append(message)
        print("\n  已把 assistant 消息追加到 messages:")
        show_messages(messages)

        # 没工具调用 → 最终回答
        if not message.tool_calls:
            hr(f"循环结束：LLM 在第 {iteration} 轮给出最终回答")
            return message.content

        # 执行每个工具并以 tool 角色回填
        for tool_call in message.tool_calls:
            args = json.loads(tool_call.function.arguments or "{}")
            result = execute_tool(tool_call.function.name, args)
            print(f"\n  执行工具 {tool_call.function.name}{args} -> {result!r}")
            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": result,
            })
            print(f"  已把 tool 结果追加到 messages:")
            show_messages(messages)

    return "已达最大迭代次数"


def main():
    cfg = load_provider_config()
    client = create_client(cfg)
    print(f"provider={cfg.provider} | model={cfg.model} "
          f"| context_window={cfg.context_window}\n")

    print("=" * 70)
    print("  Demo 1: 触发一次工具调用")
    print("=" * 70)
    answer = run_agent_traced("现在几点了？请用工具查一下", client, cfg, 5)
    print(f"\n>>> 最终回答: {answer}")

    print("\n\n" + "=" * 70)
    print("  Demo 2: 不需要工具的普通问答（一次循环就结束）")
    print("=" * 70)
    answer = run_agent_traced("1+1 等于几？", client, cfg, 5)
    print(f"\n>>> 最终回答: {answer}")


if __name__ == "__main__":
    main()
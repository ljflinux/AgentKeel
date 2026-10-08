"""最小 Agent 循环（v0.3 起走 provider 层，不再绑定智谱 SDK）。

流程：
1. 接收用户输入
2. 调用 LLM
3. 若响应包含 tool_calls，执行工具，把结果追加到消息历史
4. 再次调用 LLM
5. 重复直到 LLM 返回纯文本回答，或达到 MAX_ITERATIONS

v0.3 变化：
- client 由 provider 层按 .env 配置创建（OpenAI 兼容协议，换厂商只改配置）
- 每次调用 LLM 前过一遍上下文窗口守卫（fit_context）
"""
import json
import os

# 必须在所有 print 之前调用
from console import setup_utf8_console
setup_utf8_console()

from provider import create_client, fit_context, load_provider_config
from tools import TOOL_SCHEMA, execute_tool


def run_agent(user_input: str, client, cfg, max_iterations: int) -> str:
    """运行 Agent 循环，返回最终回答。"""
    messages = [{"role": "user", "content": user_input}]

    for iteration in range(1, max_iterations + 1):
        messages = fit_context(cfg, messages)   # 超窗守卫：必要时滑动裁剪
        response = client.chat.completions.create(
            model=cfg.model,
            messages=messages,
            tools=TOOL_SCHEMA,
        )
        message = response.choices[0].message

        messages.append(message)

        if not message.tool_calls:
            return message.content

        print(f"  [iter {iteration}] tool_calls: "
              f"{[tc.function.name for tc in message.tool_calls]}")
        for tool_call in message.tool_calls:
            args = json.loads(tool_call.function.arguments or "{}")
            result = execute_tool(tool_call.function.name, args)
            print(f"    -> {tool_call.function.name}{args} = {result}")
            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": result,
            })

    return "已达最大迭代次数，Agent 未给出最终回答。"


def main():
    cfg = load_provider_config()
    client = create_client(cfg)
    max_iter = int(os.getenv("MAX_ITERATIONS", "10"))

    print(f"[Agent] provider={cfg.provider} | model={cfg.model} "
          f"| context_window={cfg.context_window}")
    print("[Agent] 输入内容开始对话，输入 q 退出。\n")

    while True:
        user_input = input("你: ").strip()
        if user_input.lower() in {"q", "quit", "exit"}:
            break
        if not user_input:
            continue

        answer = run_agent(user_input, client, cfg, max_iter)
        print(f"\nAgent: {answer}\n")


if __name__ == "__main__":
    main()

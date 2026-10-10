"""Plan-and-Execute Agent（v0.2 三阶段流程，v0.3 起走 provider 层）。

流程：
1. Planner 把用户目标拆成 3-7 个子任务
2. Executor 逐个执行子任务（每个子任务内部可用工具）
3. Synthesizer 综合所有子任务输出，得到最终回答

和 v0.1 (ReAct) 的区别：
- v0.1：每次 LLM 调用临时决定下一步，规划在脑子里
- v0.2：先把完整计划显式生成出来，再按计划执行

v0.3 变化：
- client 与配置由 provider 层创建，各阶段签名统一为 (client, cfg, ...)
- 子任务执行循环接入上下文窗口守卫（fit_context）

v0.4 变化：
- 各阶段 system prompt 统一走 runtime.build_system_prompt（角色 + 环境注入，
  含当前日期/工作目录）；verbose 执行路径复用 EXECUTOR_SYSTEM，修复 prompt 漂移
- 作为独立入口保留：统一入口（Router 自动派发）见 main.py
"""

# 必须在所有 print 之前调用
from console import setup_utf8_console
setup_utf8_console()

from executor import EXECUTOR_SYSTEM, _build_context, synthesize
from planner import create_plan
from provider import chat_completion, create_client, fit_context, load_provider_config
from runtime import build_system_prompt
from tools import TOOL_SCHEMA, execute_tool, parse_tool_arguments


def hr(title: str) -> None:
    print()
    print("─" * 70)
    print(f"  {title}")
    print("─" * 70)


def run_agent(user_input: str, client, cfg, history: list[dict] | None = None) -> str:
    """Plan-and-Execute 主流程。

    history（v0.7）：--resume 恢复的历史问答（user/assistant 列表）。
    plan 内核的消费点在 Planner——历史作为规划参考上下文，而不是
    逐条重放进执行循环（Executor 每个子任务本就从目标独立推导）。
    """
    hr(f"用户目标: {user_input}")

    # ─── 阶段 1：规划 ───
    hr("阶段 1: Planner — 把目标拆成子任务")
    plan = create_plan(client, cfg, user_input, history=history)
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
        # 复用 executor 的上下文构建，但打印更详细
        subtask["output"] = _execute_subtask_verbose(
            client, cfg, user_input, plan, subtask["id"]
        )
        subtask["status"] = "done"
        output_preview = subtask["output"][:150].replace("\n", " ")
        print(f"    输出: {output_preview}{'...' if len(subtask['output']) > 150 else ''}")

    # ─── 阶段 3：综合 ───
    hr("阶段 3: Synthesizer — 综合所有子任务结果")
    return synthesize(client, cfg, user_input, plan)


def _execute_subtask_verbose(client, cfg, goal, plan, current_id, max_iter=5):
    """执行单个子任务，带详细打印。"""
    context = _build_context(goal, plan, current_id)
    messages = [
        # 复用 executor.EXECUTOR_SYSTEM——v0.3 之前这里是一份弱化手抄副本
        #（丢了全部规则），是 SPEC §11 prompt 漂移问题的实锤，v0.4 修复
        {"role": "system", "content": build_system_prompt(EXECUTOR_SYSTEM)},
        {"role": "user", "content": context},
    ]

    for it in range(1, max_iter + 1):
        messages = fit_context(cfg, messages)   # 超窗守卫
        # v0.5 F1 收口补漏：这里此前还是裸 SDK 调用（长任务断连会崩穿
        # 独立入口）——统一走 provider.chat_completion（进度/重试/翻译）
        response = chat_completion(client, cfg, messages, tools=TOOL_SCHEMA)
        message = response.choices[0].message
        messages.append(message)

        if not message.tool_calls:
            return message.content or f"[步骤 {current_id}] 模型返回了空内容"

        for tc in message.tool_calls:
            args, parse_error = parse_tool_arguments(tc.function.arguments)
            result = parse_error or execute_tool(tc.function.name, args)
            print(f"      [iter {it}] tool: {tc.function.name}({args})")
            print(f"        -> {result[:100]}{'...' if len(result) > 100 else ''}")
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result,
            })

    return f"[步骤 {current_id}] 未完成"


def main():
    cfg = load_provider_config()
    client = create_client(cfg)

    print(f"\n[Agent v0.4 — Plan-and-Execute] provider={cfg.provider} "
          f"| model={cfg.model} | context_window={cfg.context_window}")
    print("[Agent] 输入目标开始，输入 q 退出。\n")

    while True:
        user_input = input("你: ").strip()
        if user_input.lower() in {"q", "quit", "exit"}:
            break
        if not user_input:
            continue

        answer = run_agent(user_input, client, cfg)
        print(f"\n>>> 最终回答:\n{answer}\n")


if __name__ == "__main__":
    main()

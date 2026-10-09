"""AgentClaw 统一入口（v0.4）——单一 REPL + Router 自动派发双内核。

v0.4 之前的形态：agent-v0.1.py（ReAct）与 agent.py（Plan-and-Execute）是
两个独立入口，用户必须自己选对。v0.4 起统一到这里：每条输入先过 Router
判断范式，再派发给对应内核——用户只管提问，不再关心执行范式。

派发逻辑：
    decision = route(输入)          # M0 启发式，拿不准升级 M1 LLM 判别
    mode == "react" → react.run_react()        # 推理-行动循环（原 v0.1）
    mode == "plan"  → agent.run_agent()        # 规划-执行三阶段（原 v0.2）

可观测性（SPEC §17）：每轮把路由决策（mode + reason）打印出来——reason
是未来路由准确率评测的标注素材，先从控制台日志起步。

历史入口保留：agent-v0.1.py / agent.py 仍可独立运行，用于教学对照
（"没有 Router 时用户自己选范式"正是 v0.4 存在理由的反衬）。
"""
import os

# 必须在所有 print 之前调用
from console import setup_utf8_console
setup_utf8_console()

from agent import run_agent as run_plan_flow     # Plan-and-Execute 三阶段
import subagent                                  # SubAgent 派生（v0.6）
from provider import (LLMUnavailableError, create_client,
                      load_provider_config)
from react import run_react                      # ReAct 推理-行动循环
from router import route


def main():
    cfg = load_provider_config()
    client = create_client(cfg)
    max_iter = int(os.getenv("MAX_ITERATIONS", "10"))

    # v0.6：SubAgent 共享运行时注入 + delegate 工具注册（幂等）。
    # 注册后 Lead 的工具表多出 delegate——"一套环境，多种认知角色"
    subagent.set_context(client, cfg, max_iter)
    subagent.register()

    print(f"[Agent v0.6 — Router] provider={cfg.provider} | model={cfg.model} "
          f"| context_window={cfg.context_window}")
    if not os.getenv("AGENT_WORKSPACE"):
        # 沙箱缺失警告：write_file 将可写任意路径（tools.py 的
        # _ensure_in_workspace 在 WORKSPACE_ROOT 为空时直接放行）
        print("[警告] 未设置 AGENT_WORKSPACE：文件工具没有沙箱边界，"
              "建议在 .env 中配置（示例见 .env.example）。")
    print("[Agent] 输入任务开始，输入 q 退出。范式由 Router 自动选择。\n")

    while True:
        try:
            user_input = input("你: ").strip()
        except EOFError:
            # 管道喂入结束（printf ... | python main.py）不再裸 traceback
            print("\n[Agent] 输入结束，退出。")
            break
        except KeyboardInterrupt:
            print("\n[Agent] 收到 Ctrl+C，退出。")
            break
        if user_input.lower() in {"q", "quit", "exit"}:
            break
        if not user_input:
            continue

        # ── 路由：每条输入判一次（消息级粒度，会话级锁定待实测）──
        decision = route(user_input, client, cfg)
        print(f"[router] mode={decision.mode} | {decision.reason}")

        # ── 派发：两个内核签名不同，各按各的方式调 ──
        # F1 修复：LLM 断连/超时多次重试仍失败时，provider 层抛
        # LLMUnavailableError——在这里兜住，打印报错并回到提示符，
        # REPL 继续活着（此前异常会直接崩穿整个程序）
        try:
            if decision.mode == "plan":
                answer = run_plan_flow(user_input, client, cfg)
            else:
                answer = run_react(user_input, client, cfg, max_iter)
        except LLMUnavailableError as e:
            answer = str(e)
        except KeyboardInterrupt:
            # 任务执行中的 Ctrl+C = 取消本轮，不是退出整个 REPL
            print("\n[Agent] 本轮任务已取消（Ctrl+C）。")
            continue

        print(f"\nAgent: {answer}\n")


if __name__ == "__main__":
    main()

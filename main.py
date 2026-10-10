"""AgentClaw 统一入口（v0.4 建立，v0.7 加记忆与会话延续）。

统一 REPL + Router 自动派发双内核：每条输入先过 Router 判断范式
（react / plan），再派发给对应内核——用户只管提问，不关心执行范式。

v0.7 变化（素材库 5.3 记忆系统 M1-M4 + 多角色记忆协调）：
- 会话延续（M1）：每轮问答落库，--resume <session_id> 重放历史进
  react / planner 的上下文——messages 全量重放机制天然支持跨会话
- 热记忆注入（M3）：偏好类长期记忆随启动进 system prompt（runtime 层）
- 退出归档（M4）：REPL 结束时一次 LLM 调用把对话压成摘要存库——
  与 5.2 的 L3 compaction 共享技术
- 存档 ≠ 回灌（多角色协调不变量）：落库是全量的（含 SubAgent 过程，
  agent 列标记来源），重放只取 lead 侧 QA 骨架

可观测性（SPEC §17）：每轮打印路由决策（mode + reason）——reason 是
未来路由准确率评测的标注素材。

历史入口保留：agent-v0.1.py / agent.py 仍可独立运行，用于教学对照。
"""
import argparse
import os
import uuid

# 必须在所有 print 之前调用
from console import setup_utf8_console
setup_utf8_console()

from agent import run_agent as run_plan_flow     # Plan-and-Execute 三阶段
import memory                                    # v0.7：记忆层
import subagent                                  # SubAgent 派生（v0.6）
from provider import (LLMUnavailableError, chat_completion, create_client,
                      load_provider_config)
from react import run_react                      # ReAct 推理-行动循环
from router import route

# M4 归档时喂给摘要模型的最大原文长度——QA 可能很多轮，硬性截断保证
# 摘要调用本身不撞窗口（真超长场景的完整方案是 5.2 L3 运行中压缩，
# v0.7 只做会话结束的一次性归档）
ARCHIVE_SOURCE_LIMIT = 6000


def archive_session(client, cfg, session_id: str) -> None:
    """把本会话的问答压缩成摘要存库（M4 会话归档）。

    归档是增值功能：任何失败（LLM 断连、DB 写坏）只打印警告，
    绝不影响退出流程——REPL 存活是底线，退出干净是礼貌。
    """
    try:
        n = memory.session_message_count(session_id)
        if n == 0:
            return   # 空会话（启动就退出）不值得一次 LLM 调用
        history = memory.load_messages(session_id)
        lines = [f"{'用户' if m['role'] == 'user' else 'Agent'}: {m['content']}"
                 for m in history]
        source = "\n".join(lines)[:ARCHIVE_SOURCE_LIMIT]
        response = chat_completion(
            client, cfg,
            messages=[
                {"role": "system",
                 "content": "你是对话归档员。把用户与 Agent 的对话压缩成一段"
                            "200 字以内的摘要：保留用户的目标、关键决定、"
                            "涉及的环境事实（如服务器系统、路径）和未完成事项。"
                            "只输出摘要正文。"},
                {"role": "user", "content": source},
            ],
            temperature=0.2,
        )
        summary = (response.choices[0].message.content or "").strip()
        if summary:
            memory.save_summary(session_id, summary)
            print(f"[Agent] 会话 {session_id} 已归档（{n} 条消息 → 摘要存库）。")
    except Exception as e:
        print(f"[Agent] 会话归档失败（不影响退出）：{e}")


def main():
    parser = argparse.ArgumentParser(description="AgentClaw 统一入口")
    parser.add_argument("--resume", metavar="SESSION_ID", default=None,
                        help="恢复指定会话（重放历史问答后继续对话）")
    args = parser.parse_args()

    cfg = load_provider_config()
    client = create_client(cfg)
    max_iter = int(os.getenv("MAX_ITERATIONS", "10"))

    # v0.7：记忆库初始化（幂等建表）。失败只警告不阻断——记忆是增值
    # 功能，remember/recall 各自的 try/except 会把后续失败转为工具文案
    try:
        memory.init_db()
    except Exception as e:
        print(f"[警告] 记忆库初始化失败（{e}），本会话记忆功能不可用。")

    # 会话标识：新建用短 uuid；--resume 校验存在性，不存在的 id 回退新会话
    #（静默接受会制造"恢复成功"的假象——显式告知才是诚实失败）
    if args.resume:
        if memory.session_exists(args.resume):
            session_id = args.resume
        else:
            print(f"[Agent] 未找到会话 {args.resume}，将开启新会话。")
            session_id = uuid.uuid4().hex[:8]
    else:
        session_id = uuid.uuid4().hex[:8]

    # v0.6：SubAgent 共享运行时注入 + delegate 工具注册（幂等）。
    # v0.7：session_id 一并注入——delegate 据此把 SubAgent 过程落库存档
    subagent.set_context(client, cfg, max_iter, session_id=session_id)
    subagent.register()

    print(f"[Agent v0.7 — Router] provider={cfg.provider} | model={cfg.model} "
          f"| context_window={cfg.context_window} | session={session_id}")
    if not os.getenv("AGENT_WORKSPACE"):
        # 沙箱缺失警告：write_file 将可写任意路径（tools.py 的
        # _ensure_in_workspace 在 WORKSPACE_ROOT 为空时直接放行）
        print("[警告] 未设置 AGENT_WORKSPACE：文件工具没有沙箱边界，"
              "建议在 .env 中配置（示例见 .env.example）。")
    print("[Agent] 输入任务开始，输入 q 退出。范式由 Router 自动选择。\n")

    # M1 会话延续：--resume 时把历史 QA 重放进内核上下文。react 逐条
    # 重放；plan 作为 Planner 的参考上下文（见 agent.run_agent）
    history = memory.load_messages(session_id) if args.resume else []
    if history:
        print(f"[Agent] 已恢复会话 {session_id}（{len(history)} 条历史消息）。\n")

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
                answer = run_plan_flow(user_input, client, cfg, history=history)
            else:
                answer = run_react(user_input, client, cfg, max_iter,
                                   history=history)
        except LLMUnavailableError as e:
            answer = str(e)
        except KeyboardInterrupt:
            # 任务执行中的 Ctrl+C = 取消本轮，不是退出整个 REPL；
            # 半截对话不落库（落库点在下面的成功路径上）
            print("\n[Agent] 本轮任务已取消（Ctrl+C）。")
            continue

        print(f"\nAgent: {answer}\n")

        # M1 落库：问答骨架逐条进 messages 表（agent='lead'）。
        # Ctrl+C 取消的轮次走不到这里——存档里只有完整问答
        try:
            memory.log_message(session_id, "lead", "user", user_input)
            memory.log_message(session_id, "lead", "assistant", answer)
        except Exception as e:
            print(f"[警告] 会话落库失败：{e}")

        # 本轮问答并入 history——同会话内后续轮次立刻可见（不必等重启）
        history = history + [
            {"role": "user", "content": user_input},
            {"role": "assistant", "content": answer},
        ]

    # M4：退出前归档（EOF / q / Ctrl+C 三个出口汇合于此）
    archive_session(client, cfg, session_id)


if __name__ == "__main__":
    main()

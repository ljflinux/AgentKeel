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

import itertools   # v0.18：工具调用序号的共享计数器（跨子任务连续）
import time        # v0.18：tool_call_finished 的 duration_ms（react 同款口径）
from executor import EXECUTOR_SYSTEM, _build_context, synthesize
from planner import create_plan
import react   # v0.17 patch：BUDGET_NUDGE 共享常量（收尾提示单一事实源）
from provider import chat_completion, create_client, fit_context, load_provider_config
from runtime import build_system_prompt
from tools import TOOL_SCHEMA, execute_tool, parse_tool_arguments


def hr(title: str) -> None:
    print()
    print("─" * 70)
    print(f"  {title}")
    print("─" * 70)


def run_agent(user_input: str, client, cfg, history: list[dict] | None = None,
              max_iter: int = 20,
              emitter=None, cancel_check=None) -> str | None:
    """Plan-and-Execute 主流程。

    history（v0.7）：--resume 恢复的历史问答（user/assistant 列表）。
    plan 内核的消费点在 Planner——历史作为规划参考上下文，而不是
    逐条重放进执行循环（Executor 每个子任务本就从目标独立推导）。

    max_iter（v0.17 patch，素材库 5.10.8）：每个子任务的执行预算，由
    入口 run_turn 传入（与 react 同一份 effective cap）——此前本内核
    自设 5 轮且入口没传，react 吃到的 v0.13.1 预算修复（10→20）一样
    都没享受到，live 翻车四个子任务全部触顶后对齐。

    emitter（v0.18，Task 6）：非 None = web 事件模式：按 emitter(type_,
    data) 发粗粒度事件（phase_started / plan_created / step_started /
    step_finished / message_done，子任务内部工具层另有
    tool_call_started / finished）。与 react 不同：本内核 LLM 调用
    不走流式（spec §11），没有 message_delta——子任务内部的逐字输出
    不外发。None = CLI 行为一字不变（零事件）
    cancel_check（v0.18，Task 6）：协作式取消探针，两处边界各问一次
    ——本循环的步骤间检查点（命中 → 当前子任务标 cancelled 并返回
    None）与 _execute_subtask_verbose 的工具循环头（命中 → 返回
    None，层层短路）。取消路径绝不发 message_done
    """
    counter = itertools.count(1)     # 工具调用序号（跨步骤连续）

    def _emit(type_, data):
        if emitter is not None:
            emitter(type_, data)

    hr(f"用户目标: {user_input}")

    # ─── 阶段 1：规划 ───
    hr("阶段 1: Planner — 把目标拆成子任务")
    _emit("phase_started", {"phase": "planning"})
    plan = create_plan(client, cfg, user_input, history=history)
    for t in plan:
        t["status"] = "pending"
        t["output"] = ""
    print(f"  生成 {len(plan)} 个子任务：")
    for t in plan:
        print(f"    {t['id']}. {t['task']}")
    _emit("plan_created", {"steps": [{"id": t["id"], "task": t["task"]}
                                     for t in plan]})

    # ─── 阶段 2：执行 ───
    hr("阶段 2: Executor — 按顺序执行每个子任务")
    for subtask in plan:
        # 步骤间取消检查点（v0.18，spec §6）：上一子任务收尾、下一子
        # 任务未启动的缝隙里问一次——命中则当前子任务标 cancelled 并
        # 整体返回 None（synthesize 不再执行，message_done 不发）
        if cancel_check is not None and cancel_check():
            subtask["status"] = "cancelled"
            return None
        print(f"\n>>> 步骤 {subtask['id']}/{len(plan)}: {subtask['task']}")
        subtask["status"] = "in_progress"
        _emit("step_started", {"id": subtask["id"], "task": subtask["task"]})
        # 复用 executor 的上下文构建，但打印更详细
        subtask["output"] = _execute_subtask_verbose(
            client, cfg, user_input, plan, subtask["id"], max_iter=max_iter,
            emitter=emitter, cancel_check=cancel_check, counter=counter
        )
        if subtask["output"] is None:
            # 步骤内取消（_execute 只在取消时返回 None，见其 docstring）
            # ——同款短路：标 cancelled、返回 None、不发 message_done
            subtask["status"] = "cancelled"
            return None
        subtask["status"] = "done"
        _emit("step_finished", {"id": subtask["id"], "status": "done"})
        output_preview = subtask["output"][:150].replace("\n", " ")
        print(f"    输出: {output_preview}{'...' if len(subtask['output']) > 150 else ''}")

    # ─── 阶段 3：综合 ───
    hr("阶段 3: Synthesizer — 综合所有子任务结果")
    _emit("phase_started", {"phase": "synthesizing"})
    answer = synthesize(client, cfg, user_input, plan)
    _emit("message_done", {"text": answer})
    return answer


def _execute_subtask_verbose(client, cfg, goal, plan, current_id, max_iter=20,
                             emitter=None, cancel_check=None, counter=None):
    """执行单个子任务，带详细打印。

    max_iter 默认 20（v0.17 patch 对齐 react 入口默认，旧值 5 = 翻车
    现场）；剩 3 轮注入一次收尾提示——react.BUDGET_NUDGE 共享常量，
    v0.13.1 机制的 plan 内核补课。

    v0.18 注入（Task 6，形态同 react Task 5(f) 的工具层）：
    - emitter：非 None 时发工具层事件（tool_call_started /
      tool_call_finished）；主流程粗粒度事件由 run_agent 发
    - cancel_check：工具循环头部检查点，命中即 return None——**None
      是本函数唯一的取消出口**（正常路径要么返回子任务结论文本、
      要么返回"[步骤 n] 未完成"占位，都不会是 None），run_agent 据此
      把 None 判读为"步骤内取消"并短路后续步骤
    - counter：run_agent 传入的共享 itertools.count(1)——工具调用序号
      跨子任务连续（对照 react 的 turn 内计数，同一轮 GUI 会话里
      call_index 不重号）；None 时本地自建（直调兼容——守卫套件
      test_plan_kernel_offline.py 直调本函数不带 counter）
    """
    context = _build_context(goal, plan, current_id)
    messages = [
        # 复用 executor.EXECUTOR_SYSTEM——v0.3 之前这里是一份弱化手抄副本
        #（丢了全部规则），是 SPEC §11 prompt 漂移问题的实锤，v0.4 修复
        {"role": "system", "content": build_system_prompt(EXECUTOR_SYSTEM)},
        {"role": "user", "content": context},
    ]

    def _emit(type_, data):
        if emitter is not None:
            emitter(type_, data)

    if counter is None:   # 直调兼容：本地计数器（序号在本子任务内仍单调）
        counter = itertools.count(1)

    nudged = False   # 收尾提示只注入一次（react 同款）
    for it in range(1, max_iter + 1):
        messages = fit_context(cfg, messages)   # 超窗守卫
        # v0.17 patch（素材库 5.10.8）：剩 3 轮注入收尾提示——文案共享
        # react.BUDGET_NUDGE（单一事实源），守卫与 react 一致（小 cap 豁免）
        if not nudged and max_iter > 5 and max_iter - it + 1 <= 3:
            messages.append({"role": "user", "content": react.BUDGET_NUDGE})
            nudged = True
            print("  [budget] 迭代预算剩 3 轮，已注入收尾提示")
        # v0.5 F1 收口补漏：这里此前还是裸 SDK 调用（长任务断连会崩穿
        # 独立入口）——统一走 provider.chat_completion（进度/重试/翻译）。
        # v0.18 注明：plan 内核不改流式（spec §11——子任务内部的逐字
        # 输出不外发，emitter 在场也只有工具层事件，无 message_delta）
        response = chat_completion(client, cfg, messages, tools=TOOL_SCHEMA)
        message = response.choices[0].message
        messages.append(message)

        if not message.tool_calls:
            return message.content or f"[步骤 {current_id}] 模型返回了空内容"

        for tc in message.tool_calls:
            # 协作式取消检查点（v0.18，spec §6，react 工具循环同款位置）
            # ：命中即 return None——本函数唯一的 None 出口（见 docstring）
            if cancel_check is not None and cancel_check():
                return None
            call_index = next(counter)
            t0 = time.monotonic()
            # 参数解析防护：畸形/截断的 JSON 不崩循环，作为 tool 结果反馈给模型
            args, parse_error = parse_tool_arguments(tc.function.arguments)
            if parse_error:
                result = parse_error
            else:
                # started 先于执行发射：arguments 是模型原始入参（"模型
                # 发起的调用"口径，react 同款注释）——本内核工具循环没有
                # 扩展改写钩子（extensions.transform 只在 react 侧），
                # started/finished 就地包住 execute_tool 即可
                _emit("tool_call_started", {"call_index": call_index,
                                            "name": tc.function.name,
                                            "arguments": args})
                result = execute_tool(tc.function.name, args)
                # ok 判据是前缀启发（v0.18，react 同款五前缀元组）——如实
                # 描述覆盖面，别当完备判定：可靠命中的只有两族——确定性
                # 拒绝（"错误："未知工具/无权、"[安全拦截]"内核危险命令
                # 层、"[扩展拦截]"、确认门"用户拒绝"）与 execute_tool 外
                # 层包装（"工具 … 执行失败"）；各工具自捕异常的"××失败："
                # 族不命中前缀 → 运行期失败在面板上假绿（ok=True）。误报
                # 只影响面板颜色，不影响回模型的事实（result 原样回传）；
                # 归一化收口挂账 Task 14
                _emit("tool_call_finished", {
                    "call_index": call_index, "name": tc.function.name,
                    "ok": not result.startswith(
                        ("错误", "[安全拦截]", "[扩展拦截]", "用户拒绝", "工具 ")),
                    "duration_ms": int((time.monotonic() - t0) * 1000),
                    "result": result})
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

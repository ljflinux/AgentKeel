"""plan 内核离线单测——v0.17 patch（石家庄→保定出差查询翻车的三修）。

背景（素材库 5.10.8）：plan 内核自 v0.2 起零测试覆盖——react 内核吃到的
每项修复（v0.13.1 预算 10→20、收尾提示、v0.17 诚实信号包）plan 内核一样
都没吃到，直到 live 翻车四个子任务全部 5 轮触顶、零交付才现形。本套件是
plan 内核的第一份覆盖，三件事：

- 修 A 预算链：main.run_turn 的 max_iter 此前只传 react（main.py react
  分支传了、plan 分支没传），executor/verbose 执行器各自硬编码 5 轮——
  修后 run_plan_flow 接收入口 cap，两个执行器默认对齐 20
- 修 B 综合器提示：SYNTHESIZER_SYSTEM 此前没有"步骤未完成"的处理指引，
  live 实测模型在无工具的纯文本阶段幻觉 delegate（M3.1 原生 tool_call
  格式泄漏成乱码）——修后明示"如实转达、不编造、不调不存在的工具"
- 修 C 收尾提示：react 的剩 3 轮注入（v0.13.1）此前不进 executor 循环
  ——修后文案提为 react.BUDGET_NUDGE 共享常量，两个执行器同款注入

测试纪律（v16 同款）：假客户端按剧本响应，不摸真实 LLM；工具用 list_dir
（read 级免确认门）；本文件不摸面板/记忆库，裸跑安全。

运行：python tests/test_plan_kernel_offline.py（全部通过打印 ALL PASS）
"""
import contextlib
import inspect
import io
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent
import executor
import main as main_mod
from agent import _execute_subtask_verbose

_CFG = SimpleNamespace(provider="test", model="fake",
                       context_window=100_000, timeout=None)

_PLAN = [{"id": 1, "task": "查询测试数据", "status": "in_progress",
          "output": ""}]


def _response_of(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _tool_call_msg(name: str, arguments: str):
    call = SimpleNamespace(id="call_1",
                           function=SimpleNamespace(name=name,
                                                    arguments=arguments))
    return _response_of(SimpleNamespace(tool_calls=[call], content=None))


def _final(content: str):
    return _response_of(SimpleNamespace(tool_calls=None, content=content))


def _fake_client(script, calls: list | None = None):
    """假客户端：按剧本顺序响应（v09 套件同款）。"""
    def create(**kwargs):
        if calls is not None:
            calls.append(kwargs)
        return script.pop(0)
    return SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create)))


# ── 修 A：预算链对齐入口 cap ─────────────────────────────────────────

def test_executor_budget_follows_entry_cap():
    """执行器预算跟随入口：main 把 max_iter 只传给 react 的历史到此为止
    ——plan 分支现在同样传；两个执行器默认 20（旧值 5 = 翻车现场）。

    行为断言：cap=20 时循环吃满 20 轮（19 轮工具 + 第 20 轮出文本）。
    旧代码 5 轮即返回"未完成"，剧本第 6 项根本轮不到——红态实证。"""
    calls = []
    script = [_tool_call_msg("list_dir", '{"path": "."}')
              for _ in range(19)] + [_final("步骤完成：已查到数据")]
    client = _fake_client(script, calls)
    with contextlib.redirect_stdout(io.StringIO()):
        answer = _execute_subtask_verbose(client, _CFG, "总目标", _PLAN, 1,
                                          max_iter=20)
    assert answer == "步骤完成：已查到数据", answer
    assert len(calls) == 20, f"应吃满 20 轮，实际 {len(calls)}"


def test_executor_budget_default_aligned():
    """默认值对齐（静态 pin，显式契约事件）：两个执行器的默认 cap 与
    react 入口默认 20 一致；run_agent 有 max_iter 参数且 main 的 plan
    分支真的把 max_iter 传了进去（翻车的直接病灶就是这一处漏传）。"""
    assert (inspect.signature(agent._execute_subtask_verbose)
            .parameters["max_iter"].default) == 20
    assert (inspect.signature(executor.execute_subtask)
            .parameters["max_internal_iter"].default) == 20
    assert "max_iter" in inspect.signature(agent.run_agent).parameters
    src = inspect.getsource(main_mod.run_turn)
    # v0.18 Task 7：plan 分支派发行追加 emitter/cancel_check 透传后拆成
    # 多行——旧的单行字面量在加了任何新参数后都不可能再连续出现，pin
    # 改为空白归一化后匹配（意图不变：入口 cap 必须真传；顺带把 v0.18
    # 的透传参数也钉进契约）
    flat = " ".join(src.split())
    assert ("run_plan_flow(user_input, client, cfg, history=history,"
            " max_iter=max_iter, emitter=emitter,"
            " cancel_check=cancel_check)") in flat, "plan 分支未传入口 cap"


def test_executor_small_cap_unchanged():
    """零漂移守卫：显式传小 cap 的行为不变（3 轮耗尽返回未完成声明）。
    旧代码本就绿——钉住显式参数路径没被默认值改动波及。"""
    script = [_tool_call_msg("list_dir", '{"path": "."}')
              for _ in range(4)] + [_final("不该到达")]
    client = _fake_client(script)
    with contextlib.redirect_stdout(io.StringIO()):
        answer = _execute_subtask_verbose(client, _CFG, "总目标", _PLAN, 1,
                                          max_iter=3)
    assert "未完成" in answer, answer


# ── 修 B：综合器的失败转达指引 ───────────────────────────────────────

def test_synthesizer_prompt_handles_incomplete_steps():
    """SYNTHESIZER_SYSTEM 必须教"步骤未完成怎么办"：如实转达、不编造、
    不尝试调用不存在的工具——live 实测没有这条指引时，模型在无工具的
    纯文本阶段幻觉 delegate 补救（原生格式泄漏成乱码）。"""
    s = executor.SYNTHESIZER_SYSTEM
    assert "未完成" in s, "缺未完成步骤的处理指引"
    assert "编造" in s, "缺不编造数据的要求"
    assert "工具" in s, "缺不调用不存在工具的提醒"


# ── 修 C：执行器循环注入收尾提示 ─────────────────────────────────────

def test_executor_budget_nudge_injected():
    """剩 3 轮注入一次收尾提示（react 同款）：cap=20 时第 18 轮的
    LLM 输入里应有〔预算提示〕user 消息——旧代码 executor 循环无此
    机制，红态实证。文案共享 react.BUDGET_NUDGE（单一事实源）。"""
    calls = []
    # 17 轮工具（第 17 轮执行后剩 3 轮）→ 第 18 次调用时提示已在输入里
    # → 剧本第 18 项让模型收尾，循环结束
    script = [_tool_call_msg("list_dir", '{"path": "."}')
              for _ in range(17)] + [_final("收尾：直接给结论")]
    client = _fake_client(script, calls)
    with contextlib.redirect_stdout(io.StringIO()):
        _execute_subtask_verbose(client, _CFG, "总目标", _PLAN, 1,
                                 max_iter=20)
    seen = calls[17]["messages"]          # 第 18 次调用的完整输入
    nudges = [m for m in seen
              if isinstance(m, dict) and m.get("role") == "user"
              and "预算提示" in str(m.get("content", ""))]
    assert nudges, "第 18 轮输入缺收尾提示"
    assert "写文件" in nudges[0]["content"], "提示文案缺具体禁止动词"


def test_budget_nudge_constant_shared():
    """文案单一事实源：react.BUDGET_NUDGE 常量存在，且两个执行器源码
    引用同一常量（复制文案会让两处漂移——v0.4 prompt 漂移问题的预防针）。"""
    import react
    assert "写文件" in react.BUDGET_NUDGE
    assert "react.BUDGET_NUDGE" in inspect.getsource(agent), "agent 未引用共享常量"
    assert "react.BUDGET_NUDGE" in inspect.getsource(executor), "executor 未引用共享常量"


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    for fn in fns:
        try:
            fn()
        except Exception:
            print(f"  FAIL {fn.__name__}")
            raise
        print(f"  PASS {fn.__name__}")
    print(f"ALL PASS ({len(fns)} tests)")

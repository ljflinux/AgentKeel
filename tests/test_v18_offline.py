"""v0.18 GUI M1 离线单测——事件总线/Spinner 门/流式/审批缝/内核事件序列 pin。

对应 spec docs/superpowers/specs/2026-11-11-gui-m1-design.md §4。

运行：PYTHONUTF8=1 python -m pytest tests/test_v18_offline.py -v
（pytest 专用：monkeypatch/tmp_path/capsys 夹具驱动，无 __main__ 直跑——
带夹具参数的测试函数无法无参调用，与既有套件的直跑壳不同，docstring 如实声明）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import console
import events
from events import EventBus, Subscriber

def test_seq_monotonic_and_envelope():
    bus = EventBus()
    seqs = [bus.publish("message_delta", {"text": "a"}),
            bus.publish("message_delta", {"text": "b"}),
            bus.publish("turn_done", {})]
    assert seqs == [1, 2, 3]
    buf = bus.replay(since=0)
    assert [e["seq"] for e in buf] == [1, 2, 3]
    for e in buf:
        assert set(e) == {"type", "seq", "ts", "data"}
        assert e["ts"]   # ISO 时间戳非空

def test_subscribe_replay_then_live():
    bus = EventBus()
    bus.publish("turn_started", {})
    bus.publish("message_delta", {"text": "a"})
    no_replay = bus.subscribe()               # 无位点：不重放（首连走 /api/state 重建，spec §8.2）
    assert no_replay.queue.empty()
    sub = bus.subscribe(last_seq=0)           # 全量重放：位点 0 = 从头
    got = [sub.queue.get_nowait() for _ in range(2)]
    assert [e["seq"] for e in got] == [1, 2]
    bus.publish("message_done", {"text": "x"})   # live
    assert sub.queue.get_nowait()["seq"] == 3
    # 带位点订阅：只重放位点之后的
    bus2 = EventBus()
    bus2.publish("a", {}); bus2.publish("b", {}); bus2.publish("c", {})
    sub2 = bus2.subscribe(last_seq=2)
    assert sub2.queue.get_nowait()["seq"] == 3
    assert sub2.queue.empty()

def test_multiple_subscribers_independent():
    bus = EventBus()
    s1 = bus.subscribe()
    s2 = bus.subscribe()
    bus.publish("message_delta", {"text": "a"})
    ev1 = s1.queue.get_nowait()
    ev2 = s2.queue.get_nowait()
    assert ev1 == ev2 and ev1["seq"] == 1     # 同一信封独立送达（spec §9）

def test_gap_sets_resync():
    bus = EventBus()
    bus.publish("a", {}); bus.publish("b", {})
    sub = bus.subscribe(last_seq=-5)          # 位点早于缓冲最旧 → 缺口
    assert sub.resync_needed is True

def test_overflow_drops_delta_only():
    sub = Subscriber(maxsize=1)
    assert sub.offer({"type": "message_delta", "seq": 1, "ts": "", "data": {}})
    # 满了：delta 被丢 + 置 resync；非 delta 置 dead
    r = sub.offer({"type": "message_delta", "seq": 2, "ts": "", "data": {}})
    assert sub.resync_needed is True
    r2 = sub.offer({"type": "turn_done", "seq": 3, "ts": "", "data": {}})
    assert r2 is False and sub.dead is True

def test_publish_never_blocks_on_dead_subscriber():
    bus = EventBus()
    sub = bus.subscribe()
    sub.dead = True
    bus.publish("turn_done", {})   # 不抛异常即通过

def test_buffer_eviction_boundary():
    """重放缓冲淘汰边界（真实缺口分支）：2001 条后缓冲最旧 seq=2。
    位点 1 需重放 2000 条 > 订阅队列容量 → 截断 + resync（不标死）；
    位点 1999 只差两条 → 正常重放。"""
    bus = EventBus()
    for i in range(2001):
        bus.publish("message_delta", {"i": i})
    assert bus.replay(0)[0]["seq"] == 2          # 淘汰生效：最旧是 seq 2
    sub_far = bus.subscribe(last_seq=1)
    assert sub_far.resync_needed is True
    assert sub_far.dead is False                 # 回放积压绝不标死订阅者
    assert sub_far.queue.qsize() == 1000         # 装满即截断
    sub_near = bus.subscribe(last_seq=1999)
    assert sub_near.resync_needed is False
    got = [sub_near.queue.get_nowait() for _ in range(2)]
    assert [e["seq"] for e in got] == [2000, 2001]

def test_subscribe_future_seq_resync_but_stays_live():
    """位点超前（服务重启后旧 Last-Event-ID）：只置 resync 不重放，
    订阅者仍在场继续收 live。"""
    bus = EventBus()
    bus.publish("a", {})
    sub = bus.subscribe(last_seq=9999)
    assert sub.resync_needed is True
    assert sub.queue.empty()
    bus.publish("b", {})
    assert sub.queue.get_nowait()["seq"] == 2

def test_unsubscribe_stops_delivery():
    bus = EventBus()
    sub = bus.subscribe()
    bus.unsubscribe(sub)
    bus.publish("a", {})
    assert sub.queue.empty()

def test_close_on_full_queue_does_not_raise():
    sub = Subscriber(maxsize=1)
    sub.offer({"type": "turn_done", "seq": 1, "ts": "", "data": {}})
    sub.close()      # 满队列 close 不抛（dead 标志兜底 pump 退出）

def test_replay_overflow_never_dead_marks():
    """回放溢出绝不标死订阅者（Fix 1 的直接回归钉）：在重放范围第 1001
    条（恰越队列容量）放一条非 delta——旧实现经 offer() 走 dead 分支
    把刚出生的订阅者标死（重连死循环），修复后截断 + resync。"""
    bus = EventBus()
    for _ in range(1002):
        bus.publish("message_delta", {"i": 0})
    bus.publish("turn_started", {})              # seq 1003 = 重放第 1001 条
    for _ in range(999):
        bus.publish("message_delta", {"i": 0})   # 补到 seq 2002，缓冲 = 3..2002
    sub = bus.subscribe(last_seq=2)              # 需重放 2000 条 > 队列容量 1000
    assert sub.dead is False                     # 回放积压绝不标死
    assert sub.resync_needed is True             # 截断走 resync
    assert sub.queue.qsize() == 1000


# ══ Spinner 门（v0.18 GUI M1 Task 2）═════════════════════════════════════

def test_spinner_gate_disabled_is_noop(capsys):
    console.set_spinner_enabled(False)
    try:
        with console.Spinner("思考中"):
            pass
        out = capsys.readouterr().out
        assert out == ""          # 无静态行无线程动画
    finally:
        console.set_spinner_enabled(True)

def test_spinner_gate_default_on(capsys):
    # 默认开启：非 TTY（pytest 捕获）下行为与今天一致 = 一次性静态行
    with console.Spinner("思考中"):
        pass
    assert "思考中" in capsys.readouterr().out


# ══ provider 流式（v0.18 GUI M1 Task 3）══════════════════════════════════
import httpx
import openai
from types import SimpleNamespace as NS

import provider
from provider import LLMUnavailableError, StreamCancelled, chat_completion_stream

def _cfg_stream():
    # 每例新建：探测试例会改写 stream_usage，模块级共享会跨用例残留
    #（conftest.py 记录的 v13_2 教训——测试间状态隔离）
    return NS(provider="test", model="fake", context_window=1000,
              timeout=None, stream_usage=True)


def _chunk(delta=None, usage=None):
    return NS(choices=[NS(delta=delta if delta is not None else NS())], usage=usage)


def _d(content=None, reasoning=None, tool_calls=None):
    return NS(content=content, reasoning_content=reasoning, tool_calls=tool_calls)


def _tc(index, id=None, name=None, arguments=None):
    return NS(index=index, id=id,
              function=NS(name=name, arguments=arguments))


class FakeStreamClient:
    """剧本客户端：每项是 chunk 列表或异常实例；记录每次 create 的 kwargs。"""

    def __init__(self, script):
        self.script = list(script)
        self.calls = 0
        self.kwargs_log = []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kwargs):
        self.calls += 1
        self.kwargs_log.append(kwargs)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        def _gen():
            # 列表内的异常实例转 raise（模拟流中途断连）——直接 yield 出去
            # 会被 _absorb_chunk 当 chunk 静默吞掉，"中途抛错"就表达不出来了
            for c in step:
                if isinstance(c, Exception):
                    raise c
                yield c
        return _gen()                 # generator 有 .close()（真 SDK Stream 同款接口）


def _bad_request():
    req = httpx.Request("POST", "https://example.com/v1/chat/completions")
    return openai.BadRequestError("stream_options 不支持",
                                  response=httpx.Response(400, request=req),
                                  body=None)


def _conn_error():
    req = httpx.Request("POST", "https://example.com/v1/chat/completions")
    return openai.APIConnectionError(request=req)


def test_stream_content_accumulates_in_order():
    cli = FakeStreamClient([[_chunk(_d(content="你")), _chunk(_d(content="好"))]])
    cfg = _cfg_stream()
    seen = []
    r = chat_completion_stream(cli, cfg, [], on_delta=seen.append)
    assert r.choices[0].message.content == "你好"
    assert seen == ["你", "好"]

def test_reasoning_stays_out_of_content():
    cli = FakeStreamClient([[_chunk(_d(reasoning="思考"),),
                             _chunk(_d(content="答案"))]])
    cfg = _cfg_stream()
    seen = []
    r = chat_completion_stream(cli, cfg, [], on_delta=seen.append)
    assert r.choices[0].message.content == "答案"
    assert r.choices[0].message.reasoning_content == "思考"
    assert seen == ["答案"]          # 思考不进打字机

def test_tool_calls_assembled_by_index():
    cli = FakeStreamClient([[
        _chunk(_d(tool_calls=[_tc(0, id="c1", name="bash", arguments="")])),
        _chunk(_d(tool_calls=[_tc(0, arguments='{"comm')])),
        _chunk(_d(tool_calls=[_tc(0, arguments='and":"ls"}')])),
    ]])
    cfg = _cfg_stream()
    r = chat_completion_stream(cli, cfg, [])
    tc = r.choices[0].message.tool_calls[0]
    assert tc.id == "c1" and tc.function.name == "bash"
    assert tc.function.arguments == '{"command":"ls"}'
    d = provider.message_to_dict(r.choices[0].message)
    assert d["tool_calls"][0]["function"]["arguments"] == '{"command":"ls"}'

def test_retry_before_first_token(monkeypatch):
    monkeypatch.setattr(provider, "LLM_RETRY_WAIT", 0)   # 避免真睡 2s（test_provider_retry.py 同款惯例）
    cli = FakeStreamClient([_conn_error(),
                            [_chunk(_d(content="ok"))]])
    cfg = _cfg_stream()
    r = chat_completion_stream(cli, cfg, [])
    assert r.choices[0].message.content == "ok"
    assert cli.calls == 2

def test_no_retry_after_first_token():
    cli = FakeStreamClient([[_chunk(_d(content="你")), _conn_error()]])
    cfg = _cfg_stream()
    try:
        chat_completion_stream(cli, cfg, [])
        raise AssertionError("应当抛 LLMUnavailableError")
    except LLMUnavailableError:
        pass
    assert cli.calls == 1            # 已有输出不重试

def test_retry_after_reasoning_only_output(monkeypatch):
    # reasoning 不置 output_seen：reasoning-only 片后瞬态错误仍可重试
    #（重试收窄边界的另一半钉——与 test_no_retry_after_first_token 成对）
    monkeypatch.setattr(provider, "LLM_RETRY_WAIT", 0)
    cli = FakeStreamClient([[_chunk(_d(reasoning="想")), _conn_error()],
                            [_chunk(_d(content="ok"))]])
    cfg = _cfg_stream()
    r = chat_completion_stream(cli, cfg, [])
    assert r.choices[0].message.content == "ok"
    assert cli.calls == 2

def test_cancel_mid_stream_raises_stream_cancelled():
    cli = FakeStreamClient([[_chunk(_d(content="a")),
                             _chunk(_d(content="b")),
                             _chunk(_d(content="c"))]])
    cfg = _cfg_stream()
    flags = iter([False, True, True])
    try:
        chat_completion_stream(cli, cfg, [],
                               should_cancel=lambda: next(flags))
        raise AssertionError("应当抛 StreamCancelled")
    except StreamCancelled:
        pass

def test_usage_present_and_absent():
    usage = NS(prompt_tokens=10, completion_tokens=5,
               prompt_tokens_details=NS(cached_tokens=3))
    cli = FakeStreamClient([[_chunk(_d(content="x"), usage=usage)]])
    cfg = _cfg_stream()
    r = chat_completion_stream(cli, cfg, [])
    assert r.usage.prompt_tokens == 10
    cli2 = FakeStreamClient([[_chunk(_d(content="x"))]])
    cfg2 = _cfg_stream()
    r2 = chat_completion_stream(cli2, cfg2, [])
    assert r2.usage is None

def test_include_usage_probe_downgrades_once():
    def picky_create(**kwargs):
        if "stream_options" in kwargs:
            raise _bad_request()
        return (c for c in [_chunk(_d(content="x"))])
    cli = FakeStreamClient([])
    cli.chat = NS(completions=NS(create=picky_create))
    cfg = _cfg_stream()
    r = chat_completion_stream(cli, cfg, [])
    assert r.choices[0].message.content == "x"
    assert cfg.stream_usage is False   # 探测结果记进本例 cfg

from tools import approval_preview, execute_tool

def test_confirm_seam_carries_name_and_args():
    seen = {}
    def spy(desc, name, args):
        seen.update(desc=desc, name=name, args=args)
        return False
    result = execute_tool("write_file", {"path": "x.txt", "content": "hi"},
                          confirm=spy)
    assert result.startswith("用户拒绝")   # spy 的 False 真实流入拒绝路径
    assert seen["name"] == "write_file"
    assert seen["args"] == {"path": "x.txt", "content": "hi"}
    assert "write_file" in seen["desc"]          # description 形状不变

def test_approval_preview_write_file_diff(tmp_path, monkeypatch):
    # WORKSPACE_ROOT 也指到 tmp_path：.env 的 AGENT_WORKSPACE 会让
    # _resolve_path 无视 cwd（与 test_v13_1 _workspace 同款隔离）
    monkeypatch.setattr("tools.WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.txt").write_text("old\n", encoding="utf-8")
    preview = approval_preview("write_file",
                               {"path": "a.txt", "content": "new\n"})
    assert "---" in preview and "+++" in preview
    assert "-old" in preview and "+new" in preview

def test_approval_preview_write_file_new_file(tmp_path, monkeypatch):
    monkeypatch.setattr("tools.WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    # 新文件文案分支：旧文件读不到（OSError）且 diff 为空才触发
    preview = approval_preview("write_file",
                               {"path": "never-exists.txt", "content": ""})
    assert "新文件" in preview

def test_approval_preview_bash_and_other():
    assert approval_preview("bash", {"command": "ls -la"}) == "ls -la"
    other = approval_preview("recall", {"query": "k"})
    assert '"query"' in other            # 其余工具 = 参数 JSON

def test_approval_preview_write_file_same_content_not_new_file(tmp_path, monkeypatch):
    # 已存在文件写入相同内容：diff 为空 ≠ 新文件——审批面板不许说假话
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("tools.WORKSPACE_ROOT", str(tmp_path))
    (tmp_path / "same.txt").write_text("same\n", encoding="utf-8")
    preview = approval_preview("write_file",
                               {"path": "same.txt", "content": "same\n"})
    assert "新文件" not in preview
    assert "覆盖现有文件" in preview


# ══ react 内核事件注入（v0.18 GUI M1 Task 5）═════════════════════════════
import react
# chat_completion_stream / StreamCancelled 已在本文件 Task 3 区块 import，
# 直接复用（勿重复 import——同一名字二次绑定只是噪音）

def _stream_script_reply(content):
    return [[_chunk(_d(content=content))]]

def _mk_cfg():
    return NS(provider="test", model="fake", context_window=100000,
              timeout=None, stream_usage=True)

def test_react_emits_event_sequence(monkeypatch):
    """turn 内事件全集一次跑通：两轮 LLM——第一轮回 tool_calls，第二轮
    回纯文本。期望事件类型序列 pin 死。"""
    calls = {"n": 0}
    def fake_stream(client, cfg, messages, tools=None, on_delta=None,
                    should_cancel=None, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            if on_delta: on_delta("让我查")
            tc = NS(index=0, id="c1", function=NS(name="list_dir", arguments="{}"))
            return NS(choices=[NS(message=NS(role="assistant", content=None,
                                             reasoning_content=None,
                                             tool_calls=[NS(id="c1", type="function",
                                                            function=NS(name="list_dir", arguments="{}"))]))],
                      usage=None)
        if on_delta: on_delta("结论")
        return NS(choices=[NS(message=NS(role="assistant", content="结论",
                                         reasoning_content=None, tool_calls=None))],
                  usage=NS(prompt_tokens=10, completion_tokens=2,
                           prompt_tokens_details=NS(cached_tokens=None)))
    monkeypatch.setattr(react, "chat_completion_stream", fake_stream)
    monkeypatch.setattr(react, "maybe_compact", lambda client, cfg, messages: messages)
    events_log = []
    answer = react.run_react("测试输入", None, _mk_cfg(), max_iterations=3,
                             emitter=lambda t, d: events_log.append((t, d)))
    assert answer == "结论"
    types = [t for t, _ in events_log]
    assert types == ["message_delta", "budget_update",
                     "tool_call_started", "tool_call_finished",
                     "message_delta", "budget_update",
                     "message_done"]
    started = events_log[2][1]
    assert started["name"] == "list_dir" and started["call_index"] == 1
    finished = events_log[3][1]
    assert finished["duration_ms"] >= 0 and "result" in finished
    assert events_log[-1][1]["text"] == "结论"
    # budget 累计：第二次 budget_update 的 cum_prompt >= 第一次
    assert events_log[5][1]["cum_prompt"] >= events_log[1][1]["prompt"]
    # est 布尔：第一轮 usage 缺失走估算回退，第二轮真值不计 est
    assert events_log[1][1]["est"] is True
    assert events_log[5][1]["est"] is False

def test_react_without_emitter_uses_non_stream(monkeypatch):
    """emitter=None（CLI）：零事件、零流式——chat_completion_stream 一旦
    被触碰即 fail（哨兵），chat_completion 被正常调用。"""
    def sentinel(*a, **k):
        raise AssertionError("emitter=None 不应走流式路径")
    def fake_non_stream(client, cfg, messages, tools=None, **kw):
        msg = NS(role="assistant", content="直答", tool_calls=None)
        return NS(choices=[NS(message=msg)], usage=None)
    monkeypatch.setattr(react, "chat_completion_stream", sentinel)
    monkeypatch.setattr(react, "chat_completion", fake_non_stream)
    monkeypatch.setattr(react, "maybe_compact", lambda client, cfg, messages: messages)
    log = []
    answer = react.run_react("输入", None, _mk_cfg(), max_iterations=3,
                             emitter=None)
    assert answer == "直答"
    assert log == []

def test_react_cancel_mid_stream(monkeypatch):
    """流式中途取消：部分文本 → message_done 带（用户中断）标记并返回；
    零文本 → 返回 None。异常不穿透。"""
    def fake_stream_cancel(client, cfg, messages, tools=None, on_delta=None,
                           should_cancel=None, **kw):
        on_delta("半截")
        raise StreamCancelled("取消")
    monkeypatch.setattr(react, "chat_completion_stream", fake_stream_cancel)
    monkeypatch.setattr(react, "maybe_compact", lambda client, cfg, messages: messages)
    log = []
    answer = react.run_react("输入", None, _mk_cfg(), max_iterations=3,
                             emitter=lambda t, d: log.append((t, d)),
                             cancel_check=lambda: False)
    assert answer == "半截\n\n（用户中断）"
    assert log[-1][0] == "message_done" and "（用户中断）" in log[-1][1]["text"]
    # 零输出取消
    def fake_stream_cancel_silent(*a, **k):
        raise StreamCancelled("取消")
    monkeypatch.setattr(react, "chat_completion_stream", fake_stream_cancel_silent)
    assert react.run_react("输入", None, _mk_cfg(), max_iterations=3,
                           emitter=lambda t, d: log.append((t, d)),
                           cancel_check=lambda: False) is None

def test_react_cancel_during_tool_loop(monkeypatch):
    """spec §6 第二检查点：工具循环头部。用户按下停止后，已排队的
    兄弟工具一个都不许执行——检查点在首个工具前拦截，走 _interrupt
    部分文本分支。execute_tool 哨兵把"零执行"变成硬断言（检查点被
    摘掉时哨兵先炸，本测试即红——它是承重钉不是摆设）。"""
    def fake_stream_two_tools(client, cfg, messages, tools=None, on_delta=None,
                              should_cancel=None, **kw):
        if on_delta: on_delta("半截")
        tcs = [NS(id="c1", type="function",
                  function=NS(name="list_dir", arguments="{}")),
               NS(id="c2", type="function",
                  function=NS(name="bash", arguments='{"command":"echo hi"}'))]
        return NS(choices=[NS(message=NS(role="assistant", content=None,
                                         reasoning_content=None,
                                         tool_calls=tcs))], usage=None)
    monkeypatch.setattr(react, "chat_completion_stream", fake_stream_two_tools)
    monkeypatch.setattr(react, "maybe_compact", lambda client, cfg, messages: messages)
    def sentinel_tool(*a, **k):
        raise AssertionError("取消后不应执行任何工具")
    monkeypatch.setattr(react, "execute_tool", sentinel_tool)
    log = []
    answer = react.run_react("输入", None, _mk_cfg(), max_iterations=3,
                             emitter=lambda t, d: log.append((t, d)),
                             cancel_check=lambda: True)
    assert answer == "半截\n\n（用户中断）"
    types = [t for t, _ in log]
    assert "tool_call_started" not in types
    assert "tool_call_finished" not in types
    assert log[-1][0] == "message_done" and "（用户中断）" in log[-1][1]["text"]


# ══ plan 内核粗粒度事件（v0.18 GUI M1 Task 6）════════════════════════════
import agent

def test_plan_kernel_emits_phase_and_step_events(monkeypatch):
    plan = [{"id": 1, "task": "查"}, {"id": 2, "task": "写"}]
    monkeypatch.setattr(agent, "create_plan", lambda *a, **k: list(plan))
    counters = []
    def fake_exec(client, cfg, goal, p, cid, max_iter=20, emitter=None,
                  cancel_check=None, counter=None):
        counters.append(counter)        # M1：捕获各步骤拿到的计数器
        return f"步骤{cid}产出"
    monkeypatch.setattr(agent, "_execute_subtask_verbose", fake_exec)
    monkeypatch.setattr(agent, "synthesize",
                        lambda client, cfg, goal, p: "综合结论")
    log = []
    answer = agent.run_agent("目标", None, None,
                             emitter=lambda t, d: log.append((t, d)))
    assert answer == "综合结论"
    types = [t for t, _ in log]
    assert types == ["phase_started", "plan_created",
                     "step_started", "step_finished",
                     "step_started", "step_finished",
                     "phase_started", "message_done"]
    assert log[1][1]["steps"] == [{"id": 1, "task": "查"}, {"id": 2, "task": "写"}]
    assert log[0][1]["phase"] == "planning"
    assert log[-2][1]["phase"] == "synthesizing"
    assert counters[0] is counters[1]   # 共享计数器：call_index 跨步骤连续

def test_plan_kernel_cancel_between_steps(monkeypatch):
    """首步边界取消：cancel_check 恒 True 在第一个检查点命中——
    _execute 未被触碰、synthesize 未到达，返回 None 且事件侧只有
    planning 两事件、无 message_done。（非首步边界 / 步骤内 / 工具
    循环的取消由后三个测试分钉。）"""
    plan = [{"id": 1, "task": "查"}, {"id": 2, "task": "写"}]
    monkeypatch.setattr(agent, "create_plan", lambda *a, **k: list(plan))
    def fake_exec(client, cfg, goal, p, cid, max_iter=20, emitter=None,
                  cancel_check=None, counter=None):
        return None                     # 首检查点先命中，本假体实际不会执行
    monkeypatch.setattr(agent, "_execute_subtask_verbose", fake_exec)
    monkeypatch.setattr(agent, "synthesize",
                        lambda *a, **k: "不应到达")
    log = []
    answer = agent.run_agent("目标", None, None, cancel_check=lambda: True,
                             emitter=lambda t, d: log.append((t, d)))
    assert answer is None               # 取消 = None，事件侧不会有 message_done
    assert [t for t, _ in log] == ["phase_started", "plan_created"]


def test_plan_kernel_cancel_between_steps_midway(monkeypatch):
    """步骤间检查点在非首步触发：步骤 1 完成，步骤 2 被拦——零 step 事件、
    零 message_done（兑现"取消不发收尾事件"的注释）。"""
    plan = [{"id": 1, "task": "查"}, {"id": 2, "task": "写"}]
    monkeypatch.setattr(agent, "create_plan", lambda *a, **k: list(plan))
    monkeypatch.setattr(agent, "_execute_subtask_verbose", lambda *a, **k: "步骤1产出")
    monkeypatch.setattr(agent, "synthesize", lambda *a, **k: "不应到达")
    flips = iter([False, True, True])
    log = []
    answer = agent.run_agent("目标", None, None, cancel_check=lambda: next(flips),
                             emitter=lambda t, d: log.append((t, d)))
    assert answer is None
    assert [t for t, _ in log] == ["phase_started", "plan_created",
                                   "step_started", "step_finished"]
    assert "message_done" not in [t for t, _ in log]


def test_plan_kernel_cancel_in_step(monkeypatch):
    """步骤内取消传播：cancel_check 恒 False，None 只能来自 _execute 的
    取消出口——钉 run_agent 对步骤内 None 的短路（:106-110）。"""
    plan = [{"id": 1, "task": "查"}, {"id": 2, "task": "写"}]
    monkeypatch.setattr(agent, "create_plan", lambda *a, **k: list(plan))
    monkeypatch.setattr(agent, "_execute_subtask_verbose", lambda *a, **k: None)
    monkeypatch.setattr(agent, "synthesize", lambda *a, **k: "不应到达")
    log = []
    answer = agent.run_agent("目标", None, None, cancel_check=lambda: False,
                             emitter=lambda t, d: log.append((t, d)))
    assert answer is None
    assert [t for t, _ in log] == ["phase_started", "plan_created", "step_started"]


def test_plan_kernel_cancel_in_tool_loop(monkeypatch):
    """_execute 工具循环头检查点（生产中最真实的取消线——用户在子任务
    磨 20 轮工具循环时按停止，命中的正是这一行）。剧本客户端回一个
    tool_call 决策（guard 套件同款形态），cancel_check 命中 → 返回
    None，哨兵工具一次都不跑，零工具事件。"""
    def fake_chat(client, cfg, messages, tools=None, **kw):
        tc = NS(id="c1", type="function",
                function=NS(name="list_dir", arguments="{}"))
        return NS(choices=[NS(message=NS(role="assistant", content=None,
                                         tool_calls=[tc]))], usage=None)
    monkeypatch.setattr(agent, "chat_completion", fake_chat)
    def sentinel_tool(*a, **k):
        raise AssertionError("取消后不应执行任何工具")
    monkeypatch.setattr(agent, "execute_tool", sentinel_tool)
    subtasks = [{"id": 1, "task": "查", "status": "in_progress", "output": ""}]
    log = []
    answer = agent._execute_subtask_verbose(
        None, _mk_cfg(), "总目标", subtasks, 1, max_iter=3,
        emitter=lambda t, d: log.append((t, d)),
        cancel_check=lambda: True)
    assert answer is None
    types = [t for t, _ in log]
    assert "tool_call_started" not in types
    assert "tool_call_finished" not in types
    assert log == []                    # 检查点先于首个工具事件


# ══ main.run_turn 注入缝（v0.18 GUI M1 Task 7）══════════════════════════
import memory
import main as kernel_main

def _isolated_db(monkeypatch, tmp_path):
    """成功轮会走 run_turn 落库尾部——AGENT_MEMORY_DB 隔离真实库
    （v12 _fresh_db 同款纪律；v0.13.2 有测试写脏真实库的成文教训）。"""
    monkeypatch.setenv("AGENT_MEMORY_DB", str(tmp_path / "mem.db"))
    memory.init_db()

def test_run_turn_injects_and_reports(monkeypatch, tmp_path):
    """emitter/cancel_check/on_fail 透传 + watcher 跳过 + on_fail 翻译。"""
    _isolated_db(monkeypatch, tmp_path)
    seen = {}
    def fake_react(user_input, client, cfg, max_iter, history=None,
                   emitter=None, cancel_check=None):
        seen.update(emitter=emitter, cancel_check=cancel_check)
        return "内核回答"
    monkeypatch.setattr(kernel_main, "run_react", fake_react)
    monkeypatch.setattr(kernel_main, "route",
                        lambda *a, **k: NS(mode="react", reason="test"))
    # 承重钉：cancel_check 在场 = 调用方自带取消通道，不得装键监听——
    # 这行 if 被 revert 成无条件 start 时哨兵在实例化处即炸（worker 线程
    # 没有终端，监听是 CLI 的器官；装了会把 KeyboardInterrupt 送进
    # uvicorn 主线程，服务器控制台里一次误触双击 ESC 就是宕机）
    class NoWatcherAllowed:
        def __init__(self):
            raise AssertionError("cancel_check 在场时不得装键监听")
    monkeypatch.setattr(kernel_main.lineedit, "InterruptWatcher",
                        NoWatcherAllowed)
    cfg = NS(provider="test", model="fake", context_window=100000)
    log = []
    answer, _ = kernel_main.run_turn("问题", None, cfg, "s1", [], 20,
                                     emitter="E", cancel_check=lambda: False,
                                     on_fail=lambda r: log.append(r))
    assert answer == "内核回答"
    assert seen["emitter"] == "E"
    assert seen["cancel_check"] is not None and seen["cancel_check"]() is False
    assert log == []                    # 成功轮不触发 on_fail
    assert memory.session_message_count("s1") == 2   # 落库口径与 CLI 同（user+assistant）

def test_run_turn_on_fail_on_llm_error(monkeypatch, tmp_path):
    _isolated_db(monkeypatch, tmp_path)
    def fake_react(*a, **k):
        raise kernel_main.provider.LLMUnavailableError("断了")
    monkeypatch.setattr(kernel_main, "run_react", fake_react)
    monkeypatch.setattr(kernel_main, "route",
                        lambda *a, **k: NS(mode="react", reason="test"))
    # CLI 路径（cancel_check 缺席）必须照旧装键监听，且 finally 对称收停
    class RecordingWatcher:
        def start(self): started.append("start")
        def stop(self): started.append("stop")
    started: list = []
    monkeypatch.setattr(kernel_main.lineedit, "InterruptWatcher",
                        RecordingWatcher)
    cfg = NS(provider="test", model="fake", context_window=100000)
    log = []
    answer, _ = kernel_main.run_turn("问题", None, cfg, "s1", [], 20,
                                     on_fail=log.append)
    assert answer is None and len(log) == 1 and "断了" in log[0]
    # 载荷契约钉：on_fail 收到的是终端打印的完整文案（含 [Agent] 前缀），
    # 不是裸 str(e)——裸异常文本会丢掉失败语境，三个失败源渲染不一致
    assert "本轮失败" in log[0]
    assert started == ["start", "stop"]     # 键监听对称收停

def test_run_turn_on_fail_carries_advice_on_ctx_error(monkeypatch, tmp_path):
    """超窗失败：web 用户拿到的 on_fail 载荷必须含 CLI 的可操作建议行
    （「可缩短输入…」）——载荷 = 完整打印文案契约的另一半钉（此前
    传裸 str(e)，web 侧零建议行，与断连路径的渲染格式也不一致）。"""
    _isolated_db(monkeypatch, tmp_path)
    def fake_react(*a, **k):
        raise kernel_main.provider.ContextWindowExceededError("超窗了")
    monkeypatch.setattr(kernel_main, "run_react", fake_react)
    monkeypatch.setattr(kernel_main, "route",
                        lambda *a, **k: NS(mode="react", reason="test"))
    cfg = NS(provider="test", model="fake", context_window=100000)
    log = []
    answer, _ = kernel_main.run_turn("问题", None, cfg, "s1", [], 20,
                                     on_fail=log.append)
    assert answer is None and len(log) == 1
    assert "超窗了" in log[0] and "可缩短输入" in log[0]

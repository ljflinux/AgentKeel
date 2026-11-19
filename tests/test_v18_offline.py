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

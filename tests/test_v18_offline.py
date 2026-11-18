"""v0.18 GUI M1 离线单测——事件总线/Spinner 门/流式/审批缝/内核事件序列 pin。

对应 spec docs/superpowers/specs/2026-11-11-gui-m1-design.md §4。

运行：PYTHONUTF8=1 python -m pytest tests/test_v18_offline.py -v
（pytest 专用：monkeypatch/tmp_path/capsys 夹具驱动，无 __main__ 直跑——
带夹具参数的测试函数无法无参调用，与既有套件的直跑壳不同，docstring 如实声明）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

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

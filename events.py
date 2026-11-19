"""事件总线（v0.18 GUI M1，L0 纯基础设施）——内核事件的唯一上行通道。

设计（spec §4）：统一信封 Event{type, seq, ts, data}；seq 进程内单调自增，
是重连重放与前端去重的唯一凭证。订阅者各持一个有界队列，publish 永不阻塞：
溢出只丢 message_delta（丢中间片段无损——最终全文以 message_done 为准）
并给订阅者置 resync 标记；其余事件溢出视为订阅者已死。

只依赖标准库（L0 纪律）。M1 接线：内核经注入的 emitter 发事件、webserver import 它做 SSE 下行——它不认识任何人。
"""
import threading
import time
from collections import deque
from queue import Full, Queue

REPLAY_BUFFER_SIZE = 2000      # 断线重放缓冲条数（delta 小，内存有界）
SUBSCRIBER_QUEUE_SIZE = 1000   # 单订阅者积压上限，超过走溢出纪律


class Subscriber:
    """一个 SSE 连接的收件箱：offer 由总线线程调，queue 由 pump 线程消费。"""

    def __init__(self, maxsize: int | None = None):
        self.queue = Queue(maxsize or SUBSCRIBER_QUEUE_SIZE)
        self.resync_needed = False   # True = 前端该拉 /api/state 全量重建
        self.dead = False            # True = 非 delta 丢失，连接该关了

    def offer(self, event: dict) -> bool:
        try:
            self.queue.put_nowait(event)
            return True
        except Full:
            if event.get("type") == "message_delta":
                self.resync_needed = True
                return True          # 丢片段成功（有界纪律：只丢 delta）
            self.dead = True
            return False

    def close(self) -> None:
        """测试/收尾用：置 dead + 塞 __closed__ 哨兵让 pump 退出（pump
        消费到哨兵、或读到 dead 标志即停）。队列满时塞不进哨兵也无妨——
        dead 已置，pump 下一次 get 后自查退出。"""
        self.dead = True
        try:
            self.queue.put_nowait({"type": "__closed__", "seq": 0, "ts": "", "data": {}})
        except Full:
            pass


class EventBus:
    """发布/订阅 + 重放缓冲。publish 线程安全（锁内完成 seq 分配、缓冲与投递——put_nowait 永不阻塞）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._seq = 0
        self._buffer = deque(maxlen=REPLAY_BUFFER_SIZE)
        self._subscribers: list[Subscriber] = []

    def publish(self, type_: str, data: dict) -> int:
        with self._lock:
            self._seq += 1
            # dict(data) 浅拷贝：信封进缓冲与全部订阅者共享，发布者事后
            # 原地改 data 不得污染历史与其他订阅者（L0 地基不共享可变状态）
            event = {"type": type_, "seq": self._seq,
                     "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                     "data": dict(data)}
            self._buffer.append(event)
            # offer 在锁内：put_nowait 永不阻塞，换回跨发布者的逐订阅者
            # 投递顺序保证（seq 顺序 = 投递顺序）
            for s in self._subscribers:
                s.offer(event)
            return event["seq"]

    def subscribe(self, last_seq: int | None = None) -> Subscriber:
        """新订阅者：按位点预填重放（位点为 None = 不重放——spec §8.2
        首连先拉 /api/state 全量重建，重连才带 Last-Event-ID）。位点早于
        缓冲最旧（有缺口）或晚于当前 seq → 只置 resync 不重放缓冲（前端
        收到 resync 拉全量重建后继续消费 live，spec §4.4）。"""
        sub = Subscriber()
        with self._lock:
            if last_seq is not None:
                if last_seq > self._seq or (self._buffer
                                            and self._buffer[0]["seq"] > last_seq + 1):
                    sub.resync_needed = True
                else:
                    for e in self._buffer:
                        if e["seq"] <= last_seq:
                            continue
                        try:
                            sub.queue.put_nowait(e)
                        except Full:
                            # 预填是回放不是 live：队列装不下 → 截断重放，
                            # 只置 resync（前端全量重建后继续消费 live），
                            # 绝不走 offer 的 dead 分支——刚出生的订阅者
                            # 不该因回放积压被标死（会成重连死循环）
                            sub.resync_needed = True
                            break
            self._subscribers.append(sub)
        return sub

    def unsubscribe(self, sub: Subscriber) -> None:
        with self._lock:
            if sub in self._subscribers:
                self._subscribers.remove(sub)

    def replay(self, since: int) -> list[dict]:
        """缓冲投影（测试/调试用）：seq > since 的事件快照。"""
        with self._lock:
            return [e for e in self._buffer if e["seq"] > since]

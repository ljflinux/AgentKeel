"""v0.18 GUI M1 Web 层集成测试（FastAPI TestClient，零网络）。

对应 spec §8。隔离纪律：
- mcp.load_tools / extensions.load_all monkeypatch 为 no-op（不碰真实
  .mcp.json 的子进程与扩展目录）
- provider 走 localhost 端点（免 key）；client/cfg 不会被真调用
  （run_turn 一律 monkeypatch）
- tools.set_interactive_confirm 还原为用例前原值（现恒为 None）
- console.set_spinner_enabled 还原 True（build_state 关门）
- compaction._hk_* / provider._PROFILES / subagent._* 逐项 save/restore
  （build_state 装配会改写这三处模块级全局，残留会打红 v12 等套件）

运行：PYTHONUTF8=1 python -m pytest tests/test_v18_web_offline.py -v
（pytest 专用：monkeypatch/fixture 驱动，无 __main__ 直跑入口）

SSE 增量消费不走 TestClient：其同步传输层把 ASGI app 跑到结束才用攒好的
字节流拼装 Response（testclient.py handle_request：portal.call(self.app)
+ ByteStream 收尾），SSE 生成器永不结束、iter_lines 一行也等不到；计划
预留的备选 httpx 0.28 ASGITransport 同样等 app 结束才拼 Response（已实测
app 流式期间 2s 无一行）。故 SSE 用例经 _SSEStream 以 portal 直驱 ASGI
app（starlette WebSocketTestSession 同款姿势，零 socket，零网络纪律不变）。
"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

import compaction
import console
import provider
import subagent
import tools
import webserver


@pytest.fixture()
def web(monkeypatch):
    """装配好的 AppState + TestClient（不含 uvicorn）。"""
    import mcp, extensions, commands
    monkeypatch.setattr(mcp, "load_tools", lambda: [])
    monkeypatch.setattr(extensions, "load_all", lambda **k: None)
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_MODEL", "fake")
    # 置空而非 delenv：init_profiles 内部会 load_dotenv(override=False)——
    # delenv 后 .env 里的 LLM_PROFILES 被灌回、走多档案路径，真实云端端点
    # 装进 provider/compaction/subagent 三处全局；setenv("") 顶得住
    # override=False，init_profiles 稳落单档案路径（base_url=127.0.0.1:9）
    monkeypatch.setenv("LLM_PROFILES", "")
    saved_confirm = tools._interactive_confirm
    saved_hk = (compaction._hk_client, compaction._hk_cfg)
    saved_profiles = (provider._PROFILES, provider._CURRENT)
    saved_ctx = (subagent._client, subagent._cfg,
                 subagent._max_iterations, subagent._session_id)

    def _restore():
        """全部手工还原收拢一处：setup 段抛异常也要跑（pytest 语义是
        yield 前抛则 yield 后清理一行不执行，必须 except 兜）。"""
        console.set_spinner_enabled(True)   # build_state 关的全局门还原（防文件排序泄漏）
        tools.set_interactive_confirm(saved_confirm)
        # build_state 经 set_housekeeping / init_profiles / set_context 改写
        # 三处模块级全局，必须 save/restore（v14 套件同款纪律）：家务档残留
        # 有实证前科——v12 的 /archive 用例传入自己的假 client，却被残留
        # 绑定劫走、请求真发到 127.0.0.1:9 死端点而打红
        compaction._hk_client, compaction._hk_cfg = saved_hk
        provider._PROFILES, provider._CURRENT = saved_profiles
        subagent._client, subagent._cfg, subagent._max_iterations, subagent._session_id = saved_ctx

    try:
        state = webserver.build_state()
        assert provider.current_profile() == "default"   # 隔离保证自我执法
        app = webserver.create_app(state)
        client = TestClient(app)
    except BaseException:
        _restore()
        raise
    yield state, client
    _restore()


def test_state_projection(web):
    state, client = web
    r = client.get("/api/state")
    assert r.status_code == 200
    body = r.json()
    for key in ("busy", "pending_approval", "history",
                "route_mode", "profile", "cum_prompt", "cum_completion"):
        assert key in body
    assert body["busy"] is False and body["pending_approval"] is None

def test_static_page_served(web):
    _, client = web
    r = client.get("/")
    assert r.status_code == 200
    assert "AgentKeel" in r.text


import json as _json
import queue as _queue

import anyio
from anyio.from_thread import start_blocking_portal


class _SSEStream:
    """SSE 增量消费通道：portal 直驱 ASGI app（零 socket）。

    testclient 的同步传输层把 app 跑到结束才拼 Response（详模块 docstring），
    流式端点必须自开增量通道：portal 里起 app 任务（CancelScope 在任务内
    建、经 task_status 递回——anyio 纪律），每个 http.response.body 块即时
    进队列；测试线程逐行消费。__exit__ 经 CancelScope 取消 app——与真实
    uvicorn 收到客户端断连同路径，端点 gen() 的 finally（unsubscribe）因此
    必达。receive 在请求体发完后必须阻塞（sleep_forever）：立即返回会让
    starlette listen_for_disconnect 的 while True 忙转饿死整个事件循环。
    """

    def __init__(self, client, path="/api/events", headers=None):
        self._app = client.app
        self._scope = {
            "type": "http", "http_version": "1.1", "method": "GET",
            "path": path, "raw_path": path.encode(), "root_path": "",
            "scheme": "http",
            "headers": [(b"host", b"testserver")] + [
                (k.lower().encode(), v.encode())
                for k, v in (headers or {}).items()],
            "client": ("testclient", 0), "server": ("testserver", 80),
            "query_string": b"", "state": {},
        }
        self._chunks = _queue.Queue()
        self._req_sent = False        # 请求体只发一次；其后 receive 挂起等断连
        self._buf = ""
        self._portal_cm = None        # start_blocking_portal() 返回的是 CM，进 __enter__ 才得 portal
        self._portal = None
        self._cs = None
        self._fut = None

    def __enter__(self):
        self._portal_cm = start_blocking_portal()
        self._portal = self._portal_cm.__enter__()

        async def _run(*, task_status):
            with anyio.CancelScope() as cs:
                task_status.started(cs)
                try:
                    await self._app(self._scope, self._receive, self._send)
                finally:
                    self._chunks.put(None)   # 流终止哨兵：正常/断连/异常都让 iter_lines 收尾

        self._fut, self._cs = self._portal.start_task(_run)
        return self

    async def _receive(self):
        if not self._req_sent:
            self._req_sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await anyio.sleep_forever()   # 挂起等断连（随 CancelScope 取消而醒）

    async def _send(self, message):
        if message["type"] == "http.response.body":
            self._chunks.put(message.get("body", b""))

    def iter_lines(self):
        while True:
            try:
                chunk = self._chunks.get(timeout=5.0)
            except _queue.Empty:
                return                 # 5s 无新块按流断收尾（防测试挂死）
            if chunk is None:
                return
            self._buf += chunk.decode("utf-8", errors="replace")
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                yield line.rstrip("\r")

    def __exit__(self, *exc):
        self._portal.call(self._cs.cancel)
        self._fut.result(timeout=10)   # app 侧真实异常在此重抛进测试线程
        self._portal_cm.__exit__(None, None, None)   # portal.stop(cancel_remaining=True)
        return False


def _collect_events(client, stop_after, timeout=5.0):
    """后台线程拉 SSE 流，攒够 stop_after 条事件后由主线程 close 订阅者收尾。
    返回 (events 列表, thread)。events 是信封 dict 列表。"""
    got = []
    def run():
        with _SSEStream(client) as r:
            for line in r.iter_lines():
                if line.startswith("data: "):
                    got.append(_json.loads(line[len("data: "):]))
                    if len(got) >= stop_after:
                        break
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return got, t

def _wait_events(got, n, timeout=5.0):
    deadline = time.time() + timeout
    while len(got) < n and time.time() < deadline:
        time.sleep(0.02)
    return got[:n]

def test_sse_replay_with_last_event_id(web):
    state, client = web
    state.bus.publish("turn_started", {"message": "m"})
    state.bus.publish("message_done", {"text": "x"})
    got = []
    def run():
        with _SSEStream(client, headers={"Last-Event-ID": "1"}) as r:
            for line in r.iter_lines():
                if line.startswith("data: "):
                    got.append(_json.loads(line[6:]))
                    if len(got) >= 1:
                        break
    t = threading.Thread(target=run, daemon=True)
    t.start()
    events = _wait_events(got, 1)
    assert [e["seq"] for e in events] == [2]      # 只重放位点之后
    for s in list(state.bus._subscribers): s.close()

def test_sse_gap_sends_resync_first(web):
    state, client = web
    state.bus.publish("a", {})
    got = []
    def run():
        with _SSEStream(client, headers={"Last-Event-ID": "-5"}) as r:
            for line in r.iter_lines():
                if line.startswith("data: "):
                    got.append(_json.loads(line[6:]))
                    if len(got) >= 2:
                        break
    t = threading.Thread(target=run, daemon=True)
    t.start()
    time.sleep(0.3)
    state.bus.publish("b", {})           # 缺口场景：缓冲旧事件不重放（前端走全量重建），live 续传可达
    events = _wait_events(got, 2)
    assert events[0]["type"] == "resync"          # 缺口先 resync
    assert events[1]["type"] == "b"               # 然后照常收 live
    for s in list(state.bus._subscribers): s.close()

def test_sse_ids_use_seq(web):
    state, client = web
    got_lines = []
    def run():
        with _SSEStream(client) as r:
            for line in r.iter_lines():
                got_lines.append(line)
                if line.startswith("data: "):
                    break
    t = threading.Thread(target=run, daemon=True)
    t.start()
    time.sleep(0.3)                      # 无位点首连 = 不重放（spec §8.2），只收 live
    state.bus.publish("a", {})
    _wait_events(got_lines, 2)
    assert "id: 1" in got_lines
    assert "event: a" in got_lines
    for s in list(state.bus._subscribers): s.close()

def test_turn_happy_path_sequence(web, monkeypatch):
    state, client = web
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None):
        emitter("message_delta", {"text": "你"})
        emitter("message_done", {"text": "你好"})
        return "你好", hist        # 与 CLI 契约同口径：不含问答对，worker 负责并轮
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    got, _t = _collect_events(client, stop_after=4)
    time.sleep(0.3)                                  # 等订阅者注册
    r = client.post("/api/turn", json={"message": "问好"})
    assert r.status_code == 202 and "turn_id" in r.json()
    events = _wait_events(got, 4)
    types = [e["type"] for e in events]
    assert types == ["turn_started", "message_delta",
                     "message_done", "turn_done"]
    assert all(e["data"].get("turn_id") for e in events)
    deadline = time.time() + 2                         # 收尾解锁：轮询避免与 emit 竞态
    while state.busy and time.time() < deadline:
        time.sleep(0.02)
    assert state.busy is False
    assert len(state.history) == 2                    # 事实源已并轮

def test_turn_busy_409(web, monkeypatch):
    state, client = web
    gate = threading.Event()
    def blocking_run_turn(*a, **k):
        gate.wait(3.0)
        return "ok", a[4]      # a[4] = history（message,client,cfg,sid,history,max_iter）
    monkeypatch.setattr(webserver.kernel, "run_turn", blocking_run_turn)
    time.sleep(0.2)
    r1 = client.post("/api/turn", json={"message": "一"})
    assert r1.status_code == 202
    time.sleep(0.2)
    r2 = client.post("/api/turn", json={"message": "二"})
    assert r2.status_code == 409
    gate.set()

def test_turn_slash_rejected_422(web):
    _, client = web
    r = client.post("/api/turn", json={"message": "/route auto"})
    assert r.status_code == 422

def test_turn_failure_keeps_compressed_history(web, monkeypatch):
    """口径 pin：run_turn 失败路径（main.py 各 except / answer None 出口）
    返回的就是压缩后 history，REPL 无条件重绑保留它——web worker 同口径，
    失败轮也收压缩结果，否则同一段超阈历史每轮重新摘要（run_turn docstring
    点名的口径缺陷）。"""
    state, client = web
    def failing_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                         emitter=None, cancel_check=None, on_fail=None):
        return None, [{"role": "user", "content": "compressed"}]
    monkeypatch.setattr(webserver.kernel, "run_turn", failing_run_turn)
    got, _t = _collect_events(client, stop_after=2)
    time.sleep(0.3)                                  # 等订阅者注册
    r = client.post("/api/turn", json={"message": "会翻车的输入"})
    assert r.status_code == 202
    events = _wait_events(got, 2)
    assert [e["type"] for e in events] == ["turn_started", "turn_error"]
    assert events[1]["data"]["reason"]               # answer None 且无 failed → 未归类失败文案
    deadline = time.time() + 2                         # 收尾解锁：轮询避免与 emit 竞态
    while state.busy and time.time() < deadline:
        time.sleep(0.02)
    assert state.busy is False
    assert state.history == [{"role": "user", "content": "compressed"}]

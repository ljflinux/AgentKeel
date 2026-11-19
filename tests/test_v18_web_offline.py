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

SSE 用例不做流式消费：TestClient 同步传输层把 ASGI app 跑到结束才用攒好
的字节流拼装 Response（testclient.py handle_request：portal.call(self.app)
+ ByteStream 收尾），增量流式本就不存在——顺势全量缓冲：后台线程
client.get("/api/events")，主线程触发完事件后对 state.bus._subscribers
逐个 close() 哨兵收尾（__closed__ 经 put_nowait 排在 close 时已积压事件
之后，端点 gen() 先吐完积压再退，缓冲不丢事件），t.join 后解析 got。
只覆盖「服务端哨兵收尾」路径；真实客户端断连（uvicorn 侧取消端点生成器）
不在本套覆盖内。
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


def _wait_subscribed(state, timeout=5.0):
    """确定性等 SSE 订阅注册（bus._subscribers 非空），替代 sleep 猜测。"""
    deadline = time.time() + timeout
    while not state.bus._subscribers and time.time() < deadline:
        time.sleep(0.01)

def _collect_events(client, state, headers=None):
    """后台线程 GET /api/events 全量缓冲（TestClient 传输层本来就缓冲——
    正好顺势利用）；主线程确定性等订阅注册，返回 (got 列表, 线程)。
    用法：触发完事件后主线程对 state.bus._subscribers 逐个 close() 哨兵
    收尾，再 t.join(5.0) 后解析 got。"""
    got = []
    def run():
        r = client.get("/api/events", headers=headers)
        for line in r.text.split("\n"):
            if line.startswith("data: "):
                got.append(_json.loads(line[len("data: "):]))
    t = threading.Thread(target=run, daemon=True)
    t.start()
    _wait_subscribed(state)
    return got, t

def test_sse_replay_with_last_event_id(web):
    state, client = web
    state.bus.publish("turn_started", {"message": "m"})
    state.bus.publish("message_done", {"text": "x"})
    got, t = _collect_events(client, state, headers={"Last-Event-ID": "1"})
    for s in list(state.bus._subscribers): s.close()
    t.join(5.0)
    assert [e["seq"] for e in got] == [2]         # 只重放位点之后

def test_sse_gap_sends_resync_first(web):
    state, client = web
    state.bus.publish("a", {})
    got, t = _collect_events(client, state, headers={"Last-Event-ID": "-5"})
    state.bus.publish("b", {})           # 缺口场景：缓冲旧事件不重放（前端走全量重建），live 续传可达
    for s in list(state.bus._subscribers): s.close()
    t.join(5.0)
    assert got[0]["type"] == "resync"             # 缺口先 resync
    assert got[1]["type"] == "b"                  # 然后照常收 live

def test_sse_ids_use_seq(web):
    state, client = web
    got_lines = []
    def run():
        r = client.get("/api/events")
        got_lines.extend(r.text.split("\n"))
    t = threading.Thread(target=run, daemon=True)
    t.start()
    _wait_subscribed(state)              # 无位点首连 = 不重放（spec §8.2），只收 live
    state.bus.publish("a", {})
    for s in list(state.bus._subscribers): s.close()
    t.join(5.0)
    assert "id: 1" in got_lines
    assert "event: a" in got_lines

def test_turn_happy_path_sequence(web, monkeypatch):
    state, client = web
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None):
        emitter("message_delta", {"text": "你"})
        emitter("message_done", {"text": "你好"})
        return "你好", hist        # 与 CLI 契约同口径：不含问答对，worker 负责并轮
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    got, t = _collect_events(client, state)
    r = client.post("/api/turn", json={"message": "问好"})
    assert r.status_code == 202 and "turn_id" in r.json()
    deadline = time.time() + 2                 # busy False = worker 收尾完毕，事件已全部入队
    while state.busy and time.time() < deadline:
        time.sleep(0.02)
    assert state.busy is False
    for s in list(state.bus._subscribers): s.close()
    t.join(5.0)
    types = [e["type"] for e in got]
    assert types == ["turn_started", "message_delta",
                     "message_done", "turn_done"]
    assert all(e["data"].get("turn_id") for e in got)
    assert len(state.history) == 2                    # 事实源已并轮

def test_turn_busy_409(web, monkeypatch):
    state, client = web
    gate = threading.Event()
    def blocking_run_turn(*a, **k):
        gate.wait(3.0)
        return "ok", a[4]      # a[4] = history（message,client,cfg,sid,history,max_iter）
    monkeypatch.setattr(webserver.kernel, "run_turn", blocking_run_turn)
    # 不 sleep：busy=True 在 api_turn 处理器内同步置位，不依赖 worker 启动
    r1 = client.post("/api/turn", json={"message": "一"})
    assert r1.status_code == 202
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
    got, t = _collect_events(client, state)
    r = client.post("/api/turn", json={"message": "会翻车的输入"})
    assert r.status_code == 202
    deadline = time.time() + 2                 # busy False = worker 收尾完毕，事件已全部入队
    while state.busy and time.time() < deadline:
        time.sleep(0.02)
    assert state.busy is False
    for s in list(state.bus._subscribers): s.close()
    t.join(5.0)
    assert [e["type"] for e in got] == ["turn_started", "turn_error"]
    assert got[1]["data"]["reason"]               # answer None 且无 failed → 未归类失败文案
    assert state.history == [{"role": "user", "content": "compressed"}]

def test_turn_on_fail_emits_turn_error(web, monkeypatch):
    """pin：内核级失败（断连/超窗等）经 on_fail 回调上行，reason 原样透出
    （spec §3.2：载荷 = 终端打印的完整文案，web 层不二次加工）；turn 以
    turn_done 收尾（失败已归类，非异常路径）。"""
    state, client = web
    def failing_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                         emitter=None, cancel_check=None, on_fail=None):
        on_fail("boom: 连接中断")
        return None, hist
    monkeypatch.setattr(webserver.kernel, "run_turn", failing_run_turn)
    got, t = _collect_events(client, state)
    r = client.post("/api/turn", json={"message": "触发 on_fail"})
    assert r.status_code == 202
    deadline = time.time() + 2                 # busy False = worker 收尾完毕，事件已全部入队
    while state.busy and time.time() < deadline:
        time.sleep(0.02)
    assert state.busy is False
    for s in list(state.bus._subscribers): s.close()
    t.join(5.0)
    assert [e["type"] for e in got] == ["turn_started", "turn_error", "turn_done"]
    assert "boom" in got[1]["data"]["reason"]
    assert all(e["data"].get("turn_id") for e in got)

def test_turn_budget_update_accumulates(web, monkeypatch):
    """pin：budget_update 走 emit 的累计投影（spec §8.1 /api/state 累计 token），
    事件 data 带 turn_id，投影落在 /api/state。"""
    state, client = web
    def budget_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                        emitter=None, cancel_check=None, on_fail=None):
        emitter("budget_update", {"prompt": 10, "completion": 5})
        return "ok", hist
    monkeypatch.setattr(webserver.kernel, "run_turn", budget_run_turn)
    got, t = _collect_events(client, state)
    r = client.post("/api/turn", json={"message": "计一笔账"})
    assert r.status_code == 202
    deadline = time.time() + 2                 # busy False = worker 收尾完毕，事件已全部入队
    while state.busy and time.time() < deadline:
        time.sleep(0.02)
    assert state.busy is False
    for s in list(state.bus._subscribers): s.close()
    t.join(5.0)
    budget = [e for e in got if e["type"] == "budget_update"]
    assert len(budget) == 1 and budget[0]["data"].get("turn_id")
    body = client.get("/api/state").json()
    assert body["cum_prompt"] == 10 and body["cum_completion"] == 5

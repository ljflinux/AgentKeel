"""v0.18 GUI M1 Web 层集成测试（FastAPI TestClient，零网络）。

对应 spec §8。隔离纪律：
- mcp.load_tools / extensions.load_all monkeypatch 为 no-op（不碰真实
  .mcp.json 的子进程与扩展目录）
- provider 走 localhost 端点（免 key）；client/cfg 不会被真调用
  （run_turn 一律 monkeypatch）
- tools 组（_interactive_confirm / _approve_override）save/restore——
  Task 11 起 build_state 注册 WebConfirm（绑死 state、600s 超时），
  allow_all 用例还会写会话档；残留会让其他套件后续 execute 级调用
  挂死在 Event.wait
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
import re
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
    saved_override = tools._approve_override
    saved_hk = (compaction._hk_client, compaction._hk_cfg)
    saved_profiles = (provider._PROFILES, provider._CURRENT)
    saved_ctx = (subagent._client, subagent._cfg,
                 subagent._max_iterations, subagent._session_id)

    def _restore():
        """全部手工还原收拢一处：setup 段抛异常也要跑（pytest 语义是
        yield 前抛则 yield 后清理一行不执行，必须 except 兜）。"""
        console.set_spinner_enabled(True)   # build_state 关的全局门还原（防文件排序泄漏）
        tools.set_interactive_confirm(saved_confirm)
        tools._approve_override = saved_override
        # tools 组自我执法：断言还原到基线（None）——跨文件泄漏在此处红，
        # 而不是让后续套件的 execute 级调用挂死在残留 WebConfirm 的
        # Event.wait(600s) 上
        assert (tools._interactive_confirm is None
                and tools._approve_override is None)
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

def _wait_pending(state, timeout=5.0):
    """确定性等审批单注册（state.pending_confirm 非空），替代 sleep 猜测
    （_wait_subscribed 同款模式）。审批工具线程经确认缝走到 _begin 才置位。"""
    deadline = time.time() + timeout
    while state.pending_confirm is None and time.time() < deadline:
        time.sleep(0.02)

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

def test_sse_envelope_shape_and_page_unwraps(web):
    """契约测试（Task 13 评审 C1）：wire 半 pin 信封形状——events.publish 把
    {type,seq,ts,data} 整体进 data: 帧（webserver.sse 原样 dumps），业务载荷
    在 frame["data"]；page 半 pin 页面解包证据——dispatcher 必须从信封 .data
    取载荷（修前页面直传 JSON.parse(e.data)，handler 读顶层字段全 undefined）。
    修前此测试因 page 半红，修后双半绿。"""
    state, client = web
    got, t = _collect_events(client, state)     # 先订阅（内含 _wait_subscribed），首连不重放——publish 必须在其后
    state.bus.publish("message_delta", {"text": "你"})
    state.bus.publish("message_delta", {"text": "好"})
    for s in list(state.bus._subscribers): s.close()
    t.join(5.0)
    frame = got[0]
    assert set(frame.keys()) == {"type", "seq", "ts", "data"}   # 信封形状
    assert frame["type"] == "message_delta"
    assert frame["data"]["text"] == "你"                        # 业务字段在 data 里
    assert got[1]["data"]["text"] == "好"
    assert "env.data" in client.get("/").text                   # page 解包证据 pin

def test_turn_happy_path_sequence(web, monkeypatch):
    state, client = web
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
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
                         emitter=None, cancel_check=None, on_fail=None, **kwargs):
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
                         emitter=None, cancel_check=None, on_fail=None, **kwargs):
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
                        emitter=None, cancel_check=None, on_fail=None, **kwargs):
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


# ─── Task 11：审批 — WebConfirm + POST /api/approve/{req_id}（spec §5.2）───
# 真实 execute_tool 链（bash 真子进程，cmd shell=True 下 echo 可用）：
# 自建 WebConfirm 实例走 set_interactive_confirm 注册位，与端点经
# state.pending_confirm 天然同源。deny/timeout 文案断言子串已对
# tools.py 实际拒绝文案（"用户拒绝了本次 ..."）实证。

def _fake_emit_capture(state):
    captured = []
    state.current_emit = lambda t, d: captured.append((t, d))
    return captured

def test_approval_allow_flow(web):
    state, client = web
    # 默认档即要确认：_approve_override=None + bash 是 execute 级（tools.py 四态判定）
    captured = _fake_emit_capture(state)
    confirm = webserver.WebConfirm(state, timeout_s=2.0)
    tools.set_interactive_confirm(confirm)
    results = []
    def call_tool():
        results.append(tools.execute_tool(
            "bash", {"command": "echo hi"}))
    t = threading.Thread(target=call_tool, daemon=True)
    t.start()
    _wait_pending(state)                    # 确定性等审批单注册
    req_id = state.pending_confirm.req_id
    r = client.post(f"/api/approve/{req_id}", json={"decision": "allow"})
    assert r.status_code == 200
    t.join(3.0)
    assert "hi" in results[0]
    types = [x[0] for x in captured]
    assert types == ["approval_requested", "approval_resolved"]
    assert captured[0][1]["diff_preview"] == "echo hi"
    assert captured[1][1]["decision"] == "allow"

def test_approval_deny_blocks(web):
    state, client = web
    captured = _fake_emit_capture(state)
    confirm = webserver.WebConfirm(state, timeout_s=2.0)
    tools.set_interactive_confirm(confirm)
    results = []
    def call_tool():
        results.append(tools.execute_tool("bash", {"command": "echo no"}))
    t = threading.Thread(target=call_tool, daemon=True)
    t.start()
    _wait_pending(state)                    # 确定性等审批单注册
    client.post(f"/api/approve/{state.pending_confirm.req_id}",
                json={"decision": "deny"})
    t.join(3.0)
    assert "[安全拦截]" not in results[0]      # deny = 工具没跑
    assert "拒绝" in results[0]

def test_approval_allow_all_sets_session_level(web):
    state, client = web
    _fake_emit_capture(state)
    confirm = webserver.WebConfirm(state, timeout_s=2.0)
    tools.set_interactive_confirm(confirm)
    t = threading.Thread(target=lambda: tools.execute_tool(
        "bash", {"command": "echo a"}), daemon=True)
    t.start()
    _wait_pending(state)                    # 确定性等审批单注册
    r = client.post(f"/api/approve/{state.pending_confirm.req_id}",
                    json={"decision": "allow_all"})
    t.join(3.0)
    assert tools._approve_override == "all"     # I9 会话档生效
    try:
        # 后续 execute 级调用免确认（不再触发 approval_requested）
        assert "b" in tools.execute_tool("bash", {"command": "echo b"})
    finally:
        tools.set_auto_approve(None)            # 还原（conftest 不清这个；finally 防断言失败泄漏到后续用例）

def test_approval_timeout_denies(web):
    state, client = web
    captured = _fake_emit_capture(state)
    confirm = webserver.WebConfirm(state, timeout_s=0.2)
    tools.set_interactive_confirm(confirm)
    results = []
    t = threading.Thread(target=lambda: results.append(
        tools.execute_tool("bash", {"command": "echo t"})), daemon=True)
    t.start()
    t.join(5.0)
    assert results and "拒绝" in results[0]     # 超时从严 = deny
    assert captured[-1][0] == "approval_resolved"   # 超时照发决议事件（spec §5.2）
    assert captured[-1][1]["decision"] == "timeout"

def test_approval_state_reprojection(web):
    state, client = web
    captured = _fake_emit_capture(state)
    confirm = webserver.WebConfirm(state, timeout_s=5.0)
    tools.set_interactive_confirm(confirm)
    t = threading.Thread(target=lambda: tools.execute_tool(
        "bash", {"command": "echo p"}), daemon=True)
    t.start()
    _wait_pending(state)                    # 确定性等审批单注册
    body = client.get("/api/state").json()
    assert body["pending_approval"]["req_id"] == confirm.req_id
    assert body["pending_approval"]["diff_preview"] == "echo p"
    client.post(f"/api/approve/{confirm.req_id}", json={"decision": "deny"})
    t.join(3.0)

def test_approve_unknown_or_resolved_404_409(web):
    state, client = web
    assert client.post("/api/approve/deadbeef",
                       json={"decision": "allow"}).status_code == 404
    _fake_emit_capture(state)
    confirm = webserver.WebConfirm(state, timeout_s=5.0)
    confirm._begin("bash(command='x')", "bash", {"command": "x"})
    client.post(f"/api/approve/{confirm.req_id}", json={"decision": "deny"})
    r2 = client.post(f"/api/approve/{confirm.req_id}",
                     json={"decision": "allow"})
    assert r2.status_code == 409                # 已决议


# ─── Task 12：取消 — POST /api/cancel（协作式取消 + 审批挂起中取消）───

def test_cancel_mid_turn_interrupts(web, monkeypatch):
    state, client = web
    def cancellable_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                             emitter=None, cancel_check=None, on_fail=None, **kwargs):
        # 等取消标志（模拟流式中途），然后按真实内核语义返回 None；
        # 到期未置旗 → worker 走 turn_error → 精确等值断言红（fail loud）
        deadline = time.time() + 3
        while not cancel_check() and time.time() < deadline:
            time.sleep(0.02)
        return None, hist
    monkeypatch.setattr(webserver.kernel, "run_turn", cancellable_run_turn)
    got, t = _collect_events(client, state)     # collector 启动 + _wait_subscribed 在内
    r = client.post("/api/turn", json={"message": "长任务"})
    assert r.status_code == 202
    deadline = time.time() + 2                  # 确定性等 busy 置位（api_turn 同步置位，护栏防 cancel 撞 409）
    while not state.busy and time.time() < deadline:
        time.sleep(0.02)
    assert state.busy is True
    r = client.post("/api/cancel")
    assert r.status_code == 200
    deadline = time.time() + 2                 # busy False = worker 收尾完毕，事件已全部入队
    while state.busy and time.time() < deadline:
        time.sleep(0.02)
    assert state.busy is False
    for s in list(state.bus._subscribers): s.close()
    t.join(5.0)
    types = [e["type"] for e in got]
    assert types == ["turn_started", "turn_interrupted"]

def test_cancel_without_turn_409(web):
    _, client = web
    assert client.post("/api/cancel").status_code == 409

def test_cancel_during_pending_approval_denies_it(web):
    state, client = web
    _fake_emit_capture(state)
    confirm = webserver.WebConfirm(state, timeout_s=30.0)
    tools.set_interactive_confirm(confirm)
    results = []
    def flow():
        ok = tools.execute_tool("bash", {"command": "echo x"})
        results.append(ok)
    t = threading.Thread(target=flow, daemon=True)
    t.start()
    _wait_pending(state)                    # 确定性等审批单注册
    assert state.pending_confirm is not None        # 审批在途
    state.busy = True                # 模拟"turn 内审批挂起"（不经 /api/turn，端点 busy 门要先过）
    client.post("/api/cancel")
    t.join(3.0)
    state.busy = False
    assert "拒绝" in results[0]                      # pending 按 deny 决议
    # turn 层收尾（cancel 标志 → worker 检查点 → turn_interrupted）由
    # test_cancel_mid_turn_interrupts 的 worker 在场链路覆盖；本测试 pin 审批侧决议语义
    assert state.cancel_flag.is_set()

def test_cancel_does_not_poison_next_turn(web, monkeypatch):
    """防回归：单次取消永久毒化后续 turn。cancel_flag 是 per-turn 的——
    api_turn 准入时必须重绑新旗；若旗跨 turn 存活（重绑缺失/被删），
    同一 state 上取消 A 之后，B 的 worker 收尾检查旗已置位 → B 零工作
    即收 turn_interrupted。断言 pin B 正常 turn_done。"""
    state, client = web
    def cancellable_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                             emitter=None, cancel_check=None, on_fail=None, **kwargs):
        # 等取消标志（模拟流式中途），然后按真实内核语义返回 None；
        # 到期未置旗 → worker 走 turn_error → 精确等值断言红（fail loud）
        deadline = time.time() + 3
        while not cancel_check() and time.time() < deadline:
            time.sleep(0.02)
        return None, hist
    monkeypatch.setattr(webserver.kernel, "run_turn", cancellable_run_turn)
    got, t = _collect_events(client, state)     # 同一 collector 覆盖两个 turn
    r = client.post("/api/turn", json={"message": "长任务A"})
    assert r.status_code == 202
    deadline = time.time() + 2                  # 确定性等 busy 置位
    while not state.busy and time.time() < deadline:
        time.sleep(0.02)
    assert state.busy is True
    r = client.post("/api/cancel")
    assert r.status_code == 200
    deadline = time.time() + 2                 # busy False = A 收尾完毕
    while state.busy and time.time() < deadline:
        time.sleep(0.02)
    assert state.busy is False
    # 同一 state 再发 B（毒化回归的场景前提）：旗若跨 turn 存活，
    # B 的 fake 不查旗也会被 worker 收尾的旗检查拦成 turn_interrupted
    def plain_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                       emitter=None, cancel_check=None, on_fail=None, **kwargs):
        return "B 完成", hist       # 与 CLI 契约同口径：不含问答对，worker 负责并轮
    monkeypatch.setattr(webserver.kernel, "run_turn", plain_run_turn)
    r = client.post("/api/turn", json={"message": "任务B"})
    assert r.status_code == 202
    deadline = time.time() + 2                 # busy False = B 收尾完毕，事件全部入队
    while state.busy and time.time() < deadline:
        time.sleep(0.02)
    assert state.busy is False
    for s in list(state.bus._subscribers): s.close()
    t.join(5.0)
    types = [e["type"] for e in got]
    # B 的 fake 未发 message_done → worker 走备忘补发路径（answer 非 None 且
    # seen 空），故 B 事件段是 turn_started/message_done/turn_done 三发
    assert types == ["turn_started", "turn_interrupted",
                     "turn_started", "message_done", "turn_done"]
    assert state.history[-1]["content"] == "B 完成"   # B 正常并轮

def test_webapp_has_thinking_placeholder():
    """防回归（live 验收 #164）：流式静默窗口必须有占位提示。

    turn_started 即开气泡，但 reasoning delta 不下发 message_delta
    （provider 设计：思考内容不进正文流）→ GLM thinking / 历史压缩等
    静默期可达数十秒，页面只有一个零内容空气泡，用户感知「卡住不动」
    （live 二问卡住报告的观感根因）。占位修复属纯前端静态文件，本套
    无浏览器；此处钉住页面必须含 thinking-hint 占位类（CSS + 元素
    各至少一处），且首 delta 清除逻辑（appendDelta 附近引用 hint）
    ——静态形状断言，防占位被无意删掉。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    html = open(os.path.join(root, "webapp", "index.html"),
                encoding="utf-8").read()
    assert "thinking-hint" in html                     # 占位类名
    assert html.count("thinking-hint") >= 2            # CSS 规则 + 元素 class
    assert re.search(r"appendDelta[\s\S]{0,500}\bhint\b", html)  # 首 delta 清除


# ── M2 批追加：会话落盘隔离（autouse，作用于本文件全部用例）────────
@pytest.fixture(autouse=True)
def _isolated_agent_workspace(tmp_path, monkeypatch):
    """M2 起 build_state 尾部按 AGENT_WORKSPACE 解析会话落盘根。机器 .env
    可能把它指向真实工作区（含历史会话档），哨兵用例读到外来 history
    即假红；且测试产生的会话档不得写进真实目录。monkeypatch.setenv 先于
    fixture 内 build_state 执行，load_dotenv(override=False) 不会覆盖。"""
    monkeypatch.setenv("AGENT_WORKSPACE", str(tmp_path))

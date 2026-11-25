"""v0.20 M2 批会话核心测试（SessionStore 持久化 + 端点矩阵 + 兼容回归）。

对应 spec docs/superpowers/specs/2026-11-23-desktop-m2-ui-skeleton-design.md
§3/§4/§6。SessionStore 纯逻辑用例不碰 provider/模块级全局，只需 tmp_path；
端点矩阵用例（Task 3 起）需要 web fixture 时参照 test_v18_web_offline.py
的隔离纪律复制其 save/restore 结构。

运行：PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -v
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import session_store
from session_store import SessionRecord, SessionStore


def test_roundtrip(tmp_path):
    """to_disk/from_disk 往返一致（spec §3.1 末行：各字段含 file_activity
    均与落盘 JSON 一致）。"""
    store = SessionStore(tmp_path)
    rec = store.create()
    rec.title = "测试会话标题"
    rec.history = [{"role": "user", "content": "你好"},
                   {"role": "assistant", "content": "在"}]
    rec.cum_prompt = 12
    rec.cum_completion = 34
    rec.file_activity = [{"ts": "2026-01-01T00:00:00Z", "name": "write_file",
                          "path": "a.txt", "ok": True, "diff_preview": "--- a"}]
    store.save(rec)

    store2 = SessionStore(tmp_path)
    corrupt = store2.load_all()
    assert corrupt == []
    assert len(store2.records) == 1
    back = store2.records[rec.session_id]
    assert back.title == "测试会话标题"
    assert back.history == rec.history
    assert back.cum_prompt == 12 and back.cum_completion == 34
    assert back.file_activity == rec.file_activity
    assert back.created_at == rec.created_at


def test_atomic_write_no_tmp_left_and_survives_kill(tmp_path):
    """原子写（spec §3.2）：唯一 tmp 名 + os.replace；写后无 *.tmp 残留。"""
    store = SessionStore(tmp_path)
    rec = store.create()
    store.save(rec)
    assert list(tmp_path.rglob("*.tmp")) == []
    assert (tmp_path / ".agentkeel" / "sessions" / f"{rec.session_id}.json").exists()


def test_load_all_cleans_tmp_and_skips_corrupt(tmp_path, capsys):
    """启动加载（spec §3.2）：残留 *.tmp 清扫；损坏单文件跳过 + stderr
    警告，不炸启动（返回值供断言，警告打 stderr）。"""
    good = SessionStore(tmp_path)
    r1 = good.create()
    good.save(r1)
    sdir = tmp_path / ".agentkeel" / "sessions"
    (sdir / "stale.uuid1234.tmp").write_text("{}" * 100, encoding="utf-8")
    (sdir / "badfile.json").write_text("{not json", encoding="utf-8")

    store = SessionStore(tmp_path)
    corrupt = store.load_all()
    assert corrupt == ["badfile.json"]
    assert r1.session_id in store.records
    assert list(sdir.glob("*.tmp")) == []          # 清扫生效
    err = capsys.readouterr().err
    assert "badfile.json" in err and "损坏" in err


def test_load_all_missing_dir_returns_empty(tmp_path):
    store = SessionStore(tmp_path / "nonexistent")
    assert store.load_all() == []
    assert store.records == {}


def test_latest_orders_by_updated_at(tmp_path):
    store = SessionStore(tmp_path)
    a = store.create(); b = store.create()
    b.updated_at = "2099-01-01T00:00:00.000Z"      # 人为推新
    a.updated_at = "2001-01-01T00:00:00.000Z"
    assert store.latest() is b


def test_delete_removes_record_and_file(tmp_path):
    store = SessionStore(tmp_path)
    rec = store.create()
    store.save(rec)
    f = tmp_path / ".agentkeel" / "sessions" / f"{rec.session_id}.json"
    assert f.exists()
    store.delete(rec.session_id)
    assert rec.session_id not in store.records
    assert not f.exists()


def test_title_defaults_and_create_persists(tmp_path):
    store = SessionStore(tmp_path)
    rec = store.create()
    assert rec.title == "新会话"                    # spec §4.2 空会话显示
    assert (tmp_path / ".agentkeel" / "sessions" /
            f"{rec.session_id}.json").exists()      # create 即落盘


def _write_session_json(tmp_path, name, payload):
    sdir = tmp_path / ".agentkeel" / "sessions"
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / name).write_text(json.dumps(payload), encoding="utf-8")


def test_from_disk_legacy_missing_keys_defaults(tmp_path):
    """容错契约：legacy 缺键档照读（版本演进只增不删的前提取）。"""
    _write_session_json(tmp_path, "0a1b2c3d.json",
                        {"version": 1, "session_id": "0a1b2c3d",
                         "created_at": "2026-01-01T00:00:00.000Z",
                         "updated_at": "2026-01-01T00:00:00.000Z"})
    store = SessionStore(tmp_path)
    assert store.load_all() == []
    rec = store.records["0a1b2c3d"]
    assert rec.title == "新会话"
    assert rec.history == [] and rec.file_activity == []
    assert rec.cum_prompt == 0 and rec.cum_completion == 0


def test_from_disk_version_mismatch_still_loads(tmp_path):
    """version 不符照读——镜像语义下旧档不炸启动，写入时以当前版本覆写。"""
    _write_session_json(tmp_path, "9f8e7d6c.json",
                        {"version": 99, "session_id": "9f8e7d6c",
                         "title": "旧版会话"})
    store = SessionStore(tmp_path)
    assert store.load_all() == []
    assert store.records["9f8e7d6c"].title == "旧版会话"


def test_corrupt_ids_go_to_corrupt_list(tmp_path, capsys):
    """缺 session_id / session_id 非 8 位 hex（含 crafted 路径串，防
    pathlib 右操作数整体替换语义把 save/delete 引到目录外）→ 按损坏
    处理：入 corrupt 清单 + stderr 警告，不进 records。"""
    _write_session_json(tmp_path, "nosid.json",
                        {"version": 1, "title": "无 sid"})
    _write_session_json(tmp_path, "badsid.json",
                        {"version": 1, "session_id": "C:/foo",
                         "title": "坏 sid"})
    store = SessionStore(tmp_path)
    corrupt = store.load_all()
    assert sorted(corrupt) == ["badsid.json", "nosid.json"]
    assert store.records == {}
    err = capsys.readouterr().err
    assert "nosid.json" in err and "badsid.json" in err


def test_list_field_type_drift_falls_back_to_default(tmp_path):
    """list 字段类型漂移回退默认空列表，而非 list(str) 静默碎裂成
    字符清单（'abc' → ['a','b','c'] 的老行为）。"""
    _write_session_json(tmp_path, "11223344.json",
                        {"version": 1, "session_id": "11223344",
                         "history": "abc", "file_activity": {"k": 1}})
    store = SessionStore(tmp_path)
    assert store.load_all() == []
    rec = store.records["11223344"]
    assert rec.history == []
    assert rec.file_activity == []


def test_record_activity_caps_at_max():
    """append-only 上限（spec §5.4）：塞 101 条剩 100，首条为原第 2 条。"""
    rec = SessionRecord(session_id="a1b2c3d4")
    for i in range(101):
        rec.record_activity({"i": i})
    assert len(rec.file_activity) == 100
    assert rec.file_activity[0] == {"i": 1}
    assert rec.file_activity[-1] == {"i": 100}


def test_atomic_write_survives_mid_write_fault(tmp_path, monkeypatch):
    """durability 主张：写入中途夭折（fault injection）时既有目标档
    内容不变，残留 tmp 由下一次 load_all 清扫。"""
    store = SessionStore(tmp_path)
    rec = store.create()
    good_path = tmp_path / ".agentkeel" / "sessions" / f"{rec.session_id}.json"
    before = good_path.read_text(encoding="utf-8")

    real_write_text = Path.write_text

    def flaky_write_text(self, data, encoding=None):
        real_write_text(self, data, encoding=encoding)
        raise OSError("simulated kill mid-write")

    monkeypatch.setattr(Path, "write_text", flaky_write_text)
    with pytest.raises(OSError):
        store.save(rec)

    monkeypatch.undo()
    assert good_path.read_text(encoding="utf-8") == before   # 旧档未损
    sdir = tmp_path / ".agentkeel" / "sessions"
    assert len(list(sdir.glob("*.tmp"))) == 1                # 残留 tmp
    store2 = SessionStore(tmp_path)
    assert store2.load_all() == []                           # 清扫 + 正常载入
    assert list(sdir.glob("*.tmp")) == []
    assert rec.session_id in store2.records


# ── Task 3：AppState 重构 + 信封 session_id + 归属路由 ──────────────
import threading
import time

import compaction
import console
import provider
import subagent
import tools
import webserver

fastapi = pytest.importorskip("fastapi")     # 先挡 fastapi 缺失，再 import webserver
from fastapi.testclient import TestClient


# ── Task 6a：令牌鉴权 ──────────────────────────────────────────────
# web_token fixture：与 web fixture 同隔离纪律，差异仅一处——
# create_app(state, token=TEST_TOKEN)。模块顶定义：
TEST_TOKEN = "t" * 64            # 自造测试值，非真实凭据（可入库存）


@pytest.fixture()
def web(monkeypatch, tmp_path):
    """装配好的 AppState + TestClient（不含 uvicorn）。test_v18_web_offline
    同款隔离纪律，另 AGENT_WORKSPACE 指向 tmp_path（会话落盘隔离）。
    yield 三元组 (state, client, tmp_path)。"""
    import mcp, extensions, commands
    monkeypatch.setattr(mcp, "load_tools", lambda: [])
    monkeypatch.setattr(extensions, "load_all", lambda **k: None)
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_MODEL", "fake")
    # 置空而非 delenv（v18 同款注释）：init_profiles 内部 load_dotenv(override=False)，
    # delenv 后 .env 的 LLM_PROFILES 被灌回走多档案路径；setenv("") 顶得住
    monkeypatch.setenv("LLM_PROFILES", "")
    monkeypatch.setenv("AGENT_WORKSPACE", str(tmp_path))   # 会话落盘隔离（M2）
    saved_confirm = tools._interactive_confirm
    saved_override = tools._approve_override
    saved_hk = (compaction._hk_client, compaction._hk_cfg)
    saved_profiles = (provider._PROFILES, provider._CURRENT)
    saved_ctx = (subagent._client, subagent._cfg,
                 subagent._max_iterations, subagent._session_id)

    def _restore():
        """全部手工还原收拢一处：setup 段抛异常也要跑（v18 同款）。"""
        console.set_spinner_enabled(True)
        tools.set_interactive_confirm(saved_confirm)
        tools._approve_override = saved_override
        assert (tools._interactive_confirm is None
                and tools._approve_override is None)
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
    yield state, client, tmp_path
    _restore()


@pytest.fixture()
def web_token(monkeypatch, tmp_path):
    """web 同款 + create_app 携带 token（鉴权矩阵用例）。yield
    (state, client, tmp_path)。"""
    import mcp, extensions, commands
    monkeypatch.setattr(mcp, "load_tools", lambda: [])
    monkeypatch.setattr(extensions, "load_all", lambda **k: None)
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_MODEL", "fake")
    # 置空而非 delenv（v18 同款注释）：init_profiles 内部 load_dotenv(override=False)，
    # delenv 后 .env 的 LLM_PROFILES 被灌回走多档案路径；setenv("") 顶得住
    monkeypatch.setenv("LLM_PROFILES", "")
    monkeypatch.setenv("AGENT_WORKSPACE", str(tmp_path))   # 会话落盘隔离（承重行：缺它落到用户主目录）
    saved_confirm = tools._interactive_confirm
    saved_override = tools._approve_override
    saved_hk = (compaction._hk_client, compaction._hk_cfg)
    saved_profiles = (provider._PROFILES, provider._CURRENT)
    saved_ctx = (subagent._client, subagent._cfg,
                 subagent._max_iterations, subagent._session_id)

    def _restore():
        """全部手工还原收拢一处：setup 段抛异常也要跑（v18 同款）。"""
        console.set_spinner_enabled(True)
        tools.set_interactive_confirm(saved_confirm)
        tools._approve_override = saved_override
        assert (tools._interactive_confirm is None
                and tools._approve_override is None)
        compaction._hk_client, compaction._hk_cfg = saved_hk
        provider._PROFILES, provider._CURRENT = saved_profiles
        subagent._client, subagent._cfg, subagent._max_iterations, subagent._session_id = saved_ctx

    try:
        state = webserver.build_state()
        assert provider.current_profile() == "default"   # 隔离保证自我执法
        app = webserver.create_app(state, token=TEST_TOKEN)
        client = TestClient(app)
    except BaseException:
        _restore()
        raise
    yield state, client, tmp_path
    _restore()


def _wait_subscribed(state, timeout=5.0):
    """确定性等 SSE 订阅注册（bus._subscribers 非空），替代 sleep 猜测。"""
    deadline = time.time() + timeout
    while not state.bus._subscribers and time.time() < deadline:
        time.sleep(0.01)


def _collect_events(client, state, headers=None):
    """后台线程 GET /api/events 全量缓冲；主线程确定性等订阅注册，
    返回 (got 列表, 线程)。触发完事件后主线程对 state.bus._subscribers
    逐个 close() 哨兵收尾，再 t.join(5.0) 后解析 got（v18 同款形态）。"""
    got = []
    def run():
        r = client.get("/api/events", headers=headers)
        for line in r.text.split("\n"):
            if line.startswith("data: "):
                got.append(json.loads(line[len("data: "):]))
    t = threading.Thread(target=run, daemon=True)
    t.start()
    _wait_subscribed(state)
    return got, t


def _wait_turn_over(state):
    """确定性等 worker 收尾（busy 回 False = 事件已全部入队，v18 同款）。
    deadline 放宽只更耐心，无假绿面（慢 CI 下 busy 未落不误杀）。"""
    deadline = time.time() + 5
    while state.busy and time.time() < deadline:
        time.sleep(0.02)
    assert state.busy is False


def test_state_project_session_id_and_active(web):
    state, client, _tmp = web
    r = client.get("/api/state")
    assert r.status_code == 200
    body = r.json()
    assert body["session_id"] == state.active_id          # 十键：+session_id
    assert body["busy"] is False
    assert body["file_activity"] == []                    # +file_activity
    assert "history" in body                              # 原九键全保留


def test_envelope_injects_session_id(web, monkeypatch):
    """16 事件信封统一带 session_id（spec §3.3，与 turn_id 同法）。"""
    state, client, _tmp = web
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
        emitter("message_delta", {"text": "你"})
        emitter("message_done", {"text": "你好"})
        return "你好", hist
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    got, t = _collect_events(client, state)
    r = client.post("/api/turn", json={"message": "你好"})
    assert r.status_code == 202
    _wait_turn_over(state)
    for s in list(state.bus._subscribers):
        s.close()
    t.join(5.0)
    live = [e for e in got if e["type"] != "resync"]
    assert live, "应收到 turn 事件流"
    for e in live:
        assert e["data"]["session_id"] == state.active_id
        assert e["data"]["turn_id"]                       # v0.19 语义不回归


def test_turn_routes_to_requested_session(web, monkeypatch):
    """POST /api/turn 带 session_id → turn 写入该会话档案（spec §4.2
    turn 归属）；无参缺省=活跃（webapp 兼容形态）。判别力：活跃是 A、
    请求指定 B——写入必须落 B 且 A 不动。"""
    state, client, _tmp = web
    rec_a = state.active
    rec_b = state.store.create()
    assert state.active_id == rec_a.session_id            # 前置：活跃仍是 A
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
        return "reply-for-" + sid, hist
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    r = client.post("/api/turn", json={"message": "你好",
                                       "session_id": rec_b.session_id})
    assert r.status_code == 202
    _wait_turn_over(state)
    assert rec_b.history == [
        {"role": "user", "content": "你好"},
        {"role": "assistant", "content": "reply-for-" + rec_b.session_id}]
    assert rec_a.history == []                            # A 未被污染


def test_turn_unknown_session_404(web):
    state, client, _tmp = web
    r = client.post("/api/turn", json={"message": "x", "session_id": "nope"})
    assert r.status_code == 404


def test_state_unknown_session_404(web):
    state, client, _tmp = web
    assert client.get("/api/state?session_id=nope").status_code == 404


def test_file_activity_recorded_on_write_file_finish(web, monkeypatch):
    """write_file 收尾 → file_activity 追加（spec §5.4：只记 write_file；
    ok=False 的 deny 也记「试图变更」）。路径从 started 载荷按 call_index
    接力——finished 载荷不带 arguments（react.py:312-318 实测）。"""
    state, client, _tmp = web
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
        emitter("tool_call_started", {"call_index": 1, "name": "write_file",
                                      "arguments": {"path": "a.txt", "content": "x"}})
        emitter("tool_call_finished", {"call_index": 1, "name": "write_file",
                                       "ok": False, "duration_ms": 3,
                                       "result": "用户拒绝"})
        return "被拒", hist
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    r = client.post("/api/turn", json={"message": "写个文件"})
    assert r.status_code == 202
    _wait_turn_over(state)
    acts = state.active.file_activity
    assert len(acts) == 1
    assert acts[0]["name"] == "write_file"
    assert acts[0]["path"] == "a.txt"                     # started 接力而来
    assert acts[0]["ok"] is False                         # deny 也记


def test_file_activity_diff_preview_stashed(web, monkeypatch):
    """approval_requested 暂存 diff_preview → 同名 write_file 收尾条目
    携带快照；read_file 收尾不入档（WRITE_TOOLS 只含 write_file）。"""
    state, client, _tmp = web
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
        emitter("approval_requested", {"req_id": "r1", "name": "write_file",
                                       "arguments": {"path": "a.txt"},
                                       "diff_preview": "--- a/x",
                                       "description": "写文件"})
        emitter("tool_call_started", {"call_index": 1, "name": "write_file",
                                      "arguments": {"path": "a.txt", "content": "x"}})
        emitter("tool_call_finished", {"call_index": 1, "name": "write_file",
                                       "ok": True, "duration_ms": 3,
                                       "result": "写入成功"})
        emitter("tool_call_started", {"call_index": 2, "name": "read_file",
                                      "arguments": {"path": "a.txt"}})
        emitter("tool_call_finished", {"call_index": 2, "name": "read_file",
                                       "ok": True, "duration_ms": 1,
                                       "result": "文件内容……"})
        return "完成", hist
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    r = client.post("/api/turn", json={"message": "改完再读"})
    assert r.status_code == 202
    _wait_turn_over(state)
    acts = state.active.file_activity
    assert len(acts) == 1                                 # read_file 不入档
    assert acts[0]["diff_preview"] == "--- a/x"           # 暂存取走


def test_backward_compat_no_param_unchanged(web, monkeypatch):
    """无参形态与 v0.19 逐项一致（spec §4.4 红线）。"""
    state, client, _tmp = web
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
        return "ok", hist
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    r = client.get("/api/state")
    assert r.status_code == 200
    body = r.json()
    for key in ("busy", "pending_approval", "history", "route_mode",
                "profile", "cum_prompt", "cum_completion",
                "route_modes", "available_profiles"):
        assert key in body
    r2 = client.post("/api/turn", json={"message": "hi"})   # 无 session_id
    assert r2.status_code == 202


# ── Task 4：sessions 端点矩阵 ──────────────────────────────────────

def test_sessions_list_sorted_and_busy_marked(web):
    """GET /api/sessions（spec §4.1）：(created_at, session_id) 元组倒序；
    busy 只标 owner。"""
    state, client, _tmp = web
    rec_b = state.store.create()
    rec_b.title = "会话 B"
    rec_b.created_at = "2099-01-01T00:00:00.000Z"   # 显式钉死，不赌时钟精度
    state.store.save(rec_b)
    state.active_id = rec_b.session_id
    state.busy = True
    state.owner_session_id = state.active_id        # B 在跑
    r = client.get("/api/sessions")
    assert r.status_code == 200
    body = r.json()
    assert body["active_id"] == rec_b.session_id
    ids = [s["session_id"] for s in body["sessions"]]
    assert ids[0] == rec_b.session_id               # created_at 最新 → 首位
    busy_flags = {s["session_id"]: s["busy"] for s in body["sessions"]}
    assert busy_flags[rec_b.session_id] is True
    assert all(v is False for k, v in busy_flags.items()
               if k != rec_b.session_id)
    # 摘要字段齐（spec §4.1 SessionSummary）
    for s in body["sessions"]:
        assert set(s) >= {"session_id", "title", "created_at",
                          "updated_at", "busy"}


def test_sessions_list_tiebreak_by_session_id(web):
    """同 created_at 并列时按 session_id 字典序倒序（spec §4.1 稳定排序：
    同毫秒会话不再随内部 dict 顺序抖动）。"""
    state, client, _tmp = web
    base = "2026-03-01T00:00:00.000Z"
    rec_a = state.store.create()
    rec_a.created_at = base
    rec_a.title = "同毫秒 A"
    state.store.save(rec_a)
    rec_z = state.store.create()
    rec_z.created_at = base
    rec_z.title = "同毫秒 Z"
    state.store.save(rec_z)
    r = client.get("/api/sessions")
    assert r.status_code == 200
    body = r.json()
    ids = [s["session_id"] for s in body["sessions"]]
    ia, iz = ids.index(rec_a.session_id), ids.index(rec_z.session_id)
    assert abs(ia - iz) == 1                        # 两并列会话相邻
    tied = [body["sessions"][i] for i in sorted((ia, iz))]
    assert tied == sorted(tied, key=lambda s: s["session_id"],
                          reverse=True)             # 字典序大者在前


def test_sessions_list_order_immune_to_touch(web):
    """回归（spec §4.1）：turn 收尾 touch/save（updated_at 推进）后列表
    顺序零漂移——排序键已与 updated_at 解耦。"""
    state, client, _tmp = web
    rec_x = state.store.create()
    # created_at 与 updated_at 必须都钉旧值：SessionRecord 构造时两者同为
    # now_iso()（session_store.py:42-43），只钉 created_at 则 updated_at 仍比
    # 夹具新 → 旧排序下 X 天然居首，touch 前后不动，红门虚设
    rec_x.created_at = "2026-04-01T00:00:00.000Z"
    rec_x.updated_at = "2026-04-01T00:00:00.000Z"   # 双旧值 → 旧排序恒居次位
    rec_x.title = "次序 X"
    state.store.save(rec_x)
    before = [s["session_id"]
              for s in client.get("/api/sessions").json()["sessions"]]
    assert before[1] == rec_x.session_id            # 前提自证：X 确居次位
    rec_x.title = "次序 X 改"
    state.store.touch(rec_x)          # 模拟 turn 收尾：updated_at 被推进
    state.store.save(rec_x)
    after = [s["session_id"]
             for s in client.get("/api/sessions").json()["sessions"]]
    assert before == after            # 旧实现下 X 跳到首位 → 必红


def test_create_session_switches_active_even_when_busy(web):
    """POST /api/sessions（spec §4.1）：busy 放行（后台任务继续跑）；
    新会话即活跃；空档案 title=新会话。"""
    state, client, _tmp = web
    state.busy = True
    state.owner_session_id = state.active_id
    r = client.post("/api/sessions")
    assert r.status_code == 201
    body = r.json()
    assert body["session_id"] == state.active_id    # 已切换
    assert body["title"] == "新会话"


def test_activate_switches_and_persists(web):
    """POST /api/sessions/{sid}/activate（spec §3.2 写入时机：切换）。"""
    state, client, tmp = web
    rec_a_id = state.active_id
    rec_b = state.store.create()
    # create 即落盘（Task 2 语义），先删档再切换——否则存在性断言测不出
    # 「切换时 flush」这件事本身
    f = Path(tmp) / ".agentkeel" / "sessions" / f"{rec_a_id}.json"
    f.unlink()
    assert not f.exists()
    r = client.post(f"/api/sessions/{rec_b.session_id}/activate")
    assert r.status_code == 200
    assert state.active_id == rec_b.session_id
    assert f.exists()                               # 切换把原活跃 flush 回盘


def test_activate_unknown_404(web):
    state, client, _tmp = web
    assert client.post("/api/sessions/nope/activate").status_code == 404


def test_delete_active_falls_back_to_latest_or_new(web):
    """DELETE 活跃会话 → 回落最新余档；无余档则新建空会话（spec §4.2）。"""
    state, client, _tmp = web
    rec_b = state.store.create()
    rec_b.updated_at = "2099-01-01T00:00:00.000Z"   # 比 A 新
    r = client.delete(f"/api/sessions/{state.active_id}")
    assert r.status_code == 200
    assert state.active_id == rec_b.session_id
    # 再删到只剩一个、删光
    r = client.delete(f"/api/sessions/{rec_b.session_id}")
    assert r.status_code == 200
    assert state.active_id in state.store.records   # 新建空会话顶上
    assert len(state.store.records) == 1


def test_delete_busy_owner_409_but_other_ok(web):
    """DELETE owner==busy → 409（spec §4.1）；DELETE 非 owner 放行。"""
    state, client, _tmp = web
    busy_id = state.active_id
    other = state.store.create()
    state.busy = True
    state.owner_session_id = busy_id
    assert client.delete(f"/api/sessions/{busy_id}").status_code == 409
    assert client.delete(f"/api/sessions/{other.session_id}").status_code == 200


def test_delete_unknown_404(web):
    state, client, _tmp = web
    assert client.delete("/api/sessions/nope").status_code == 404


# ── Task 4 覆盖补缺（Task 3 评审 ae3da88 遗留契约）─────────────────

def test_busy_409_names_owner_title(web, monkeypatch):
    """busy 409 文案报 owner 会话标题（spec §5.3：用户看得见谁占着通道）。"""
    state, client, _tmp = web
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
        import time as _t
        _t.sleep(1.0)                     # 慢 CI 防 flaky：占位窗口加宽
        return "慢回复", hist
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    state.active.title = "占坑会话"
    r1 = client.post("/api/turn", json={"message": "第一个"})
    assert r1.status_code == 202
    # 无 SSE 订阅需求，_wait_subscribed 只会空转等满超时（turn 0.3s 早收尾）；
    # busy=True 在 202 返回前已锁内置位，下方循环首轮即过
    deadline = time.time() + 2
    while not state.busy and time.time() < deadline:
        time.sleep(0.02)
    r2 = client.post("/api/turn", json={"message": "第二个"})
    assert r2.status_code == 409
    assert "占坑会话" in r2.json()["detail"]
    _wait_turn_over(state)


def test_envelope_routes_to_non_active_session(web, monkeypatch):
    """turn 路由到非活跃会话 B 时，事件信封带 B 的 session_id（spec §4.2
    「即使 UI 已切走，事件仍流向原会话」）。"""
    state, client, _tmp = web
    rec_b = state.store.create()
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
        emitter("message_delta", {"text": "x"})
        return "done", hist
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    got, t = _collect_events(client, state)
    r = client.post("/api/turn", json={"message": "你好",
                                       "session_id": rec_b.session_id})
    assert r.status_code == 202
    _wait_turn_over(state)
    for s in list(state.bus._subscribers):
        s.close()
    t.join(5.0)
    live = [e for e in got if e["type"] == "message_delta"]
    assert live
    for e in live:
        assert e["data"]["session_id"] == rec_b.session_id


def test_per_session_busy_projection(web, monkeypatch):
    """api_state per-session 视图：owner 会话 busy=True，其余 False；
    无参形态恒 owner 投影（v0.19 语义）。"""
    state, client, _tmp = web
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
        import time as _t
        _t.sleep(1.0)                     # 慢 CI 防 flaky：占位窗口加宽
        return "慢回复", hist
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    other = state.store.create()
    r = client.post("/api/turn", json={"message": "跑起来"})
    assert r.status_code == 202
    # 无 SSE 订阅需求，_wait_subscribed 只会空转等满超时（turn 0.3s 早收尾）；
    # busy=True 在 202 返回前已锁内置位，下方循环首轮即过
    deadline = time.time() + 2
    while not state.busy and time.time() < deadline:
        time.sleep(0.02)
    owner_id = state.owner_session_id
    r_owner = client.get(f"/api/state?session_id={owner_id}")
    r_other = client.get(f"/api/state?session_id={other.session_id}")
    assert r_owner.json()["busy"] is True
    assert r_other.json()["busy"] is False
    assert r_other.json()["pending_approval"] is None
    _wait_turn_over(state)


def test_sessions_endpoints_concurrent_smoke(web, monkeypatch):
    """端点线程并发面冒烟：create/delete 与 GET /api/sessions 并发交错，
    全程无 500（锁内快照把迭代窗口收窄到副本拷贝；写侧 create/delete
    同锁配合后，迭代与增删完整串行化）。"""
    state, client, _tmp = web
    errors = []

    def hammer(i):
        for j in range(5):
            try:
                r = client.post("/api/sessions")
                assert r.status_code == 201, r.status_code
                if j % 2 == 1:
                    sid = r.json()["session_id"]
                    d = client.delete(f"/api/sessions/{sid}")
                    assert d.status_code == 200, d.status_code
            except BaseException as e:      # 线程内异常不能丢
                errors.append(f"worker{i}.{j}: {e}")

    import threading as _th
    threads = [_th.Thread(target=hammer, args=(i,), daemon=True)
               for i in range(4)]
    for t in threads:
        t.start()
    for k in range(40):                     # 主线程并发 poll
        r = client.get("/api/sessions")
        assert r.status_code == 200, (k, r.status_code)
        for t in threads:
            t.join(timeout=0.001)
    for t in threads:
        t.join(5.0)
    assert errors == []
    assert state.active_id in state.store.records


# ── Task 5：workspace tree / file + 防穿越 ─────────────────────────

def test_workspace_tree_lists_and_skips_agentkeel(web):
    state, client, tmp = web
    ws = Path(tmp)
    (ws / "src").mkdir(exist_ok=True)
    (ws / "src" / "a.py").write_text("x=1", encoding="utf-8")
    (ws / "b.txt").write_text("hi", encoding="utf-8")
    (ws / ".agentkeel" / "sessions").mkdir(parents=True, exist_ok=True)
    (ws / ".agentkeel" / "sessions" / "secret.json").write_text("{}", encoding="utf-8")
    r = client.get("/api/workspace/tree")
    assert r.status_code == 200
    body = r.json()
    paths = []
    def walk(nodes):
        for n in nodes:
            paths.append(n["path"])
            walk(n.get("children") or [])
    walk(body["nodes"])
    assert "b.txt" in paths and "src/a.py" in paths
    assert not any(".agentkeel" in p for p in paths)   # 私档不入树
    assert body["truncated"] is False


def test_workspace_tree_dirs_before_files_and_truncated(web, monkeypatch):
    """排序：目录优先、各自字母序；节点预算触顶 truncated=True。
    预算 4：aa_dir + zz_dir + inner（zz_dir 的子节点）+ a_file.txt 恰好
    用完，z_file.txt 被跳过——同时钉「文件在列时目录必在前」与「触顶
    截断」两件事（单文件布局下文件恒为被跳项，两者不可兼得）。"""
    import webserver as ws_mod
    monkeypatch.setattr(ws_mod, "WORKSPACE_TREE_MAX_NODES", 4)
    state, client, tmp = web
    ws = Path(tmp)
    (ws / "zz_dir" / "inner").mkdir(parents=True, exist_ok=True)
    (ws / "aa_dir").mkdir(exist_ok=True)
    (ws / "a_file.txt").write_text("x", encoding="utf-8")
    (ws / "z_file.txt").write_text("y", encoding="utf-8")
    r = client.get("/api/workspace/tree")
    body = r.json()
    names = [n["name"] for n in body["nodes"]]
    assert names.index("zz_dir") < names.index("a_file.txt")   # 目录在前
    assert "a_file.txt" in names
    assert "z_file.txt" not in names                           # 预算触顶被跳
    assert body["truncated"] is True


def test_workspace_file_preview_ok_and_missing(web):
    state, client, tmp = web
    (Path(tmp) / "note.md").write_text("# 标题\n正文", encoding="utf-8")
    r = client.get("/api/workspace/file", params={"path": "note.md"})
    assert r.status_code == 200
    body = r.json()
    assert body["content"].startswith("# 标题")
    assert body["truncated"] is False
    assert client.get("/api/workspace/file",
                      params={"path": "ghost.md"}).status_code == 404


def test_workspace_file_blocks_traversal_and_escape(web):
    """防穿越（spec §4.3）：../ 越界与外部绝对路径一律 404（不泄露
    存在性差异）。先在 workspace 外放一个真实文件，证明拒绝的是
    「越界」而非「不存在」。"""
    state, client, tmp = web
    outside = Path(tmp).parent / "outside_secret.txt"
    outside.write_text("TOP SECRET", encoding="utf-8")
    try:
        (Path(tmp) / "sub").mkdir(exist_ok=True)
        (Path(tmp) / "sub" / "f.txt").write_text("ok", encoding="utf-8")
        # ../ 越界（拼到 workspace 外）
        assert client.get("/api/workspace/file",
                          params={"path": "sub/../../outside_secret.txt"}
                          ).status_code == 404
        # 外部绝对路径
        assert client.get("/api/workspace/file",
                          params={"path": str(outside)}).status_code == 404
        # 合法相对路径不受影响
        assert client.get("/api/workspace/file",
                          params={"path": "sub/f.txt"}).status_code == 200
    finally:
        outside.unlink(missing_ok=True)


def test_workspace_file_blocks_symlink_escape(web):
    """symlink 指向 workspace 外 → 404（resolve 解引用，spec §7 测试清单
    「symlink」项；越界/不存在统一 404 统一 detail）。Windows 无特权建
    symlink 会 OSError——平台/权限不支持则 skip。"""
    state, client, tmp = web
    outside = Path(tmp).parent / "outside_link_target.txt"
    outside.write_text("TOP SECRET", encoding="utf-8")
    link = Path(tmp) / "evil.lnk"
    try:
        link.symlink_to(outside)
        assert client.get("/api/workspace/file",
                          params={"path": "evil.lnk"}).status_code == 404
        r_ok = client.get("/api/workspace/file",
                          params={"path": "evil.lnk"})
        assert "TOP SECRET" not in (r_ok.text or "")
    except OSError:
        pytest.skip("当前平台/权限不支持 symlink")
    finally:
        outside.unlink(missing_ok=True)


def test_workspace_file_binary_422_and_truncation(web):
    """二进制（NUL 字节）→ 422 不给文本预览（spec §4.1/§7「二进制 422」）；
    >256KB 截断标记 truncated=True（spec §9「截断与二进制态」）。"""
    state, client, tmp = web
    (Path(tmp) / "img.bin").write_bytes(b"\x00\x01binary")
    assert client.get("/api/workspace/file",
                      params={"path": "img.bin"}).status_code == 422
    big = "x" * (256 * 1024 + 10)                    # ASCII：字节=字符
    (Path(tmp) / "big.txt").write_text(big, encoding="utf-8")
    r = client.get("/api/workspace/file", params={"path": "big.txt"})
    assert r.status_code == 200
    body = r.json()
    assert body["truncated"] is True
    assert len(body["content"]) == 256 * 1024        # 只预览前 256KB


def test_token_missing_or_wrong_rejected(web_token):
    _state, client, _tmp = web_token
    assert client.get("/api/state").status_code == 401
    assert client.get("/api/state",
                      params={"token": "x" * 64}).status_code == 401
    r = client.get("/api/state", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401
    assert r.json() == {"detail": "unauthorized"}   # 不 echo 提供值


def test_token_bearer_header_and_query_accepted(web_token):
    _state, client, _tmp = web_token
    r = client.get("/api/state",
                   headers={"Authorization": f"Bearer {TEST_TOKEN}"})
    assert r.status_code == 200
    r2 = client.get("/api/state", params={"token": TEST_TOKEN})   # SSE 兜底
    assert r2.status_code == 200


def test_token_non_api_paths_open_and_no_token_app_unaffected(web_token):
    """仅 /api/* 拦截；无 token 形态（webapp create_app(state)）零影响。
    不堆叠 web fixture：两个 fixture 各自 build_state 都会注册新 WebConfirm，
    先 teardown 的一方 restore 回非 None confirm，撞碎 _restore 的
    `assert is None` 自执法——无 token 形态直接用同 state 现建。"""
    _state, client_t, _tmp = web_token
    assert client_t.get("/").status_code == 200     # 页面不拦
    plain = TestClient(webserver.create_app(_state))   # webapp 无 token 形态
    assert plain.get("/api/state").status_code == 200   # 无 token 全放行


def test_token_preflight_options_bypasses_auth(web_token):
    """CORS 外层（spec §6.1 安装顺序）：preflight OPTIONS 不带凭据也 200；
    401 响应带 CORS 放行头。"""
    _state, client, _tmp = web_token
    pre = client.options("/api/state", headers={
        "Origin": "null",
        "Access-Control-Request-Method": "GET"})
    assert pre.status_code == 200
    denied = client.get("/api/state", headers={"Origin": "null"})
    assert denied.status_code == 401
    assert denied.headers.get("access-control-allow-origin") is not None


# ── Task 6b：WebConfirm 竞态锁（spec §2.1 第 5 项「彻底关窗」）──────

def test_webconfirm_resolve_wins_over_timeout(web):
    """行为探针（主窗口）：resolve() 完整落地后，无论 wait 返回什么，
    __call__ 返回 resolve 裁决——超时路径让位。resolve 必须落在 patched
    wait 内部：__call__ 一进来就 _begin（重置 _decision=None + clear event），
    事前 resolve 的裁决会被 _begin 抹掉，测的就不是目标窗口了。「wait
    返回 False、resolve 恰在返回与检查之间落地」正是注释描述的竞态窗。"""
    state, client, _tmp = web
    from webserver import WebConfirm
    confirm = WebConfirm(state)
    state.pending_confirm = confirm
    state.current_emit = lambda t, d: None
    def fake_wait(timeout=None):
        confirm.resolve("allow")                       # wait 假超时前裁决落地
        return False
    confirm._event.wait = fake_wait
    got = confirm("写文件", "write_file", {"path": "a.txt", "content": "x"})
    assert got is True
    assert confirm._decision == "allow"


def test_webconfirm_timeout_judgement_and_resolve_share_lock(web):
    """结构探针（残余窗口的载体）：超时判定段与 resolve 段都在同一把
    _lock 临界区内。行为探针只能钉「resolve 先落地」的主窗口；is_set()
    检查与赋值之间的纳秒级交错无法行为级决定性复现，靠锁的结构串行
    关闭——本探针锁死实现载体（回退即红）。"""
    state, client, _tmp = web
    import webserver as ws_mod
    confirm = ws_mod.WebConfirm(state)
    state.pending_confirm = confirm
    state.current_emit = lambda t, d: None

    real_lock = confirm._lock
    seq: list[str] = []

    class SpyLock:
        def __enter__(self):
            seq.append("acquire")
            return real_lock.__enter__()

        def __exit__(self, *a):
            seq.append("release")
            return real_lock.__exit__(*a)

    confirm._event.wait = lambda timeout=None: False
    confirm._lock = SpyLock()
    confirm("写文件", "write_file", {"path": "a.txt"})
    assert "acquire" in seq and seq.count("acquire") == seq.count("release")

    seq.clear()
    confirm._lock = SpyLock()
    confirm.resolve("deny")
    assert seq == ["acquire", "release"]

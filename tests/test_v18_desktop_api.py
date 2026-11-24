"""v0.19 Desktop 批后端增量测试（FastAPI TestClient，零网络）。

对应 spec docs/superpowers/specs/2026-11-20-desktop-dialog-loop-design.md §4/§6.
隔离纪律与 test_v18_web_offline.py 完全同款（复制其 fixture——那套
save/restore 执法是实证过的，不要简化）。

运行：PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py -v
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

import compaction
import console
import main
import memory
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


# ── Task 1: format_message_with_attachments ──────────────────────────

def test_format_message_no_attachments():
    assert webserver.format_message_with_attachments("帮我看看", []) == "帮我看看"


def test_format_message_with_attachments_lists_paths():
    out = webserver.format_message_with_attachments(
        "检查错误处理", ["D:\\VibeCoding\\AgentKeel\\provider.py",
                        "C:\\Users\\me\\Desktop\\note.txt"])
    assert out.startswith("检查错误处理\n\n[用户附加了以下文件路径，可用 read_file 查看内容]")
    assert "- D:\\VibeCoding\\AgentKeel\\provider.py" in out
    assert "- C:\\Users\\me\\Desktop\\note.txt" in out


# ── Task 2: provider.profile_client_cfg ──────────────────────────────

@pytest.fixture()
def two_profiles(monkeypatch):
    """双档案 env 下 init_profiles，验返回缓存 client；save/restore 同 web。"""
    import mcp, extensions
    monkeypatch.setattr(mcp, "load_tools", lambda: [])
    monkeypatch.setattr(extensions, "load_all", lambda **k: None)
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.setenv("LLM_PROFILES", "a,b")
    monkeypatch.setenv("LLM_A_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_A_MODEL", "fake-a")
    monkeypatch.setenv("LLM_B_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_B_MODEL", "fake-b")
    monkeypatch.setenv("LLM_DEFAULT_PROFILE", "a")   # 钉死启动档，防 .env 灌入
    saved_profiles = (provider._PROFILES, provider._CURRENT)
    saved_hk = (compaction._hk_client, compaction._hk_cfg)
    try:
        provider.init_profiles()
        assert provider.current_profile() == "a"      # 隔离保证自我执法，同 web:68
        yield
    finally:
        provider._PROFILES, provider._CURRENT = saved_profiles
        compaction._hk_client, compaction._hk_cfg = saved_hk


def test_profile_client_cfg_returns_cached_client(two_profiles):
    client, cfg = provider.profile_client_cfg("b")
    assert cfg.model == "fake-b"
    assert client is provider._PROFILES["b"].client   # 缓存零构造，非新建
    assert cfg is provider._PROFILES["b"].cfg         # 零构造对 tuple 两个成员都成立
    assert (provider.profile_client_cfg(provider.current_profile())
            == provider.active())                     # override 现档 ≡ active()（Task 5 契约）


def test_profile_client_cfg_unknown_name_is_none(two_profiles):
    assert provider.profile_client_cfg("nope") is None


# ── Task 3: run_turn route_mode_override ─────────────────────────────

@pytest.fixture()
def kernel_state(monkeypatch, tmp_path):
    """最小 run_turn 环境：只 init_profiles，不起 TestClient。

    AGENT_MEMORY_DB 必须指 tmp_path——fake 返回成功 answer 后 run_turn
    成功路径会 memory.log_message 落库，不隔离就写脏真实库（v0.13.2
    成文教训，test_v18_offline._isolated_db 同款）。"""
    monkeypatch.setenv("AGENT_MEMORY_DB", str(tmp_path / "mem.db"))
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.setenv("LLM_PROFILES", "")
    monkeypatch.setenv("LLM_DEFAULT_PROFILE", "")   # 防 .env 灌入非空默认档（Task 2 评审同款教训）
    saved_hk = (compaction._hk_client, compaction._hk_cfg)
    saved_profiles = (provider._PROFILES, provider._CURRENT)
    try:
        provider.init_profiles()
        memory.init_db()                              # 真落库路径可走（tmp 库，同 _isolated_db 前例）
        assert provider.current_profile() == "default"   # 隔离保证自我执法（同 web:68 纪律）
        yield
    finally:
        compaction._hk_client, compaction._hk_cfg = saved_hk
        provider._PROFILES, provider._CURRENT = saved_profiles


def _run_turn_capture(monkeypatch, override, inner="react"):
    """跑一轮 run_turn，捕获路由决策行与实际进的内核。
    返回 (route_called, router_line, inner_used)。

    patch 目标是 main 命名空间的 route——main.py L64 `from router import
    route` 已把函数绑进 main，patch router.route 拦不到（仓库先例
    test_v12_offline / test_v18_offline 同款）。两个内核入口都 patch
    且非预期入口抛错——fail-fast，不让错误派发白耗断连重试。"""
    import io, contextlib
    import router
    called = {"route": 0, "inner": None}
    client, cfg = provider.active()

    def fake_route(user_input, client=None, cfg=None):
        called["route"] += 1
        return router.Decision(mode="react", reason="fake-discriminated")

    monkeypatch.setattr(main, "route", fake_route)
    if inner == "plan":
        monkeypatch.setattr(main, "run_plan_flow",
                            lambda *a, **k: called.__setitem__(
                                "inner", "plan") or None)
        monkeypatch.setattr(main, "run_react",
                            lambda *a, **k: (_ for _ in ()).throw(
                                AssertionError("override=plan 却进了 react")))
    else:
        monkeypatch.setattr(main, "run_react",
                            lambda *a, **k: called.__setitem__(
                                "inner", "react") or "ok")
        monkeypatch.setattr(main, "run_plan_flow",
                            lambda *a, **k: (_ for _ in ()).throw(
                                AssertionError("预期 react 却进了 plan")))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        main.run_turn("任务", client, cfg, "sid", [], 20,
                      route_mode_override=override)
    line = next((l for l in buf.getvalue().splitlines()
                 if l.startswith("[router]")), "")
    return called["route"], line, called["inner"]


def test_route_override_plan_goes_direct(kernel_state, monkeypatch):
    route_called, line, inner = _run_turn_capture(monkeypatch, "plan", inner="plan")
    assert route_called == 0                      # 跳过判别
    assert "per-turn override (plan)" in line     # 归因纪律：reason 带来源
    assert inner == "plan"


def test_route_override_react_goes_direct(kernel_state, monkeypatch):
    route_called, line, inner = _run_turn_capture(monkeypatch, "react")
    assert route_called == 0                      # 跳过判别（同 plan 孪生断言）
    assert "mode=react" in line and "per-turn override (react)" in line
    assert inner == "react"


def test_route_override_auto_uses_discrimination(kernel_state, monkeypatch):
    route_called, line, _ = _run_turn_capture(monkeypatch, "auto")
    assert route_called == 1                      # auto 走既有判别链
    assert "fake-discriminated" in line


def test_route_override_none_uses_discrimination(kernel_state, monkeypatch):
    route_called, _, _ = _run_turn_capture(monkeypatch, None)
    assert route_called == 1                      # None = CLI 原行为


def test_route_override_illegal_value_treated_as_unset(kernel_state, monkeypatch):
    # 内核层宽容（"bogus" 不在 {react,plan} → 走判别）；API 层 422 拦（Task 5）
    route_called, _, _ = _run_turn_capture(monkeypatch, "bogus")
    assert route_called == 1


# ── Task 4: CORS + PNA ───────────────────────────────────────────────

def _preflight(client, origin, pna=True):
    h = {"Origin": origin, "Access-Control-Request-Method": "POST"}
    if pna:
        h["Access-Control-Request-Private-Network"] = "true"
    return client.options("/api/turn", headers=h)


def test_cors_null_origin_preflight_with_pna(web):
    _, client = web
    r = _preflight(client, "null")
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "null"
    assert r.headers.get("access-control-allow-private-network") == "true"


def test_cors_dev_origin_allowed(web):
    _, client = web
    r = _preflight(client, "http://localhost:5173")
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_cors_foreign_origin_rejected(web):
    _, client = web
    r = _preflight(client, "http://evil.example")
    assert "access-control-allow-origin" not in r.headers


def test_cors_simple_get_null_origin_ok(web):
    _, client = web
    r = client.get("/api/state", headers={"Origin": "null"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "null"


def test_cors_foreign_origin_simple_get_no_allow_header(web):
    # 简单请求路径同样不发放行头（EventSource 走的就是这条，无 preflight）
    _, client = web
    r = client.get("/api/state", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_cors_pna_grant_conditional_on_request_header(web):
    # 放行 PNA 头以请求先声明为前提——不无条件喷 Access-Control-Allow-Private-Network
    _, client = web
    r = _preflight(client, "null", pna=False)
    assert r.status_code == 200
    assert "access-control-allow-private-network" not in r.headers


# ── Task 5: /api/turn 扩展 + 422 + worker 接线 ───────────────────────

def _patch_worker_run_turn(monkeypatch, capture):
    """替换 webserver 内核入口，捕获本轮实际参数。"""
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **k):
        capture["message"] = user_input
        capture["client"] = cli
        capture["route_mode_override"] = k.get("route_mode_override")
        return "答", hist   # 与 CLI 契约同口径：不含问答对，worker 负责并轮
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)


def _drain_worker(state, timeout_s=5.0):
    """等 worker 收尾；超时 assert 报红——fail loud，不静默放过卡死。"""
    import time as _t
    deadline = _t.monotonic() + timeout_s
    while _t.monotonic() < deadline:
        if not state.busy:
            return
        _t.sleep(0.05)
    assert not state.busy, "worker 5s 未收尾（卡死现场，勿静默放过）"


def test_turn_accepts_override_fields(web, monkeypatch):
    state, client = web
    cap = {}
    _patch_worker_run_turn(monkeypatch, cap)
    r = client.post("/api/turn", json={
        "message": "干活", "attachments": ["D:\\a.py"],
        "route_mode": "plan", "profile": "default"})
    assert r.status_code == 202
    _drain_worker(state)
    assert cap["message"].startswith("干活\n\n[用户附加了以下文件路径")
    assert cap["route_mode_override"] == "plan"


def test_turn_without_new_fields_is_unchanged(web, monkeypatch):
    """向后兼容断言（webapp 零改动的依据）：旧形状请求行为不变。"""
    state, client = web
    cap = {}
    _patch_worker_run_turn(monkeypatch, cap)
    r = client.post("/api/turn", json={"message": "纯文本"})
    assert r.status_code == 202
    _drain_worker(state)
    assert cap["message"] == "纯文本"
    assert cap["route_mode_override"] is None


def test_turn_bad_route_mode_422(web):
    _, client = web
    r = client.post("/api/turn", json={"message": "x", "route_mode": "bogus"})
    assert r.status_code == 422


def test_turn_unknown_profile_422(web):
    _, client = web
    r = client.post("/api/turn", json={"message": "x", "profile": "nope"})
    assert r.status_code == 422


def test_turn_route_mode_auto_accepted(web, monkeypatch):
    """auto 是合法显式选择（spec §4.2）——API 放行直达内核判别链。"""
    state, client = web
    cap = {}
    _patch_worker_run_turn(monkeypatch, cap)
    r = client.post("/api/turn", json={"message": "x", "route_mode": "auto"})
    assert r.status_code == 202
    _drain_worker(state)
    assert cap["route_mode_override"] == "auto"


@pytest.fixture()
def dual_web(monkeypatch, tmp_path):
    """双档案版 web fixture：env 在 build_state **之前**设好。

    save/restore 项同 web fixture（执法 assert 仅 web fixture 承载，
    dual_web 用例不触 confirm 缝），差异仅 env 与断言——
    .env 的 LLM_DEFAULT_PROFILE 可能 ∉ {a,b}，init_profiles 告警后落
    首档 a（无害打印），故断言 current_profile()=="a" 而非 "default"。
    不复用 web fixture 中途改 env：build_state 之后再改写档案表是
    自相矛盾的装配（spec 评审同款教训）。"""
    import mcp, extensions, commands
    monkeypatch.setattr(mcp, "load_tools", lambda: [])
    monkeypatch.setattr(extensions, "load_all", lambda **k: None)
    monkeypatch.setenv("AGENT_MEMORY_DB", str(tmp_path / "mem.db"))
    monkeypatch.setenv("LLM_PROFILES", "a,b")
    monkeypatch.setenv("LLM_DEFAULT_PROFILE", "a")   # 钉死启动档，防 .env 灌入（Task 2 评审同款）
    monkeypatch.setenv("LLM_A_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_A_MODEL", "fake-a")
    monkeypatch.setenv("LLM_B_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_B_MODEL", "fake-b")
    saved_confirm = tools._interactive_confirm
    saved_override = tools._approve_override
    saved_hk = (compaction._hk_client, compaction._hk_cfg)
    saved_profiles = (provider._PROFILES, provider._CURRENT)
    saved_ctx = (subagent._client, subagent._cfg,
                 subagent._max_iterations, subagent._session_id)

    def _restore():
        console.set_spinner_enabled(True)
        tools.set_interactive_confirm(saved_confirm)
        tools._approve_override = saved_override
        compaction._hk_client, compaction._hk_cfg = saved_hk
        provider._PROFILES, provider._CURRENT = saved_profiles
        subagent._client, subagent._cfg, subagent._max_iterations, subagent._session_id = saved_ctx

    try:
        state = webserver.build_state()
        assert provider.current_profile() == "a"
        app = webserver.create_app(state)
        client = TestClient(app)
    except BaseException:
        _restore()
        raise
    yield state, client
    _restore()


def test_turn_profile_override_uses_converted_client(dual_web, monkeypatch,
                                                     capsys):
    """profile override 换算 + 归因行（spec §4.2 / §6① 断言）：
    override=b 轮走 b 的缓存 client，归因行带 (override) 标注。
    capsys 能抓到 worker 线程的 print——sys.stdout 替换是进程级全局。"""
    state, client = dual_web
    cap = {}
    _patch_worker_run_turn(monkeypatch, cap)
    r = client.post("/api/turn", json={"message": "x", "profile": "b"})
    assert r.status_code == 202
    _drain_worker(state)
    assert cap["client"] is provider._PROFILES["b"].client
    assert "profile=b(override)" in capsys.readouterr().out


# ── Task 6: /api/state 增补 + 安全断言 ───────────────────────────────

def test_state_has_selector_lists(web):
    """选择器数据源：路由三档 + 档案名清单（只含名字，绝不含凭证）。"""
    _, client = web
    r = client.get("/api/state")
    assert r.status_code == 200
    s = r.json()
    assert s["route_modes"] == ["auto", "react", "plan"]
    assert s["available_profiles"] == ["default"]   # web fixture 单档案


def test_state_never_leaks_credentials(web):
    """安全断言（spec §3.3：profile listing 不打印 key）。
    护栏测试——现行 /api/state 已不含 key/base_url/sk- 字样，诞生即绿；
    防未来增键时不慎把凭证漏进响应。"""
    import json as _json
    _, client = web
    raw = _json.dumps(client.get("/api/state").json()).lower()
    assert "api_key" not in raw
    assert "base_url" not in raw
    assert "sk-" not in raw


def test_build_state_assembly_env_overrides(web, monkeypatch, tmp_path):
    """装配源隔离缝（spec §6 mcp/extensions no-op 的兑现）：env 指向
    workdir 空配置时 build_state 用之；未设时装配源与现状逐字节相同。
    借 web fixture 的全套隔离与还原执法（三道防线 + 五处模块级全局
    save/restore 都长在 fixture 里——绕开它 build_state 会改写全局
    无还原）；memory.db 轴 conftest autouse 已兜底指 tmp，测试体再钉
    一次为自证（fixture 自身首遍装配与 v0.18 现行套件同水位）。"""
    import extensions
    import mcp
    import webserver

    empty_cfg = tmp_path / "empty_mcp.json"
    empty_cfg.write_text('{"mcpServers": {}}', encoding="utf-8")
    empty_ext = tmp_path / "empty_ext"
    empty_ext.mkdir()
    seen: dict = {}
    # 弹性签名 spy：接得住实现侧无参/单参两种调用形态
    monkeypatch.setattr(mcp, "load_tools",
                        lambda *a, **k: seen.__setitem__("mcp", a[0] if a else None))
    monkeypatch.setattr(extensions, "load_all",
                        lambda **k: seen.__setitem__("ext", k.get("directory")))
    monkeypatch.setenv("AGENT_MEMORY_DB", str(tmp_path / "mem.db"))
    monkeypatch.setenv("AGENTKEEL_MCP_CONFIG", str(empty_cfg))
    monkeypatch.setenv("AGENTKEEL_EXTENSIONS_DIR", str(empty_ext))
    webserver.build_state()
    assert seen["mcp"] == empty_cfg
    assert seen["ext"] == empty_ext

    # 未设 → 默认装配源：mcp 不传参 → 函数默认参 None → 模块内 CONFIG_PATH；
    # extensions 不带 directory 键（函数默认 EXTENSIONS_DIR）——现状不变的证据
    monkeypatch.delenv("AGENTKEEL_MCP_CONFIG")
    monkeypatch.delenv("AGENTKEEL_EXTENSIONS_DIR")
    seen.clear()
    webserver.build_state()
    assert seen["mcp"] is None
    assert seen["ext"] is None   # None = spy 收到未带 directory 的调用


# ── M2 批追加：会话落盘隔离（autouse，作用于本文件全部用例）────────
@pytest.fixture(autouse=True)
def _isolated_agent_workspace(tmp_path, monkeypatch):
    """M2 起 build_state 尾部按 AGENT_WORKSPACE 解析会话落盘根。机器 .env
    可能把它指向真实工作区（含历史会话档），哨兵用例读到外来 history
    即假红；且测试产生的会话档不得写进真实目录。monkeypatch.setenv 先于
    fixture 内 build_state 执行，load_dotenv(override=False) 不会覆盖。"""
    monkeypatch.setenv("AGENT_WORKSPACE", str(tmp_path))

# Desktop Dialog-Loop Batch (PC Client 首批) Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Electron + React + TypeScript 桌面壳直连 M1 现有 `/api/*`，交付 WorkBuddy 式对话闭环首版（流式对话、工具卡、审批模态、输入框三件套）。

**Architecture:** 薄壳直连——Electron 主进程只管窗口与 Python sidecar 生命周期（spawn `python main.py --web`，HTTP/SSE 直连不经 IPC 桥）；渲染进程 React 组件按 M1 16 事件语义组件化；后端增量 6 项全部向后兼容（webapp 与 CLI 零改动）。

**Tech Stack:** Python/FastAPI（现有）、electron-vite + Electron + React 18 + TypeScript + Zustand + react-markdown、vitest + @testing-library/react、Playwright Electron。

**Spec:** `docs/superpowers/specs/2026-11-20-desktop-dialog-loop-design.md`（评审通过，f81c07e）

---

## 全局纪律（每个任务都适用）

- **红态先行**：新测试先写、先跑 FAIL（证伪假件三教训：lambda 非绑定方法 / 生成器须真终止 / `__iter__` 须显式），再实现转绿
- **fixture 假 key**：`monkeypatch.setenv("LLM_API_KEY", "sk-fake-dummy")` 同款（E2E spawn 注入同值——全文统一 `sk-fake-dummy`）；**绝不**读 `.env` 原文、绝不打印 key/base_url
- **commit**：message 英文，两段 `-m`，尾行 `Co-Authored-By: Claude <noreply@anthropic.com>`；显式 `git add` 文件清单，禁 `git add -A`
- **Python 命令**：一律 `PYTHONUTF8=1` 前缀
- **现有测试零破坏**：每个后端任务收尾跑一次 `PYTHONUTF8=1 python -m pytest tests/ -q`（全套），红了不 commit
- WorkBuddy-UI/、.tmp/、scratch 文件永不入库

---

## Chunk 1: 后端增量（Python 先行——桌面壳联调依赖它）

### Task 1: `format_message_with_attachments` 纯函数

附件路径注入格式化（spec §4 增量 #4）。纯函数，无 IO、无副作用。

**Files:**
- Modify: `webserver.py`（模块级，`WEB_HOST` 常量区之后、`AppState` 之前）
- Test: `tests/test_v18_desktop_api.py`（新文件）

- [ ] **Step 1: 创建测试文件（含文件头与 fixture 骨架）**

`tests/test_v18_desktop_api.py` 新建。文件头隔离纪律复制 `test_v18_web_offline.py` 同款（mcp/extensions no-op、env 死端点、全局 save/restore），fixture 命名 `web`，完整复制其 fixture（含 `_restore` 的 try/yield/except 结构与全部 save/restore 项——不要简化，那套执法是实证过的）：

```python
"""v0.19 Desktop 批后端增量测试（FastAPI TestClient，零网络）。

对应 spec docs/superpowers/specs/2026-11-20-desktop-dialog-loop-design.md §4/§6。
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
import provider
import subagent
import tools
import webserver


@pytest.fixture()
def web(monkeypatch):
    """装配好的 AppState + TestClient（不含 uvicorn）。

    fixture 体从 tests/test_v18_web_offline.py 的同名 fixture 逐行复制
    （monkeypatch env、save/restore、_restore 执法），本文件自包含。"""
    import mcp, extensions, commands
    monkeypatch.setattr(mcp, "load_tools", lambda: [])
    monkeypatch.setattr(extensions, "load_all", lambda **k: None)
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.setenv("LLM_PROFILES", "")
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
        assert (tools._interactive_confirm is None
                and tools._approve_override is None)
        compaction._hk_client, compaction._hk_cfg = saved_hk
        provider._PROFILES, provider._CURRENT = saved_profiles
        subagent._client, subagent._cfg, subagent._max_iterations, subagent._session_id = saved_ctx

    try:
        state = webserver.build_state()
        assert provider.current_profile() == "default"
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
```

- [ ] **Step 2: 跑红**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py -v`
Expected: FAIL——`AttributeError: module 'webserver' has no attribute 'format_message_with_attachments'`

- [ ] **Step 3: 实现**

`webserver.py` 在 `WEB_HOST = "127.0.0.1"` / `APP_DIR = ...` 之后加：

```python
def format_message_with_attachments(message: str,
                                    attachments: list[str]) -> str:
    """附件路径注入格式化（Desktop 批 spec §4 增量 #4）。

    路径注入纪律：附件只是文本提示，Agent 用 read_file 工具自读内容——
    不上传文件、不拼正文；沙箱与审批分级仍是既有工具面，附件不扩大
    任何安全面。"""
    if not attachments:
        return message
    lines = "\n".join(f"- {p}" for p in attachments)
    return (f"{message}\n\n"
            f"[用户附加了以下文件路径，可用 read_file 查看内容]\n{lines}")
```

- [ ] **Step 4: 跑绿**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py -v`
Expected: 2 PASS

- [ ] **Step 5: Commit**

```bash
git add webserver.py tests/test_v18_desktop_api.py
git commit -m "feat(v0.19): attachment path-injection formatter (pure fn)" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 2: `provider.profile_client_cfg` 公开换算函数

per-turn profile override 的 worker 侧换算入口（spec §4 增量 #6）：返回 `_PROFILES` 缓存的 client，**零构造**。

**Files:**
- Modify: `provider.py`（`profile_cfg` 之后）
- Test: `tests/test_v18_desktop_api.py`

- [ ] **Step 1: 写失败测试（追加到测试文件尾部）**

```python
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
    saved_profiles = (provider._PROFILES, provider._CURRENT)
    saved_hk = (compaction._hk_client, compaction._hk_cfg)
    try:
        provider.init_profiles()
        yield
    finally:
        provider._PROFILES, provider._CURRENT = saved_profiles
        compaction._hk_client, compaction._hk_cfg = saved_hk


def test_profile_client_cfg_returns_cached_client(two_profiles):
    client, cfg = provider.profile_client_cfg("b")
    assert cfg.model == "fake-b"
    assert client is provider._PROFILES["b"].client   # 缓存零构造，非新建


def test_profile_client_cfg_unknown_name_is_none(two_profiles):
    assert provider.profile_client_cfg("nope") is None
```

- [ ] **Step 2: 跑红**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py::test_profile_client_cfg_returns_cached_client -v`
Expected: FAIL——`AttributeError: module 'provider' has no attribute 'profile_client_cfg'`

- [ ] **Step 3: 实现**

`provider.py` 在 `profile_cfg` 函数之后加：

```python
def profile_client_cfg(name: str) -> tuple[OpenAI, ProviderConfig] | None:
    """指定档案的 (client, cfg)（Desktop 批 spec §4 增量 #6）。

    返回 _PROFILES 里启动时建好的缓存 client——零构造，与档案切换
    零构造的设计取舍一致；未知名返回 None（调用方 422）。/model 的
    profile_cfg 只给 cfg（展示面），本函数是 override 换算的公开入口，
    不触私有 _PROFILES。"""
    p = _PROFILES.get(name)
    return (p.client, p.cfg) if p else None
```

- [ ] **Step 4: 跑绿**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py -v`
Expected: 4 PASS

- [ ] **Step 5: Commit**

```bash
git add provider.py tests/test_v18_desktop_api.py
git commit -m "feat(v0.19): provider.profile_client_cfg public conversion (cached client)" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 3: `run_turn` 的 `route_mode_override` 可选参数

route override 进内核（spec §4 增量 #5 + §4.2 语义）：`react/plan` 直达、`auto`/None/非法走既有判别链；`Decision.reason` 天然携带 `per-turn override` 来源（归因纪律）。

**Files:**
- Modify: `main.py:64`（import 行）、`main.py:137`（签名）、`main.py:179-181`（路由派发）
- Test: `tests/test_v18_desktop_api.py`

- [ ] **Step 1: 写失败测试（追加）**

```python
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
    saved_hk = (compaction._hk_client, compaction._hk_cfg)
    saved_profiles = (provider._PROFILES, provider._CURRENT)
    try:
        provider.init_profiles()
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
                                "inner", "plan") or (None, []))
        monkeypatch.setattr(main, "run_react",
                            lambda *a, **k: (_ for _ in ()).throw(
                                AssertionError("override=plan 却进了 react")))
    else:
        monkeypatch.setattr(main, "run_react",
                            lambda *a, **k: called.__setitem__(
                                "inner", "react") or ("ok", []))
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
    _, line, inner = _run_turn_capture(monkeypatch, "react")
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
```

注意：测试文件头部需补 `import main`（fixture 区之后、用例之前）。

- [ ] **Step 2: 跑红**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py::test_route_override_plan_goes_direct -v`
Expected: FAIL——`TypeError: run_turn() got an unexpected keyword argument 'route_mode_override'`

- [ ] **Step 3: 实现**

`main.py` 三处：

(a) L64 import 行改为：

```python
from router import route, Decision
```

(b) `run_turn` 签名（L137）追加 keyword-only 参数（放 `on_fail` 之后）：

```python
def run_turn(user_input: str, client, cfg, session_id: str,
             history: list, max_iter: int,
             emitter=None, cancel_check=None, on_fail=None, *,
             route_mode_override: str | None = None) -> tuple[str | None, list]:
```

docstring 追加一段（v0.19 条目）：

```
    v0.19（Desktop 批，spec §4.2）：route_mode_override 为 per-turn 路由
    覆盖——"react"/"plan" 直达对应内核（reason 标 per-turn override）；
    "auto"/None/其他值走既有 route() 判别链（auto 是判别路径不是内核，
    与 v0.17「auto 是显式选择」同构）。CLI 不传 = 行为逐字节不变。
```

(c) 路由派发段（原 `decision = route(user_input, client, cfg)` 一行）改为：

```python
        if route_mode_override in ("react", "plan"):
            decision = Decision(mode=route_mode_override,
                                reason=f"per-turn override ({route_mode_override})")
        else:
            decision = route(user_input, client, cfg)
        print(f"[router] mode={decision.mode} | {decision.reason}")
```

- [ ] **Step 4: 跑绿 + 全套回归**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py -v` → 全 PASS
Run: `PYTHONUTF8=1 python -m pytest tests/ -q` → 全绿（CLI 路径零感知的证明）

- [ ] **Step 5: Commit**

```bash
git add main.py tests/test_v18_desktop_api.py
git commit -m "feat(v0.19): run_turn route_mode_override keyword param (react/plan direct, auto discriminates)" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 4: CORS + Private Network Access

桌面渲染进程直连 loopback 的跨源解法（spec §3.3）：origin 白名单 `null` + dev 端口，显式放行 PNA preflight。

**Files:**
- Modify: `webserver.py`（create_app 开头、import 区）
- Test: `tests/test_v18_desktop_api.py`

- [ ] **Step 1: 写失败测试（追加）**

```python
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
```

- [ ] **Step 2: 跑红**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py::test_cors_null_origin_preflight_with_pna -v`
Expected: FAIL——无 CORS 中间件时 OPTIONS /api/turn 先被 FastAPI 以 405 拒（路由表无 OPTIONS），**首个失败断言是 `assert r.status_code == 200` 的 AssertionError（实际 405）**——先 405 断言红，后续无放行头断言无从触达。405 是预期红态的一部分，勿误判为意外失败。若 `allow_private_network` 参数报 `TypeError`，先升级 starlette（`pip install -U starlette`）再继续——spec 已实测本机 starlette 0.52.1 支持该参数。

- [ ] **Step 3: 实现**

`webserver.py` import 区（`from fastapi.responses import ...` 之后）加：

```python
from fastapi.middleware.cors import CORSMiddleware
```

`create_app` 的 `app = FastAPI(...)` 之后加：

```python
    # Desktop 批（spec §3.3）：渲染进程（file:// → Origin "null"）与 dev
    # HMR（electron-vite 5173）直连 loopback。不开 *——白名单外 origin
    # 一律无放行头。allow_private_network：Chromium PNA 对 public→local
    # 发带 Access-Control-Request-Private-Network 的 preflight，默认 400
    # 拒——file:// → 127.0.0.1 恰是最严的 public→local，须显式放行
    #（服务仅绑 127.0.0.1，放行安全无损）。残余：Origin "null" 不区分
    # 我们的页面与任意本地 HTML（令牌认证第二批关闭此面，spec §2.2）
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["null", "http://localhost:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
        allow_private_network=True,
    )
```

- [ ] **Step 4: 跑绿 + 全套回归**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py -v` → 全 PASS
Run: `PYTHONUTF8=1 python -m pytest tests/ -q` → 全绿

- [ ] **Step 5: Commit**

```bash
git add webserver.py tests/test_v18_desktop_api.py
git commit -m "feat(v0.19): CORS whitelist (null + dev origin) with PNA preflight enabled" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 5: `/api/turn` 扩展——三可选字段 + 422 校验 + worker override 接线

per-turn override 的 API 面（spec §4 增量 #2 + §4.2）：`attachments/route_mode/profile` 可选、非法值 422、worker 换算与归因。

**⚠️ 机械更新预警**：worker 调 `kernel.run_turn(...)` 将新增 `route_mode_override=` 关键字（恒传，None 默认）——`tests/test_v18_web_offline.py` 里固定签名的 fake 会 `TypeError`。**共 7 处**（已逐个核实行号）：L204 `fake_run_turn`、L250 与 L272 `failing_run_turn`、L294 `budget_run_turn`、L430 与 L489 `cancellable_run_turn`、L513 `plain_run_turn`——只有 L228 `blocking_run_turn` 已是 `*a, **k` 无需动。**给 7 处 fake 签名尾加 `**kwargs`**（最小改动，语义不变）。这是 M1「confirm 缝加宽 35 处」同款机械面——改完立刻全套回归。

**Files:**
- Modify: `webserver.py`（TurnRequest、api_turn、_worker）
- Modify: `router.py`（`ROUTE_MODES` 常量——422 校验的依赖，本任务引入）
- Modify: `tests/test_v18_web_offline.py`（fake 签名 `**kwargs`，7 处）
- Test: `tests/test_v18_desktop_api.py`

- [ ] **Step 1: 先给旧 fakes 加 `**kwargs`（防红扩散）并全套回归确认绿**

`tests/test_v18_web_offline.py` 七处 fake 签名尾加 `**kwargs`（仅签名，函数体不动；L228 已有 `*a, **k` 跳过）。跑 `PYTHONUTF8=1 python -m pytest tests/ -q` 确认仍全绿。单独 commit：

```bash
git add tests/test_v18_web_offline.py
git commit -m "test: widen fake run_turn signatures with **kwargs for v0.19 override kwarg" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

- [ ] **Step 2: 写失败测试（追加）**

```python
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
```

- [ ] **Step 3: 跑红**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py::test_turn_accepts_override_fields -v`
Expected: FAIL——202 但 `cap["message"]` 无附件注入（TurnRequest 拒绝多余字段或忽略；pydantic 默认忽略未知字段，attachments 丢失）、`cap["route_mode_override"]` 为 None（worker 未传）。

- [ ] **Step 4: 实现**

`webserver.py` 四处 + `router.py` 一处：

(a) `TurnRequest`（L255-256）改为：

```python
    class TurnRequest(BaseModel):
        message: str
        attachments: list[str] = []
        route_mode: str | None = None    # per-turn override（spec §4.2）
        profile: str | None = None       # per-turn override（spec §4.2）
```

(b) `api_turn` 开头（斜杠命令 422 之后）加校验：

```python
        if req.route_mode is not None and req.route_mode not in router.ROUTE_MODES:
            raise HTTPException(422, "route_mode 只许 auto/react/plan")
        if req.profile is not None and req.profile not in provider.profile_names():
            raise HTTPException(422, f"未知档案 '{req.profile}'（.env 的 LLM_PROFILES）")
```

(c) `api_turn` 的 worker 启动段改为（message 先格式化、args 带上 override）：

```python
        message = format_message_with_attachments(req.message, req.attachments)
        worker = threading.Thread(target=_worker, daemon=True,
                                  args=(state, message, turn_id, emit,
                                        req.route_mode, req.profile))
```

(d) `_worker` 签名与 run_turn 调用改为：

```python
def _worker(state: AppState, message: str, turn_id: str, emit,
            route_mode: str | None = None,
            profile: str | None = None) -> None:
```

函数体 try 内、`kernel.run_turn(...)` 调用前加：

```python
        client, cfg = state.client, state.cfg
        if profile is not None:
            client, cfg = provider.profile_client_cfg(profile)   # 422 已挡未知名
            print(f"[turn {turn_id}] profile={profile}(override)")
```

`kernel.run_turn(...)` 调用改为：

```python
        answer, new_history = kernel.run_turn(
            message, client, cfg, state.session_id,
            state.history, state.max_iter,
            emitter=emit_tracked, cancel_check=state.cancel_flag.is_set,
            on_fail=on_fail, route_mode_override=route_mode)
```

(e) `router.py` 在 `_override: str | None = None` 之前加常量（422 校验的
依赖——route_mode 白名单的单一事实源，Task 6 的 `/api/state` 复用）：

```python
# 三档名单（v0.19 Desktop 批抽出）：/api/turn 422 校验与 /api/state
# 的单一事实源——前端不写死路由器知识，避免漂移（spec §4 增量 #3）
ROUTE_MODES = ("auto", "react", "plan")
```

- [ ] **Step 5: 跑绿 + 全套回归**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py -v` → 全 PASS
Run: `PYTHONUTF8=1 python -m pytest tests/ -q` → 全绿（含 web_offline 七处 fake 加宽后）

- [ ] **Step 6: Commit**

```bash
git add webserver.py router.py tests/test_v18_desktop_api.py
git commit -m "feat(v0.19): /api/turn optional attachments/route_mode/profile with 422 and worker override wiring" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 6: `/api/state` 增补 + build_state 装配源 env 覆盖（E2E 隔离缝）

选择器数据源（spec §4 增量 #3）：`route_modes` 三档名单、`available_profiles` 档案名（**绝不含 key/base_url**——安全断言钉死）。`ROUTE_MODES` 常量已在 Task 5 (e) 落地，本任务只加 `/api/state` 两键。后半步是 spec §6「mcp/extensions no-op」测试隔离纪律的兑现（Chunk 5 E2E 的 sidecar 是真 `main.py --web`，进程内 monkeypatch 不适用——`mcp.py:32` `CONFIG_PATH` 是模块常量硬编码，E2E 无开关可禁；给 `build_state` 开 env 注入口，**env 未设时装配源与现状逐字节相同，CLI/webapp 零行为变化**）。

**Files:**
- Modify: `webserver.py`（api_state 返回体 + build_state 装配源两行）
- Test: `tests/test_v18_desktop_api.py`

- [ ] **Step 1: 写失败测试（追加）**

```python
# ── Task 6: /api/state 增补 + 安全断言 ───────────────────────────────

def test_state_has_selector_lists(web):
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
    无还原）；fixture 不拦 memory.db 轴，测试体另设 AGENT_MEMORY_DB
    指 tmp（fixture 自身首遍装配与 v0.18 现行套件同水位）。"""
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
                        lambda *a, **k: seen.setdefault("mcp", a[0] if a else None))
    monkeypatch.setattr(extensions, "load_all",
                        lambda **k: seen.setdefault("ext", k.get("directory")))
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
```

- [ ] **Step 2: 跑红**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py::test_state_has_selector_lists -v`
Expected: FAIL——`KeyError: 'route_modes'`

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py::test_build_state_assembly_env_overrides -v`
Expected: FAIL——`assert seen["mcp"] == empty_cfg` 失败（env 未被消费）

- [ ] **Step 3: 实现**

`webserver.py` `api_state` 返回体在 `cum_completion` 行后追加两键（注意
`cum_completion` 行尾要新加逗号——追加两键后它不再是末键）：

```python
                "cum_completion": state.cum_completion,
                "route_modes": list(router.ROUTE_MODES),
                "available_profiles": provider.profile_names()}
```

`webserver.py` `build_state` 的装配两行改为可注入（`Path` 已在
webserver.py L31、`os` 已在 L10——零 import 改动）：

```python
    # 装配源 env 覆盖（E2E 隔离缝，spec §6 no-op 纪律兑现）：env 未设时
    # 两个 else 分支与原两行逐字节相同（连零参调用形态都同——既有
    # test_v18_web_offline 的零参 no-op spy 不破）——CLI/webapp 零行为变化
    ext_dir = os.getenv("AGENTKEEL_EXTENSIONS_DIR")
    if ext_dir:
        extensions.load_all(commands=commands.COMMANDS, directory=Path(ext_dir))
    else:
        extensions.load_all(commands=commands.COMMANDS)
    mcp_cfg = os.getenv("AGENTKEEL_MCP_CONFIG")
    if mcp_cfg:
        mcp.load_tools(Path(mcp_cfg))
    else:
        mcp.load_tools()
```

- [ ] **Step 4: 跑绿 + 全套回归**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_desktop_api.py -v` → 21 PASS（Task 1-6 累计：2+2+5+4+5+3）
Run: `PYTHONUTF8=1 python -m pytest tests/ -q` → 全绿

- [ ] **Step 5: Commit**

```bash
git add webserver.py tests/test_v18_desktop_api.py
git commit -m "feat(v0.19): /api/state selector lists + build_state assembly-source env override (E2E isolation seam)" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 7: Chunk 1 收尾——后端全套回归

**Files:** 无新改动（纯验证）

- [ ] **Step 1: 全套回归**

Run: `PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: 全绿（25 套既有 + 1 套新增；套数以实跑为准）

- [ ] **Step 2: webapp 回归冒烟（零改动证明）**

Run: `PYTHONUTF8=1 python main.py --web`（另开终端，浏览器开 `http://127.0.0.1:8000`）——发一问确认旧页面行为不变（不需要真 LLM 跑通，看到 422/错误气泡即证明路由层活着）。测完 Ctrl+C。

- [ ] **Step 3: Chunk 1 无独立 commit（各任务已提交），标记完成**

---

## Chunk 2: Electron 壳与 sidecar 生命周期（desktop/ 新工程）

与 spec 映射：§3.1 进程模型 / §3.2 Sidecar 生命周期 / §3.3 安全基线（CSP、导航门、
沙箱三开关）/ §3.4 目录结构 / §6 主进程测试层。本 chunk 交付「窗口能起、sidecar
能连」，对话 UI 本体归 Chunk 3。

**落地决策（写计划时钉死，执行者不再临场抉择）：**

- **手工搭骨架，不跑交互式脚手架**——`@quick-start/electron` 的 create 是交互式
  问答（updater？mirror？typecheck？），subagent 执行会卡在交互；本 chunk 给全部
  骨架文件（每个 <30 行），`pnpm install` 装依赖即可，零交互
- **sidecar.ts 只用 node API、不 import electron**——vitest 直接可测；electron
  侧事实（homedir、repoRoot）由调用方（index.ts）算好传入。这是本文件可测性的
  关键约束
- **dev 工作区覆盖用环境变量 `AGENTKEEL_WORKSPACE`**——spec §3.2 写「启动参数
  覆盖」，落地选 env：`pnpm dev --workspace=x` 会被 pnpm 吃掉、透传 argv 链
  （pnpm→electron-vite→electron）脆弱；env 语义等价且可靠。默认仍用户主目录
- **端口注入点**：`SidecarManager` 构造参数 `port?: number`——测试传固定端口
  拿确定性；生产不传走 `net` 空闲端口探测。`getFreePort()` 不写单测（listen(0)
  是 OS 原生语义，mock 它只会测到 mock；真实路径由 Chunk 4 E2E 覆盖）
- **CSP 双机制**：生产 file:// 无响应头可挂，走 renderer/index.html `<meta>`
  严格值；dev HMR（React refresh preamble 是 inline script）走主进程
  `onHeadersReceived` 对 5173 响应注入宽松值。**dev 下必须摘除 meta**（评审
  I1）——CSP 多策略按 W3C 规格取交集，宽松响应头会被严格 meta 掐成交集、
  HMR 直接死；`electron.vite.config.ts` 的 `stripCspMetaInDev` 插件在 serve
  时摘 meta、build 时保留，两套值都钉死在代码里
- **preload 极小面钉死为四件**：`pickFiles()` / `getStatus()` / `onSidecar(cb)`
  / `retrySidecar()`（spec §3.3「pickFiles() 等极小面」；系统边框，无窗口控制
  面。getStatus 是时序兜底——推送与 renderer effect 注册之间的缝，评审 I3。
  onSidecar 返回退订函数（评审修复 I2）——effect cleanup 调用，防重复订阅）
- **运行时探测前置**：spawn 主进程前先 `python --version` 探测（spec §3.2 六点
  之第 5 点）——探测失败立即错误屏，不等 60s 就绪超时；spawn ENOENT 经
  child 'error' 事件即时失败（无监听者即 uncaught exception，评审 I2）
- **单实例锁不做**（评审 M4）：spec §3.2 列为取舍项——本批不做 `requestSingleInstanceLock`，
  双开实例的端口冲突由 getFreePort 天然规避（各拿各的端口），数据层
  AGENT_MEMORY_DB 并发写是 M2 批事项
- **收尾取舍**：Windows 主场 `taskkill /pid /T /F`；非 win 平台一行
  `child.kill('SIGTERM')` 只为不炸，不做完整跨平台适配

### Task 8: desktop/ 工程骨架（构建链跑通）

**Files:**
- Create: `desktop/.gitignore`
- Create: `desktop/package.json`
- Create: `desktop/electron.vite.config.ts`
- Create: `desktop/tsconfig.json`、`desktop/tsconfig.node.json`
- Create: `desktop/vitest.config.ts`
- Create: `desktop/src/main/index.ts`（占位，Task 10 替换真身）
- Create: `desktop/src/preload/index.ts`（空占位，Task 10 替换真身）
- Create: `desktop/src/renderer/index.html`（含生产 CSP meta，一步到位）
- Create: `desktop/src/renderer/src/main.tsx`、`desktop/src/renderer/src/App.tsx`
- Create: `desktop/src/renderer/src/env.d.ts`
- Create: `desktop/pnpm-lock.yaml`（pnpm install 生成；lockfile 入库保证
  可复现安装——评审 I4）

- [ ] **Step 1: 写骨架文件**

`desktop/.gitignore`：

```
node_modules/
out/
*.local
```

`desktop/package.json`（版本号不钉——安装时取最新稳定；electron-vite 与 vite
peer 冲突时以 electron-vite 的 peer 要求为准）：

```json
{
  "name": "agentkeel-desktop",
  "version": "0.19.0",
  "private": true,
  "main": "out/main/index.js",
  "scripts": {
    "dev": "electron-vite dev",
    "build": "electron-vite build",
    "start": "electron-vite preview",
    "test": "vitest run",
    "typecheck": "tsc --noEmit -p tsconfig.json && tsc --noEmit -p tsconfig.node.json"
  }
}
```

`desktop/electron.vite.config.ts`（约定目录零配置，只挂 react 插件与 CSP
摘除插件）：

```typescript
import { defineConfig, externalizeDepsPlugin } from 'electron-vite'
import react from '@vitejs/plugin-react'
import type { Plugin } from 'vite'

// CSP 多策略取交集（W3C 规格）：dev 下 index.html 的严格 meta 与主进程注入
// 的宽松响应头并存，交集会把 HMR 掐死——serve 时摘 meta，build 保留（评审 I1）
const stripCspMetaInDev = (): Plugin => ({
  name: 'strip-csp-meta-in-dev',
  transformIndexHtml(html, ctx) {
    if (!ctx.server) return html
    return html.replace(
      /<meta\s+http-equiv="Content-Security-Policy"[^>]*>/i,
      '<!-- CSP 由 dev 响应头注入（宽松值）；生产 build 保留 meta 严格值 -->'
    )
  }
})

export default defineConfig({
  main: { plugins: [externalizeDepsPlugin()] },
  preload: { plugins: [externalizeDepsPlugin()] },
  renderer: { plugins: [react(), stripCspMetaInDev()] }
})
```

`desktop/tsconfig.json`（renderer + shared）：

```json
{
  "compilerOptions": {
    "target": "ES2022",
    "lib": ["ES2022", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "moduleResolution": "bundler",
    "jsx": "react-jsx",
    "strict": true,
    "skipLibCheck": true,
    "noEmit": true,
    "types": ["vite/client"]
  },
  "include": ["src/renderer/src/**/*", "src/shared/**/*"]
}
```

`desktop/tsconfig.node.json`（main + preload）：

```json
{
  "compilerOptions": {
    "target": "ES2022",
    "lib": ["ES2022"],
    "module": "ESNext",
    "moduleResolution": "bundler",
    "strict": true,
    "skipLibCheck": true,
    "noEmit": true,
    "types": ["node"],
    "resolveJsonModule": true
  },
  "include": ["src/main/**/*", "src/preload/**/*", "src/shared/**/*",
              "tests/**/*", "electron.vite.config.ts", "vitest.config.ts"]
}
```

`desktop/vitest.config.ts`（默认 jsdom 供 renderer 组件测试；node 环境测试
用 per-file 注释 `// @vitest-environment node` 覆盖——vitest 原生支持）：

```typescript
import { defineConfig } from 'vitest/config'

export default defineConfig({
  test: {
    environment: 'jsdom',
    include: ['tests/**/*.test.ts', 'src/**/*.test.{ts,tsx}'],
    passWithNoTests: true
  }
})
```

`desktop/src/main/index.ts`（占位——只验证构建链，Task 10 整文件替换）：

```typescript
import { app, BrowserWindow } from 'electron'
import { join } from 'node:path'

function createWindow(): void {
  const win = new BrowserWindow({ width: 1200, height: 800 })
  if (process.env.ELECTRON_RENDERER_URL) {
    win.loadURL(process.env.ELECTRON_RENDERER_URL)
  } else {
    win.loadFile(join(__dirname, '../renderer/index.html'))
  }
}

app.whenReady().then(createWindow)
app.on('window-all-closed', () => app.quit())
```

`desktop/src/preload/index.ts`（空占位，防 electron-vite 找不到入口）：

```typescript
export {}
```

`desktop/src/renderer/index.html`（生产 CSP meta 一步到位——file:// 无响应头
可挂，meta 是唯一注入点；`127.0.0.1:*` 端口通配是 CSP host-source 原生语法；
style 'unsafe-inline' 是 React inline style 的业界常态取舍）：

```html
<!DOCTYPE html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta
      http-equiv="Content-Security-Policy"
      content="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self' http://127.0.0.1:*; img-src 'self' data:"
    />
    <title>AgentKeel</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```

`desktop/src/renderer/src/main.tsx`：

```tsx
import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
)
```

`desktop/src/renderer/src/App.tsx`（占位，Chunk 2 内 Task 11 会包 SidecarGate；
组件不写返回类型注解——JSX 返回类型由 react-jsx 运行时推断，`React.JSX.Element`
引用还需额外 import，纯冗余）：

```tsx
export default function App() {
  return <div className="app">AgentKeel</div>
}
```

`desktop/src/renderer/src/env.d.ts`：

```typescript
/// <reference types="vite/client" />
```

- [ ] **Step 2: 装依赖**

Run（工作目录在仓库根，相对路径——执行环境是 Git Bash，反斜杠绝对路径
在 POSIX shell 里会解析失败，评审 I5）: `cd desktop`

```bash
pnpm add react react-dom zustand react-markdown
pnpm add -D electron electron-vite vite @vitejs/plugin-react typescript vitest jsdom @testing-library/react @testing-library/user-event @types/react @types/react-dom @types/node
```

（无 @testing-library/jest-dom——断言用 `toBeTruthy`/`toBeNull` 原生匹配
即可，少一个依赖；lockfile 由 pnpm 生成、随本任务入库。）

国内网络 electron 二进制下载超时时：设 `ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/` 重跑 `pnpm install`。

- [ ] **Step 3: 验证构建链**

Run: `pnpm build`
Expected: `out/main/index.js`、`out/preload/index.js`、`out/renderer/` 三目录生成，无 TS 报错

Run: `pnpm typecheck`
Expected: 零错误退出

- [ ] **Step 4: Commit**

```bash
git add desktop/.gitignore desktop/package.json desktop/pnpm-lock.yaml desktop/electron.vite.config.ts desktop/tsconfig.json desktop/tsconfig.node.json desktop/vitest.config.ts desktop/src
git commit -m "feat(v0.19): desktop Electron scaffold (electron-vite + React + TS + vitest)" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 9: `sidecar.ts` SidecarManager（TDD）

spec §3.2 全条款 + §6 主进程测试层。文件只用 node API（可测性约束见 chunk 头）。

**Files:**
- Create: `desktop/src/shared/types.ts`（三端共享类型）
- Create: `desktop/src/main/sidecar.ts`
- Test: `desktop/tests/sidecar.test.ts`（`// @vitest-environment node`）

- [ ] **Step 1: 写失败测试**

`desktop/tests/sidecar.test.ts`：

```typescript
// @vitest-environment node
// SidecarManager 单测：mock node:child_process + stub 全局 fetch。
// 真实 spawn/uvicorn 路径由 Chunk 4 E2E 覆盖，本文件只管逻辑。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// vi.hoisted：vi.mock 工厂被提升到文件顶，其内引用的外部变量须同提升，
// 否则 "Cannot access before initialization"（vitest 惯用法）
const spawnMock = vi.hoisted(() => vi.fn())
vi.mock('node:child_process', () => ({
  spawn: (...a: unknown[]) => spawnMock(...a)
}))

import { SidecarManager } from '../src/main/sidecar'
import type { SidecarStatus } from '../src/shared/types'

/** 可触发事件的假进程：on 注册 / fire 手动触发。
 *  exitCode/signalCode 补齐真实 ChildProcess 字段——实现的活性判据
 *  （pid + 双 null）靠它们区分「活着」与「早亡/ENOENT」（评审 C1）。
 *  实现有三类 spawn 要分流：运行时探测（args[0]==='--version'）、
 *  工作 spawn（['main.py','--web']）与收树 taskkill（args[0]==='/pid'）；
 *  error/exit 路径靠 fire 驱动 */
function fakeProcess() {
  const handlers = new Map<string, Array<(...a: unknown[]) => void>>()
  return {
    pid: 4321 as number | undefined,
    killed: false,
    exitCode: null as number | null,
    signalCode: null as string | null,
    kill: vi.fn(),
    on: (ev: string, cb: (...a: unknown[]) => void) => {
      const arr = handlers.get(ev) ?? []
      arr.push(cb)
      handlers.set(ev, arr)
    },
    fire: (ev: string, ...rest: unknown[]) => {
      for (const cb of handlers.get(ev) ?? []) cb(...rest)
    }
  }
}

/** 默认桩：探测异步 exit(0)（通过）；工作 spawn 正常起、不发事件；
 *  taskkill 异步 exit(0)（收树即返回，killTree 才能兑现） */
function stubHappyPath(): void {
  spawnMock.mockImplementation((_cmd: unknown, args: string[]) => {
    const p = fakeProcess()
    if (args[0] === '--version') queueMicrotask(() => p.fire('exit', 0))
    if (args[0] === '/pid') queueMicrotask(() => p.fire('exit', 0))
    return p
  })
}

/** 宏任务 tick：冲刷全部挂起微任务，把 start 推进到指定 await 点。
 *  C2 用例靠它控制「旧 child exit 相对新 start 的送达时机」 */
const tick = (): Promise<void> => new Promise((r) => setTimeout(r, 0))

const baseOpts = {
  cwd: 'D:/repo',
  workspace: 'C:/Users/me',
  port: 49152,
  readinessTimeoutMs: 500
}

describe('SidecarManager', () => {
  beforeEach(() => {
    spawnMock.mockReset()
    // 健康探测默认通过
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200 })))
  })
  afterEach(() => vi.unstubAllGlobals())

  it('spawn 带 WEB_PORT / AGENT_WORKSPACE env 且 windowsHide；onStatus 序列 starting→ready', async () => {
    stubHappyPath()
    const statuses: SidecarStatus[] = []
    const m = new SidecarManager({ ...baseOpts, onStatus: (s) => statuses.push(s) })
    await expect(m.start()).resolves.toBe(49152)
    expect(statuses.map((s) => s.phase)).toEqual(['starting', 'ready'])
    expect(statuses[1].port).toBe(49152)
    expect(spawnMock).toHaveBeenCalledWith(
      'python',
      ['main.py', '--web'],
      expect.objectContaining({
        cwd: 'D:/repo',
        windowsHide: true,
        env: expect.objectContaining({
          WEB_PORT: '49152',
          AGENT_WORKSPACE: 'C:/Users/me'
        })
      })
    )
  })

  it('非 200 响应继续轮询，200 才就绪', async () => {
    stubHappyPath()
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, status: 500 })
      .mockResolvedValueOnce({ ok: true, status: 200 })
    vi.stubGlobal('fetch', fetchMock)
    // deadline 必须容下两次轮询：首次 500 后 sleep 500ms 再试，
    // 500ms 的 deadline 会在第二次 fetch 前到期（评审 B1 时序核算）
    const m = new SidecarManager({ ...baseOpts, readinessTimeoutMs: 3000 })
    await expect(m.start()).resolves.toBe(49152)
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('超时未就绪 → start reject 且 onStatus(error)', async () => {
    stubHappyPath()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('fetch failed') // 模拟 ECONNREFUSED
      })
    )
    const statuses: SidecarStatus[] = []
    const m = new SidecarManager({
      ...baseOpts,
      readinessTimeoutMs: 100,
      onStatus: (s) => statuses.push(s)
    })
    await expect(m.start()).rejects.toThrow(/就绪/)
    expect(statuses.at(-1)).toMatchObject({ phase: 'error' })
  })

  it('超时 reject 后活性清理：taskkill 收整棵树（评审 C1 泄漏修复）', async () => {
    stubHappyPath()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('fetch failed')
      })
    )
    const m = new SidecarManager({ ...baseOpts, readinessTimeoutMs: 100 })
    await expect(m.start()).rejects.toThrow(/就绪/)
    // 假进程 pid 4321 且双 null（活）——超时放弃前必须收树，
    // 否则 python + MCP 子树全泄漏（评审 C1 主场景）
    expect(spawnMock).toHaveBeenCalledWith(
      'taskkill',
      ['/pid', '4321', '/T', '/F'],
      expect.objectContaining({ windowsHide: true })
    )
  })

  it('python --version 探测失败 → start reject 且不触工作 spawn（spec §3.2.5）', async () => {
    spawnMock.mockImplementation((_cmd: unknown, args: string[]) => {
      const p = fakeProcess()
      if (args[0] === '--version') queueMicrotask(() => p.fire('exit', 9009))
      return p
    })
    const statuses: SidecarStatus[] = []
    const m = new SidecarManager({ ...baseOpts, onStatus: (s) => statuses.push(s) })
    await expect(m.start()).rejects.toThrow(/Python/)
    expect(statuses.at(-1)).toMatchObject({ phase: 'error' })
    const workSpawns = spawnMock.mock.calls.filter(
      (c) => (c[1] as string[])[0] === 'main.py'
    )
    expect(workSpawns).toHaveLength(0)
  })

  it('spawn ENOENT（child error 事件）→ start reject 而非 uncaught 崩溃', async () => {
    stubHappyPath()
    // Node 语义：spawn 失败发 child 'error' 事件，无监听者即 uncaught
    // exception——评审 I2 的主进程崩溃点，此用例钉住「有监听者」。
    // 真 ENOENT 的 child 无 pid（句柄不可杀），活性判据必须据此跳过收树
    spawnMock.mockImplementation((_cmd: unknown, args: string[]) => {
      const p = fakeProcess()
      if (args[0] === '--version') queueMicrotask(() => p.fire('exit', 0))
      else {
        p.pid = undefined
        queueMicrotask(() => p.fire('error', new Error('spawn python ENOENT')))
      }
      return p
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('fetch failed')
      })
    )
    const statuses: SidecarStatus[] = []
    const m = new SidecarManager({ ...baseOpts, onStatus: (s) => statuses.push(s) })
    await expect(m.start()).rejects.toThrow(/ENOENT/)
    expect(statuses.at(-1)).toMatchObject({ phase: 'error' })
    // C1：ENOENT 无 pid——绝不空杀（taskkill /pid undefined 误伤无辜进程）
    expect(spawnMock.mock.calls.filter((c) => c[0] === 'taskkill')).toHaveLength(0)
  })

  it('工作进程早亡（exit）→ reject 带退出码取证且不误杀（I2 + C1 活性判据）', async () => {
    spawnMock.mockImplementation((_cmd: unknown, args: string[]) => {
      const p = fakeProcess()
      if (args[0] === '--version') queueMicrotask(() => p.fire('exit', 0))
      else {
        // 早亡：先置 exitCode 再发事件——真实 Node 语义；活性判据必须
        // 据此跳过收树（该 pid 可能已被复用，误杀就是杀别人）
        queueMicrotask(() => {
          p.exitCode = 1
          p.fire('exit', 1, null)
        })
      }
      return p
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('fetch failed')
      })
    )
    const statuses: SidecarStatus[] = []
    const m = new SidecarManager({
      ...baseOpts,
      readinessTimeoutMs: 3000,
      onStatus: (s) => statuses.push(s)
    })
    // I2：打包态无控制台，退出码/信号是唯一取证，必须进错误文案
    await expect(m.start()).rejects.toThrow(/code=1/)
    expect(statuses.at(-1)).toMatchObject({ phase: 'error' })
    expect(spawnMock.mock.calls.filter((c) => c[0] === 'taskkill')).toHaveLength(0)
  })

  it('顺序双 start：第二次先 taskkill 收掉第一个 child 再起（I3 隐式清理）', async () => {
    stubHappyPath()
    const m = new SidecarManager({ ...baseOpts })
    await m.start()
    spawnMock.mockClear()
    // 不 stop 直接再 start——上一个 child 若不先收掉就是覆盖泄漏
    await expect(m.start()).resolves.toBe(49152)
    expect(spawnMock).toHaveBeenCalledWith(
      'taskkill',
      ['/pid', '4321', '/T', '/F'],
      expect.objectContaining({ windowsHide: true })
    )
  })

  it('旧 start 的取消令牌不得毒化新 start——stop 后再起必须真探测（C2 假 ready 钉）', async () => {
    // fetch 受控：serverUp=false 时全部 not-ok，把 start#1 钉在 in-flight 轮询
    let serverUp = false
    const fetchMock = vi.fn(async () => ({
      ok: serverUp,
      status: serverUp ? 200 : 500
    }))
    vi.stubGlobal('fetch', fetchMock)

    // probe 挂起：pendingProbes 逐个手动放行，精确制造「旧 child exit
    // 落在新 start 探测 await 窗口内」的毒化时序（评审 C2 主场景）
    const pendingProbes: Array<() => void> = []
    let child1: ReturnType<typeof fakeProcess> | null = null
    spawnMock.mockImplementation((_cmd: unknown, args: string[]) => {
      const p = fakeProcess()
      if (args[0] === '--version') pendingProbes.push(() => p.fire('exit', 0))
      else if (args[0] === '/pid') queueMicrotask(() => p.fire('exit', 0))
      else if (!child1) child1 = p // 第一个工作 spawn 即 child#1
      return p
    })

    const m = new SidecarManager({ ...baseOpts, readinessTimeoutMs: 5000 })
    const start1 = m.start()
    await tick()
    pendingProbes.shift()!() // 放行 probe#1 → child#1 注册、waitReady#1 轮询
    await tick()
    await m.stop() // 杀 child#1；start#1 仍 in-flight（fetch 未就绪）
    const start2 = m.start() // 新 start：卡在 probe#2 await 窗口
    await tick()
    // 窗口内送达 child#1 的 exit → 旧 start 的失败收尾此刻执行（毒化源）
    child1!.exitCode = 1
    child1!.fire('exit', 1, null)
    await expect(start1).rejects.toThrow(/退出|就绪/)
    // 关键断言：新 start 必须真探测过——清零计数后至少一次 fetch。
    // 共享取消标志若被旧收尾毒化，waitReady 首轮即退 → 零探测假 ready → 此断言红
    fetchMock.mockClear()
    serverUp = true
    pendingProbes.shift()!() // 放行 probe#2
    await expect(start2).resolves.toBe(49152)
    expect(fetchMock).toHaveBeenCalled()
  })

  it('陈旧 catch 不得清掉新 child 注册——最终 stop 仍能收树（C2 句柄守卫钉）', async () => {
    let serverUp = false
    const fetchMock = vi.fn(async () => ({
      ok: serverUp,
      status: serverUp ? 200 : 500
    }))
    vi.stubGlobal('fetch', fetchMock)

    const pendingProbes: Array<() => void> = []
    let child1: ReturnType<typeof fakeProcess> | null = null
    spawnMock.mockImplementation((_cmd: unknown, args: string[]) => {
      const p = fakeProcess()
      if (args[0] === '--version') pendingProbes.push(() => p.fire('exit', 0))
      else if (args[0] === '/pid') queueMicrotask(() => p.fire('exit', 0))
      else if (!child1) child1 = p
      return p
    })

    const statuses: SidecarStatus[] = []
    const m = new SidecarManager({
      ...baseOpts,
      readinessTimeoutMs: 5000,
      onStatus: (s) => statuses.push(s)
    })
    const start1 = m.start()
    await tick()
    pendingProbes.shift()!()
    await tick() // child#1 注册、waitReady#1 轮询中
    await m.stop() // taskkill#1（pid 4321）
    const start2 = m.start()
    await tick()
    pendingProbes.shift()!() // 放行 probe#2 → child#2 注册（窄窗变体前置）
    await tick()
    // 此刻才送达 child#1 的 exit——陈旧 catch 落在 child#2 注册之后：
    // 无条件 this.child = null 会清掉 child#2 注册 → 后续 stop 变 no-op
    child1!.exitCode = 1
    child1!.fire('exit', 1, null)
    await expect(start1).rejects.toThrow(/退出|就绪/)
    // 被打断的 start 终态序列钉：start#1 只出 starting+error（无 ready），
    // start#2 出 starting+ready；窄窗时序下 starting(2) 先于 error(1)
    serverUp = true
    await expect(start2).resolves.toBe(49152)
    expect(statuses.map((s) => s.phase)).toEqual([
      'starting',
      'starting',
      'error',
      'ready'
    ])
    // 句柄守卫行为验证：最终 stop 必须还能收树（第 2 次 taskkill）——
    // 注册被陈旧 catch 清掉即此断言红（C1 型泄漏后门回归）
    await m.stop()
    const taskkills = spawnMock.mock.calls.filter((c) => c[0] === 'taskkill')
    expect(taskkills).toHaveLength(2)
  })

  it('stop 用 taskkill /T /F 杀整棵树（Windows 主场）', async () => {
    stubHappyPath()
    const m = new SidecarManager({ ...baseOpts })
    await m.start()
    spawnMock.mockClear()
    // taskkill 假进程：on('exit') 立即回调，stop() 才能返回
    spawnMock.mockImplementation(() => ({
      on: (ev: string, cb: () => void) => {
        if (ev === 'exit') cb()
      }
    }))
    await m.stop()
    expect(spawnMock).toHaveBeenCalledWith(
      'taskkill',
      ['/pid', '4321', '/T', '/F'],
      expect.objectContaining({ windowsHide: true })
    )
  })

  it('未 start 时 stop 幂等（不 spawn taskkill）', async () => {
    const m = new SidecarManager({ ...baseOpts })
    await m.stop()
    expect(spawnMock).not.toHaveBeenCalled()
  })
})
```

`desktop/src/shared/types.ts`（三端共享类型——单一事实源。preload 的 api 对象
形状也在此声明：renderer 的 window.api 声明引用它，避免 renderer project
为了拿类型反向拉进 preload 文件、连带解析 electron 模块）：

```typescript
// 三端共享类型（main / preload / renderer 仅 import type，编译期擦除）
// 注：'stopped' 不在 phase 里——stop() 是收尾动作，无 UI 态；不造死类型
export type SidecarPhase = 'starting' | 'ready' | 'error'

export interface SidecarStatus {
  phase: SidecarPhase
  port?: number
  error?: string
}

/** preload 暴露面（spec §3.3 极小面，钉死四件——系统边框，无窗口控制）。
 *  getStatus 是竞态兜底：推送（ipcRenderer.on）早于 React effect 注册的
 *  帧会丢，mount 时 request 一次初值（评审 I3） */
export interface DesktopApi {
  pickFiles(): Promise<string[]>
  getStatus(): Promise<SidecarStatus | null>
  /** 订阅 sidecar 状态推送；返回退订函数（effect cleanup 调用，防重复订阅） */
  onSidecar(cb: (s: SidecarStatus) => void): () => void
  retrySidecar(): Promise<void>
}
```

- [ ] **Step 2: 跑红**

Run: `cd desktop && pnpm vitest run tests/sidecar.test.ts`
Expected: FAIL——模块解析失败（vite resolver 报 `Failed to resolve import "../src/main/sidecar"`）

- [ ] **Step 3: 实现**

`desktop/src/main/sidecar.ts` 整文件：

```typescript
import { spawn, type ChildProcess } from 'node:child_process'
import { createServer } from 'node:net'
import type { SidecarStatus } from '../shared/types'

export interface SidecarOptions {
  command?: string // 默认 "python"
  args?: string[] // 默认 ["main.py", "--web"]
  cwd: string // 仓库根（main.py 所在处）——electron 侧事实由调用方算好传入
  workspace: string // AGENT_WORKSPACE（tools 沙箱 / bash cwd / prompt 三处效应）
  port?: number // 注入端口（测试确定性）；缺省取系统空闲端口
  readinessTimeoutMs?: number // 默认 60_000（MCP 冷启动可超 30s，spec §3.2）
  onStatus?: (s: SidecarStatus) => void
}

const sleep = (ms: number): Promise<void> =>
  new Promise((r) => setTimeout(r, ms))

async function getFreePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = createServer()
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address() as { port: number }
      srv.close(() => resolve(port))
    })
    srv.on('error', reject)
  })
}

/** 活性判据（评审 C1）：pid 存在且 exitCode/signalCode 均为 null 才算
 *  活着——ENOENT 无 pid、早亡已置 exitCode/signalCode，任一不满足即跳过
 *  收树，避免对 pid 复用者空杀/误杀。谓词顺带把 pid 收窄成 number，
 *  调用方无需再判 undefined。 */
function isAlive(
  child: ChildProcess | null
): child is ChildProcess & { pid: number } {
  return !!child?.pid && child.exitCode === null && child.signalCode === null
}

/** Python sidecar 生命周期：spawn → 健康探测 → taskkill 收树。
 *  刻意只用 node API、不 import electron——vitest 直接可测（单测 mock
 *  child_process + stub fetch 即可，无需起真 Electron）。 */
export class SidecarManager {
  private child: ChildProcess | null = null
  /** I3 世代守卫：start/stop 每次进出都推进；in-flight start 在关键点
   *  比对世代，被 stop/restart 打断即放弃，不与后续生命周期打架 */
  private epoch = 0
  private readonly command: string
  private readonly args: string[]
  private readonly cwd: string
  private readonly workspace: string
  private readonly port?: number
  private readonly readinessTimeoutMs: number
  private readonly onStatus?: (s: SidecarStatus) => void

  constructor(opts: SidecarOptions) {
    this.command = opts.command ?? 'python'
    this.args = opts.args ?? ['main.py', '--web']
    this.cwd = opts.cwd
    this.workspace = opts.workspace
    this.port = opts.port
    this.readinessTimeoutMs = opts.readinessTimeoutMs ?? 60_000
    this.onStatus = opts.onStatus
  }

  /** 运行时探测（spec §3.2.5）：先 spawn 一个 `python --version`，error
   *  事件（ENOENT）或非零退出都判缺失——宁可提前失败，也不 spawn 主进程
   *  后干等 60s 超时。探测进程 stdio ignore、瞬时即逝，不收树。 */
  private probeRuntime(): Promise<void> {
    return new Promise((resolve, reject) => {
      const p = spawn(this.command, ['--version'], {
        stdio: 'ignore',
        windowsHide: true
      })
      p.on('error', (e) =>
        reject(new Error(`Python 运行时不可用：${e.message}`))
      )
      p.on('exit', (code) => {
        if (code === 0) resolve()
        else reject(new Error(`Python 运行时不可用（--version 退出码 ${code}）`))
      })
    })
  }

  async start(): Promise<number> {
    // I3 隐式清理：上一个 child 若还活着先收树——顺序双 start 不再覆盖泄漏
    if (isAlive(this.child)) await this.killTree(this.child.pid)
    this.child = null
    const myEpoch = ++this.epoch
    // C2：取消令牌按次独立（闭包持有，非实例字段）——旧 start 的失败
    // 收尾发生时间由事件送达决定，若共享实例标志会毒化新 start 的探测
    // （首轮即退 → 零探测假 ready）
    const cancelled = { value: false }
    try {
      await this.probeRuntime()
    } catch (e) {
      this.onStatus?.({ phase: 'error', error: String(e) })
      throw e
    }
    // 世代已变（stop/restart 插入）→ 放弃；sidecar 尚未起，直接 throw。
    // 终态口径（三个世代放弃出口共用）：此处不发 onStatus——「无终态」
    // 是打断方（stop 调用者）负责收尾与 UI 状态所致，Task 10 IPC 层按此对齐
    if (myEpoch !== this.epoch) {
      throw new Error('start 已被 stop/restart 打断（探测后放弃）')
    }
    const port = this.port ?? (await getFreePort())
    // spawn 赋值处同样校验世代：getFreePort 的 await 窗口内 stop 可能
    // 插入——此时 sidecar 尚未起，直接放弃，不给 stop 留下无主进程
    // （终态口径同上，见探测后出口）
    if (myEpoch !== this.epoch) {
      throw new Error('start 已被 stop/restart 打断（spawn 前放弃）')
    }
    this.onStatus?.({ phase: 'starting', port })
    // env 只覆盖两键、其余继承——PATH 必须继承，否则 Windows 找不到 python
    const child = spawn(this.command, this.args, {
      cwd: this.cwd,
      env: {
        ...process.env,
        WEB_PORT: String(port),
        AGENT_WORKSPACE: this.workspace
      },
      stdio: 'inherit', // dev 期 sidecar 日志直通终端；打包后无控制台静默无害
      windowsHide: true
    })
    // C2 句柄身份守卫：只向空槽注册——防御性不变式，槽位非空时不静默
    // 覆盖；顺序流里此处恒为 null（入口已清），并发双 start 由 epoch 排除
    if (!this.child) this.child = child
    // spawn 失败（ENOENT → 'error'）与进程早亡（'exit'）必须即时失败——
    // 否则要干等 60s 就绪超时才知道 spawn 根本没起来。事件直接驱动 race
    // 支 reject（无轮询间隙）；race 已 settle 后再 reject 是 no-op，
    // start 成功后 stop() 触发的正常 exit 同样无副作用
    try {
      await Promise.race([
        this.waitReady(port, () => cancelled.value),
        new Promise<never>((_, reject) => {
          child.on('error', (e) =>
            reject(e instanceof Error ? e : new Error(String(e)))
          )
          // I2：打包态无控制台，退出码/信号是唯一取证，必须进错误文案
          child.on('exit', (code, signal) =>
            reject(
              new Error(
                `sidecar 进程在就绪探测期间退出（code=${code}, signal=${signal}）`
              )
            )
          )
        })
      ])
    } catch (e) {
      // C1：超时/异常路径活性清理——树还活着就收掉再放弃，否则 python +
      // MCP 子树全泄漏，且句柄置 null 后 stop() 变 no-op、消费方无自救。
      // 用局部 child（不读 this.child——后者可能已被并发改写）
      cancelled.value = true // M1：只取消本 start 的令牌，输家即刻停轮
      if (isAlive(child)) await this.killTree(child.pid)
      // C2：句柄身份守卫——本 start 的 child 才归本 start 清理；
      // 陈旧 catch 不得覆盖后续 start 的注册
      if (this.child === child) this.child = null
      this.onStatus?.({ phase: 'error', port, error: String(e) })
      throw e
    }
    // race settle 后世代已变（stop 打断）→ C1 同款活性清理 + 放弃
    // （终态口径见探测后出口：不发 onStatus，打断方负责收尾）
    if (myEpoch !== this.epoch) {
      cancelled.value = true
      if (isAlive(child)) await this.killTree(child.pid)
      if (this.child === child) this.child = null
      throw new Error('start 已被 stop/restart 打断（就绪后放弃）')
    }
    this.onStatus?.({ phase: 'ready', port })
    return port
  }

  async restart(): Promise<number> {
    await this.stop()
    return this.start()
  }

  /** Windows 主场：taskkill /T /F 杀整棵树——真正会泄漏的孙进程是 MCP
   *  server 子树（mcp.py Popen 的 client→cmd.exe→uvx 多层），child.kill()
   *  只杀直接子进程。/F 跳过 python 侧 finally（mcp.shutdown()），由 /T
   *  兜住子树，可接受（spec §3.2 同款取舍）。非 win 分支只求不炸。
   *  stop() 与 start() 的失败清理共用本方法（评审 C1）。 */
  private killTree(pid: number): Promise<void> {
    return new Promise<void>((resolve) => {
      const killer = spawn(
        'taskkill',
        ['/pid', String(pid), '/T', '/F'],
        { windowsHide: true, stdio: 'ignore' }
      )
      // M-b：taskkill 是 spawn 不是 fetch——用退出竞速 timer 兜底
      // resolve，挂死的 taskkill 不得卡死 stop / 失败清理路径
      const bail = setTimeout(resolve, 5000)
      const done = (): void => {
        clearTimeout(bail)
        resolve()
      }
      killer.on('exit', done)
      killer.on('error', done)
    })
  }

  async stop(): Promise<void> {
    this.epoch++ // I3：推进世代，打断 in-flight start
    const child = this.child
    this.child = null
    if (!child?.pid) return
    if (process.platform === 'win32') {
      await this.killTree(child.pid)
    } else {
      child.kill('SIGTERM')
    }
  }

  /** 轮询 GET /api/state 直到 200（M1 就绪口径）。500ms 间隔、deadline
   *  上限；连接拒绝、5xx 与单请求超时 abort 同等对待（都算「未就绪」
   *  继续等）；取消谓词为真即停轮（评审 M1/C2：令牌按 start 独立）。 */
  private async waitReady(
    port: number,
    isCancelled: () => boolean
  ): Promise<void> {
    const url = `http://127.0.0.1:${port}/api/state`
    const deadline = Date.now() + this.readinessTimeoutMs
    while (Date.now() < deadline) {
      if (isCancelled()) return
      try {
        // I1：单请求 2s 硬超时——单个挂死请求不再击穿整体 deadline
        const r = await fetch(url, { signal: AbortSignal.timeout(2000) })
        if (r.ok) return
      } catch {
        /* 未起/未就绪/单请求 abort，继续轮询 */
      }
      await sleep(500)
    }
    throw new Error(
      `sidecar 未在 ${this.readinessTimeoutMs}ms 内就绪（GET ${url}）`
    )
  }
}
```

- [ ] **Step 4: 跑绿**

Run: `pnpm vitest run tests/sidecar.test.ts`
Expected: 12 PASS（耗时 <5s；「非 200 继续轮询」用例含一次真实 500ms sleep）

- [ ] **Step 5: Commit**

```bash
git add desktop/src/shared/types.ts desktop/src/main/sidecar.ts desktop/tests/sidecar.test.ts
git commit -m "feat(v0.19): SidecarManager (spawn env, readiness probe, taskkill tree) with vitest" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 10: 主进程真身——窗口 + 安全基线 + IPC + 生命周期

spec §3.2/§3.3。整文件替换 Task 8 占位。（复审修复 C1/I1/I2/M1/M2 已并入：
导航门抽纯函数模块 `url-gate.ts`——URL 解析判本地，禁 startsWith 前缀匹配
（userinfo 注入 `http://127.0.0.1:1@evil.example` 能伪造前缀、`localhost:51730`
能命中 5173 前缀串）；openExternal 走 http/https 协议白名单；onSidecar 返回
退订函数。M3（dev CSP 硬编码 5173，端口冲突时注入静默失效）落档不修。）

**Files:**
- Create: `desktop/src/main/url-gate.ts`（导航门纯函数，零 electron import 可直测）
- Modify: `desktop/src/main/index.ts`（整文件替换）
- Modify: `desktop/src/preload/index.ts`（整文件替换）
- Test: `desktop/tests/url-gate.test.ts`

- [ ] **Step 1: 写失败测试（url-gate 红态）**

`desktop/tests/url-gate.test.ts`：

```typescript
import { describe, expect, it } from 'vitest'
import { externalOpenable, isLocalUrl } from '../src/main/url-gate'

// C1 评审修复的测试：导航门不得用 startsWith 前缀匹配判 URL——
// userinfo 注入（http://127.0.0.1:1@evil.example）能伪造前缀、真实主机
// 是远程站点；必须 new URL 解析后按 hostname 严格相等判本地。
describe('isLocalUrl', () => {
  it('拒绝 userinfo 注入：真实主机是 evil.example，不是 127.0.0.1', () => {
    expect(isLocalUrl('http://127.0.0.1:1@evil.example/x')).toBe(false)
  })

  it('拒绝子域伪装：localhost.evil.example / 127.0.0.1.evil.example', () => {
    expect(isLocalUrl('http://localhost.evil.example/')).toBe(false)
    expect(isLocalUrl('http://127.0.0.1.evil.example/')).toBe(false)
  })

  it('放行合法 loopback 任意端口', () => {
    expect(isLocalUrl('http://127.0.0.1:8321/api/state')).toBe(true)
    expect(isLocalUrl('http://localhost:5173/')).toBe(true)
    expect(isLocalUrl('http://localhost:51730/')).toBe(true) // 前缀串陷阱：非 5173 端口也是本地
    expect(isLocalUrl('http://127.0.0.1')).toBe(true) // 缺省端口
    expect(isLocalUrl('https://localhost/x')).toBe(true) // https 同判
  })

  it('scheme 大小写不敏感（URL 规范化兜底）', () => {
    expect(isLocalUrl('HTTP://LOCALHOST:5173/x')).toBe(true)
  })

  it('放行 file:（钉死语义，含 UNC 形态——导航门只拦远程 http）', () => {
    expect(isLocalUrl('file:///D:/repo/main.py')).toBe(true)
    expect(isLocalUrl('file://evil-host/share')).toBe(true)
  })

  it('拒绝远程 http(s)', () => {
    expect(isLocalUrl('https://example.com/')).toBe(false)
    expect(isLocalUrl('http://evil.example/')).toBe(false)
  })

  it('拒绝非 http(s) scheme', () => {
    expect(isLocalUrl('ms-msdt:msteams')).toBe(false)
    expect(isLocalUrl('search-ms:query=x')).toBe(false)
  })

  it('畸形 URL 返回 false（catch 兜底，不抛）', () => {
    expect(isLocalUrl('not a url')).toBe(false)
    expect(isLocalUrl('http://[::1')).toBe(false)
    expect(isLocalUrl('')).toBe(false)
  })
})

describe('externalOpenable', () => {
  it('仅 http/https 放行', () => {
    expect(externalOpenable('https://example.com/')).toBe(true)
    expect(externalOpenable('http://127.0.0.1:1@evil.example/x')).toBe(true) // 凭据注入在系统浏览器地址栏暴露真实主机，可外抛
  })

  it('拒绝 handler 劫持向量：ms-msdt: / search-ms:', () => {
    expect(externalOpenable('ms-msdt:msteams')).toBe(false)
    expect(externalOpenable('search-ms:query=x')).toBe(false)
  })

  it('拒绝 file:（UNC 形态 file://host/share 不得交系统浏览器）', () => {
    expect(externalOpenable('file:///D:/repo/main.py')).toBe(false)
    expect(externalOpenable('file://evil-host/share')).toBe(false)
  })

  it('畸形 URL 返回 false（catch 兜底，不抛）', () => {
    expect(externalOpenable('not a url')).toBe(false)
    expect(externalOpenable('')).toBe(false)
  })
})
```

- [ ] **Step 2: 跑红 + 实现**

红态口径：对**旧 startsWith 语义**实现跑测试证 FAIL——把原 Task 10 围栏里
`isLocalUrl` 的三行 startsWith 逻辑临时置入 `url-gate.ts`（externalOpenable 桩
`return true`），跑 `pnpm test`：6 用例 FAIL（userinfo 注入 true≠false、
https://localhost false≠true、大写 scheme false≠true、ms-msdt/file/畸形 URL
三处 true≠false），sidecar 12 用例不受影响。随后整文件替换为：

`desktop/src/main/url-gate.ts`：

```typescript
/** URL 导航门纯函数（评审 C1 修复）：零 electron import——vitest 可直测。
 *  禁用 startsWith 前缀匹配：`http://127.0.0.1:1@evil.example/x` 的真实
 *  主机是 evil.example，前缀串（localhost:51730）也能伪装命中 5173。
 *  语义钉死：
 *  - isLocalUrl：file: 放行；http/https 且 hostname 严格等于 127.0.0.1 或
 *    localhost（任意端口）放行；解析失败一律 false。
 *  - externalOpenable：仅 http/https 放行——挡 file: UNC、ms-msdt:、
 *    search-ms: 等 handler 劫持 / 凭据泄漏向量。 */

function parse(u: string): URL | null {
  try {
    return new URL(u)
  } catch {
    return null
  }
}

export function isLocalUrl(u: string): boolean {
  const parsed = parse(u)
  if (!parsed) return false
  if (parsed.protocol === 'file:') return true
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return false
  return parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost'
}

export function externalOpenable(u: string): boolean {
  const parsed = parse(u)
  if (!parsed) return false
  return parsed.protocol === 'http:' || parsed.protocol === 'https:'
}
```

- [ ] **Step 3: 实现 `desktop/src/main/index.ts`**

```typescript
import { app, BrowserWindow, dialog, ipcMain, session, shell } from 'electron'
import { join } from 'node:path'
import { homedir } from 'node:os'
import { SidecarManager } from './sidecar'
import { externalOpenable, isLocalUrl } from './url-gate'
import type { SidecarStatus } from '../shared/types'

const isDev = !!process.env.ELECTRON_RENDERER_URL // electron-vite 约定
const DEV_URL = process.env.ELECTRON_RENDERER_URL

let win: BrowserWindow | null = null
let manager: SidecarManager | null = null
let quitting = false

/** 系统浏览器外抛门（评审 I1/M4）：仅 http/https——file: UNC、ms-msdt:、
 *  search-ms: 等一律静默丢弃；Windows 无协议处理器时 openExternal 会
 *  reject，catch 吞掉防 unhandled rejection。 */
function openExternally(url: string): void {
  if (!externalOpenable(url)) return
  void shell.openExternal(url).catch(() => {})
}

function createWindow(): void {
  // 闭包持有局部 w（评审 M2）：closed 时若模块级 win 仍指向本实例才置
  // null——不再捕获可能已陈旧的模块引用
  const w = new BrowserWindow({
    width: 1200,
    height: 800,
    minWidth: 900,
    minHeight: 600,
    title: 'AgentKeel',
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      // 三开关显式写——默认值虽同，显式是安全基线的自文档（spec §3.3）
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false
    }
  })
  win = w

  // 外链导航门（spec §3.3 + 评审 C1）：LLM 回答带 URL 是常态，链接点击
  // 不得让窗口导航到远程内容。判本地用 url-gate 的 URL 解析（hostname
  // 严格相等，userinfo 注入/前缀串骗不过 startsWith）。新窗口一律拒：
  // 本地链接静默 deny；非本地交系统浏览器后 deny
  w.webContents.setWindowOpenHandler(({ url }) => {
    if (!isLocalUrl(url)) openExternally(url)
    return { action: 'deny' }
  })
  w.webContents.on('will-navigate', (e, url) => {
    if (!isLocalUrl(url)) {
      e.preventDefault()
      openExternally(url)
    }
  })

  if (isDev && DEV_URL) {
    w.loadURL(DEV_URL)
  } else {
    w.loadFile(join(__dirname, '../renderer/index.html'))
  }
  // 时序缝防护（评审 I3）：sidecar 起得快时 ready 推送可能早于页面 load
  // 完成——did-finish-load 补发一次；renderer mount 侧另有 getStatus 主动
  // 拉初值，两道互补（补发缺帧场景由 getStatus 兜住）
  w.webContents.on('did-finish-load', () => {
    if (lastStatus && win && !win.isDestroyed()) {
      win.webContents.send('sidecar:status', lastStatus)
    }
  })
  w.on('closed', () => {
    if (win === w) win = null
  })
}

/** dev HMR 的 CSP：renderer/index.html 的 meta 只管生产（file://）；
 *  dev 页面由 5173 服务，响应头可挂——对 dev 响应注入宽松值（React
 *  refresh preamble 是 inline script，严格 meta 会掐死 HMR）。 */
function installDevCsp(): void {
  session.defaultSession.webRequest.onHeadersReceived(
    { urls: ['http://localhost:5173/*'] },
    (details, callback) => {
      callback({
        responseHeaders: {
          ...details.responseHeaders,
          'Content-Security-Policy': [
            "default-src 'self'; script-src 'self' 'unsafe-inline' http://localhost:5173; style-src 'self' 'unsafe-inline'; connect-src 'self' http://127.0.0.1:* http://localhost:5173 ws://localhost:5173; img-src 'self' data:"
          ]
        }
      })
    }
  )
}

let lastStatus: SidecarStatus | null = null

function pushStatus(s: SidecarStatus): void {
  lastStatus = s
  if (win && !win.isDestroyed()) win.webContents.send('sidecar:status', s) // 评审 M1
}

app.whenReady().then(async () => {
  if (isDev) installDevCsp()
  createWindow()

  // dev：desktop/ 的上一级是仓库根（main.py 所在处）；打包形态归第二批
  const repoRoot = join(app.getAppPath(), '..')
  manager = new SidecarManager({
    cwd: repoRoot,
    workspace: process.env.AGENTKEEL_WORKSPACE || homedir(),
    onStatus: pushStatus
  })

  // 初值兜底（评审 I3）：推送与 renderer effect 注册之间有时序缝，mount
  // 时主动拉一次 lastStatus
  ipcMain.handle('sidecar:status:get', () => lastStatus)

  ipcMain.handle('sidecar:retry', async () => {
    if (!manager) return
    try {
      await manager.restart() // 失败时 onStatus 已推 error
    } catch {
      /* 已推送，此处只兜住 reject 不炸主进程 */
    }
  })

  ipcMain.handle('dialog:pickFiles', async () => {
    if (!win || win.isDestroyed()) return [] // 评审 M1：销毁后调用其方法会抛
    const r = await dialog.showOpenDialog(win, {
      properties: ['openFile', 'multiSelections'],
      filters: [
        {
          name: '文本/代码文件',
          extensions: [
            'txt', 'md', 'py', 'ts', 'tsx', 'js', 'jsx', 'json',
            'yaml', 'yml', 'toml', 'csv', 'html', 'css', 'java',
            'go', 'rs', 'sh', 'sql', 'log', 'xml'
          ]
        },
        { name: '全部文件', extensions: ['*'] }
      ]
    })
    return r.canceled ? [] : r.filePaths
  })

  try {
    await manager.start()
  } catch {
    /* start 内部已推 error 状态，renderer 错误屏接管（含重试按钮） */
  }
})

app.on('window-all-closed', () => app.quit())

app.on('before-quit', (e) => {
  if (quitting || !manager) return
  // quit 事件里做异步收尾的 Electron 惯用法：先拦、收完树、再真退
  e.preventDefault()
  quitting = true
  void manager.stop().finally(() => app.quit())
})
```

- [ ] **Step 4: 实现 `desktop/src/preload/index.ts`（真身替换空占位）**

```typescript
import { contextBridge, ipcRenderer } from 'electron'
import type { IpcRendererEvent } from 'electron'
import type { DesktopApi, SidecarStatus } from '../shared/types'

// 实现共享的 DesktopApi 接口——形状单一事实源在 shared/types.ts
const api: DesktopApi = {
  pickFiles: (): Promise<string[]> => ipcRenderer.invoke('dialog:pickFiles'),
  getStatus: () => ipcRenderer.invoke('sidecar:status:get'),
  // 包一层具名 listener 才能退订（评审 I2）：裸 on 的匿名回调无法 off
  onSidecar: (cb): (() => void) => {
    const wrapped = (_e: IpcRendererEvent, s: SidecarStatus): void => cb(s)
    ipcRenderer.on('sidecar:status', wrapped)
    return () => {
      ipcRenderer.off('sidecar:status', wrapped)
    }
  },
  retrySidecar: (): Promise<void> => ipcRenderer.invoke('sidecar:retry')
}

contextBridge.exposeInMainWorld('api', api)
```

- [ ] **Step 5: 验证**

Run: `pnpm test`（sidecar 12 + url-gate 12）
Expected: 24 PASS

Run: `pnpm build && pnpm typecheck`
Expected: 三入口编译通过、TS 零错误（此时窗口逻辑已完整但未人工目检——目检归 Task 11 收尾）

- [ ] **Step 6: Commit**

```bash
git add desktop/src/main/url-gate.ts desktop/tests/url-gate.test.ts desktop/src/main/index.ts desktop/src/preload/index.ts
git commit -m "feat(v0.19): main window with security baseline (CSP/nav gate/sandbox), preload api, sidecar wiring" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

（实际执行历史：主体提交 feat(v0.19) main+preload 两文件；复审修复批再落
fix(v0.19)——url-gate 两文件 + index/preload 终稿 + types.ts 契约 + 本节围栏
同步。终稿以本节围栏为准。）

### Task 11: renderer SidecarGate 占位门面 + Chunk 2 收尾

壳内错误屏（spec §3.2 就绪探测超时进错误屏 + 重试按钮）的最小实现；真对话 UI
归 Chunk 3 替换 `App.tsx`。

**Files:**
- Create: `desktop/src/renderer/src/components/SidecarGate.tsx`
- Modify: `desktop/src/renderer/src/App.tsx`（包上 SidecarGate）
- Modify: `desktop/src/renderer/src/env.d.ts`（window.api 全局声明）
- Test: `desktop/src/renderer/src/components/SidecarGate.test.tsx`

- [ ] **Step 1: 写失败测试**

`desktop/src/renderer/src/components/SidecarGate.test.tsx`：

```tsx
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { DesktopApi, SidecarStatus } from '../../../shared/types'
import { SidecarGate } from './SidecarGate'

type Listener = (s: SidecarStatus) => void

function stubApi(
  getStatus: () => Promise<SidecarStatus | null> = async () => null
) {
  const listeners: Listener[] = []
  const retrySidecar = vi.fn(async () => {})
  window.api = {
    pickFiles: vi.fn(async () => []),
    getStatus: vi.fn(getStatus),
    // 契约要求返回退订函数（评审修复 I2）——桩给 no-op 即可（单测不测退订）
    onSidecar: (cb: Listener): (() => void) => {
      listeners.push(cb)
      return () => {}
    },
    retrySidecar
  } as DesktopApi
  return {
    // React 19 自动批处理下 emit 需包 act，同步断言才可见（执行期实测修订）
    emit: (s: SidecarStatus) => act(() => { listeners.forEach((cb) => cb(s)) }),
    retrySidecar
  }
}

beforeEach(() => {
  delete (window as { api?: unknown }).api
})

describe('SidecarGate', () => {
  it('starting 态显示启动占位，render prop 不调用（不渲染 children）', () => {
    stubApi()
    render(<SidecarGate>{() => <div>对话区</div>}</SidecarGate>)
    expect(screen.getByText(/正在启动/)).toBeTruthy()
    expect(screen.queryByText('对话区')).toBeNull()
  })

  it('error 态渲染错误屏 + 重试按钮，点击调 retrySidecar', async () => {
    const { emit, retrySidecar } = stubApi()
    render(<SidecarGate>{() => <div>对话区</div>}</SidecarGate>)
    emit({ phase: 'error', error: 'sidecar 未在 60000ms 内就绪' })
    expect(screen.getByText(/启动失败/)).toBeTruthy()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: '重试' }))
    expect(retrySidecar).toHaveBeenCalledTimes(1)
    expect(screen.queryByText('对话区')).toBeNull()
  })

  it('ready 态以 port 调用 render prop（端口单向下放，chunk 3 决策 #5）', () => {
    const { emit } = stubApi()
    render(<SidecarGate>{(p) => <div>对话区:{p}</div>}</SidecarGate>)
    emit({ phase: 'ready', port: 49152 })
    expect(screen.getByText('对话区:49152')).toBeTruthy()
  })

  it('mount 时 getStatus 已 ready → 直接放行（推送早于 effect 注册的兜底，评审 I3）', async () => {
    stubApi(async () => ({ phase: 'ready', port: 49160 }))
    render(<SidecarGate>{(p) => <div>对话区:{p}</div>}</SidecarGate>)
    // getStatus 是异步 promise——findBy 等 resolve 后的渲染
    expect(await screen.findByText('对话区:49160')).toBeTruthy()
  })
})
```

（执行期修订：React 19 自动批处理下 emit 需包 act，同步断言才可见——
stubApi 的 emit 行与顶部 import 行已随实际测试文件同步。）

- [ ] **Step 2: 跑红**

Run: `cd desktop && pnpm vitest run src/renderer/src/components/SidecarGate.test.tsx`
Expected: FAIL——vite resolver 报 `Failed to resolve import "./SidecarGate" from "components/SidecarGate.test.tsx"`

- [ ] **Step 3: 实现**

`desktop/src/renderer/src/env.d.ts`（整文件替换——window.api 全局声明；
DesktopApi 从 shared 拿，renderer project 不反向拉 preload）：

```typescript
/// <reference types="vite/client" />
import type { DesktopApi } from '../../shared/types'

declare global {
  interface Window {
    api: DesktopApi
  }
}
```

（执行期修订：import 路径按 renderer/src 起算两级——env.d.ts 在 src/renderer/src 层，
不在 components/ 层；`../../../` 会越出到 desktop 根且被 skipLibCheck 静默吞掉。）

`desktop/src/renderer/src/components/SidecarGate.tsx`：

```tsx
import { useEffect, useState, type ReactNode } from 'react'
import type { SidecarStatus } from '../../../shared/types'

/** 壳内门面：sidecar starting 占位 / error 错误屏+重试 / ready 以 port
 *  调用 render prop（端口单向下放——ChatApp 据此建立 api baseUrl）。
 *  状态由主进程经 IPC 推送（preload 极小面的 onSidecar）。 */
export function SidecarGate({
  children
}: {
  children: (port: number) => ReactNode
}) {
  const [status, setStatus] = useState<SidecarStatus>({ phase: 'starting' })

  useEffect(() => {
    let alive = true
    // 推送可能早于本 effect 注册（主进程 did-finish-load 补发也追不上
    // React effect 时序）——mount 先拉一次初值兜底（评审 I3），再订推送；
    // onSidecar 契约返回退订函数（评审修复 I2），cleanup 调用防重复订阅
    void window.api.getStatus().then((s) => {
      if (alive && s) setStatus(s)
    })
    const unsubscribe = window.api.onSidecar(setStatus)
    return () => {
      alive = false
      unsubscribe()
    }
  }, [])

  if (status.phase === 'ready' && typeof status.port === 'number') {
    return <>{children(status.port)}</>
  }

  if (status.phase === 'error') {
    return (
      <div className="gate gate-error">
        <p>Sidecar 启动失败：{status.error ?? '未知错误'}</p>
        <button onClick={() => void window.api.retrySidecar()}>重试</button>
      </div>
    )
  }

  return <div className="gate">正在启动 sidecar…</div>
}
```

`desktop/src/renderer/src/App.tsx`（整文件替换）：

```tsx
import { SidecarGate } from './components/SidecarGate'

export default function App() {
  return (
    <SidecarGate>
      {(port) => <div className="app">AgentKeel :{port}（对话 UI 于下一 chunk 接入）</div>}
    </SidecarGate>
  )
}
```

- [ ] **Step 4: 跑绿 + 构建链全验证**

Run: `pnpm vitest run`（全量：sidecar 12 + url-gate 12 + gate 4）
Expected: 28 PASS

Run: `pnpm build && pnpm typecheck`
Expected: 零错误

- [ ] **Step 5: dev 冒烟——用户手动验收清单（subagent 跳过，不碰进程管理）**

窗口出现与进程收尾本就需要人眼；且任何 `taskkill /im node.exe` 形态的脚本
清场都会误杀执行者自身（评审 B2——执行环境里 subagent 自身就跑在 node
上）。此步骤整体交由用户执行：

1. `cd desktop && pnpm dev`——窗口应出现，短暂「正在启动 sidecar…」后进入占位对话区（含 `:端口` 字样）
2. 任务管理器应见 python（main.py --web）子进程
3. 把仓库根 `python` 改名模拟无运行时：应见错误屏 + 重试按钮，主进程不崩（验证 probeRuntime + ENOENT 监听）
4. 直接关窗（点 ×）：python 子进程树应随之消失（before-quit → taskkill /T /F 收树）
5. （可选）`pnpm build && pnpm start` 生产形态：file:// 加载、CSP meta 生效

若 1/3/4 任一异常，回到对应任务修（spawn env / probeRuntime / 收树路径），
其余视觉项留用户终验。

- [ ] **Step 6: Commit**

```bash
git add desktop/src/renderer/src/components/SidecarGate.tsx desktop/src/renderer/src/components/SidecarGate.test.tsx desktop/src/renderer/src/App.tsx desktop/src/renderer/src/env.d.ts
git commit -m "feat(v0.19): SidecarGate shell facade (starting/error/retry) with component tests" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Chunk 3: 渲染进程地基——store、事件矩阵、api 层

与 spec 映射：§5.3 store / §5.4 16 事件映射 / §5.5 流式渲染（store 侧）/
§6 渲染进程测试层（本 chunk 红态主体）。UI 组件与装配归 Chunk 4
（§5.1 布局 / §5.2 Composer 细节 / §5.6 滚动随组件走）。

**落地决策（写计划时钉死）：**

- **timeline 统一保序模型**（对 spec §5.3 store 字段表的实现层精化）：M1 webapp
  的对话流是「消息/工具卡/计划卡按事件到达序交错」的 DOM 流；若按 spec 表把
  messages/tools/plan 分槽存，渲染时交错顺序失真。落地为单一
  `timeline: TimelineItem[]`（message 定稿 / message 流式 / tool 卡引用 / plan
  槽四种 item），工具卡详情仍按 call_index 存 Record 供查。这是实现精化不违
  spec 意图（「与 M1 webapp 语义零漂移」正是交错保序）
- **applyEvent 纯函数 + needsRefresh 信号**：applyEvent 不做网络；turn_done /
  turn_interrupted / resync 置 `needsRefresh=true`，由装配层（ChatApp）消费后
  执行异步 refreshState（GET /api/state 全清重建）。spec §6「turn_interrupted
  的 refreshState 口径」据此变为可断言的 store 字段
- **用户气泡提前**：send() 收到 202 即入 timeline（不等 turn_started 事件）——
  点发送立刻见自己的消息；服务端拒收（409/422）则不入。与 M1 webapp 的
  turn_started 时机的微差在此记录，桌面端体验优先
- **选择器「跟随全局」语义**：`routeMode/profile` 初始 `''` = 不传字段（真跟随
  全局）；用户显式选了任何档（含 auto）才随请求传 override——与 spec §5.2
  「默认跟随全局」字面一致，也与服务端 §4.2 语义兼容
- **端口流动**：SidecarGate 已于 Task 11 用 render prop `children(port)`；
  ChatApp 挂载时 `setSidecarPort(port)`（归 Chunk 4 Task 17），api 层模块级
  baseUrl 单写点
- **样式**：M1 webapp 配色 CSS 变量延续（styles.css 手写，不引 UI 框架——YAGNI）

### Task 12: shared 事件类型 + Zustand 两切片 store

**Files:**
- Modify: `desktop/src/shared/types.ts`（追加事件信封与 UI 类型）
- Create: `desktop/src/renderer/src/stores/agentStore.ts`
- Create: `desktop/src/renderer/src/stores/uiStore.ts`
- Test: `desktop/src/renderer/src/stores/agentStore.test.ts`

- [ ] **Step 1: 追加 shared 类型**

`desktop/src/shared/types.ts` 末尾追加：

```typescript
// ── M1 事件协议（16 事件统一信封，events.py 同构） ──────────────────
export interface EventEnvelope {
  type: string
  seq: number
  /** events.py time.strftime ISO 字符串（resync 哨兵帧为 ""）——非数字，
   *  webapp v0.18 已按字符串实测，别改回 number */
  ts: string
  data: Record<string, unknown>
}

export interface ToolCallPayload {
  call_index: number
  name: string
  arguments: Record<string, unknown>
  ok?: boolean
  duration_ms?: number
  result?: string
}

export interface PlanStep {
  id: string
  task: string
  status: 'pending' | 'running' | 'done'
}

/** 只列 UI 消费的键——服务端 approval_requested 实发另有 arguments/
 *  description，且 webserver emit 给所有事件 data 注入 turn_id；此处
 *  不随实发面加宽（UI 不消费的键进类型只会诱导误用） */
export interface ApprovalPayload {
  req_id: string
  name: string
  diff_preview: string
}

export interface HistoryMessage {
  role: 'user' | 'assistant'
  content: string
}

/** GET /api/state 返回（webserver.build_state 投影，只列 UI 消费的键） */
export interface StateSnapshot {
  busy: boolean
  history: HistoryMessage[]
  route_mode: string
  profile: string
  cum_prompt: number
  cum_completion: number
  route_modes: string[]
  available_profiles: string[]
  pending_approval: ApprovalPayload | null
}
```

- [ ] **Step 2: 写失败测试**

`desktop/src/renderer/src/stores/agentStore.test.ts`（stores 是纯逻辑，
jsdom 默认环境直接跑）：

```typescript
import { beforeEach, describe, expect, it } from 'vitest'
import { createAgentStore } from './agentStore'
import { useUiStore } from './uiStore'

describe('agentStore', () => {
  it('初始态：timeline 空、busy false、needsRefresh false、选择器空表', () => {
    const s = createAgentStore().getState()
    expect(s.timeline).toEqual([])
    expect(s.busy).toBe(false)
    expect(s.needsRefresh).toBe(false)
    expect(s.selectorLists).toEqual({ routeModes: [], availableProfiles: [] })
    expect(s.pendingApproval).toBeNull()
  })
})

describe('uiStore', () => {
  // useUiStore 是模块级单例（与 createAgentStore 工厂不同）——用例间
  // 手动复位防串染：上一用例残留会把去重断言搞成假红
  beforeEach(() => {
    useUiStore.setState({
      draft: '',
      attachments: [],
      routeMode: '',
      profile: '',
      followBottom: true,
      sendError: ''
    })
  })

  it('setDraft / setRouteMode / setProfile 原样写入', () => {
    useUiStore.getState().setDraft('你好')
    useUiStore.getState().setRouteMode('plan')
    useUiStore.getState().setProfile('glm')
    expect(useUiStore.getState().draft).toBe('你好')
    expect(useUiStore.getState().routeMode).toBe('plan')
    expect(useUiStore.getState().profile).toBe('glm')
  })

  it('addAttachments 去重并取 basename（正反斜杠都切）', () => {
    useUiStore.getState().addAttachments(['D:\\a\\b.py'])
    useUiStore.getState().addAttachments(['D:\\a\\b.py', '/tmp/note.md'])
    const att = useUiStore.getState().attachments
    expect(att).toHaveLength(2)
    expect(att[0]).toEqual({ path: 'D:\\a\\b.py', name: 'b.py' })
    expect(att[1]).toEqual({ path: '/tmp/note.md', name: 'note.md' })
  })

  it('removeAttachment 按路径删', () => {
    useUiStore.getState().addAttachments(['D:\\a\\b.py'])
    useUiStore.getState().removeAttachment('D:\\a\\b.py')
    expect(useUiStore.getState().attachments).toEqual([])
  })
})
```

- [ ] **Step 3: 跑红**

Run: `cd desktop && pnpm vitest run src/renderer/src/stores/agentStore.test.ts`
Expected: FAIL——vite resolver 报 `Failed to resolve import "./agentStore" from "agentStore.test.ts"`

- [ ] **Step 4: 实现**

`desktop/src/renderer/src/stores/agentStore.ts`：

```typescript
import { create } from 'zustand'
import type {
  ApprovalPayload,
  HistoryMessage,
  PlanStep,
  ToolCallPayload
} from '../../../shared/types'

// ── timeline 统一保序模型（chunk 头落地决策 #1） ────────────────────
export interface StreamingMsgItem {
  kind: 'message'
  streaming: true
  text: string
  hasHint: boolean // thinking-hint 呼吸占位（§5.5：静默期防「卡住」感知）
}
export interface DoneMsgItem {
  kind: 'message'
  streaming: false
  /** 定稿消息必有角色：user 来自历史重放，assistant 来自事件定稿 */
  role: 'user' | 'assistant'
  content: string
}
export interface ToolItem {
  kind: 'tool'
  callIndex: number
}
export interface PlanItem {
  kind: 'plan'
}
export type TimelineItem =
  | StreamingMsgItem
  | DoneMsgItem
  | ToolItem
  | PlanItem

export interface Badge {
  routeMode: string
  profile: string
  cumPrompt: number
  cumCompletion: number
  est: boolean
}

export interface AgentState {
  timeline: TimelineItem[]
  /** call_index → 卡片详情；timeline 里的 ToolItem 只持引用保序 */
  tools: Record<number, ToolCallPayload & { status: 'running' | 'done' }>
  plan: PlanStep[] | null
  pendingApproval: ApprovalPayload | null
  busy: boolean
  /** applyEvent 置位 → 装配层消费后执行 refreshState（chunk 头决策 #2） */
  needsRefresh: boolean
  badge: Badge
  selectorLists: { routeModes: string[]; availableProfiles: string[] }
  connected: boolean
  /** 本轮 override（spec §4.2：仅前端本地显示，不改事件协议） */
  turnOverride: { routeMode?: string; profile?: string } | null
}

export const initialAgentState: AgentState = {
  timeline: [],
  tools: {},
  plan: null,
  pendingApproval: null,
  busy: false,
  needsRefresh: false,
  badge: {
    routeMode: '',
    profile: '',
    cumPrompt: 0,
    cumCompletion: 0,
    est: false
  },
  selectorLists: { routeModes: [], availableProfiles: [] },
  connected: false,
  turnOverride: null
}

/** 工厂（每测试新实例防串染；应用用单例 useAgentStore）。
 *  展开是浅拷贝：badge/selectorLists 等嵌套对象仍共享引用——applyEvent
 *  全程不可变更新（slice/map/spread，从不原地改）故安全；若有人改成
 *  可变更新，这里会变成跨实例串染点（纪律：applyEvent 保持不可变） */
export function createAgentStore() {
  return create<AgentState>(() => ({ ...initialAgentState }))
}

export const useAgentStore = createAgentStore()

export function historyToTimeline(history: HistoryMessage[]): TimelineItem[] {
  return history.map((m) => ({
    kind: 'message',
    streaming: false,
    role: m.role,
    content: m.content
  }))
}
```

`desktop/src/renderer/src/stores/uiStore.ts`：

```typescript
import { create } from 'zustand'

export interface Attachment {
  path: string
  name: string
}

interface UiState {
  draft: string
  attachments: Attachment[]
  /** '' = 跟随全局（不传 override）；显式选项含 auto（chunk 头决策 #4） */
  routeMode: string
  profile: string
  followBottom: boolean
  sendError: string
  setDraft(d: string): void
  addAttachments(paths: string[]): void
  removeAttachment(path: string): void
  setRouteMode(m: string): void
  setProfile(p: string): void
  setFollowBottom(b: boolean): void
  setSendError(e: string): void
}

export const useUiStore = create<UiState>((set) => ({
  draft: '',
  attachments: [],
  routeMode: '',
  profile: '',
  followBottom: true,
  sendError: '',
  setDraft: (d) => set({ draft: d }),
  addAttachments: (paths) =>
    set((s) => ({
      attachments: [
        ...s.attachments,
        ...paths
          .filter((p) => !s.attachments.some((a) => a.path === p))
          .map((p) => ({ path: p, name: p.split(/[\\/]/).pop() ?? p }))
      ]
    })),
  removeAttachment: (path) =>
    set((s) => ({ attachments: s.attachments.filter((a) => a.path !== path) })),
  setRouteMode: (m) => set({ routeMode: m }),
  setProfile: (p) => set({ profile: p }),
  setFollowBottom: (b) => set({ followBottom: b }),
  setSendError: (e) => set({ sendError: e })
}))
```

- [ ] **Step 5: 跑绿 + Commit**

Run: `pnpm vitest run src/renderer/src/stores/agentStore.test.ts`
Expected: 4 PASS

```bash
git add desktop/src/shared/types.ts desktop/src/renderer/src/stores
git commit -m "feat(v0.19): renderer stores (agent timeline model, ui composer state) with tests" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 13: `events/applyEvent`——16 事件矩阵 + 4 防御分支 + 前向兼容（本 chunk 红态主体）

spec §5.4 全表 + §5.5 静默期策略。纯函数（无 DOM、无网络），签名
`applyEvent(store, envelope)`；refreshState 类事件置 `needsRefresh` 信号。

**Files:**
- Create: `desktop/src/renderer/src/events/applyEvent.ts`
- Test: `desktop/src/renderer/src/events/applyEvent.test.ts`

- [ ] **Step 1: 写失败测试（16 事件矩阵 + 4 防御分支）**

`desktop/src/renderer/src/events/applyEvent.test.ts`：

```typescript
import { describe, expect, it } from 'vitest'
import { createAgentStore } from '../stores/agentStore'
import type { AgentState } from '../stores/agentStore'
import { applyEvent } from './applyEvent'
import type { EventEnvelope } from '../../../shared/types'

type Store = ReturnType<typeof createAgentStore>

function env(type: string, data: Record<string, unknown> = {}): EventEnvelope {
  return { type, seq: 1, ts: '', data } // ts 是 ISO 字符串（events.py 同构）
}

/** 便捷断言：最后一个 timeline item */
function last(s: AgentState) {
  return s.timeline[s.timeline.length - 1]
}

describe('applyEvent 16 事件矩阵', () => {
  it('turn_started：busy=true + 开流式槽（thinking-hint 占位）', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    const s = st.getState()
    expect(s.busy).toBe(true)
    expect(last(s)).toEqual({
      kind: 'message', streaming: true, text: '', hasHint: true
    })
  })

  it('turn_started 幂等：已有流式槽不重复开', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('turn_started'))
    expect(st.getState().timeline).toHaveLength(1)
  })

  it('message_delta：追加文本并清 hint', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_delta', { text: '你' }))
    applyEvent(st, env('message_delta', { text: '好' }))
    const s = st.getState()
    expect(last(s)).toMatchObject({ kind: 'message', streaming: true,
      text: '你好', hasHint: false })
  })

  it('message_delta 防御：无流式槽时现开槽（M1 appendDelta 同款）', () => {
    const st = createAgentStore()
    applyEvent(st, env('message_delta', { text: 'x' }))
    expect(last(st.getState())).toMatchObject({ streaming: true, text: 'x' })
  })

  it('message_done：流式槽定稿为正式消息', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_delta', { text: '答案' }))
    applyEvent(st, env('message_done', { text: '答案定稿' }))
    const s = st.getState()
    expect(s.timeline).toEqual([
      { kind: 'message', streaming: false, role: 'assistant', content: '答案定稿' }
    ])
  })

  it('message_done 防御：无流式槽现开槽再定稿（plan 档一次性答案，M1 同款）', () => {
    const st = createAgentStore()
    applyEvent(st, env('message_done', { text: '一次性回答' }))
    expect(st.getState().timeline).toEqual([
      { kind: 'message', streaming: false, role: 'assistant', content: '一次性回答' }
    ])
  })

  it('message_done：text 显式空串时兜底取流式槽文本（|| 链防 ?? 回归）', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_delta', { text: '槽内已有' }))
    applyEvent(st, env('message_done', { text: '' }))
    expect(st.getState().timeline).toEqual([
      { kind: 'message', streaming: false, role: 'assistant', content: '槽内已有' }
    ])
  })

  it('turn_done：busy=false + needsRefresh=true', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_done', { text: 'a' }))
    applyEvent(st, env('turn_done'))
    const s = st.getState()
    expect(s.busy).toBe(false)
    expect(s.needsRefresh).toBe(true)
  })

  it('turn_error：错误定稿 + busy=false（有流式槽则覆盖）', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_delta', { text: '半截' }))
    applyEvent(st, env('turn_error', { reason: 'API 超时' }))
    const s = st.getState()
    expect(s.busy).toBe(false)
    expect(s.timeline).toEqual([
      { kind: 'message', streaming: false, role: 'assistant', content: '❌ API 超时' }
    ])
  })

  it('turn_interrupted：流式槽在 → 中断标记 + busy=false + needsRefresh', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_delta', { text: '写到一半' }))
    applyEvent(st, env('turn_interrupted'))
    const s = st.getState()
    expect(s.busy).toBe(false)
    expect(s.needsRefresh).toBe(true)
    expect(s.timeline).toEqual([
      { kind: 'message', streaming: false, role: 'assistant', content: '（用户中断）' }
    ])
  })

  it('turn_interrupted：message_done 先到（槽已清）→ 只改状态不加双气泡', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_done', { text: '已完成' }))
    applyEvent(st, env('turn_interrupted'))
    const s = st.getState()
    expect(s.timeline).toEqual([
      { kind: 'message', streaming: false, role: 'assistant', content: '已完成' }
    ])
    expect(s.busy).toBe(false)
    expect(s.needsRefresh).toBe(true)
  })

  it('tool_call_started：清 hint + tools[call_index] running + timeline 插卡', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('tool_call_started', {
      call_index: 0, name: 'list_dir', arguments: { path: '.' }
    }))
    const s = st.getState()
    expect(s.tools[0]).toMatchObject({ name: 'list_dir', status: 'running' })
    expect(last(s)).toEqual({ kind: 'tool', callIndex: 0 })
    expect(s.timeline[0]).toMatchObject({ streaming: true, hasHint: false })
  })

  it('tool_call_finished：定稿耗时/结果/失败态', () => {
    const st = createAgentStore()
    applyEvent(st, env('tool_call_started',
      { call_index: 3, name: 'read_file', arguments: {} }))
    applyEvent(st, env('tool_call_finished', {
      call_index: 3, name: 'read_file', ok: false,
      duration_ms: 1200, result: 'PermissionError: 沙箱外'
    }))
    const t = st.getState().tools[3]
    expect(t).toMatchObject({ status: 'done', ok: false, duration_ms: 1200 })
  })

  it('tool_call_finished：未见 started 的 index 忽略（重放缺口防御，M1 同款）', () => {
    const st = createAgentStore()
    applyEvent(st, env('tool_call_finished',
      { call_index: 9, name: 'x', ok: true, duration_ms: 1 }))
    expect(st.getState().tools[9]).toBeUndefined()
  })

  it('phase_started：忽略（M1 同款）', () => {
    const st = createAgentStore()
    applyEvent(st, env('phase_started', { phase: 'react' }))
    expect(st.getState().timeline).toEqual([])
  })

  it('plan_created：清 hint + 计划清单 pending + timeline 插 plan 槽', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('plan_created', {
      steps: [{ id: 's1', task: '调研' }, { id: 's2', task: '实现' }]
    }))
    const s = st.getState()
    expect(s.plan).toEqual([
      { id: 's1', task: '调研', status: 'pending' },
      { id: 's2', task: '实现', status: 'pending' }
    ])
    expect(last(s)).toEqual({ kind: 'plan' })
    expect(s.timeline[0]).toMatchObject({ streaming: true, hasHint: false })
  })

  it('step_started / step_finished：步骤状态机 ▶ / ☑', () => {
    const st = createAgentStore()
    applyEvent(st, env('plan_created',
      { steps: [{ id: 's1', task: 'a' }] }))
    applyEvent(st, env('step_started', { id: 's1', task: 'a' }))
    expect(st.getState().plan?.[0].status).toBe('running')
    applyEvent(st, env('step_finished', { id: 's1', task: 'a' }))
    expect(st.getState().plan?.[0].status).toBe('done')
  })

  it('budget_update：徽章 tokens 更新（含「估」标记）', () => {
    const st = createAgentStore()
    applyEvent(st, env('budget_update', {
      cum_prompt: 120, cum_completion: 45, est: true
    }))
    expect(st.getState().badge).toEqual({
      routeMode: '', profile: '',
      cumPrompt: 120, cumCompletion: 45, est: true
    })
  })

  it('approval_requested / approval_resolved：模态数据进出', () => {
    const st = createAgentStore()
    applyEvent(st, env('approval_requested', {
      req_id: 'r1', name: 'write_file', diff_preview: '--- a\n+++ b'
    }))
    expect(st.getState().pendingApproval).toMatchObject({ req_id: 'r1' })
    applyEvent(st, env('approval_resolved', { req_id: 'r1' }))
    expect(st.getState().pendingApproval).toBeNull()
  })

  it('resync：全清 + needsRefresh=true + 保留 connected 与选择器列表', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_delta', { text: 'x' }))
    st.setState({
      connected: true,
      selectorLists: { routeModes: ['auto'], availableProfiles: ['glm'] }
    })
    applyEvent(st, env('resync'))
    const s = st.getState()
    expect(s.timeline).toEqual([])
    expect(s.tools).toEqual({})
    expect(s.needsRefresh).toBe(true)
    expect(s.connected).toBe(true)
    expect(s.selectorLists.availableProfiles).toEqual(['glm'])
  })

  it('未知事件类型：静默忽略（服务端向前兼容）', () => {
    const st = createAgentStore()
    expect(() => applyEvent(st, env('future_event'))).not.toThrow()
    expect(st.getState().timeline).toEqual([])
  })
})
```

- [ ] **Step 2: 跑红**

Run: `pnpm vitest run src/renderer/src/events/applyEvent.test.ts`
Expected: FAIL——vite resolver 报 `Failed to resolve import "./applyEvent" from "applyEvent.test.ts"`

- [ ] **Step 3: 实现**

`desktop/src/renderer/src/events/applyEvent.ts`：

```typescript
import type {
  AgentState,
  DoneMsgItem,
  StreamingMsgItem,
  TimelineItem
} from '../stores/agentStore'
import { initialAgentState } from '../stores/agentStore'
import type {
  ApprovalPayload,
  EventEnvelope,
  PlanStep,
  ToolCallPayload
} from '../../../shared/types'

type Store = {
  setState: (partial: Partial<AgentState>) => void
  getState: () => AgentState
}

/** 最后一个流式消息槽的下标；-1 = 无 */
function lastStreamingIndex(timeline: TimelineItem[]): number {
  for (let i = timeline.length - 1; i >= 0; i--) {
    const it = timeline[i]
    if (it.kind === 'message' && it.streaming) return i
  }
  return -1
}

/** 清流式槽的 thinking-hint（§5.5：delta/工具卡/计划卡到达时清）。
 *  只在有槽时有意义——无槽返回原数组（M1 streamingEl?.hint 同款语义） */
function withHintCleared(timeline: TimelineItem[]): TimelineItem[] {
  const i = lastStreamingIndex(timeline)
  if (i === -1) return timeline
  const it = timeline[i]
  if (it.kind !== 'message' || !it.streaming) return timeline
  const next = timeline.slice()
  next[i] = { ...it, hasHint: false }
  return next
}

/** 把下标 i 的流式槽替换为定稿消息（本函数处理的定稿路径全是 assistant；
 *  user 气泡两条进入路径：send() 202 乐观插入（chunk 头决策 #3）与历史
 *  重放 historyToTimeline） */
function finalizeAt(
  timeline: TimelineItem[],
  i: number,
  content: string
): TimelineItem[] {
  const next = timeline.slice()
  const done: DoneMsgItem = {
    kind: 'message',
    streaming: false,
    role: 'assistant',
    content
  }
  next[i] = done
  return next
}

/**
 * 16 事件 → store 分发（纯函数，spec §5.4 表逐行对齐；refreshState 类
 * 事件置 needsRefresh 信号，由装配层消费——本函数绝不 fetch）
 */
export function applyEvent(store: Store, env: EventEnvelope): void {
  const s = store.getState()
  switch (env.type) {
    case 'turn_started': {
      // hasSlot 去重是与 M1 webapp 的有意偏差（M1 turn_started 无条件
      // beginAssistant 开新气泡，webapp/index.html:247）——此处去重防
      // 重放/双连接场景下的 M1 式双空气泡；后人勿「修」回无条件开槽
      const hasSlot = lastStreamingIndex(s.timeline) !== -1
      // busy: true 是与 M1 webapp 的有意偏差（M1 在 send() 202 后置、此事件
      // 不碰）——桌面端 SSE 丢帧时 202 置位可能没发生，事件侧兜底；后人勿「修」
      store.setState({
        busy: true,
        timeline: hasSlot
          ? s.timeline
          : [
              ...s.timeline,
              { kind: 'message', streaming: true, text: '', hasHint: true }
            ]
      })
      break
    }
    case 'message_delta': {
      const text = (env.data as { text?: string }).text ?? ''
      const i = lastStreamingIndex(s.timeline)
      if (i === -1) {
        // 防御：无槽现开（M1 appendDelta 同款；hint 直接 false——已有内容）
        const slot: StreamingMsgItem = {
          kind: 'message', streaming: true, text, hasHint: false
        }
        store.setState({ timeline: [...s.timeline, slot] })
        break
      }
      const it = s.timeline[i]
      if (it.kind !== 'message' || !it.streaming) break
      const next = s.timeline.slice()
      next[i] = { ...it, text: it.text + text, hasHint: false }
      store.setState({ timeline: next })
      break
    }
    case 'message_done': {
      // truthiness 兜底与 M1 finishMessage 逐字对齐：?? 接不住空串 text
      // （空串不是 nullish），而补发路径可能只带空 text——必须用 ||
      const content =
        (env.data as { text?: string }).text ||
        (s.timeline[lastStreamingIndex(s.timeline)] as
          | StreamingMsgItem
          | undefined)?.text ||
        ''
      const i = lastStreamingIndex(s.timeline)
      const done: DoneMsgItem = {
        kind: 'message',
        streaming: false,
        role: 'assistant',
        content
      }
      store.setState({
        timeline:
          i === -1 ? [...s.timeline, done] : finalizeAt(s.timeline, i, content)
      })
      break
    }
    case 'turn_done':
      store.setState({ busy: false, needsRefresh: true })
      break
    case 'turn_error': {
      const reason = (env.data as { reason?: string }).reason ?? '未知错误'
      const i = lastStreamingIndex(s.timeline)
      store.setState({
        busy: false,
        timeline:
          i === -1
            ? [
                ...s.timeline,
                {
                  kind: 'message',
                  streaming: false,
                  role: 'assistant',
                  content: `❌ ${reason}`
                }
              ]
            : finalizeAt(s.timeline, i, `❌ ${reason}`)
      })
      break
    }
    case 'turn_interrupted': {
      const i = lastStreamingIndex(s.timeline)
      store.setState({
        busy: false,
        needsRefresh: true,
        // 有 message_done 先到（槽已清）则不动 timeline——防双气泡（M1 同款）
        timeline:
          i === -1
            ? s.timeline
            : finalizeAt(s.timeline, i, '（用户中断）')
      })
      break
    }
    case 'tool_call_started': {
      const p = env.data as unknown as ToolCallPayload
      store.setState({
        timeline: withHintCleared([
          ...s.timeline,
          { kind: 'tool', callIndex: p.call_index }
        ]),
        tools: { ...s.tools, [p.call_index]: { ...p, status: 'running' } }
      })
      break
    }
    case 'tool_call_finished': {
      const p = env.data as unknown as ToolCallPayload
      const prev = s.tools[p.call_index]
      if (!prev) break // 未见 started——重放缺口防御（M1 toolCards 同款）
      store.setState({
        tools: {
          ...s.tools,
          [p.call_index]: { ...prev, ...p, status: 'done' }
        }
      })
      break
    }
    case 'phase_started':
      break // M1 同款忽略
    case 'plan_created': {
      const steps = (env.data as { steps?: Array<{ id: string; task: string }> })
        .steps ?? []
      const plan: PlanStep[] = steps.map((st) => ({
        ...st,
        status: 'pending'
      }))
      // hasPlan 去重是与 M1 的有意偏差（M1 每次 plan_created 都 append 新
      // 卡）——桌面端 plan 是单槽（PlanCard 读 s.plan），重复事件不加卡；
      // 后人勿「修」
      const hasPlan = s.timeline.some((it) => it.kind === 'plan')
      store.setState({
        plan,
        timeline: withHintCleared(
          hasPlan ? s.timeline : [...s.timeline, { kind: 'plan' }]
        )
      })
      break
    }
    case 'step_started':
    case 'step_finished': {
      const { id } = env.data as { id?: string }
      if (!s.plan || !id) break
      const status = env.type === 'step_started' ? 'running' : 'done'
      store.setState({
        plan: s.plan.map((st) => (st.id === id ? { ...st, status } : st))
      })
      break
    }
    case 'budget_update': {
      const d = env.data as {
        cum_prompt?: number
        cum_completion?: number
        est?: boolean
      }
      store.setState({
        badge: {
          ...s.badge,
          cumPrompt: d.cum_prompt ?? s.badge.cumPrompt,
          cumCompletion: d.cum_completion ?? s.badge.cumCompletion,
          est: d.est ?? s.badge.est
        }
      })
      break
    }
    case 'approval_requested':
      store.setState({ pendingApproval: env.data as unknown as ApprovalPayload })
      break
    case 'approval_resolved':
      store.setState({ pendingApproval: null })
      break
    case 'resync':
      // 全清重建（M1 historyLen=-1 + refreshState 同款）；连接态与选择器
      // 列表保留——重建瞬间不闪空
      store.setState({
        ...initialAgentState,
        needsRefresh: true,
        connected: s.connected,
        selectorLists: s.selectorLists
      })
      break
    default:
      break // 未知事件静默忽略（服务端向前演进）
  }
}
```

（执行期修订：tool_call_started / tool_call_finished 两处断言 `env.data as
ToolCallPayload` → `as unknown as ToolCallPayload`——EventEnvelope.data 是
Record<string, unknown>，ToolCallPayload 是 interface 无隐式 index signature，
双向兼容检查都不通故 TS2352；与同围栏 approval_requested 分支既有先例
`as unknown as ApprovalPayload` 对齐。已随实际 applyEvent.ts 同步。）

- [ ] **Step 4: 跑绿**

Run: `pnpm vitest run src/renderer/src/events/applyEvent.test.ts`
Expected: 21 PASS（16 事件 + 5 防御/兜底分支：turn_started 幂等 / delta 无槽现
开 / done 无槽定稿 / done 空串兜底槽文本 / finished 重放缺口；前向兼容含在 16 内）

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/events
git commit -m "feat(v0.19): applyEvent 16-event matrix into timeline store (pure fn, needsRefresh signal)" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 14: api 层——fetch 封装 + SSE 连接管理

spec §5.4 尾注（SSE 连接管理薄封装）+ §3.1（直连不经 IPC 桥）。EventSource
原生 Last-Event-ID 重连（浏览器机制，不手动重造）。

**Files:**
- Create: `desktop/src/renderer/src/api/client.ts`
- Create: `desktop/src/renderer/src/api/sse.ts`
- Test: `desktop/src/renderer/src/api/client.test.ts`、`api/sse.test.ts`

- [ ] **Step 1: 写失败测试**

`desktop/src/renderer/src/api/client.test.ts`：

```typescript
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  approve,
  cancelTurn,
  getState,
  postTurn,
  setSidecarPort
} from './client'

afterEach(() => vi.unstubAllGlobals())

describe('api/client', () => {
  it('postTurn 202 → ok:true，请求体含可选 override 字段', async () => {
    setSidecarPort(49152)
    const fetchMock = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) =>
      new Response(null, { status: 202 }))
    vi.stubGlobal('fetch', fetchMock)
    const r = await postTurn({
      message: '干活',
      attachments: ['D:\\a.py'],
      route_mode: 'plan',
      profile: 'glm'
    })
    expect(r).toEqual({ ok: true })
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:49152/api/turn',
      expect.objectContaining({
        method: 'POST',
        body: expect.stringContaining('"route_mode":"plan"')
      })
    )
  })

  it('postTurn 422 提取 detail（服务端 422 语义，spec §4 增量 #2）', async () => {
    setSidecarPort(49152)
    vi.stubGlobal('fetch', vi.fn(async () =>
      new Response(JSON.stringify({ detail: 'route_mode 只许 auto/react/plan' }),
        { status: 422 })))
    const r = await postTurn({ message: 'x', route_mode: 'bogus' })
    expect(r).toEqual({
      ok: false,
      code: 422,
      detail: 'route_mode 只许 auto/react/plan'
    })
  })

  it('postTurn 409 非 JSON detail 兜底 HTTP 码（busy 双保险）', async () => {
    setSidecarPort(49152)
    vi.stubGlobal('fetch', vi.fn(async () => new Response('busy', { status: 409 })))
    const r = await postTurn({ message: 'x' })
    expect(r).toEqual({ ok: false, code: 409, detail: 'HTTP 409' })
  })

  it('getState 非 200 抛错；200 返回投影', async () => {
    setSidecarPort(49152)
    const snap = { busy: false, history: [], route_mode: 'auto',
      profile: 'glm', cum_prompt: 0, cum_completion: 0,
      route_modes: ['auto', 'react', 'plan'],
      available_profiles: ['glm'], pending_approval: null }
    vi.stubGlobal('fetch', vi.fn(async () =>
      new Response(JSON.stringify(snap), { status: 200 })))
    expect(await getState()).toMatchObject({ route_mode: 'auto' })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 500 })))
    await expect(getState()).rejects.toThrow(/500/)
  })

  it('approve 序列化 decision；cancelTurn POST 空 body', async () => {
    setSidecarPort(49152)
    const fetchMock = vi.fn(async () => new Response(null, { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    await approve('r1', 'allow_all')
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:49152/api/approve/r1',
      expect.objectContaining({ body: expect.stringContaining('allow_all') })
    )
    await cancelTurn()
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:49152/api/cancel', { method: 'POST' }
    )
  })
})
```

`desktop/src/renderer/src/api/sse.test.ts`：

```typescript
import { afterEach, describe, expect, it, vi } from 'vitest'
import { connectEvents } from './sse'
import { setSidecarPort } from './client'
import type { EventEnvelope } from '../../../shared/types'

class FakeEventSource {
  static last: FakeEventSource | null = null
  url: string
  onopen: (() => void) | null = null
  onerror: (() => void) | null = null
  closed = false
  private listeners = new Map<string, ((e: MessageEvent) => void)[]>()
  constructor(url: string) {
    this.url = url
    FakeEventSource.last = this
  }
  addEventListener(type: string, cb: (e: MessageEvent) => void): void {
    const arr = this.listeners.get(type) ?? []
    arr.push(cb)
    this.listeners.set(type, arr)
  }
  emit(type: string, data: unknown): void {
    this.emitRaw(type, JSON.stringify(data))
  }
  /** 坏帧用例直发原始串（类内访问 listeners——外部越界访问 private
   *  运行时能跑但 typecheck 关口会炸 TS2341） */
  emitRaw(type: string, raw: string): void {
    for (const cb of this.listeners.get(type) ?? []) {
      cb({ data: raw } as MessageEvent)
    }
  }
  close(): void {
    this.closed = true
  }
}

afterEach(() => vi.unstubAllGlobals())

describe('api/sse', () => {
  it('连 /api/events；named 帧解析完整信封回传', () => {
    setSidecarPort(49152)
    vi.stubGlobal('EventSource', FakeEventSource)
    const got: EventEnvelope[] = []
    connectEvents((e) => got.push(e), () => {})
    const src = FakeEventSource.last!
    expect(src.url).toBe('http://127.0.0.1:49152/api/events')
    const envelope = { type: 'turn_done', seq: 1, ts: '', data: {} }
    src.emit('turn_done', envelope)
    expect(got).toEqual([envelope])
  })

  it('onopen/onerror → 连接状态回传；close 真关闭', () => {
    setSidecarPort(49152)
    vi.stubGlobal('EventSource', FakeEventSource)
    const statuses: boolean[] = []
    const conn = connectEvents(() => {}, (c) => statuses.push(c))
    const src = FakeEventSource.last!
    src.onopen?.()
    src.onerror?.()
    expect(statuses).toEqual([true, false])
    conn.close()
    expect(src.closed).toBe(true)
  })

  it('坏帧 JSON 不炸（忽略）', () => {
    setSidecarPort(49152)
    vi.stubGlobal('EventSource', FakeEventSource)
    const got: EventEnvelope[] = []
    connectEvents((e) => got.push(e), () => {})
    const src = FakeEventSource.last!
    src.emitRaw('message_delta', '{broken')
    expect(got).toEqual([])
  })
})
```

（执行期修订：postTurn fetch 包 try-catch，网络 reject 映射进 TurnResult
联合（code:0 哨兵 + detail「无法连接 sidecar」）——sidecar 死亡/重启窗口
期 fetch 会 reject，消费方 Composer 是 void 调用，上抛=unhandled rejection
静默失败，故契约钉死为「只有 postTurn 吞网络层错误，getState/approve/
cancelTurn 网络层错误（fetch reject）由调用方处理，本函数只映射 HTTP
状态」（client.ts 三函数 JSDoc 已补）；另末条用例补 cancelTurn 三行断言
——原用例名声称覆盖 cancelTurn 实未断言，系计划笔误继承。已随实际
client.ts / client.test.ts 同步。）

- [ ] **Step 2: 跑红**

Run: `pnpm vitest run src/renderer/src/api`
Expected: FAIL——vite resolver 报 `Failed to resolve import "./client" from "client.test.ts"`

- [ ] **Step 3: 实现**

`desktop/src/renderer/src/api/client.ts`：

```typescript
import type { StateSnapshot } from '../../../shared/types'

let baseUrl = ''

/** SidecarGate ready 后由 ChatApp 调用（端口单向下放，chunk 3 决策 #5） */
export function setSidecarPort(port: number): void {
  baseUrl = `http://127.0.0.1:${port}`
}

/** sse.ts 连接 URL 用（模块内单一事实源；不导出 setter，端口只从
 *  setSidecarPort 单写点进来） */
export function getBaseUrl(): string {
  return baseUrl
}

export interface TurnRequestPayload {
  message: string
  attachments?: string[]
  route_mode?: string
  profile?: string
}

export type TurnResult =
  | { ok: true }
  | { ok: false; code: number; detail: string }

async function readDetail(r: Response, fallback: string): Promise<string> {
  try {
    const j = (await r.json()) as { detail?: unknown }
    if (typeof j.detail === 'string') return j.detail
  } catch {
    /* 非 JSON 响应保持 fallback */
  }
  return fallback
}

export async function postTurn(body: TurnRequestPayload): Promise<TurnResult> {
  let r: Response
  try {
    r = await fetch(`${baseUrl}/api/turn`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    })
  } catch {
    // sidecar 死亡/重启窗口期 fetch reject——映射进联合而非上抛
    // （消费方 Composer 是 void 调用，上抛=unhandled rejection 静默失败）
    return { ok: false, code: 0, detail: '无法连接 sidecar（可能正在重启）' }
  }
  if (r.status === 202) return { ok: true }
  return {
    ok: false,
    code: r.status,
    // 422 用服务端 detail（下拉挡不住的 API 直发兜底）；409 M1 语义保留
    detail: await readDetail(r, `HTTP ${r.status}`)
  }
}

/** GET /api/state 投影（非 200 抛 Error）；网络层错误（fetch reject）
 *  由调用方处理，本函数只映射 HTTP 状态 */
export async function getState(): Promise<StateSnapshot> {
  const r = await fetch(`${baseUrl}/api/state`)
  if (!r.ok) throw new Error(`GET /api/state -> ${r.status}`)
  return (await r.json()) as StateSnapshot
}

export type ApprovalDecision = 'allow' | 'deny' | 'allow_all'

/** POST 审批决策（无返回体消费）；网络层错误（fetch reject）由调用方
 *  处理，本函数只映射 HTTP 状态 */
export async function approve(
  reqId: string,
  decision: ApprovalDecision
): Promise<void> {
  await fetch(`${baseUrl}/api/approve/${reqId}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ decision })
  })
}

/** POST /api/cancel 空 body（无返回体消费）；网络层错误（fetch reject）
 *  由调用方处理，本函数只映射 HTTP 状态 */
export async function cancelTurn(): Promise<void> {
  await fetch(`${baseUrl}/api/cancel`, { method: 'POST' })
}
```

`desktop/src/renderer/src/api/sse.ts`：

```typescript
import type { EventEnvelope } from '../../../shared/types'
import { getBaseUrl } from './client'

export interface EventsConnection {
  close(): void
}

/** M1 16 事件名（events.py 同表；服务端加新事件时此处同步） */
const EVENT_TYPES = [
  'turn_started',
  'message_delta',
  'message_done',
  'turn_done',
  'turn_error',
  'turn_interrupted',
  'tool_call_started',
  'tool_call_finished',
  'phase_started',
  'plan_created',
  'step_started',
  'step_finished',
  'budget_update',
  'approval_requested',
  'approval_resolved',
  'resync'
] as const

/** SSE 连接（浏览器原生 Last-Event-ID 自动重连 + 服务端重放/resync；
 *  keepalive ping 是 comment 帧，EventSource 自动忽略——M1 同款） */
export function connectEvents(
  onEnvelope: (e: EventEnvelope) => void,
  onStatus: (connected: boolean) => void
): EventsConnection {
  const source = new EventSource(`${getBaseUrl()}/api/events`)
  source.onopen = () => onStatus(true)
  source.onerror = () => onStatus(false)
  for (const type of EVENT_TYPES) {
    source.addEventListener(type, (e) => {
      try {
        // 每帧 data 是完整信封 {type,seq,ts,data}（events.py 统一格式）
        onEnvelope(JSON.parse((e as MessageEvent).data) as EventEnvelope)
      } catch {
        /* 坏帧忽略，不炸订阅循环 */
      }
    })
  }
  return {
    close: () => source.close()
  }
}
```

- [ ] **Step 4: 跑绿 + Chunk 3 收尾全验证**

Run: `pnpm vitest run`（全量：sidecar 12 + url-gate 12 + gate 4 + stores 4 + applyEvent 21 + client 5 + sse 3）
Expected: 61 PASS

Run: `pnpm build && pnpm typecheck`
Expected: 零错误

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/api
git commit -m "feat(v0.19): renderer api layer (fetch wrapper + SSE envelope parser) with tests" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Chunk 4: 对话流组件与装配（TitleBar / ConversationView / ApprovalModal / Composer / ChatApp）

与 spec 映射：§5.1 布局 / §5.2 Composer 三件套 / §5.4 组件呈现列 / §5.5 流式
渲染 / §5.6 滚动。Chunk 3 的 store/事件/api 层在此装配成完整 UI。

**落地决策（写计划时钉死）：**

- **样式**：`styles.css` 手写，M1 webapp CSS 变量原样延续（`--bg/--fg/--dim/
  --card/--accent/--warn/--bad/--ok`），组件 class 名与 M1 webapp 同名对齐
  （`.bubble/.thinking-hint/.plan-steps` 等）——视觉零重设计，WorkBuddy 精修
  归第二批
- **markdown 定稿**：`react-markdown` 只在 `streaming:false` 的消息用；流式期
  纯文本 + `white-space:pre-wrap`（§5.5：半截 markdown 渲染会闪烁错排）
- **滚动**：ConversationView 容器 onScroll 判距底 >120px → followBottom=false
  + 浮标；跟随态在 timeline/badge 变化的 useEffect 里 scrollTo。逻辑放
  useFollowBottom hook，可单测（mock 容器 ref）→ hook 直接组件内联测试，
  不单独抽文件（YAGNI）
- **busy 禁发不禁输**：textarea 恒可输入；发送键 `disabled={busy ||
  !draft.trim()}`；409/422 错误显示在 Composer 下方一行（uiStore.sendError）
- **override 徽章**：TitleBar 显示 `badge.routeMode/profile`；`turnOverride`
  非空时追加 `(本轮)` 标注——turn_done/needsRefresh 消费后清空（refreshState
  重置全局徽章即恢复）
- **发送键双态**：busy 时发送键变「停止」（调 cancelTurn）；非 busy 且 draft
  空则禁用——一个键位两个语义（WorkBuddy 同款），M1 webapp 的双按钮并排
  不搬；409/422 错误显示在 Composer 下方一行，不打断对话流
- **拖拽选文件后置第二批（spec §5.2 首批项的显式砍除留痕）**：拖拽路径通道
  `webUtils.getPathForFile` 必须经 preload 暴露——需扩 Chunk 2 已 Approved
  的冻结面（加第五件 pathForFile），触发已过审区段重开评审回环；＋按钮选
  文件首批已可用。挂账节已记 M2 批补拖拽；spec §5.2 首批范围以此记录为准
  修订

### Task 15: 对话流组件（TitleBar / ConversationView / ToolCard / PlanCard / ApprovalModal）

**Files:**
- Create: `desktop/src/renderer/src/components/TitleBar.tsx`
- Create: `desktop/src/renderer/src/components/ConversationView.tsx`
- Create: `desktop/src/renderer/src/components/ToolCard.tsx`
- Create: `desktop/src/renderer/src/components/PlanCard.tsx`
- Create: `desktop/src/renderer/src/components/ApprovalModal.tsx`
- Test: `desktop/src/renderer/src/components/components.test.tsx`（集中一个
  测试文件——组件小而同构，分五个文件徒增样板）

- [ ] **Step 1: 写失败测试**

`desktop/src/renderer/src/components/components.test.tsx`：

```tsx
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createAgentStore } from '../stores/agentStore'
import type { AgentState } from '../stores/agentStore'
import { TitleBar } from './TitleBar'
import { ConversationView } from './ConversationView'
import { ToolCard } from './ToolCard'
import { PlanCard } from './PlanCard'
import { ApprovalModal } from './ApprovalModal'

function storeWith(partial: Partial<AgentState>) {
  const st = createAgentStore()
  st.setState(partial)
  return st
}

// AgentState 类型只读可见——组件 props 收 store 实例，避免模块级单例耦合
describe('TitleBar', () => {
  it('徽章：范式 / 档案 / tokens（含「估」标记）/ 连接点', () => {
    const st = storeWith({
      badge: { routeMode: 'auto', profile: 'glm', cumPrompt: 120,
               cumCompletion: 45, est: true },
      connected: true
    })
    render(<TitleBar store={st} />)
    expect(screen.getByText(/范式 auto/)).toBeTruthy()
    expect(screen.getByText(/档案 glm/)).toBeTruthy()
    expect(screen.getByText(/120.*45.*（估）/)).toBeTruthy()
    expect(screen.getByTitle('已连接')).toBeTruthy()
  })

  it('本轮 override 显示 (本轮) 标注', () => {
    const st = storeWith({
      badge: { routeMode: 'auto', profile: 'glm', cumPrompt: 0,
               cumCompletion: 0, est: false },
      turnOverride: { routeMode: 'plan', profile: 'b' }
    })
    render(<TitleBar store={st} />)
    expect(screen.getByText(/范式 plan（本轮）/)).toBeTruthy()
    expect(screen.getByText(/档案 b（本轮）/)).toBeTruthy()
  })
})

describe('ToolCard', () => {
  it('running 显示执行中；done 显示耗时，失败自动展开', () => {
    const running = render(<ToolCard tool={{
      call_index: 0, name: 'list_dir', arguments: { path: '.' },
      status: 'running'
    }} />)
    expect(running.getByText(/list_dir.*执行中/)).toBeTruthy()
    running.unmount()
    const okCard = render(<ToolCard tool={{
      call_index: 1, name: 'list_dir', arguments: {},
      status: 'done', ok: true, duration_ms: 2100, result: 'ok'
    }} />)
    expect(okCard.getByText(/2\.1s/)).toBeTruthy()
    expect((okCard.container.querySelector('details') as HTMLDetailsElement).open).toBe(false)
    okCard.unmount()
    const fail = render(<ToolCard tool={{
      call_index: 2, name: 'read_file', arguments: {},
      status: 'done', ok: false, duration_ms: 5, result: 'PermissionError'
    }} />)
    expect((fail.container.querySelector('details') as HTMLDetailsElement).open).toBe(true)
  })
})

describe('PlanCard', () => {
  it('◻ pending / ▶ running / ☑ done', () => {
    render(<PlanCard plan={[
      { id: 's1', task: '调研', status: 'done' },
      { id: 's2', task: '实现', status: 'running' },
      { id: 's3', task: '验证', status: 'pending' }
    ]} />)
    expect(screen.getByText('☑ 调研')).toBeTruthy()
    expect(screen.getByText('▶ 实现')).toBeTruthy()
    expect(screen.getByText('◻ 验证')).toBeTruthy()
  })
})

describe('ApprovalModal', () => {
  it('diff 预览 + 三按钮各发对 decision', async () => {
    const approve = vi.fn()
    render(<ApprovalModal payload={{
      req_id: 'r1', name: 'write_file', diff_preview: '--- a\n+++ b'
    }} onApprove={approve} />)
    expect(screen.getByText(/请求执行：write_file/)).toBeTruthy()
    expect(screen.getByText(/\+\+\+ b/)).toBeTruthy()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: '允许' }))
    expect(approve).toHaveBeenCalledWith('r1', 'allow')
    await user.click(screen.getByRole('button', { name: '拒绝' }))
    expect(approve).toHaveBeenCalledWith('r1', 'deny')
    await user.click(screen.getByRole('button', { name: '本会话全允许' }))
    expect(approve).toHaveBeenCalledWith('r1', 'allow_all')
  })
})
```

`ConversationView` 的渲染用例追加在同一文件末尾（流式槽 hint / 定稿 markdown /
工具卡交错保序——timeline 模型的行为锚点）：

```tsx
describe('ConversationView', () => {
  it('timeline 交错保序：消息/流式槽(hint)/工具卡按序渲染', () => {
    const st = storeWith({
      timeline: [
        { kind: 'message', streaming: false, role: 'assistant', content: '第一问答案' },
        { kind: 'tool', callIndex: 0 },
        { kind: 'message', streaming: true, text: '', hasHint: true }
      ],
      tools: { 0: { call_index: 0, name: 'list_dir', arguments: {},
                    status: 'running' } }
    })
    const { container } = render(<ConversationView store={st} />)
    const order = Array.from(
      container.querySelectorAll<HTMLElement>(
        '[data-kind="message"],[data-kind="tool"]'
      )
    ).map((el) => el.dataset.kind)
    // timeline 三项全数进断言：流式槽也带 data-kind="message"（与定稿
    // 同标）——少断言一项会漏掉「流式槽丢 data-kind」这类回归
    expect(order).toEqual(['message', 'tool', 'message'])
    expect(screen.getByText(/思考中/)).toBeTruthy() // hint 占位
    expect(screen.getByText('第一问答案')).toBeTruthy()
  })

  it('user/assistant 定稿消息按 role 显示 who；定稿走 react-markdown', () => {
    const st = storeWith({
      timeline: [
        { kind: 'message', streaming: false, role: 'user', content: '帮我看看' },
        { kind: 'message', streaming: false, role: 'assistant',
          content: '看：\n\n```py\nprint(1)\n```' }
      ]
    })
    const { container } = render(<ConversationView store={st} />)
    expect(screen.getByText('你')).toBeTruthy()
    expect(container.querySelectorAll('.msg.assistant')).toHaveLength(1)
    expect(container.querySelector('pre code')).toBeTruthy()
  })

  it('滚动浮标：距底 >120px 显示，点击回底后消失（§5.6）', () => {
    const st = storeWith({
      timeline: [
        { kind: 'message', streaming: false, role: 'user', content: '早前' }
      ]
    })
    const { container } = render(<ConversationView store={st} />)
    const feed = container.querySelector('.feed') as HTMLElement
    // jsdom 无布局引擎——scrollHeight/clientHeight/scrollTop 手工定值
    Object.defineProperty(feed, 'scrollHeight', {
      value: 1000,
      configurable: true
    })
    Object.defineProperty(feed, 'clientHeight', {
      value: 400,
      configurable: true
    })
    let scrollTop = 0
    Object.defineProperty(feed, 'scrollTop', {
      get: () => scrollTop,
      set: (v: number) => {
        scrollTop = v
      },
      configurable: true
    })
    expect(screen.queryByText('↓ 最新')).toBeNull() // 跟随态无浮标
    fireEvent.scroll(feed) // dist = 1000 - 0 - 400 = 600 > 120 → 浮标现
    expect(screen.getByText('↓ 最新')).toBeTruthy()
    fireEvent.click(screen.getByText('↓ 最新')) // 回底：scrollTop → 1000
    expect(feed.scrollTop).toBe(1000)
    fireEvent.scroll(feed) // dist = 1000 - 1000 - 400 ≤ 120 → 浮标消失
    expect(screen.queryByText('↓ 最新')).toBeNull()
  })
})
```

- [ ] **Step 2: 跑红**

Run: `pnpm vitest run src/renderer/src/components/components.test.tsx`
Expected: FAIL——vite resolver 报 `Failed to resolve import "./TitleBar" from "src/renderer/src/components/components.test.tsx"`

- [ ] **Step 3: 实现（五个组件文件）**

`desktop/src/renderer/src/components/TitleBar.tsx`：

```tsx
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { AgentState } from '../stores/agentStore'

/** 顶栏徽章区（spec §5.1）。系统边框，不自绘窗口控制——TitleBar 只是
 *  徽章 + 连接状态点（spec §3.3 安全基线的必然结果） */
export function TitleBar({ store }: { store: StoreApi<AgentState> }) {
  const { badge, connected, turnOverride } = useStore(store)
  const route = turnOverride?.routeMode ?? badge.routeMode
  const profile = turnOverride?.profile ?? badge.profile
  const mark = (isOverride: boolean) => (isOverride ? '（本轮）' : '')
  return (
    <header className="titlebar">
      <b className="brand">AgentKeel</b>
      <span className="badge">
        范式 {route}
        {mark(turnOverride?.routeMode != null)}
      </span>
      <span className="badge">
        档案 {profile}
        {mark(turnOverride?.profile != null)}
      </span>
      <span className="badge">
        tokens {badge.cumPrompt}↑/{badge.cumCompletion}↓
        {badge.est ? '（估）' : ''}
      </span>
      <span
        className={`dot ${connected ? 'ok' : 'bad'}`}
        title={connected ? '已连接' : '连接断开（自动重连中）'}
      />
    </header>
  )
}
```

`desktop/src/renderer/src/components/ToolCard.tsx`：

```tsx
import type { ToolCallPayload } from '../../../shared/types'

type ToolState = ToolCallPayload & { status: 'running' | 'done' }

/** 工具卡（spec §5.4：执行中… / 耗时+失败态；失败自动展开——M1 同款） */
export function ToolCard({ tool }: { tool: ToolState }) {
  const running = tool.status === 'running'
  const summary = running
    ? `🔧 ${tool.name}（执行中…）`
    : `🔧 ${tool.name}（${((tool.duration_ms ?? 0) / 1000).toFixed(1)}s${tool.ok ? '' : ' · 失败'}）`
  return (
    <details className={`tool ${tool.ok === false ? 'fail' : ''}`}
             data-kind="tool"
             open={!running && tool.ok === false}>
      <summary>{summary}</summary>
      <div className="body">
        <div className="args">
          {JSON.stringify(tool.arguments, null, 2)}
        </div>
        {!running && <div className="res">{tool.result ?? ''}</div>}
      </div>
    </details>
  )
}
```

`desktop/src/renderer/src/components/PlanCard.tsx`：

```tsx
import type { PlanStep } from '../../../shared/types'

const MARK = { pending: '◻', running: '▶', done: '☑' } as const

/** 计划卡（spec §5.4：◻▶☑ 状态机） */
export function PlanCard({ plan }: { plan: PlanStep[] }) {
  return (
    <div className="plan-steps">
      <span>计划：</span>
      {plan.map((st) => (
        <div key={st.id} className={st.status === 'done' ? 'done' : ''}>
          {MARK[st.status]} {st.task}
        </div>
      ))}
    </div>
  )
}
```

`desktop/src/renderer/src/components/ApprovalModal.tsx`：

```tsx
import type { ApprovalPayload } from '../../../shared/types'
import type { ApprovalDecision } from '../api/client'

const ACTIONS: Array<[ApprovalDecision, string, string]> = [
  ['allow', '允许', 'primary'],
  ['deny', '拒绝', 'danger'],
  ['allow_all', '本会话全允许', 'ok']
]

/** 审批模态（spec §5.4：diff 预览 + 三按钮；决策经 api 层上送） */
export function ApprovalModal({
  payload,
  onApprove
}: {
  payload: ApprovalPayload
  onApprove: (reqId: string, d: ApprovalDecision) => void
}) {
  return (
    <div className="modal">
      <div className="card">
        <h3>🔒 请求执行：{payload.name}</h3>
        <pre>{payload.diff_preview}</pre>
        <div className="row">
          {ACTIONS.map(([d, label, cls]) => (
            <button key={d} className={cls}
                    onClick={() => onApprove(payload.req_id, d)}>
              {label}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
```

`desktop/src/renderer/src/components/ConversationView.tsx`：

```tsx
import { useEffect, useRef, useState } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import ReactMarkdown from 'react-markdown'
import type { AgentState } from '../stores/agentStore'
import type { DoneMsgItem } from '../stores/agentStore'
import { ToolCard } from './ToolCard'
import { PlanCard } from './PlanCard'

const FOLLOW_THRESHOLD_PX = 120

/** 定稿消息：user 气泡纯文本（历史重放），assistant 走 react-markdown */
function DoneMessage({ item }: { item: DoneMsgItem }) {
  if (item.role === 'user') {
    return (
      <div className="msg user" data-kind="message">
        <div className="who">你</div>
        <div className="bubble">{item.content}</div>
      </div>
    )
  }
  return (
    <div className="msg assistant" data-kind="message">
      <div className="who">Agent</div>
      <div className="bubble md">
        <ReactMarkdown>{item.content}</ReactMarkdown>
      </div>
    </div>
  )
}

/** 对话流：timeline 保序渲染 + §5.6 滚动跟随（距底 >120px 暂停 + 浮标） */
export function ConversationView({ store }: { store: StoreApi<AgentState> }) {
  const timeline = useStore(store, (s) => s.timeline)
  const tools = useStore(store, (s) => s.tools)
  const plan = useStore(store, (s) => s.plan)
  const [follow, setFollow] = useState(true)
  const [showJump, setShowJump] = useState(false)
  const feedRef = useRef<HTMLDivElement>(null)

  const onScroll = () => {
    const el = feedRef.current
    if (!el) return
    const dist = el.scrollHeight - el.scrollTop - el.clientHeight
    setFollow(dist <= FOLLOW_THRESHOLD_PX)
    setShowJump(dist > FOLLOW_THRESHOLD_PX)
  }

  useEffect(() => {
    if (follow && feedRef.current) {
      feedRef.current.scrollTop = feedRef.current.scrollHeight
    }
  }, [timeline, tools, plan, follow])

  return (
    <div className="conv-wrap">
      <div className="feed" ref={feedRef} onScroll={onScroll}>
        {timeline.map((item, i) => {
          if (item.kind === 'tool') {
            const t = tools[item.callIndex]
            return t ? <ToolCard key={`t${i}`} tool={t} /> : null
          }
          if (item.kind === 'plan') {
            return plan ? <PlanCard key={`p${i}`} plan={plan} /> : null
          }
          if (item.streaming) {
            return (
              <div className="msg assistant" data-kind="message" key={`s${i}`}>
                <div className="who">Agent</div>
                <div className="bubble">
                  {item.hasHint && item.text === '' ? (
                    <span className="thinking-hint">（思考中…）</span>
                  ) : (
                    <span className="pre">{item.text}</span>
                  )}
                </div>
              </div>
            )
          }
          return <DoneMessage key={`m${i}`} item={item} />
        })}
      </div>
      {showJump && (
        <button className="jump" onClick={() => {
          setFollow(true)
          const el = feedRef.current
          if (el) el.scrollTop = el.scrollHeight
        }}>
          ↓ 最新
        </button>
      )}
    </div>
  )
}
```

用户气泡与 assistant 定稿都在上面的 `DoneMessage` 里按 `role` 渲染。
`DoneMsgItem.role` 字段已在 Task 12（接口 + historyToTimeline）与 Task 13
（finalizeAt / turn_error 无槽路径 + 四处 toEqual 断言）一并落齐——本任务
直接使用，不需要回头改 Chunk 3。

- [ ] **Step 4: 跑绿**

Run: `pnpm vitest run src/renderer/src/components/components.test.tsx`
Expected: 8 PASS（TitleBar 2 + ToolCard 1 + PlanCard 1 + ApprovalModal 1 + ConversationView 3——保序 2 例 + 滚动浮标 1 例）

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/components desktop/src/renderer/src/stores desktop/src/renderer/src/events
git commit -m "feat(v0.19): conversation components (TitleBar/ToolCard/PlanCard/ApprovalModal/ConversationView) with role-aware timeline" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 16: Composer 三件套（＋添加文件 / 模式模型下拉 / 发送停止）

spec §5.2 + §4.2（per-turn override）。uiStore（draft/attachments/选择器/
sendError）+ agentStore（busy/selectorLists/turnOverride/timeline）在此交汇。

**Files:**
- Create: `desktop/src/renderer/src/components/Composer.tsx`
- Test: `desktop/src/renderer/src/components/Composer.test.tsx`

- [ ] **Step 1: 写失败测试**

`desktop/src/renderer/src/components/Composer.test.tsx`：

```tsx
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { DesktopApi, SidecarStatus } from '../../../shared/types'
import { createAgentStore } from '../stores/agentStore'
import { useUiStore } from '../stores/uiStore'
import { postTurn, cancelTurn } from '../api/client'
import { Composer } from './Composer'

// mock 而非 stub fetch：send 的 payload 组装逻辑（附件/override 条件键）
// 是本任务核心——在 api 边界断言比在 fetch 边界更贴近被测物
vi.mock('../api/client', () => ({
  postTurn: vi.fn(),
  cancelTurn: vi.fn()
}))
const postTurnMock = vi.mocked(postTurn)
const cancelTurnMock = vi.mocked(cancelTurn)

beforeEach(() => {
  postTurnMock.mockReset()
  postTurnMock.mockResolvedValue({ ok: true })
  cancelTurnMock.mockReset()
  useUiStore.setState({
    draft: '',
    attachments: [],
    routeMode: '',
    profile: '',
    followBottom: true,
    sendError: ''
  })
  window.api = {
    pickFiles: vi.fn(async () => []),
    getStatus: vi.fn(async () => null),
    // 契约要求返回退订函数（评审修复 I2）——桩给 no-op 即可
    onSidecar: (_cb: (s: SidecarStatus) => void): (() => void) => () => {},
    retrySidecar: vi.fn(async () => {})
  } as DesktopApi
})

afterEach(() => {
  cleanup()
  delete (window as { api?: unknown }).api
  vi.unstubAllGlobals()
})

describe('Composer', () => {
  it('空 draft 发送禁用；输入后启用；三件套元素齐', async () => {
    render(<Composer store={createAgentStore()} />)
    const send = screen.getByRole('button', { name: '发送' }) as HTMLButtonElement
    expect(send.disabled).toBe(true)
    expect(screen.getByRole('button', { name: /添加文件/ })).toBeTruthy()
    expect(screen.getByRole('combobox', { name: '模式' })).toBeTruthy()
    expect(screen.getByRole('combobox', { name: '模型' })).toBeTruthy()
    await userEvent.setup().type(screen.getByRole('textbox'), 'hi')
    expect(send.disabled).toBe(false)
  })

  it('＋按钮 → pickFiles → chip 显示 basename；× 删除', async () => {
    vi.mocked(window.api.pickFiles).mockResolvedValue([
      'D:\\a\\b.py',
      '/tmp/note.md'
    ])
    render(<Composer store={createAgentStore()} />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: /添加文件/ }))
    expect(await screen.findByText('b.py')).toBeTruthy()
    expect(screen.getByText('note.md')).toBeTruthy()
    await user.click(screen.getAllByRole('button', { name: '×' })[0])
    expect(screen.queryByText('b.py')).toBeNull()
    expect(screen.getByText('note.md')).toBeTruthy()
  })

  it('Enter 发送：payload 带附件与 override；气泡提前入 timeline；draft 清空', async () => {
    const store = createAgentStore()
    store.setState({
      selectorLists: {
        routeModes: ['auto', 'react', 'plan'],
        availableProfiles: ['glm', 'b']
      }
    })
    const user = userEvent.setup()
    render(<Composer store={store} />)
    await user.type(screen.getByRole('textbox'), '干活')
    await user.selectOptions(screen.getByRole('combobox', { name: '模式' }), 'plan')
    await user.selectOptions(screen.getByRole('combobox', { name: '模型' }), 'glm')
    useUiStore.getState().addAttachments(['D:\\a.py'])
    await user.type(screen.getByRole('textbox'), '{Enter}')
    await vi.waitFor(() => {
      expect(postTurnMock).toHaveBeenCalledWith({
        message: '干活',
        attachments: ['D:\\a.py'],
        route_mode: 'plan',
        profile: 'glm'
      })
    })
    // 用户气泡提前：202 即入 timeline，不等 turn_started（chunk 3 决策 #3）
    expect(store.getState().timeline).toEqual([
      { kind: 'message', streaming: false, role: 'user', content: '干活' }
    ])
    expect(store.getState().busy).toBe(true)
    expect(store.getState().turnOverride).toEqual({
      routeMode: 'plan',
      profile: 'glm'
    })
    expect(useUiStore.getState().draft).toBe('')
    expect(useUiStore.getState().attachments).toEqual([])
    // 选择器保留（下一轮继续用同档），气泡入列后 sendError 不出现
    expect(useUiStore.getState().routeMode).toBe('plan')
    expect(useUiStore.getState().sendError).toBe('')
  })

  it("选择器保持 ''（跟随全局）→ payload 只含 message，turnOverride null", async () => {
    const store = createAgentStore()
    const user = userEvent.setup()
    render(<Composer store={store} />)
    await user.type(screen.getByRole('textbox'), 'hi')
    await user.type(screen.getByRole('textbox'), '{Enter}')
    await vi.waitFor(() => {
      // toHaveBeenCalledWith 全量精确匹配——多一个键都不行（chunk 3 决策 #4）
      expect(postTurnMock).toHaveBeenCalledWith({ message: 'hi' })
    })
    expect(store.getState().turnOverride).toBeNull()
  })

  it('postTurn 非 ok → sendError 显示 detail；不插气泡、busy/turnOverride 不置', async () => {
    const store = createAgentStore()
    store.setState({
      selectorLists: {
        routeModes: ['auto', 'react', 'plan'],
        availableProfiles: ['glm']
      }
    })
    postTurnMock.mockResolvedValueOnce({
      ok: false,
      code: 409,
      detail: '已有任务在执行'
    })
    const user = userEvent.setup()
    render(<Composer store={store} />)
    await user.type(screen.getByRole('textbox'), 'hi')
    await user.selectOptions(screen.getByRole('combobox', { name: '模式' }), 'plan')
    await user.type(screen.getByRole('textbox'), '{Enter}')
    expect(await screen.findByText('已有任务在执行')).toBeTruthy()
    expect(store.getState().timeline).toEqual([])
    expect(store.getState().busy).toBe(false)
    // 被拒时 override 不闪出（置位在 202 之后——否则徽章残留（本轮）标注）
    expect(store.getState().turnOverride).toBeNull()
  })

  it('busy 态发送键变「停止」→ 点击调 cancelTurn', async () => {
    const store = createAgentStore()
    store.setState({ busy: true })
    const user = userEvent.setup()
    render(<Composer store={store} />)
    expect(screen.queryByRole('button', { name: '发送' })).toBeNull()
    await user.click(screen.getByRole('button', { name: '停止' }))
    expect(cancelTurnMock).toHaveBeenCalledTimes(1)
  })
})
```

（执行期修订：RTL import 行加 `cleanup`、afterEach 首行加 `cleanup()`——
RTL auto-cleanup 需 `globals: true` 才自注册 afterEach，本仓
vitest.config.ts 未开 globals 也无 setupFiles，六用例的 render 容器在
document.body 累积不清场，T2-T6 全数撞 "Found multiple elements"。
suite 本地 cleanup 而非全局 setupFiles：最小爆炸半径——既有
components.test.tsx 已按文本唯一性设计不受影响，挂账⑮的全局方案
决策留给收尾任务。已随实际 Composer.test.tsx 同步。）

- [ ] **Step 2: 跑红**

Run: `cd desktop && pnpm vitest run src/renderer/src/components/Composer.test.tsx`
Expected: FAIL——vite resolver 报 `Failed to resolve import "./Composer" from "src/renderer/src/components/Composer.test.tsx"`

- [ ] **Step 3: 实现**

`desktop/src/renderer/src/components/Composer.tsx`：

```tsx
import type { KeyboardEvent } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { AgentState } from '../stores/agentStore'
import { useUiStore } from '../stores/uiStore'
import { postTurn, cancelTurn } from '../api/client'
import type { TurnRequestPayload } from '../api/client'

/** Composer 三件套（spec §5.2）：＋添加文件（路径注入，spec §2 决策）、
 *  模式/模型 per-turn 下拉（'' = 跟随全局不传字段）、发送/停止双态键。
 *  busy 禁发不禁输（chunk 4 决策）：textarea 恒可输入，仅键受控。 */
export function Composer({ store }: { store: StoreApi<AgentState> }) {
  const busy = useStore(store, (s) => s.busy)
  const selectorLists = useStore(store, (s) => s.selectorLists)
  const { draft, attachments, routeMode, profile, sendError } = useUiStore()

  const send = async (): Promise<void> => {
    const text = draft.trim()
    if (!text || busy) return
    useUiStore.getState().setSendError('')
    const payload: TurnRequestPayload = { message: text }
    const paths = attachments.map((a) => a.path)
    if (paths.length) payload.attachments = paths
    const ov: { routeMode?: string; profile?: string } = {}
    if (routeMode !== '') ov.routeMode = routeMode
    if (profile !== '') ov.profile = profile
    if (ov.routeMode) payload.route_mode = ov.routeMode
    if (ov.profile) payload.profile = ov.profile
    const r = await postTurn(payload)
    if (r.ok && (ov.routeMode || ov.profile)) {
      // 本轮 override（spec §4.2：仅前端本地显示与随请求传参，不改事件协议）
      // ——置位须在 202 之后：请求被拒（409/422）时徽章不该闪出（本轮）标注
      store.setState({ turnOverride: ov })
    }
    if (r.ok) {
      // 用户气泡提前：202 即入 timeline，不等 turn_started（chunk 3 决策
      // #3；applyEvent 的 turn_started 只开槽 hint、不插用户气泡，与此
      // 约定配套——历史重放场景由 refreshState 重建补回）
      const s = store.getState()
      store.setState({
        timeline: [
          ...s.timeline,
          { kind: 'message', streaming: false, role: 'user', content: text }
        ],
        busy: true
      })
      useUiStore.setState({ draft: '', attachments: [] })
    } else {
      // 409 双保险 / 422 挡不住的 API 直发兜底——错误一行显示，对话流不动
      useUiStore.getState().setSendError(r.detail)
    }
  }

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>): void => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void send()
    }
  }

  return (
    <div className="composer">
      <div className="att-row">
        {attachments.map((a) => (
          <span className="chip" key={a.path} title={`${a.path}（以文本读入）`}>
            {a.name}
            <button
              className="chip-x"
              onClick={() => useUiStore.getState().removeAttachment(a.path)}
            >
              ×
            </button>
          </span>
        ))}
        <button
          className="add"
          onClick={() => void window.api.pickFiles().then((paths) => {
            if (paths.length) useUiStore.getState().addAttachments(paths)
          })}
        >
          ＋ 添加文件
        </button>
      </div>
      <div className="input-row">
        <textarea
          value={draft}
          onChange={(e) => useUiStore.getState().setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="输入任务，Enter 发送，Shift+Enter 换行"
        />
        <select
          aria-label="模式"
          value={routeMode}
          disabled={busy}
          onChange={(e) => useUiStore.getState().setRouteMode(e.target.value)}
        >
          <option value="">跟随全局</option>
          {selectorLists.routeModes.map((m) => (
            <option key={m} value={m}>{m}</option>
          ))}
        </select>
        <select
          aria-label="模型"
          value={profile}
          disabled={busy}
          onChange={(e) => useUiStore.getState().setProfile(e.target.value)}
        >
          <option value="">跟随全局</option>
          {selectorLists.availableProfiles.map((p) => (
            <option key={p} value={p}>{p}</option>
          ))}
        </select>
        {busy ? (
          <button className="danger" onClick={() => void cancelTurn()}>
            停止
          </button>
        ) : (
          <button
            className="primary"
            disabled={!draft.trim()}
            onClick={() => void send()}
          >
            发送
          </button>
        )}
      </div>
      {sendError && <div className="send-error">{sendError}</div>}
    </div>
  )
}
```

- [ ] **Step 4: 跑绿**

Run: `pnpm vitest run src/renderer/src/components/Composer.test.tsx`
Expected: 6 PASS

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/components/Composer.tsx desktop/src/renderer/src/components/Composer.test.tsx
git commit -m "feat(v0.19): Composer trio (path-injected attachments, per-turn selectors, send/stop dual-state) with tests" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 17: ChatApp 装配 + styles.css + Chunk 4 收尾

装配层：SidecarGate render prop 的 `port` 在此落进 api 层；SSE 接线在此；
needsRefresh 信号在此消费（chunk 3 决策 #2 的另一半）。

**Files:**
- Create: `desktop/src/renderer/src/components/ChatApp.tsx`
- Create: `desktop/src/renderer/src/styles.css`
- Modify: `desktop/src/renderer/src/App.tsx`（render prop 接 ChatApp）
- Modify: `desktop/src/renderer/src/main.tsx`（import styles.css）
- Test: `desktop/src/renderer/src/components/ChatApp.test.tsx`

- [ ] **Step 1: 写失败测试**

`desktop/src/renderer/src/components/ChatApp.test.tsx`（FakeEventSource 与
sse.test.ts 内联桩同构——测试桩各自内联，DRY 让位可读性；要合并时抽
`tests/helpers/` 即可）：

```tsx
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen } from '@testing-library/react'
import type { EventEnvelope } from '../../../shared/types'
import { createAgentStore } from '../stores/agentStore'
import { ChatApp } from './ChatApp'

class FakeEventSource {
  static last: FakeEventSource | null = null
  closed = false
  private listeners = new Map<string, ((e: MessageEvent) => void)[]>()
  constructor(_url: string) {
    FakeEventSource.last = this
  }
  addEventListener(type: string, cb: (e: MessageEvent) => void): void {
    const arr = this.listeners.get(type) ?? []
    arr.push(cb)
    this.listeners.set(type, arr)
  }
  emit(type: string, env: EventEnvelope): void {
    for (const cb of this.listeners.get(type) ?? []) {
      cb({ data: JSON.stringify(env) } as MessageEvent)
    }
  }
  close(): void {
    this.closed = true
  }
}

const SNAP1 = {
  busy: false,
  history: [
    { role: 'user', content: '早前问题' },
    { role: 'assistant', content: '早前回答' }
  ],
  route_mode: 'auto',
  profile: 'glm',
  cum_prompt: 5,
  cum_completion: 7,
  route_modes: ['auto', 'react', 'plan'],
  available_profiles: ['glm'],
  pending_approval: null
}
const SNAP2 = { ...SNAP1, route_mode: 'react' }

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('ChatApp 装配', () => {
  it('mount：setSidecarPort 生效 + 初次 refreshState（徽章 + 历史重放）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const fetchMock = vi.fn(
      async (_url: RequestInfo | URL) =>
        new Response(JSON.stringify(SNAP1), { status: 200 })
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<ChatApp store={createAgentStore()} port={49152} />)
    expect(FakeEventSource.last!.closed).toBe(false)
    // baseUrl 生效的证据链：fetch URL 指向注入端口（getState 走 getBaseUrl）
    expect(String(fetchMock.mock.calls[0][0])).toContain(':49152')
    expect(await screen.findByText('范式 auto')).toBeTruthy()
    expect(await screen.findByText('早前问题')).toBeTruthy()
    expect(screen.getByText('档案 glm')).toBeTruthy()
    expect(screen.getByText('早前回答')).toBeTruthy()
  })

  it('SSE 接线：message_delta → applyEvent → 流式气泡渲染', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify(SNAP1), { status: 200 }))
    )
    render(<ChatApp store={createAgentStore()} port={49152} />)
    // emit 包 act：帧驱动 setState 同步落盘后再断言（testing-library 的
    // auto-act 只包 render/userEvent，不包裸事件回调）
    act(() => {
      FakeEventSource.last!.emit('message_delta', {
        type: 'message_delta',
        seq: 1,
        ts: '',
        data: { text: '流式回答' }
      })
    })
    expect(await screen.findByText(/流式回答/)).toBeTruthy()
  })

  it('turn_done → needsRefresh 消费 → 二次 /api/state → 徽章更新', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(SNAP1), { status: 200 }))
      .mockResolvedValue(new Response(JSON.stringify(SNAP2), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    render(<ChatApp store={createAgentStore()} port={49152} />)
    expect(await screen.findByText('范式 auto')).toBeTruthy()
    act(() => {
      FakeEventSource.last!.emit('turn_done', {
        type: 'turn_done',
        seq: 2,
        ts: '',
        data: {}
      })
    })
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    expect(await screen.findByText('范式 react')).toBeTruthy()
  })

  it('turn_error → turnOverride 归零（不走 refreshState 链，徽章标注同步终局）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const fetchMock = vi.fn(
      async () => new Response(JSON.stringify(SNAP1), { status: 200 })
    )
    vi.stubGlobal('fetch', fetchMock)
    const store = createAgentStore()
    render(<ChatApp store={store} port={49152} />)
    // 先等初次 refreshState 落地再置 override——否则 refreshState 会把它
    // 先洗成 null，断言失去判别力（测不出特判的有无）
    await screen.findByText('范式 auto')
    store.setState({ turnOverride: { routeMode: 'plan' } })
    act(() => {
      FakeEventSource.last!.emit('turn_error', {
        type: 'turn_error',
        seq: 3,
        ts: '',
        data: { reason: 'boom' }
      })
    })
    expect(store.getState().turnOverride).toBeNull()
  })

  it('unmount：EventSource close（不泄漏连接）', () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify(SNAP1), { status: 200 }))
    )
    const { unmount } = render(<ChatApp store={createAgentStore()} port={49152} />)
    unmount()
    expect(FakeEventSource.last!.closed).toBe(true)
  })
})
```

（执行期修订：cleanup 缺陷同 Task 16 预裁决（挂账⑮），五用例四
render 累积撞「范式 auto」徽章；suite 本地 cleanup，全局方案留收尾。）

- [ ] **Step 2: 跑红**

Run: `cd desktop && pnpm vitest run src/renderer/src/components/ChatApp.test.tsx`
Expected: FAIL——vite resolver 报 `Failed to resolve import "./ChatApp" from "src/renderer/src/components/ChatApp.test.tsx"`

- [ ] **Step 3: 实现**

`desktop/src/renderer/src/components/ChatApp.tsx`：

```tsx
import { useEffect } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { AgentState } from '../stores/agentStore'
import { historyToTimeline } from '../stores/agentStore'
import { applyEvent } from '../events/applyEvent'
import { approve, getState, setSidecarPort } from '../api/client'
import type { ApprovalDecision } from '../api/client'
import { connectEvents } from '../api/sse'
import { TitleBar } from './TitleBar'
import { ConversationView } from './ConversationView'
import { ApprovalModal } from './ApprovalModal'
import { Composer } from './Composer'

/** 装配层（spec §5.1 布局 + §3.1 直连）：port 从 SidecarGate render prop
 *  落进 api 层；SSE 帧 → applyEvent → store → 各组件纯消费。
 *  refreshState 是唯一重建点：初次 mount + needsRefresh 信号（turn_done/
 *  turn_interrupted/resync 置位）——M1 webapp refreshState 同构，历史全清
 *  重放（工具卡/计划不入 history，turn 收尾随重建消失，M1 同款简化）。
 *  已知窄窗口（M1 同水位，接受）：turn_done 置 busy=false 到 refreshState
 *  在飞完成的间隙可发新问——在飞重建可能盖掉新气泡；真关闭需
 *  「needsRefresh 未消费期禁发」，M1 YAGNI 后置，第二批随重建去抖一起做。 */
export function ChatApp({
  store,
  port
}: {
  store: StoreApi<AgentState>
  port: number
}) {
  const pendingApproval = useStore(store, (s) => s.pendingApproval)
  const needsRefresh = useStore(store, (s) => s.needsRefresh)

  const refreshState = async (): Promise<void> => {
    const snap = await getState()
    store.setState((s) => ({
      busy: snap.busy,
      badge: {
        routeMode: snap.route_mode,
        profile: snap.profile,
        cumPrompt: snap.cum_prompt,
        cumCompletion: snap.cum_completion,
        est: false
      },
      selectorLists: {
        routeModes: snap.route_modes,
        availableProfiles: snap.available_profiles
      },
      pendingApproval: snap.pending_approval,
      timeline: historyToTimeline(snap.history),
      tools: {},
      plan: null,
      needsRefresh: false, // 消费即清——防 effect 循环
      turnOverride: null // 新一轮开始，本轮标注归零（TitleBar 回落全局徽章）
    }))
  }

  // SSE 接线：mount 一次；端口流动（重试换端口）时重建连接
  useEffect(() => {
    setSidecarPort(port)
    const conn = connectEvents(
      (e) => {
        // turn_error 不走 refreshState 链（applyEvent 不置 needsRefresh，M1
        // 同水位）——但「本轮」标注随本轮终局归零是统一不变量：成功轮/
        // 中断轮经 refreshState 归零，失败轮在此特判（评审 I-1：否则
        // turnOverride 残留，徽章（本轮）标注跨轮说谎）
        if (e.type === 'turn_error') store.setState({ turnOverride: null })
        applyEvent(store, e)
      },
      (connected) => store.setState({ connected })
    )
    void refreshState() // 初次：历史重放 + 徽章 + 选择器列表
    return () => conn.close()
  }, [port, store])

  // needsRefresh 消费：applyEvent 置位 → 此处异步拉全量投影
  useEffect(() => {
    if (needsRefresh) void refreshState()
  }, [needsRefresh])

  return (
    <div className="app">
      <TitleBar store={store} />
      <ConversationView store={store} />
      {pendingApproval && (
        <ApprovalModal
          payload={pendingApproval}
          onApprove={(reqId, d: ApprovalDecision) => void approve(reqId, d)}
        />
      )}
      <Composer store={store} />
    </div>
  )
}
```

注：`onApprove` 只 POST，模态消失由 `approval_resolved` 事件的 applyEvent
清 `pendingApproval`（M1 webapp `decide()` 同款口径——不本地抢清，防服务端
拒绝时 UI 与状态脱节）。

注（执行期修订，Task 16 质量评审 I-1）：原 ChatApp 围栏的 SSE 回调直接
`applyEvent(store, e)`，turn_error 后 turnOverride 残留——turn_error 不置
needsRefresh（applyEvent 仅 turn_done/turn_interrupted/resync 置位，M1
同水位：webapp/index.html:251 失败轮同样不 refresh），refreshState 的
`turnOverride: null` 清除点够不到失败轮；而 override 是 Desktop 新增显示
面，「（本轮）」标注会跨轮说谎（用户失败后重置选择器为跟随全局再发，
徽章仍显示旧 override；且 Composer 的 `ov.routeMode || ov.profile` 条件
意味着重置后重发不会覆写，残留到下一成功 turn 边界）。修正：SSE 回调对
turn_error 特判 `turnOverride: null`（装配层持有清除职责、语义同位、零
触碰 Task 13 冻结产物——不给 turn_error 补 needsRefresh 是刻意保留 M1
水位，失败轮全量重建有吞气泡风险）。配套 ChatApp.test.tsx 增第五用例
钉住（先等初次 refreshState 落地再置 override，防 refreshState 抢先洗
null 使断言失去判别力）。不变量：turnOverride 随 turn 终局归零——成功/
中断轮经 refreshState，失败轮经本特判。

`desktop/src/renderer/src/App.tsx`（整文件替换）：

```tsx
import { SidecarGate } from './components/SidecarGate'
import { ChatApp } from './components/ChatApp'
import { useAgentStore } from './stores/agentStore'

export default function App() {
  return (
    <SidecarGate>
      {(port) => <ChatApp store={useAgentStore} port={port} />}
    </SidecarGate>
  )
}
```

`desktop/src/renderer/src/main.tsx`（Modify——加一行样式引入）：

```tsx
import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './styles.css'

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
)
```

`desktop/src/renderer/src/styles.css`（M1 webapp CSS 变量原样延续，class 名
对齐 M1 + 桌面新 class；无 UI 框架）：

```css
:root { --bg:#101418; --fg:#d7dde3; --dim:#7a828a; --card:#1a2129;
        --accent:#4da3ff; --warn:#e2b93b; --bad:#e26d5a; --ok:#57b26a; }
* { box-sizing: border-box; }
html, body, #root { height: 100%; }
body { margin:0; background:var(--bg); color:var(--fg);
       font:14px/1.6 "Segoe UI",system-ui,sans-serif; }

/* ── 布局骨架（spec §5.1：上徽章/中对话/下输入）── */
.app { display:flex; flex-direction:column; height:100vh; }
.titlebar { padding:10px 16px; border-bottom:1px solid #232b33;
            display:flex; gap:12px; align-items:center; }
.titlebar .brand { color:var(--accent); }
.badge { background:var(--card); border:1px solid #2b3540;
         border-radius:10px; padding:2px 10px; font-size:12px;
         color:var(--dim); }
.dot { width:10px; height:10px; border-radius:50%;
       margin-left:auto; display:inline-block; }
.dot.ok { background:var(--ok); }
.dot.bad { background:var(--bad); }

/* ── 对话流 ── */
.conv-wrap { flex:1; position:relative; display:flex;
             flex-direction:column; min-height:0; }
.feed { flex:1; overflow-y:auto; padding:16px 20%; }
@media (max-width:900px){ .feed { padding:16px; } }
.msg { margin:10px 0; }
.msg .who { color:var(--dim); font-size:12px; margin-bottom:2px; }
.msg.user .bubble { background:#1d2833; }
.bubble { background:var(--card); border-radius:10px; padding:10px 14px;
          white-space:pre-wrap; }
.bubble.md { white-space:normal; }
.bubble.md code { background:#0c1116; padding:1px 5px; border-radius:4px; }
.bubble.md pre { background:#0c1116; padding:10px; border-radius:8px;
                 overflow-x:auto; }
.bubble .pre { white-space:pre-wrap; }
.thinking-hint { color:var(--dim); font-style:italic;
                 animation:thinkpulse 1.4s ease-in-out infinite; }
@keyframes thinkpulse { 0%,100%{opacity:.35} 50%{opacity:1} }
.jump { position:absolute; right:24px; bottom:16px; }

/* ── 工具卡 / 计划卡（M1 同名对齐）── */
details.tool { border:1px solid #2b3540; border-radius:8px;
               margin:8px 0; background:#141a20; }
details.tool summary { padding:6px 12px; cursor:pointer; color:var(--dim);
                       font-size:13px; }
details.tool .body { padding:8px 12px; font-size:13px; }
details.tool .args { color:var(--warn); }
details.tool .res { white-space:pre-wrap; max-height:220px; overflow-y:auto; }
details.tool.fail { border-color:var(--bad); }
.plan-steps { margin:8px 0; color:var(--dim); font-size:13px; }
.plan-steps .done { color:var(--ok); }

/* ── 审批模态 ── */
.modal { position:fixed; inset:0; background:rgba(0,0,0,.6);
         display:flex; align-items:center; justify-content:center; }
.modal .card { background:var(--card); border:1px solid #2b3540;
               border-radius:12px; padding:18px; width:min(680px,92vw);
               max-height:80vh; overflow-y:auto; }
.modal pre { background:#0c1116; padding:10px; border-radius:8px;
             white-space:pre-wrap; max-height:300px; overflow-y:auto; }
.modal .row { display:flex; gap:10px; margin-top:14px; }
.modal .row button { flex:1; }

/* ── Composer ── */
.composer { border-top:1px solid #232b33; padding:10px 20%;
            display:flex; flex-direction:column; gap:8px; }
@media (max-width:900px){ .composer { padding:10px 16px; } }
.att-row { display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
.chip { background:var(--card); border:1px solid #2b3540;
        border-radius:10px; padding:2px 10px; font-size:12px;
        color:var(--dim); display:inline-flex; gap:6px; align-items:center; }
.chip-x { background:none; border:0; color:var(--dim); cursor:pointer;
          padding:0 2px; font-size:13px; }
.add { background:none; border:1px dashed #2b3540; color:var(--dim);
       border-radius:10px; padding:2px 10px; font-size:12px; cursor:pointer; }
.add:hover { color:var(--fg); border-color:var(--dim); }
.input-row { display:flex; gap:8px; }
.composer textarea { flex:1; background:var(--card); color:var(--fg);
                     border:1px solid #2b3540; border-radius:10px;
                     padding:10px 14px; resize:none; font:inherit; }
.composer select { background:var(--card); color:var(--fg);
                   border:1px solid #2b3540; border-radius:10px;
                   padding:10px 8px; font:inherit; cursor:pointer; }
.composer select:disabled { opacity:.5; }
.send-error { color:var(--bad); font-size:12px; }

/* ── 按钮基形 ── */
button.primary, button.danger, button.ok,
.modal .row button { background:var(--accent); color:#08131f; border:0;
                     border-radius:10px; padding:10px 18px; cursor:pointer;
                     font-weight:600; }
button.danger, .modal .row button.danger { background:var(--bad);
                                           color:#fff; }
button.ok, .modal .row button.ok { background:var(--ok); color:#08131f; }
button:disabled { opacity:.5; cursor:default; }

/* ── SidecarGate（Task 11）── */
.gate { display:flex; flex-direction:column; gap:12px; height:100vh;
        align-items:center; justify-content:center; color:var(--dim); }
.gate-error p { color:var(--bad); margin:0 0 8px; }
```

- [ ] **Step 4: 跑绿 + Chunk 4 收尾全验证**

Run: `pnpm vitest run`
Expected: 80 PASS（sidecar 12 + url-gate 12 + gate 4 + stores 4 + applyEvent 21 + client 5 + sse 3 + components 8 + Composer 6 + ChatApp 5）

Run: `pnpm build && pnpm typecheck`
Expected: 零错误

- [ ] **Step 5: Commit**

```bash
git add desktop/src/renderer/src/components/ChatApp.tsx desktop/src/renderer/src/components/ChatApp.test.tsx desktop/src/renderer/src/styles.css desktop/src/renderer/src/App.tsx desktop/src/renderer/src/main.tsx
git commit -m "feat(v0.19): ChatApp assembly (SSE wiring, needsRefresh consumption) + styles + full dialog loop" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Chunk 5: E2E 冒烟 + 全链路收尾

与 spec 映射：§6 四层测试的最后一层（Playwright Electron E2E）+ 交付验证
（Python 回归零破坏 / vitest 全量 / CLI 与 webapp 零改动证明 / live 验收挂账）。

**落地决策（写计划时钉死）：**

- **假 LLM 在进程外（HTTP 层）**：E2E 起的是真 `main.py --web` sidecar，
  M1 复现台 `.tmp/serve_fake.py` 的进程内假 client 机制（替换
  `state.client`）不适用——写独立 `fake_llm_server.py`（`http.server`
  手写 OpenAI 流式 SSE 帧），sidecar 经 `LLM_BASE_URL` 指向它。链路
  全真（Electron→spawn→uvicorn→provider→SSE→React），唯 LLM 假
- **env 四道防线**（复现台纪律成文化）：① `LLM_PROFILES` 设**空串**而非
  不设——`load_dotenv` 默认 override=False，不设则 .env 里的多档案配置
  会灌回来指向真实云端端点（test_v18_web_offline 同款教训）；②
  `LLM_API_KEY=sk-fake-dummy` 假 key；③ `AGENT_MEMORY_DB` 指 tmp 目录
  （v0.13.2 教训：不污染真实 data/agentkeel.db；memory.py:44 每次
  现场读 env，spawn 注入有效）；④ 装配源隔离（spec §6「mcp/extensions
  no-op」的兑现——sidecar 是真 main.py，进程内 monkeypatch 不适用，
  `mcp.py:32` CONFIG_PATH 模块常量硬编码无开关）：`AGENTKEEL_MCP_CONFIG`
  指 workdir 空配置 `{"mcpServers": {}}`、`AGENTKEEL_EXTENSIONS_DIR` 指
  tmp 空目录（Chunk 1 Task 6 增量开的注入口）。不隔离则真起 uvx/npx
  MCP server，冷启动可击穿 60s 就绪门（build_state 在 uvicorn.run 之前
  同步装配）——冒烟必 flaky
- **Playwright 独立 runner、不进 vitest**：spec 文件名 `*.e2e.spec.ts`
  与 vitest include（`tests/**/*.test.ts`、`src/**/*.test.{ts,tsx}`）
  天然隔离；`pnpm e2e` 独立命令（script 串死 `electron-vite build &&`
  ——E2E 跑 `out/` 产物，忘 build 即测旧代码）
- **workers 1**：Electron 实例互斥，并行无意义且抢固定资源（sidecar
  端口/假 LLM 端口）
- **live 验收挂账**：真实 key、真实窗口目检、PNA 生产形态实测——不进
  自动化（subagent 无桌面视线、不碰用户额度），收尾任务落成清单由
  用户执行

### Task 18: Playwright Electron E2E 冒烟（1 条）

**Files:**
- Create: `desktop/tests/e2e/fake_llm_server.py`
- Create: `desktop/tests/e2e/smoke.e2e.spec.ts`
- Create: `desktop/playwright.config.ts`
- Modify: `desktop/package.json`（scripts.e2e + devDep）

- [ ] **Step 1: 写假 LLM server**

`desktop/tests/e2e/fake_llm_server.py`：

```python
"""E2E 假 LLM server：进程外 OpenAI 兼容流式端点。

sidecar 是真 main.py——serve_fake.py 的进程内假 client 机制不适用，
假在 HTTP 层：sidecar 经 LLM_BASE_URL 指到本进程。帧形态对齐真 GLM 流
（content delta 单字下发 + 空 choices 的 usage 帧 + [DONE] 终止）。

用法：python fake_llm_server.py <port>（缺省 8123）
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

REPLY = "E2E 假回答：链路全通。"


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for ch in REPLY:
            frame = {
                "id": "chatcmpl-e2e", "object": "chat.completion.chunk",
                "model": "fake",
                "choices": [{"index": 0,
                             "delta": {"content": ch},
                             "finish_reason": None}],
            }
            self.wfile.write(
                f"data: {json.dumps(frame, ensure_ascii=False)}\n\n".encode()
            )
        usage = {
            "id": "chatcmpl-e2e", "object": "chat.completion.chunk",
            "model": "fake", "choices": [],
            "usage": {"prompt_tokens": 10, "completion_tokens": 12,
                      "prompt_tokens_details": None},
        }
        self.wfile.write(f"data: {json.dumps(usage)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *a):  # 静默——E2E 输出只留 playwright 的
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8123
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
```

- [ ] **Step 2: 写 Playwright 配置与冒烟用例**

`desktop/playwright.config.ts`：

```typescript
import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: 'tests/e2e',
  timeout: 120_000, // sidecar 冷启动 + uvicorn 装配，60s 探测上限外留余量
  workers: 1,
  retries: 0,
  reporter: 'line'
})
```

`desktop/tests/e2e/smoke.e2e.spec.ts`：

```typescript
import { expect, test, _electron, type ElectronApplication, type Page } from '@playwright/test'
import { spawn, type ChildProcess } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createServer } from 'node:net'

let fakeLlm: ChildProcess | null = null
let app: ElectronApplication | null = null
let page: Page | null = null
let workdir = ''

test.beforeAll(async () => {
  // 空闲端口：listen(0) 拿到即释放——进程间有极小抢占窗口，单机 E2E 可接受
  const fakePort = await new Promise<number>((resolve) => {
    const srv = createServer()
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address() as { port: number }
      srv.close(() => resolve(port))
    })
  })
  fakeLlm = spawn('python', ['tests/e2e/fake_llm_server.py', String(fakePort)], {
    stdio: 'ignore',
    env: { ...process.env, PYTHONUTF8: '1' }
  })
  // spawn 的 error 事件（python 不在 PATH）无人接则 beforeAll 以难读堆栈炸
  fakeLlm.on('error', (e) => {
    throw new Error(`fake LLM spawn 失败：${String(e)}（python 在 PATH？）`)
  })
  workdir = mkdtempSync(join(tmpdir(), 'agentkeel-e2e-'))
  // 装配源隔离件（chunk 5 头决策 ④）：空 MCP 配置 + 空 extensions 目录
  writeFileSync(join(workdir, 'mcp.json'), '{"mcpServers": {}}')
  mkdirSync(join(workdir, 'empty_ext'))
  // 探活：假 LLM 就绪才 launch（error 事件在 PATH 缺失时不一定即时，
  // 探活给出确定失败点；POST 任意 body 即可，假件不校验）
  const fakeProbe = async (): Promise<boolean> => {
    try {
      const r = await fetch(`http://127.0.0.1:${fakePort}/v1/chat/completions`, {
        method: 'POST'
      })
      return r.ok
    } catch {
      return false
    }
  }
  let fakeReady = false
  for (let t = 0; t < 50 && !fakeReady; t++) {
    fakeReady = await fakeProbe()
    if (!fakeReady) await new Promise((r) => setTimeout(r, 200))
  }
  if (!fakeReady) throw new Error('假 LLM 探活超时 10s——python 在 PATH？端口被抢？')
  // env 四道防线（chunk 5 头决策）经 electron.launch → 主进程 process.env
  // → SidecarManager spawn env 继承，全链传导到 sidecar
  app = await _electron.launch({
    // 目录启动（package.json "main" 解析）——不能用文件路径启动：那形态下
    // app.getAppPath() 是主脚本路径，Task 10 的 repoRoot = join(appPath,'..')
    // 会算错、sidecar cwd 错、python 找不到 main.py；目录启动 appPath=desktop/
    args: ['.'],
    env: {
      ...process.env,
      LLM_PROFILES: '',
      LLM_BASE_URL: `http://127.0.0.1:${fakePort}/v1`,
      LLM_MODEL: 'fake',
      LLM_API_KEY: 'sk-fake-dummy',
      AGENT_MEMORY_DB: join(workdir, 'e2e_mem.db'),
      AGENTKEEL_WORKSPACE: workdir,
      AGENTKEEL_MCP_CONFIG: join(workdir, 'mcp.json'),
      AGENTKEEL_EXTENSIONS_DIR: join(workdir, 'empty_ext')
    } as Record<string, string> // LaunchOptions.env 是 {[key:string]:string}（严格）——process.env 运行时值恒为 string，类型层收窄断言
  })
  page = await app.firstWindow()
  await page.waitForLoadState('domcontentloaded')
})

test.afterAll(async () => {
  await app?.close() // before-quit → taskkill /T /F 收树（Task 10 链路）
  fakeLlm?.kill()
  // 防 Defender 短暂持句柄（sidecar 收树后句柄释放与删除间有窗口，EPERM/EBUSY
  // 是现实干扰源，force 只吞 ENOENT）：250ms 退避重试 3 次；仍失败放弃清理
  // （OS tmp 迟早回收）——清理噪声不翻红，retries:0 下 afterAll 抛错会把
  // 全绿测试归账成失败
  for (let t = 0; t < 3; t++) {
    try {
      rmSync(workdir, { recursive: true, force: true })
      return
    } catch {
      await new Promise((r) => setTimeout(r, 250))
    }
  }
  console.warn(`[e2e] workdir 清理失败（EPERM/EBUSY 持续），放弃：${workdir}`)
})

test('冒烟：窗口 → sidecar 就绪 → 对话一轮 → 假回答流式上屏 → busy 回落', async () => {
  if (!page) throw new Error('page 未初始化')
  // gate 放行的标志：TitleBar 徽章出现（refreshState 完成才有文案）；
  // sidecar 60s 探测上限与 spec §3.2 对齐
  await expect(page.getByText(/范式/)).toBeVisible({ timeout: 60_000 })
  await page.getByRole('textbox').fill('你好')
  await page.getByRole('textbox').press('Enter')
  // 假 LLM 单字流式 → message_done → react-markdown 定稿上屏
  await expect(page.getByText(/链路全通/)).toBeVisible({ timeout: 30_000 })
  // turn 收尾：busy=false → 停止键回发送键
  await expect(
    page.getByRole('button', { name: '发送' })
  ).toBeVisible({ timeout: 30_000 })
})
```

（执行期修订：围栏原 `} as NodeJS.ProcessEnv` 在 playwright-core
1.65.1 下 TS2322——`_electron.launch` 的 `LaunchOptions.env` 是严格
`{ [key: string]: string }`（types.d.ts:24396），而 `NodeJS.ProcessEnv`
值域含 `undefined`，同型断言不消除不兼容；改为 `as Record<string,
string>`（运行时等价：`{...process.env}` 展开后值恒 string，且该类型
可赋给 ProcessEnv 故断言合法），并带行尾注释——spec 评审裁决：注释有
后人价值予吸收，围栏行已更新至与落盘代码字节一致。）

（执行期修订二（质量评审 I-1，commit 882ad0f）：afterAll 的 rmSync
原为单发调用，force 只吞 ENOENT 不吞 Windows EPERM/EBUSY——sidecar
收树后句柄释放与删除间的小窗口（Defender 实扫 tmpdir 新建 db 是现实
干扰源）可致绿跑翻红且 retries:0 无兜底。改为 try/catch + 250ms 退避
重试 3 次，耗尽则 console.warn 后放弃（清理噪声不归账测试）。围栏
afterAll 块已同步。）

- [ ] **Step 3: 装依赖 + 接线命令**

Run: `cd desktop && pnpm add -D @playwright/test`

`desktop/package.json` scripts 增补：

```json
"e2e": "electron-vite build && playwright test"
```

（build 串死在 e2e 里——out/ 产物是 E2E 的被测物，忘 build 即测旧代码。）

- [ ] **Step 4: 跑 E2E**

Run: `pnpm e2e`
Expected: `1 passed`（无需 `playwright install`——`electron` 不是合法的
浏览器目标；Electron 二进制来自 devDeps 的 electron 包，playwright-core
经 `require('electron')` 自行解析）

失败排查表（按序核对）：

| 症状 | 根因方向 |
|---|---|
| 超时在「范式」不可见 | sidecar 没起：python 不在 PATH / `out/` 未 build（e2e script 已串 build，直跑 `playwright test` 会踩）/ probeRuntime 失败（gate 错误屏文案可见性）/ 启动形态失配（必须 `.` 目录启动——文件路径启动时 getAppPath 是脚本路径，repoRoot 算错）/ MCP 装配阻塞（若见 [mcp] 警告查 AGENTKEEL_MCP_CONFIG 传导） |
| beforeAll 探活超时 / spawn 失败信息 | 假 LLM 没起来：python 不在 PATH（error 事件已转译）/ fakePort 被抢 |
| 「范式」可见但回答不上屏 | 假 LLM 没通：fakePort 抢占 / SSE 帧格式（`data: ` 前缀与 `\n\n` 终止）/ provider 对 usage 帧的解析 |
| 回答上屏但发送键不回来 | turn_done 事件链：events.py 下发 → sse.ts named 帧 → applyEvent busy=false → needsRefresh |

- [ ] **Step 5: Commit**

```bash
git add desktop/tests/e2e desktop/playwright.config.ts desktop/package.json desktop/pnpm-lock.yaml
git commit -m "feat(v0.19): Playwright Electron E2E smoke (out-of-process fake LLM, env four-line defense)" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

（`pnpm-lock.yaml` 必须入 add 清单：装 `@playwright/test` 会改锁文件，
漏 add 即脏工作树——执行期修正；该锁文件自 scaffold 起入库 8997621。）

### Task 19: 全链路收尾（三套回归 + 零改动证明 + 挂账落档）

**Files:**
- Modify: `docs/superpowers/plans/2026-11-20-desktop-dialog-loop.md`（末尾挂账节）

- [ ] **Step 1: Python 全套回归（桌面批增量不破坏既有 25 套）**

Run（仓库根）: `PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: 全绿无失败；总用例数 = v0.18 基线 361 + 24 = **385**（执行期修正
——计划预估 +21 系写作口径：Task 4 实为 6（评审回环 +2 CORS/PNA 边界）、
Task 5 实为 6（评审回环 +1 route_mode auto 用例），Task 1/2/3/6 = 2/2/5/3
与预估一致；增量全部在 tests/test_v18_desktop_api.py，基线 361 系
59e0204 worktree collect-only 实测）

- [ ] **Step 2: vitest 全量**

Run: `cd desktop && pnpm vitest run`
Expected: 80 PASS（sidecar 12 + url-gate 12 + gate 4 + stores 4 + applyEvent 21 + client 5 + sse 3 + components 8 + Composer 6 + ChatApp 5；执行期修正——计划写作时预估 61，T15/16/17 三任务落地后实为 80）

- [ ] **Step 3: E2E 冒烟**

Run: `cd desktop && pnpm e2e`
Expected: 1 passed

- [ ] **Step 4: CLI 与 webapp 零改动证明**

Run（仓库根）: `BASE=$(git log --reverse --grep='(v0\.19)' --format=%H | head -1)^ && git diff --stat "$BASE" -- webapp/`
Expected: 空输出（webapp 零改动。本批在 main 上直接提交——三点 diff
`main...HEAD` 恒空转，故用两点 diff 对批次起点 = 本批首个 v0.19 提交的父提交）

Run: `git diff --stat "$BASE"`
Expected: 变更面 = Python 六文件（webserver.py×4 处 / provider.py / main.py /
router.py / tests/test_v18_web_offline.py 修改 + 新建
tests/test_v18_desktop_api.py）+ docs + desktop/ 全新目录；人工审阅列表确认
无 `commands.py` REPL 交互路径改动（run_turn 的 route_mode_override 是
keyword-only 带默认值，CLI 调用点签名不变）。

（执行期修正——窗口实际含 55 文件：desktop/ 全新 43 + Python 六 + 本计划
文档 + **批窗口顺带的 v0.18 收尾 5 文件**。原因：BASE=939211d 的父
59e0204，而 v0.18 收尾提交 adf9dd9/84e6800 落在计划文档提交之后——
commands.py 仅 VERSION 一行（REPL 零改动人工审阅确认）、mcp.py
CLIENT_INFO、两个测试版本 pin、gui-m1 计划 live 记录。核心断言不变：
REPL 交互路径与 webapp/ 零改动。）

- [ ] **Step 5: 挂账节写入计划文档**

在本文档末尾追加 `## 挂账（不阻塞本批交付）` 一节，内容含：

1. **live 验收清单（用户执行，需真实 key）**：真实 key 全流程对话
   （真 GLM 流式 + thinking-hint 静默期观感）；`pnpm build && pnpm start`
   生产形态 PNA/CSP 实测（file:// 生产 meta 下 SSE 直连 127.0.0.1 端口
   是否放行——Chunk 1 CORS+PNA 配置的真实 Electron 验证）；附件路径
   注入端到端（真实文件 + format_message_with_attachments 生效可见）；
   真实 write 工具审批模态流；关窗收树目检（python 无残留）
2. **VERSION bump**：v0.19 bump 随下一批（M2/第二批）收尾任务执行——#163
   的 M1 终裁已裁定 0.18 并落地（adf9dd9），bump 时机不得再指回已关账
   裁决点（执行期修正——原表述「随 M1 挂账一并终裁」指向已发生的裁决
   点，待办不可执行）
3. **评审 advisory 挂账（第二批）**：probeRuntime 无超时（python wrapper
   挂起 → gate 永停「正在启动」，包 3-5s 超时即可）；sidecar 运行期崩溃
   主进程不感知（exit 监听只在 start 窗口内活跃，随第二批会话管理一并
   考虑）；单实例锁（chunk 2 头决策已记录取舍）
4. **M2 批挂账**：多会话 / 右侧面板 / Minimap / WorkBuddy 视觉精修 /
   拖拽选文件（`webUtils.getPathForFile` 经 preload 暴露，chunk 4 头
   决策砍除留痕）/ 打包形态（electron-builder）——spec §7 后续批次清单
5. **评审挂账全集落档**：本批 19 任务两段评审累计挂账 ①-㊹（44 条；
   维护于 .tmp/v019_ledger.md，含 [open]/[done]/[钉死]/[观察] 状态与
   live 验收留意项⑦/㉟）——逐条落进交付文档：销账项一行简记，开放项
   保留位置与修法指针（执行期修正——写作时点为 ①-㊳，T18 评审增补
   ㊴-㊹ 后为全集 44 条）

- [ ] **Step 6: Commit**

```bash
git add docs/superpowers/plans/2026-11-20-desktop-dialog-loop.md
git commit -m "docs(v0.19): desktop batch closeout ledger (live acceptance, advisories, M2 backlog)" -m "Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## 挂账（不阻塞本批交付）

本节为 v0.19 PC Client 批（19 任务）交付时点的挂账全集，由 Task 19 收尾落档。
四态标记沿用评审台账：[open] 待处理 / [done] 已销账 / [钉死] 文档化决策不再动 /
[观察] live 验收或后续批次留意。编号 ①-㊹ 连续无断号（共 44 条）。

### 一、live 验收清单（用户执行，需真实 key）

自动化三套回归只覆盖离线与假 LLM 冒烟；以下需真实 GLM key 与人眼：

1. **真实 key 全流程对话**：真 GLM 流式上屏 + thinking-hint 静默期观感（v0.18
   同款占位在桌面端是否仍自然）
2. **`pnpm build && pnpm start` 生产形态 PNA/CSP 实测**：file:// 生产 meta 下
   SSE 直连 127.0.0.1 端口是否放行——Chunk 1 CORS+PNA 配置的真实 Electron 验证
   （并纳 Task 11 Step 5 第 5 条：file:// 加载、CSP meta 生效，合并执行）
3. **附件路径注入端到端**：真实文件经对话框选入 + format_message_with_attachments
   生效可见（发出的 prompt 里出现路径清单）
4. **真实 write 工具审批模态流**：ApprovalModal 弹出 → 批准/拒绝 → 工具卡落定
5. **关窗收树目检**：关窗前先在任务管理器确认 python（main.py --web）子进程
   可见，再点 × 关窗，进程树应无残留（并纳 Task 11 Step 5 第 2/4 条：运行期
   应见子进程 → 关窗后消失，一增一灭完整对照；收树走 before-quit →
   taskkill /T /F）
6. **dev 冒烟（来源 Task 11 Step 5 顺延，用户手动验收）**：`cd desktop && pnpm dev`
   ——窗口应出现，短暂「正在启动 sidecar…」后进入对话区（含 `:端口` 字样）；
   把仓库根 python 改名模拟无运行时，应见错误屏 + 重试按钮，主进程不崩
   （验证 probeRuntime + ENOENT 监听）。若任一异常，回对应任务修（spawn env /
   probeRuntime / 收树路径），其余视觉项留本清单终验
7. **live 留意项（台账⑦/㉟）**：localhost DNS 异常（现象：hosts/代理把
   localhost 解析改写、不再指向本机回环——dev 态窗口加载 `localhost:5173`
   白屏或 dev console 出现 CSP/CORS 拒绝；sidecar API 基址用 `127.0.0.1`
   字面不受 DNS 影响，受影响的是 dev 页面加载与 CORS origin 串匹配）、
   5173 被占 +1（现象：`pnpm dev` 控制台提示端口占用、dev server 实际起在
   5174+，CORS 白名单与 dev CSP 注入仍钉 5173 即静默失效）（⑦）；
   首连空 UI 路径——refreshState 失败无自愈，若首连即失败 UI 持续空到下一置位
   事件（㉟；SidecarGate 端口探测使失败窗口极窄，可顺带观察）

### 二、VERSION bump

v0.19 bump 随下一批（M2/第二批）收尾任务执行——#163 的 M1 终裁已裁定 0.18
并落地（adf9dd9），bump 时机不得再指回已关账裁决点（执行期修正——本节原
表述「随 M1 挂账一并终裁」指向已发生的裁决点，待办不可执行）。注：本批两
点 diff 里出现的 commands.py / mcp.py 0.17→0.18 升版正是该裁定批中落地所
致，非本批升版动作。

### 三、评审 advisory 挂账（第二批）

1. **probeRuntime 无超时**：python wrapper 挂起 → gate 永停「正在启动」；包
   3-5s 超时即可（=⑪ 内 probeRuntime 无超时，两处同指一事；sidecar.ts probe
   fetch，与㊷同形机制，第二批一并落）
2. **sidecar 运行期崩溃主进程不感知**：exit 监听只在 start 窗口内活跃；随第
   二批会话管理一并考虑
3. **单实例锁**：chunk 2 头决策已记录取舍（未做，第二批视需要）

### 四、M2 批（=第二批）挂账

多会话 / 右侧面板 / Minimap / WorkBuddy 视觉精修 / 拖拽选文件
（`webUtils.getPathForFile` 经 preload 暴露，chunk 4 头决策砍除留痕）/
打包形态（electron-builder）——spec §2.2 + §7 后续批次清单。

### 五、评审挂账全集（①-㊹）

#### Chunk 1-3（v0.18 遗留 + 本批 Chunk 1-3）

- ① [open] design-doc §3.3 补沙箱 iframe 向量（文档缺口，第二批补）
- ② [done] 行档案归因——已销账
- ③ [done] dev server host 验证——已销账
- ④ [open] Chunk 5 E2E 应投 marker extension 实证 env 缝（现 smoke 走
  fake_llm_server.py 直连，未过 marker extension 路径）
- ⑤ [open] M2 thinking-hint 残留
- ⑥ [open] v0.17 fetch MCP 冷启动超时
- ⑦ [观察] T8 spec 边缘备注 ×2：localhost DNS 异常、5173 被占 +1 → live 留意
  （已并入本节 live 清单第 7 条）
- ⑧ [done] dev CSP 空窗——T10 落地时销账
- ⑨ [done] T8→Task 14 api 层：base URL 127.0.0.1 字面 + ws:// 约束——围栏已
  验证遵守，销账
- ⑩ [open] vitest configLoader ESM/CJS 警告（Task 19 收尾复跑仍现：Vite
  configLoader native 对 vitest.config.ts 按 CJS 加载的告警，功能无损）
- ⑪ [open] T9 顺延 Minors：restart 组合测试 / probeRuntime 无超时 / types 判别联合
- ⑫ [open] T10 M3：dev CSP 硬编码 5173
- ⑬ [open] T10 可选 userinfo 测试变体（http://localhost:5173@evil.example）
- ⑭ [钉死] file://evil-host/share UNC 窗内放行是文档化决策
- ⑮ [open] RTL cleanup 全局方案：Composer.test.tsx 已用 suite 本地 cleanup
  （Task 16）；components.test.tsx 仍无（文本唯一性设计）——全局
  setupFiles/globals:true 决策留第二批裁决（本批已收尾，不再收口）
- ⑯ [open] T11 Minors：A ready-无-port 防御分支注释 / B void 补 .catch / C
  重试空窗无反馈+双击闪烁 / D 退订断言补测 / E as DesktopApi→satisfies /
  F error 屏 role="alert"（Chunk 3/4 装配统一 live region）
- ⑰ [open] T12 Minors：initialAgentState 工厂化（timeline/tools 容器共享引用，
  消费方已实证全不可变）/ addAttachments 批内去重 Set 播种 / `?? p` 死分支
  注释+尾分隔符空名 / uiStore 复位快照+replace / historyToTimeline+工厂隔离性
  补测（搭后续 commit 顺车）
- ⑱ [open] T13 Minors：M2 turn_error 无槽分支用例（ChatApp 第 5 用例已部分
  覆盖该路径，applyEvent 级用例仍缺）/ M3 env.data ?? {} 入口归一 / M5 防御
  分支覆盖三缺口 / M6 message_done 双扫描微效率 / M7 plan:[] vs null 下游区分
  ——消费方实锤 ConversationView.tsx:64（plan:[] 渲染空「计划：」头卡），组件
  守卫 `plan && plan.length > 0` 可选治标，治本 store 层区分（Task 15 M-a 并入
  此条）/ M8 PlanStep 类型卫生
- ⑲ [open] T14 Minors：M1 EVENT_TYPES 16 名遍历用例 / M2 getBaseUrl 空串
  fail-fast / M3 approve 非 2xx「不抛」契约用例 / M4 onerror 重连抖动同值
  re-render（观察）/ M5 同机信任不做运行时形状校验显式钉一处 / M6
  approve/cancelTurn JSDoc 措辞修正

#### Task 15（对话流组件五件，commit 0b07129）

- ⑳ [open] T15 M-b：ConversationView useEffect 跟随分支无测试（defineProperty
  生效后 setState 断言 scrollTop===1000，锁依赖数组回归）
- ㉑ [open] T15 M-c：useEffect → useLayoutEffect（passive effect paint 后赋值，
  流式高频下单帧跳动，理论性）
- ㉒ [open] T15 M-d：ApprovalModal 决议期可重复点击（后端 webserver.py:362 409
  幂等兜底；组件内 submitting state 可选，功能无损）
- ㉓ [open] T15 S-a：ToolCard open 混合模式「勿改受控 onToggle」注释（依赖
  React 同值不写 DOM 语义）
- ㉔ [open] T15 S-b：索引 key append-only 前提注释（applyEvent 无中间插入路径）

#### Task 16（Composer 三件套，commit 95f516c）

- ㉕ [done] T16 评审 I-1（Important）：turn_error 后 turnOverride 残留 → 徽章
  跨轮说谎。已修并销账：ChatApp SSE 回调 turn_error 特判 `turnOverride: null`
  （commit 04f6e94）+ ChatApp.test 第 5 用例钉住；计划 Task 17 围栏已回写
  （commit b4f171b）
- ㉖ [观察] T16 M-1：turn_done → refreshState 在飞窗口内徽章短暂残留（M1 同
  水位 webapp/index.html:250，一次 fetch RTT 量级）
- ㉗ [open] void 调用 fetch reject 双落点（T17 评审扩写）：A=T16 Composer
  `void cancelTurn()`（Composer.tsx:114）；B=T17 ChatApp
  `void approve(reqId, d)`（ChatApp.tsx:87，质量评审 I-1，模态不清+无反馈后果
  更重）——client.ts 契约把网络 reject 推调用方而两处调用方均 void →
  unhandled rejection。水位=sidecar 死亡窗口整 app 可见断连 + SSE 恢复路径
  存在 + 服务端 409 幂等兜底（webserver.py:362）。协调者裁决：单点修 B 不修
  A 会制造「同一决策两调用点」不对称——按体系性修法收口（client 层 postTurn
  形状映射联合或 safePost helper），第二批落
- ㉘ [open] T16 M-3：Composer pickFiles().then(...) 无 .catch（reject 面极小：
  preload ipcRenderer.invoke + 主进程销毁守卫返回 []；表现仅 console 告警+
  附件不加）
- ㉙ [open] T16 M-4：半 override（仅 routeMode 或仅 profile）无用例钉住
  `ov.routeMode || ov.profile` 单边真与 TitleBar 按字段 mark 配套
  （Composer.test.tsx 可顺带）
- ㉚ [open] T16 M-5：停止键连点无防抖（webserver.py:369 非 busy 409 幂等兜底；
  与㉒同水位，可合并记）
- ㉛ [open] T16 S-1：Composer 按字段选择器订阅 uiStore（现全量订阅随
  followBottom 重渲；组件小不报）
- ㉜ [open] T16 S-2：Composer.tsx:27-28 与 25-26 双重判断冗余 + 值域注解
  （auto/react/plan 非 falsy 字符串）

#### Task 17（ChatApp 装配+styles，commit 04f6e94）

- ㉝ [open] T17 M-1：needsRefresh 布尔信号可被在飞 refreshState 吞掉——在飞
  期间第二置位事件到达（turn_done 后紧跟 resync/turn_interrupted，窗口≈一次
  fetch RTT），在飞落地 `needsRefresh:false` 抹掉新信号且 effect 不再触发，
  该轮重建永久丢失直到下一置位。M1 无此问题（每事件直接调 refreshState 无
  旗标）——与 M1 第二处不同构。修法=needsRefresh 代数计数（applyEvent +1，
  消费比对 generation）
- ㉞ [open] T17 M-2：ChatApp.tsx:18 注释「M1 同构」不准——M1 有 historyLen
  守卫（webapp/index.html:230，历史长度不变时跳过清空保护在飞流式 DOM），
  桌面端无条件重放；turn 边界同构成立（历史必增长），「两个在飞 refreshState
  交错且快照间有已应用帧」子场景桌面多抹一遍。修法=注释补一句钉水位（可搭
  后续 commit 顺车），行为修复随重建去抖
- ㉟ [open] T17 M-3：初次/消费 refreshState 均无失败处理（getState throw/
  reject → unhandled rejection + 空 UI 徽章），且首连失败无自愈——
  subscribe(None) 不重放不 resync（events.py:73-98）、EventSource 首连无
  Last-Event-ID，SSE 恢复也不触发重建，空 UI 持续到下一置位事件。水位=M1
  同位置更糟（refreshState().then(connect) 失败连 SSE 都不连），桌面严格优于
  M1；SidecarGate 端口探测（sidecar.ts:145-168）使失败窗口极窄。修法=catch
  后置 needsRefresh:true 自愈；live 验收可顺带观察空 UI 路径（已并入本节
  live 清单第 7 条）
- ㊱ [open] T17 S-1：ChatApp.test T1 URL 断言 `toContain(':49152')` 可一字符
  强化为 `':49152/api/state'`（同时钉端口注入与 getState 路径）
- ㊲ [open] T17 S-2：`[port, store]` port 变化重建分支无测试——SidecarGate
  error→retry→新 port 的重连+setSidecarPort+二次 refreshState 链路五用例未
  覆盖。当前结构下 error 屏先卸载 ChatApp，分支实为防御性冗余，优先级低；
  可并入⑳ useEffect 分支测试家族
- ㊳ [观察] T17 S-3：port 变化瞬间 connected 假绿——close() 不触发 onerror，
  旧连接关闭后 connected 残留 true 直至新连接 onopen（sse.ts:47-49 +
  ChatApp.tsx:69）。实践中 port 变化必经 error 屏卸载，纯理论记录即可

#### Task 18（E2E 冒烟，commit f2f7040 + 修复 882ad0f）

- ㊴ [观察] T18 环境注记：electron@45 devDep 的 postinstall（下载 ~150MB
  二进制）被 pnpm 构建审批跳过 → node_modules/electron 只有 JS 壳，此前
  vitest/jsdom 与 electron-vite build 均不碰真二进制，E2E 是首个真启动时刻
  （`electron.launch: Electron failed to install correctly`）。本机已补齐（一行
  式可复制，需 bash；Windows PowerShell 先
  `$env:ELECTRON_MIRROR='https://cdn.npmmirror.com/binaries/electron/'` 再
  `node node_modules/electron/install.js`）：
  `ELECTRON_MIRROR=https://cdn.npmmirror.com/binaries/electron/ node node_modules/electron/install.js`
  （GitHub 源与 npmmirror.com/mirrors 前缀 fetch failed，CDN 前缀
  200 OK）。CI/他人环境复现需同款补救；治本=
  package.json `pnpm.onlyBuiltDependencies` 审批 electron
- ㊵ [open] T18（spec 评审发现）：`test-results/` 不在 desktop/.gitignore 与根
  .gitignore——每次 e2e 跑后生成（.last-run.json）造成未跟踪脏面（Task 19
  收尾已按计划逐轮手删）；治本=desktop/.gitignore 增 `test-results/`（可搭
  后续 commit 顺车）
- ㊶ [open] T18 M-1：`fakeLlm.on('error')` 监听器 throw 的归宿是 unhandled
  error 中断（runner workerProcessEntry.js:1380 注册 uncaughtException →
  归账当前测试 + 停 worker），非注释声称的「beforeAll 确定失败点」形态；且
  监听器常驻（afterAll kill 失败也走同路径）。修法=监听器改记录（spawnErr
  变量），探活超时 throw 并入 spawnErr 信息形成唯一确定性失败点，注释同步
- ㊷ [open] T18 M-2：probe fetch 无单次超时（无 AbortSignal）——「accept 但
  不响应」型被抢端口致挂死走 120s hook 超时而非 ：51 文案的 10s 友好报错
  （该文案只覆盖 ECONNREFUSED 形态）。修法=每轮
  `signal: AbortSignal.timeout(1500)`
- ㊸ [open] T18 S-1：可补 `await expect(page.getByText('❌')).toHaveCount(0)`
  钉死 turn_error 收尾缝隙（❌ 前缀 applyEvent.ts:138；断言判别力从「busy
  回落」升级为「busy 回落且非错误收尾」）
- ㊹ [open] T18 S-2：fake_llm_server.py wfile 写循环包
  `except (BrokenPipeError, ConnectionResetError): break`——客户端早断显式化
  （当前 stdio:'ignore' 吞掉无害，日后排查去 ignore 会喷噪声）

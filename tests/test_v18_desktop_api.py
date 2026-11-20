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

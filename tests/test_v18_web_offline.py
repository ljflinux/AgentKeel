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

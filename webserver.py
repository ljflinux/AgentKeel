"""Web 服务层（v0.18 GUI M1，L3）——FastAPI + uvicorn，单进程同体。

装配与 REPL 完整同序列（spec §3.3，工具面不能有差异），只跳过三件
交互性的东西：startup_panel、按键监听、_repl_confirm 注册（改注册
WebConfirm）。turn 生命周期事件归本层，turn 内部事件归内核（spec §3.2）。

本模块只在 python main.py --web 时被 import——CLI 用户不需要 fastapi。
"""
import json
import os
import threading
import uuid
from dataclasses import dataclass, field

import compaction
import commands
import console
import extensions
import main as kernel
import mcp
import memory
import provider
import router
import subagent
import tools
from events import EventBus

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pathlib import Path

WEB_HOST = "127.0.0.1"
APP_DIR = Path(__file__).resolve().parent


@dataclass
class AppState:
    """web 进程的会话状态（spec §3.3：进程内 history 是单一事实源）。"""
    bus: EventBus
    history: list
    session_id: str
    client: object = None
    cfg: object = None
    max_iter: int = 20
    busy: bool = False
    busy_lock: threading.Lock = field(default_factory=threading.Lock)
    cancel_flag: threading.Event = field(default_factory=threading.Event)
    pending_confirm: object = None     # WebConfirm | None（审批单 pending）
    current_emit: object = None        # 当前 turn 的 emit 闭包（WebConfirm 用）
    cum_prompt: int = 0
    cum_completion: int = 0


def build_state() -> AppState:
    """装配（spec §3.3）：与 REPL 同序列，跳过三个交互件。另如实点名三处
    M1 豁免（后人勿当漏装配修）：extensions 的 session_start/end 钩子不
    触发、commands._current_session 不赋值（web 无斜杠命令）、Spinner 全局
    门关闭（测试须还原 True）。"""
    console.set_spinner_enabled(False)          # spec §10 风险 4
    provider.init_profiles()
    client, cfg = provider.active()
    compaction.set_housekeeping(client, cfg)
    max_iter, cap_warn = commands.effective_max_iterations()
    if cap_warn:
        print(cap_warn)
    try:
        memory.init_db()
    except Exception as e:
        print(f"[警告] 记忆库初始化失败（{e}），本会话记忆功能不可用。")
    session_id = uuid.uuid4().hex[:8]
    subagent.set_context(client, cfg, max_iter, session_id=session_id)
    subagent.register()
    extensions.load_all(commands=commands.COMMANDS)
    mcp.load_tools()
    state = AppState(bus=EventBus(), history=[], session_id=session_id,
                     client=client, cfg=cfg, max_iter=max_iter)
    tools.set_interactive_confirm(None)   # 先清 CLI 残留；Task 11 换 WebConfirm
    return state


def create_app(state: AppState) -> FastAPI:
    app = FastAPI(title="AgentKeel Web")

    @app.get("/")
    def index():
        return FileResponse(APP_DIR / "webapp" / "index.html")

    @app.get("/api/state")
    def api_state():
        c = state.pending_confirm      # 先取引用再判空——投影与决议同拍时防 None.snapshot()
        pending = c.snapshot() if c is not None else None
        mode, _source, _warn = router.effective_route_mode()
        return {"busy": state.busy,
                "pending_approval": pending,
                "history": list(state.history),
                "route_mode": mode,
                "profile": provider.current_profile(),
                "cum_prompt": state.cum_prompt,
                "cum_completion": state.cum_completion}

    @app.get("/api/events")
    def api_events(request: Request):
        last = request.headers.get("last-event-id", "").strip()
        try:
            last_seq = int(last) if last else None   # int() 接受负数——测试用它构造缺口
        except ValueError:
            last_seq = None
        sub = state.bus.subscribe(last_seq=last_seq)

        def sse(event: dict) -> str:
            return (f"id: {event['seq']}\n"
                    f"event: {event['type']}\n"
                    f"data: {json.dumps(event, ensure_ascii=False)}\n\n")

        def gen():
            try:
                if sub.resync_needed:
                    sub.resync_needed = False
                    yield "id: 0\nevent: resync\ndata: " + json.dumps(
                        {"type": "resync", "seq": 0, "ts": "", "data": {}},
                        ensure_ascii=False) + "\n\n"
                while True:
                    try:
                        ev = sub.queue.get(timeout=15)
                    except Exception:
                        yield ": ping\n\n"        # SSE 注释行当 keepalive
                        continue
                    if ev.get("type") == "__closed__":
                        break
                    yield sse(ev)
                    if sub.resync_needed:          # 慢订阅者溢出标记（spec §4.3）
                        sub.resync_needed = False
                        yield "id: 0\nevent: resync\ndata: " + json.dumps(
                            {"type": "resync", "seq": 0, "ts": "", "data": {}},
                            ensure_ascii=False) + "\n\n"
                    if sub.dead:
                        break
            finally:
                state.bus.unsubscribe(sub)

        return StreamingResponse(gen(), media_type="text/event-stream")

    return app


def serve() -> None:
    """入口：装配 + uvicorn 阻塞运行。"""
    import uvicorn
    port = int(os.getenv("WEB_PORT", "").strip() or 8000)
    state = build_state()
    app = create_app(state)
    print(f"[web] http://{WEB_HOST}:{port}  （Ctrl+C 退出）")
    try:
        uvicorn.run(app, host=WEB_HOST, port=port, log_level="warning")
    finally:
        mcp.shutdown()

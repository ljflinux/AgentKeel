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

from pydantic import BaseModel
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path

WEB_HOST = "127.0.0.1"
APP_DIR = Path(__file__).resolve().parent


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


class WebConfirm:
    """审批模态的服务端半边（spec §5.2）：emit approval_requested →
    Event.wait(timeout_s) → POST /api/approve 回填。经
    tools.set_interactive_confirm 注册进既有确认链（confirm 缝优先级
    第二位：显式 confirm 参数 > _interactive_confirm 注册位 >
    _default_confirm 兜底），react/subagent 的 execute_tool 调用零改动触达。"""

    def __init__(self, state: "AppState", timeout_s: float = 600.0):
        self._state = state
        self._timeout_s = timeout_s
        self._event = threading.Event()
        self._decision = None
        self._meta = None
        self.req_id = ""

    def _begin(self, description: str, name: str, arguments: dict) -> None:
        self.req_id = uuid.uuid4().hex[:8]
        self._meta = {"req_id": self.req_id, "name": name,
                      "arguments": arguments,
                      "diff_preview": tools.approval_preview(name, arguments),
                      "description": description}
        self._decision = None
        self._event.clear()
        self._state.pending_confirm = self
        emit = self._state.current_emit
        if emit:
            emit("approval_requested", dict(self._meta))

    def __call__(self, description: str, name: str = "",
                 arguments: dict | None = None) -> bool:
        self._begin(description, name, arguments or {})
        decided = self._event.wait(timeout=self._timeout_s)
        # 超时从严 = deny；但 wait 返回 False ≠ 无人决议——resolve 可能恰在
        # 超时与赋值之间落地（patched wait 探针实证过"端点 200 allow / 事件
        # timeout / 工具 deny"的三方不一致）。赋值前复查 event 收掉这个窗口
        # 的大头；残余是 is_set() 检查与 resolve 赋值的纳秒级交错，仍理论可达
        # （彻底关窗需小锁包住检查+赋值，挂账 M2）——不是"已消除竞态"。
        if not decided and not self._event.is_set():
            self._decision = "timeout"
        self._state.pending_confirm = None
        emit = self._state.current_emit
        if emit:
            emit("approval_resolved", {"req_id": self.req_id,
                                       "decision": self._decision})
        return self._decision in ("allow", "allow_all")

    def resolve(self, decision: str) -> None:
        self._decision = decision
        self._event.set()

    def is_decided(self) -> bool:
        """端点判 409 用：决议是否已落地（resolve 置位 event 即算）。"""
        return self._event.is_set()

    def snapshot(self) -> dict:
        """断线重连的 /api/state 重投影（spec §5.2）。"""
        return dict(self._meta) if self._meta else None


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
    # 装配源 env 覆盖（E2E 隔离缝，spec §6 no-op 纪律兑现）：env 未设时
    # 两个 else 分支与原两行逐字节相同（连零参调用形态都同——既有
    # test_v18_web_offline 的零参 no-op spy 不破）——CLI/webapp 零行为变化
    # 空串视同未设；路径须绝对路径（相对路径按 CWD 解析——E2E 传绝对路径）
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
    state = AppState(bus=EventBus(), history=[], session_id=session_id,
                     client=client, cfg=cfg, max_iter=max_iter)
    tools.set_interactive_confirm(WebConfirm(state))   # 审批模态注册进确认缝（spec §5.2）
    return state


def _worker(state: AppState, message: str, turn_id: str, emit,
            route_mode: str | None = None,
            profile: str | None = None) -> None:
    """turn 生命周期（spec §3.2）：started/interrupted/error/done 归本层；
    内部事件由内核经 emit 上行。取消/失败判别以 cancel 标志位为准，
    异常不跨层（spec §6）。"""
    failed = []
    seen = []   # 可变 cell：message_done 是否流过（用途见 turn_done 分支的补发）
    def on_fail(reason):
        failed.append(reason)
        emit("turn_error", {"reason": reason})
    def emit_tracked(type_, data):
        if type_ == "message_done":
            seen.append(True)
        emit(type_, data)
    try:
        emit("turn_started", {"message": message})
        client, cfg = state.client, state.cfg
        if profile is not None:
            client, cfg = provider.profile_client_cfg(profile)   # 422 已挡未知名
            print(f"[turn {turn_id}] profile={profile}(override)")
        answer, new_history = kernel.run_turn(
            message, client, cfg, state.session_id,
            state.history, state.max_iter,
            emitter=emit_tracked, cancel_check=state.cancel_flag.is_set,
            on_fail=on_fail, route_mode_override=route_mode)
        # 与 CLI REPL 同口径：压缩后的 history 无条件收（失败轮也收——
        # run_turn 失败路径返回的就是压缩后列表，REPL 无条件重绑保留；
        # 只成功才收会让 web 失败轮每轮重新摘要，即 run_turn docstring
        # 点名的口径缺陷）。问答对仅成功才并。
        state.history = new_history + ([
            {"role": "user", "content": message},
            {"role": "assistant", "content": answer}] if answer is not None else [])
        if state.cancel_flag.is_set():
            emit("turn_interrupted", {})
        elif answer is None and not failed:
            emit("turn_error", {"reason": "内核返回空结果（未归类失败）"})
        else:
            if answer is not None and not seen:
                # 备忘既定补发：扩展拦截早退 / run_turn 失败文案两条路径都
                # 不发 message_done，补发一发让前端流式气泡能 finalize
                emit("message_done", {"text": answer})
            emit("turn_done", {})
    except Exception as e:                     # worker 兜底：不让线程静默死
        emit("turn_error", {"reason": f"{type(e).__name__}: {e}"})
    finally:
        # 顺序纪律：先清 current_emit 再落 busy——若先落 busy，新 turn 可立刻
        # 进 api_turn 重绑 current_emit，随即被这里的置 None 覆盖（新 turn 的
        # 事件静默丢失）。busy==False 即上一 worker 收尾完毕，api_turn 据此
        # 才安全重绑 current_emit。
        state.current_emit = None
        state.busy = False


def create_app(state: AppState) -> FastAPI:
    app = FastAPI(title="AgentKeel Web")

    # Desktop 批（spec §3.3）：渲染进程（file:// → Origin "null"）与 dev
    # HMR（electron-vite 5173）直连 loopback。不开 *——白名单外 origin
    # 一律无放行头。allow_private_network：Chromium PNA 对 public→local
    # 发带 Access-Control-Request-Private-Network 的 preflight，默认 400
    # 拒——file:// → 127.0.0.1 恰是最严的 public→local，须显式放行
    #（服务仅绑 127.0.0.1，放行安全无损）。残余：Origin "null" 不区分
    # 我们的页面与任意本地 HTML——含公网网页 <iframe sandbox> 发出的
    # Origin "null"（令牌认证第二批关闭此面，spec §2.2）
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["null", "http://localhost:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
        allow_private_network=True,
    )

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
                "cum_completion": state.cum_completion,
                "route_modes": list(router.ROUTE_MODES),
                "available_profiles": provider.profile_names()}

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
                    # dead（溢出判死/close 置位）只标记"该断"，不断已入队的
                    # 账：队列排空才退——close() 的 __closed__ 哨兵排在已积压
                    # 事件之后，先置 dead 也不会截断它们；溢出判死同样吐完
                    # 手里的事件再断（spec §4.3「断开」前的存量不丢）
                    if sub.dead and not sub.queue.qsize():
                        break
            finally:
                state.bus.unsubscribe(sub)

        return StreamingResponse(gen(), media_type="text/event-stream")

    class TurnRequest(BaseModel):
        message: str
        attachments: list[str] = []
        route_mode: str | None = None    # per-turn override（spec §4.2）
        profile: str | None = None       # per-turn override（spec §4.2）

    @app.post("/api/turn", status_code=202)
    def api_turn(req: TurnRequest):
        if req.message.startswith("/"):
            raise HTTPException(422, "web 输入暂不支持斜杠命令（挂账 M2）")
        if req.route_mode is not None and req.route_mode not in router.ROUTE_MODES:
            raise HTTPException(422, f"route_mode 只许 {'/'.join(router.ROUTE_MODES)}，收到 '{req.route_mode}'")
        if req.profile is not None and req.profile not in provider.profile_names():
            raise HTTPException(422, f"未知档案 '{req.profile}'（.env 的 LLM_PROFILES）")
        with state.busy_lock:
            if state.busy:
                raise HTTPException(409, "已有任务在执行")
            state.busy = True
            # busy 与新旗同拍原子生效：api_cancel 锁内 fetch 时 busy=True
            # 蕴含旗必属当前 turn。若重绑留在锁外，「busy 读之后、旗 fetch
            # 之前」的缝隙里 worker A 收尾 + turn B 准入重绑，cancel 的 set
            # 落 B 的新旗上，B 出生即被取消（探针实证过）；且旗若跨 turn
            # 存活，单次取消会永久毒化后续所有 turn。锁外段只剩 current_emit
            # 重绑：worker finally 顺序纪律（先清 current_emit 再落
            # busy=False）保证准入时旧值已清，此处覆盖安全。
            state.cancel_flag = threading.Event()
        turn_id = uuid.uuid4().hex[:8]

        def emit(type_, data):
            if type_ == "budget_update":   # 累计投影（spec §8.1）：/api/state 徽章的持久值
                state.cum_prompt += data.get("prompt") or 0
                state.cum_completion += data.get("completion") or 0
            state.bus.publish(type_, {**data, "turn_id": turn_id})

        state.current_emit = emit
        message = format_message_with_attachments(req.message, req.attachments)
        worker = threading.Thread(target=_worker, daemon=True,
                                  args=(state, message, turn_id, emit,
                                        req.route_mode, req.profile))
        worker.start()
        return {"turn_id": turn_id}

    class DecisionRequest(BaseModel):
        decision: str

    @app.post("/api/approve/{req_id}")
    def api_approve(req_id: str, body: DecisionRequest):
        # 单一事实源：审批在途单就是 state.pending_confirm（WebConfirm._begin
        # 写入、决议后清空）——投影与决议同源，测试自建局部实例也走同一通道。
        # 两态分界：挂起中重复决议 → 409（resolve 不清 pending，等待线程在场）；
        # worker 收尾清空 pending 后同 req_id 重放 → 404（请求已不存在）。
        c = state.pending_confirm
        if c is None or c.req_id != req_id:
            raise HTTPException(404, "没有这个待审批请求")
        if body.decision not in ("allow", "deny", "allow_all"):
            raise HTTPException(422, "decision 只许 allow/deny/allow_all")
        if c.is_decided():
            raise HTTPException(409, "该请求已决议")
        if body.decision == "allow_all":
            tools.set_auto_approve("all")      # I9：会话档，四态判定生效
        c.resolve(body.decision)
        return {"ok": True}

    @app.post("/api/cancel")
    def api_cancel():
        with state.busy_lock:
            if not state.busy:
                raise HTTPException(409, "当前没有在执行的任务")
            # 锁内 fetch：busy=True 蕴含旗必属当前 turn（重绑同拍）。
            # 残余良性窗：turn 已过末次检查点则 set 无效果（协作式取消
            # 固有的幽灵取消，spec §6 语义可接受）——不是"零竞态"。
            state.cancel_flag.set()
        if state.pending_confirm is not None:
            # 审批挂起中取消 = 按 deny 决议（spec §6：取消即停止，
            # 被取消的 turn 不应再执行任何工具）
            state.pending_confirm.resolve("deny")
        return {"ok": True}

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

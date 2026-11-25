"""Web 服务层（v0.18 GUI M1，L3）——FastAPI + uvicorn，单进程同体。

装配与 REPL 完整同序列（spec §3.3，工具面不能有差异），只跳过三件
交互性的东西：startup_panel、按键监听、_repl_confirm 注册（改注册
WebConfirm）。turn 生命周期事件归本层，turn 内部事件归内核（spec §3.2）。

本模块只在 python main.py --web 时被 import——CLI 用户不需要 fastapi。
"""
import hmac
import json
import os
import sys
import threading
import urllib.parse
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
from session_store import SessionRecord, SessionStore, now_iso

from pydantic import BaseModel
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path

WEB_HOST = "127.0.0.1"
APP_DIR = Path(__file__).resolve().parent

# spec §5.4：文件活动只记变更类工具。write_file 是唯一带路径参数的
# 变更类工具（tools.py 工具面实测；bash 无路径参数不可归档）
WRITE_TOOLS = {"write_file"}
TITLE_MAX_CHARS = 24               # spec §4.2：首条用户消息前 24 字符

# spec §4.1/§4.3（含三点契约修订，见任务头声明）：workspace 只读面。
# 私档目录不入树；节点预算防巨树拖垮渲染端；预览截断 256KB（truncated
# 标记，不静默丢）
WORKSPACE_TREE_SKIP_DIRS = {".agentkeel", ".git", "node_modules",
                            "__pycache__"}
WORKSPACE_TREE_MAX_NODES = 500
WORKSPACE_TREE_MAX_DEPTH = 6
WORKSPACE_PREVIEW_MAX_BYTES = 256 * 1024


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
    """web 进程运行态（M2 spec §3.1）：SessionRecord × N + turn 通道单份。

    busy/busy_lock/cancel_flag/pending_confirm/current_emit 平铺在本对象
    上——AppState 是进程级单份，它承载通道字段即「TurnChannel 单份」语义
    （spec §3.1 右列）；绝不可复制进 SessionRecord（并发感染点）。
    owner_session_id 标注当前 turn 归属会话（409 文案/列表徽章/信封注入）。"""
    bus: EventBus
    client: object = None
    cfg: object = None
    max_iter: int = 20
    store: SessionStore = None          # SessionRecord × N + 落盘镜像
    active_id: str = ""                 # 活跃会话指针（切换=换指针）
    workspace: Path | None = None       # 会话落盘与 workspace 端点的根（Task 5 用）
    busy: bool = False
    busy_lock: threading.Lock = field(default_factory=threading.Lock)
    cancel_flag: threading.Event = field(default_factory=threading.Event)
    pending_confirm: object = None     # WebConfirm | None（审批单 pending）
    current_emit: object = None        # 当前 turn 的 emit 闭包（WebConfirm 用）
    owner_session_id: str = ""         # 当前 turn 归属会话 id

    # ── v0.18/v0.19 兼容面：旧测试读单会话字段 → 委托活跃档案 ──
    @property
    def active(self) -> SessionRecord:
        return self.store.records[self.active_id]

    @property
    def session_id(self) -> str:
        return self.active_id

    @property
    def history(self) -> list:
        return self.active.history

    @property
    def cum_prompt(self) -> int:
        return self.active.cum_prompt

    @property
    def cum_completion(self) -> int:
        return self.active.cum_completion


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
        self._lock = threading.Lock()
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
        # timeout / 工具 deny"的三方不一致）。M2 已用 _lock 彻底关窗（spec
        # §2.1 第 5 项）：resolve 与本判定同锁串行，且 resolve 锁内先赋值后
        # 置位——锁内见 is_set() 为 True 时 _decision 必已是 resolve 值，
        # 纳秒级交错窗口不复存在（不再是 v0.18 的"收大头"）。
        with self._lock:
            if not decided and not self._event.is_set():
                self._decision = "timeout"
        self._state.pending_confirm = None
        emit = self._state.current_emit
        if emit:
            emit("approval_resolved", {"req_id": self.req_id,
                                       "decision": self._decision})
        return self._decision in ("allow", "allow_all")

    def resolve(self, decision: str) -> None:
        with self._lock:                # 与超时判定同锁串行（spec §2.1 第 5 项）
            self._decision = decision
            self._event.set()

    def is_decided(self) -> bool:
        """端点判 409 用：决议是否已落地（resolve 置位 event 即算）。"""
        return self._event.is_set()

    def snapshot(self) -> dict:
        """断线重连的 /api/state 重投影（spec §5.2）。"""
        return dict(self._meta) if self._meta else None


def _switch_active(state: AppState, sid: str) -> None:
    """切换活跃指针（spec §3.2 写入时机：切换）。原活跃 flush + 新活跃
    touch（updated_at 推新 →「最近使用」排列表首），双写各自防御 try——
    磁盘故障不得阻断切换。"""
    old = state.store.records.get(state.active_id)
    if old is not None and old.session_id != sid:
        try:
            state.store.save(old)
        except OSError as e:
            print(f"[警告] 会话档落盘失败（{e}）", file=sys.stderr)
    # .get 而非 []：调用方的 membership 预检与本次索引之间可能被并发
    # delete 插档（KeyError→500 面）；调用方预检保留，双防御
    new = state.store.records.get(sid)
    if new is None:
        raise HTTPException(404, "没有这个会话")
    state.store.touch(new)
    state.active_id = sid
    try:
        state.store.save(new)
    except OSError as e:
        print(f"[警告] 会话档落盘失败（{e}）", file=sys.stderr)


def _owner_busy(state: AppState, sid: str) -> bool:
    """owner busy 判定（唯一实现）：busy_lock 内读 busy+owner 对——
    api_turn 锁内同拍置位，锁外散读会读到「新 busy 配旧 owner」撕裂。"""
    with state.busy_lock:
        return state.busy and state.owner_session_id == sid


def _session_summary(state: AppState, rec: SessionRecord) -> dict:
    return {"session_id": rec.session_id, "title": rec.title,
            "created_at": rec.created_at, "updated_at": rec.updated_at,
            "busy": _owner_busy(state, rec.session_id)}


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
    workspace = Path(os.getenv("AGENT_WORKSPACE")
                     or Path(os.path.expanduser("~")))
    store = SessionStore(workspace)
    store.load_all()
    active = store.latest() or store.create()   # 无档→首个空会话；有档→最新
    subagent.set_context(client, cfg, max_iter,
                         session_id=active.session_id)   # 启动时归属=活跃会话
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
    state = AppState(bus=EventBus(), client=client, cfg=cfg, max_iter=max_iter,
                     store=store, active_id=active.session_id,
                     workspace=workspace)
    tools.set_interactive_confirm(WebConfirm(state))   # 审批模态注册进确认缝（spec §5.2）
    return state


def _worker(state: AppState, rec: SessionRecord, message: str, turn_id: str,
            emit, route_mode: str | None = None,
            profile: str | None = None) -> None:
    """turn 生命周期（spec §3.2）：started/interrupted/error/done 归本层；
    内部事件由内核经 emit 上行。取消/失败判别以 cancel 标志位为准，
    异常不跨层（spec §6）。rec 是准入时捕获的 owner 档案引用——写入直接
    落档案（不走兼容面），UI 切换只动指针不影响本 turn 的归属。"""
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
            message, client, cfg, rec.session_id,
            rec.history, state.max_iter,
            emitter=emit_tracked, cancel_check=state.cancel_flag.is_set,
            on_fail=on_fail, route_mode_override=route_mode)
        # 与 CLI REPL 同口径：压缩后的 history 无条件收（失败轮也收——
        # run_turn 失败路径返回的就是压缩后列表，REPL 无条件重绑保留；
        # 只成功才收会让 web 失败轮每轮重新摘要，即 run_turn docstring
        # 点名的口径缺陷）。问答对仅成功才并。
        rec.history = new_history + ([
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
        # turn 收尾落盘（spec §3.2 写入时机）。档案若已被删则不落盘（防
        # 幽灵档复活）。防御性 try 放宽 Exception：磁盘故障与 json.dumps
        # 遇非可序列化条目的 TypeError 都不得穿出 daemon 线程裸 traceback
        # （busy 已清无卡死面，档案下次收尾再补写）
        rec.updated_at = now_iso()
        if rec.session_id in state.store.records:
            try:
                state.store.save(rec)
            except Exception as e:
                print(f"[警告] 会话档落盘失败（{e}）", file=sys.stderr)


class TokenAuthMiddleware:
    """纯 ASGI 令牌鉴权（spec §6.1）。不用 BaseHTTPMiddleware——SSE 流式
    响应经它有缓冲风险，纯 ASGI 原样透传零影响。仅拦 /api/*；Bearer
    header 优先、?token= query 兜底（EventSource 无法设 header）；恒时
    比较；失败响应不回显提供值。"""

    def __init__(self, app, token: str):
        self.app = app
        self._token = token.encode("utf-8")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        supplied = None
        for k, v in scope.get("headers", []):
            if k == b"authorization":
                supplied = v.decode("latin-1")
                break
        if supplied is None:
            qs = urllib.parse.parse_qs(
                scope.get("query_string", b"").decode("latin-1"))
            supplied = (qs.get("token") or [None])[0]
        ok = False
        if supplied is not None:
            cand = (supplied[7:] if supplied[:7].lower() == "bearer "
                    else supplied)
            ok = hmac.compare_digest(cand.encode("utf-8"), self._token)
        if ok:
            await self.app(scope, receive, send)
            return
        resp = JSONResponse({"detail": "unauthorized"}, status_code=401)
        await resp(scope, receive, send)


def create_app(state: AppState, token: str | None = None) -> FastAPI:
    app = FastAPI(title="AgentKeel Web")

    if token:
        # 内层（先 add）：CORS 后 add 在外层——preflight OPTIONS 由 CORS
        # 直接应答不经 401；401 响应穿出时带上 CORS 放行头
        # （spec §6.1 安装顺序）
        app.add_middleware(TokenAuthMiddleware, token=token)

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
    def api_state(session_id: str | None = None):
        rec = (state.store.records.get(session_id)
               if session_id else state.store.records.get(state.active_id))
        if rec is None:
            raise HTTPException(404, "没有这个会话")
        c = state.pending_confirm      # 先取引用再判空——投影与决议同拍时防 None.snapshot()
        # 审批单是全局单份。无参形态（webapp 兼容面）保持 v0.19 语义：
        # pending_confirm 在即投影——v0.18 哨兵 test_approval_state_
        # reprojection 在 busy==False 时直接经确认缝触发审批并断言投影
        # 非空，busy/owner 门只用于 per-session 视图
        mine = _owner_busy(state, rec.session_id)
        pending = c.snapshot() if (c is not None
                                   and (session_id is None or mine)) else None
        mode, _source, _warn = router.effective_route_mode()
        return {"busy": mine,
                "pending_approval": pending,
                "history": list(rec.history),
                "route_mode": mode,
                "profile": provider.current_profile(),
                "cum_prompt": rec.cum_prompt,
                "cum_completion": rec.cum_completion,
                "route_modes": list(router.ROUTE_MODES),
                "available_profiles": provider.profile_names(),
                "session_id": rec.session_id,
                "file_activity": list(rec.file_activity)}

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
        session_id: str | None = None    # M2：缺省=活跃会话（webapp 兼容）

    @app.post("/api/turn", status_code=202)
    def api_turn(req: TurnRequest):
        if req.message.startswith("/"):
            raise HTTPException(422, "web 输入暂不支持斜杠命令（挂账 M3）")
        if req.route_mode is not None and req.route_mode not in router.ROUTE_MODES:
            raise HTTPException(422, f"route_mode 只许 {'/'.join(router.ROUTE_MODES)}，收到 '{req.route_mode}'")
        if req.profile is not None and req.profile not in provider.profile_names():
            raise HTTPException(422, f"未知档案 '{req.profile}'（.env 的 LLM_PROFILES）")
        rec = (state.store.records.get(req.session_id)
               if req.session_id
               else state.store.records.get(state.active_id))
        if rec is None:
            raise HTTPException(404, "没有这个会话")
        with state.busy_lock:
            if state.busy:
                owner = state.store.records.get(state.owner_session_id, rec)
                raise HTTPException(
                    409, f"会话「{owner.title}」有任务在执行")   # spec §5.3 文案
            state.busy = True
            state.owner_session_id = rec.session_id
            # busy 与新旗同拍原子生效：api_cancel 锁内 fetch 时 busy=True
            # 蕴含旗必属当前 turn。若重绑留在锁外，「busy 读之后、旗 fetch
            # 之前」的缝隙里 worker A 收尾 + turn B 准入重绑，cancel 的 set
            # 落 B 的新旗上，B 出生即被取消（探针实证过）；且旗若跨 turn
            # 存活，单次取消会永久毒化后续所有 turn。锁外段只剩 current_emit
            # 重绑：worker finally 顺序纪律（先清 current_emit 再落
            # busy=False）保证准入时旧值已清，此处覆盖安全。
            state.cancel_flag = threading.Event()
            # 内核侧归属绑定（spec §4.2）：subagent 档案/压缩 housekeeping
            # 是模块级全局，单通道串行下按 turn 重绑 session_id 是安全且
            # 必要的（否则切换后新 turn 的 subagent 档案仍标启动时会话）
            subagent.set_context(state.client, state.cfg, state.max_iter,
                                 session_id=rec.session_id)
        # 标题生成（spec §4.2）：首条用户消息前 24 字符；「新会话」占位
        # 才生成（改名归 M3，此后不覆盖）
        if rec.title == "新会话" and req.message:
            rec.title = req.message[:TITLE_MAX_CHARS]
        turn_id = uuid.uuid4().hex[:8]

        # diff_preview 暂存（spec §5.4）：approval_requested 到 tool_call_
        # finished 之间按工具名挂快照；收尾条目取走即清
        pending_previews: dict[str, str] = {}
        # started 参数接力（react.py:312-318 实测：finished 载荷不带
        # arguments，路径只能从 started 载荷按 call_index 取回）
        started_args: dict[int, dict] = {}

        def emit(type_, data):
            # 归属一律用准入时捕获的 rec.session_id（turn 期间 owner 恒等于
            # 它，写点唯一）：捕获值消除 emit 闭包对 state.owner_session_id
            # 的跨线程读推理负担，零行为变化
            if type_ == "budget_update":   # 累计投影：写入 owner 档案
                owner = state.store.records.get(rec.session_id)
                if owner is not None:
                    owner.cum_prompt += data.get("prompt") or 0
                    owner.cum_completion += data.get("completion") or 0
            elif type_ == "approval_requested":
                pending_previews[str(data.get("name"))] = \
                    str(data.get("diff_preview") or "")
            elif type_ == "tool_call_started":
                started_args[int(data.get("call_index") or 0)] = \
                    dict(data.get("arguments") or {})
            elif type_ == "tool_call_finished":
                name = str(data.get("name"))
                if name in WRITE_TOOLS:
                    owner = state.store.records.get(rec.session_id)
                    if owner is not None:
                        args = started_args.pop(
                            int(data.get("call_index") or 0), {})
                        owner.record_activity({
                            "ts": now_iso(), "name": name,
                            "path": str(args.get("path", "")),
                            "ok": bool(data.get("ok")),
                            "diff_preview": pending_previews.pop(name, "")})
            state.bus.publish(type_, {**data, "turn_id": turn_id,
                                      "session_id": rec.session_id})

        state.current_emit = emit
        message = format_message_with_attachments(req.message, req.attachments)
        worker = threading.Thread(target=_worker, daemon=True,
                                  args=(state, rec, message, turn_id, emit,
                                        req.route_mode, req.profile))
        worker.start()
        return {"turn_id": turn_id, "session_id": rec.session_id}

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

    @app.get("/api/sessions")
    def api_sessions():
        # 稳定排序（spec §4.1）：(created_at, session_id) 元组倒序——
        # 按创建先后，同毫秒并列时 session_id 字典序大者在前，
        # 消除 updated_at 同刻并列随 dict 迭代顺序的漂移
        items = [_session_summary(state, rec) for rec in
                 sorted(state.store.snapshot(),
                        key=lambda r: (r.created_at, r.session_id),
                        reverse=True)]
        return {"sessions": items, "active_id": state.active_id}

    @app.post("/api/sessions", status_code=201)
    def api_sessions_create():
        # busy 放行（spec §4.1）：新建不碰 turn 通道，后台任务继续跑
        rec = state.store.create()
        _switch_active(state, rec.session_id)
        return _session_summary(state, rec)

    @app.post("/api/sessions/{sid}/activate")
    def api_sessions_activate(sid: str):
        if sid not in state.store.records:
            raise HTTPException(404, "没有这个会话")
        _switch_active(state, sid)
        return {"session_id": sid}

    @app.delete("/api/sessions/{sid}")
    def api_sessions_delete(sid: str):
        if sid not in state.store.records:
            raise HTTPException(404, "没有这个会话")
        if _owner_busy(state, sid):
            raise HTTPException(409, "会话有任务在执行，先取消再删除")
        state.store.delete(sid)
        if state.active_id == sid:
            # 回落磁盘防御：latest/create 落盘失败则维持悬空 active_id
            # （api_state 404 + POST /api/sessions create 即自愈）
            try:
                nxt = state.store.latest() or state.store.create()
            except OSError as e:
                print(f"[警告] 会话档落盘失败（{e}）", file=sys.stderr)
                nxt = None
            if nxt is not None:
                state.active_id = nxt.session_id
        return {"ok": True}

    @app.get("/api/workspace/tree")
    def api_workspace_tree():
        budget = WORKSPACE_TREE_MAX_NODES

        def build(d: Path, rel: str, depth: int) -> tuple[list, bool]:
            nonlocal budget
            if depth > WORKSPACE_TREE_MAX_DEPTH:
                return [], False
            try:
                entries = sorted(d.iterdir(),
                                 key=lambda p: (p.is_file(), p.name.lower()))
            except OSError:
                return [], False
            out: list = []
            truncated = False
            for p in entries:
                if budget <= 0:
                    truncated = True
                    break
                # path 全程携带相对 workspace 的路径（src、src/a.py）——
                # 渲染端点击回传 file 端点的就是它
                child_rel = f"{rel}/{p.name}" if rel else p.name
                if p.is_dir():
                    if p.name in WORKSPACE_TREE_SKIP_DIRS:
                        continue
                    budget -= 1
                    kids, kid_trunc = build(p, child_rel, depth + 1)
                    out.append({"name": p.name, "path": child_rel,
                                "type": "dir", "children": kids})
                    truncated = truncated or kid_trunc
                else:
                    budget -= 1
                    out.append({"name": p.name, "path": child_rel,
                                "type": "file"})
            return out, truncated

        nodes, truncated = build(state.workspace, "", 0)
        return {"root": str(state.workspace), "nodes": nodes,
                "truncated": truncated}

    @app.get("/api/workspace/file")
    def api_workspace_file(path: str):
        root = Path(state.workspace).resolve()
        target = (root / path).resolve()
        # 防穿越（spec §4.3）：resolve 后必须仍落 workspace 内（resolve
        # 解引用 symlink，逃逸链接同被挡）。越界与不存在统一 404 + 统一
        # detail——分叉本身就泄露 workspace 边界存在性（契约修订 ③）
        no_such = "没有这个文件"
        if target != root and root not in target.parents:
            raise HTTPException(404, no_such)
        if not target.is_file():
            raise HTTPException(404, no_such)
        try:
            size = target.stat().st_size
            with target.open("rb") as fh:
                data = fh.read(WORKSPACE_PREVIEW_MAX_BYTES)
        except OSError as e:
            raise HTTPException(400, f"读取失败：{e}")
        if b"\x00" in data:
            # 二进制（NUL 字节）不给文本预览（spec §4.1；按已读前缀判定，
            # 与截断语义一致）
            raise HTTPException(422, "二进制文件不支持文本预览")
        return {"path": path,
                "content": data.decode("utf-8", errors="replace"),
                "truncated": size > WORKSPACE_PREVIEW_MAX_BYTES}

    return app


def serve() -> None:
    """入口：装配 + uvicorn 阻塞运行。"""
    import uvicorn
    port = int(os.getenv("WEB_PORT", "").strip() or 8000)
    token = os.getenv("AGENTKEEL_TOKEN") or None   # 未设 = 关闭（webapp 兼容）
    state = build_state()
    app = create_app(state, token=token)
    print(f"[web] http://{WEB_HOST}:{port}  （Ctrl+C 退出）")
    try:
        uvicorn.run(app, host=WEB_HOST, port=port, log_level="warning")
    finally:
        mcp.shutdown()

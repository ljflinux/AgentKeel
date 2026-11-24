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
  /** Fetch the sidecar session token (spec 6.1). fetch sends Bearer,
   *  EventSource appends ?token=. Generated in main before spawn,
   *  delivered over IPC. */
  getToken(): Promise<string>
}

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

// ── M2 sessions & workspace (spec 4.1) ────────────────────────────
export interface SessionSummary {
  session_id: string
  title: string
  created_at: string
  updated_at: string
  busy: boolean
}

export interface SessionsSnapshot {
  sessions: SessionSummary[]
  active_id: string
}

export interface TreeNode {
  name: string
  path: string
  type: 'file' | 'dir'
  children?: TreeNode[]
}

export interface TreeResponse {
  root: string
  nodes: TreeNode[]
  truncated: boolean
}

export interface FilePreviewResponse {
  path: string
  content: string
  truncated: boolean
}

/** File activity entry (derived server-side from write_file completion, spec 5.4) */
export interface FileActivityEntry {
  ts: string
  name: string
  path: string
  ok: boolean
  diff_preview: string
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
  session_id: string
  file_activity: FileActivityEntry[]
}

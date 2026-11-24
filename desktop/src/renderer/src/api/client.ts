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

let authToken = ''

/** Injected by ChatApp mount over IPC (spec 6.1). Empty string = no
 *  token, all fetches go without Authorization (manual sidecar start
 *  debugging mode). */
export function setAuthToken(t: string): void {
  authToken = t
}

/** For sse.ts to build the EventSource query (EventSource cannot set
 *  custom headers). */
export function getAuthToken(): string {
  return authToken
}

function authHeaders(): Record<string, string> {
  return authToken ? { Authorization: `Bearer ${authToken}` } : {}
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

// fetch reject 的统一 detail（postTurn/approve/cancelTurn 三处共用——
// 文案改动只动这一处）
const CONNECT_FAIL_DETAIL = '无法连接 sidecar（可能正在重启）'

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
      headers: { ...authHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    })
  } catch {
    // sidecar 死亡/重启窗口期 fetch reject——映射进联合而非上抛
    // （消费方 Composer 是 void 调用，上抛=unhandled rejection 静默失败）
    return { ok: false, code: 0, detail: CONNECT_FAIL_DETAIL }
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
  const r = await fetch(`${baseUrl}/api/state`, { headers: authHeaders() })
  if (!r.ok) throw new Error(`GET /api/state -> ${r.status}`)
  return (await r.json()) as StateSnapshot
}

export type ApprovalDecision = 'allow' | 'deny' | 'allow_all'

/** POST 审批决策；fetch reject 映射进联合而非上抛（调用方 ChatApp 是
 *  void 调用，上抛=unhandled rejection 静默失败，与 postTurn 同法） */
export async function approve(
  reqId: string,
  decision: ApprovalDecision
): Promise<TurnResult> {
  let r: Response
  try {
    r = await fetch(`${baseUrl}/api/approve/${reqId}`, {
      method: 'POST',
      headers: { ...authHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify({ decision })
    })
  } catch {
    return { ok: false, code: 0, detail: CONNECT_FAIL_DETAIL }
  }
  if (r.ok) return { ok: true }
  return { ok: false, code: r.status, detail: await readDetail(r, `HTTP ${r.status}`) }
}

/** POST /api/cancel 空 body；fetch reject 映射进联合（postTurn 同法——
 *  调用方 Composer 是 void 调用，上抛=unhandled rejection 静默失败） */
export async function cancelTurn(): Promise<TurnResult> {
  let r: Response
  try {
    r = await fetch(`${baseUrl}/api/cancel`, {
      method: 'POST',
      headers: { ...authHeaders() }
    })
  } catch {
    return { ok: false, code: 0, detail: CONNECT_FAIL_DETAIL }
  }
  if (r.ok) return { ok: true }
  return { ok: false, code: r.status, detail: await readDetail(r, `HTTP ${r.status}`) }
}

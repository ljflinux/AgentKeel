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
  const r = await fetch(`${baseUrl}/api/turn`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  })
  if (r.status === 202) return { ok: true }
  return {
    ok: false,
    code: r.status,
    // 422 用服务端 detail（下拉挡不住的 API 直发兜底）；409 M1 语义保留
    detail: await readDetail(r, `HTTP ${r.status}`)
  }
}

export async function getState(): Promise<StateSnapshot> {
  const r = await fetch(`${baseUrl}/api/state`)
  if (!r.ok) throw new Error(`GET /api/state -> ${r.status}`)
  return (await r.json()) as StateSnapshot
}

export type ApprovalDecision = 'allow' | 'deny' | 'allow_all'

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

export async function cancelTurn(): Promise<void> {
  await fetch(`${baseUrl}/api/cancel`, { method: 'POST' })
}

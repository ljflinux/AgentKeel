import type { EventEnvelope } from '../../../shared/types'
import { getBaseUrl, getAuthToken } from './client'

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
  // 原生 EventSource 不能设自定义 header——token 走 query（spec §6.1）
  const tokenQs = getAuthToken()
    ? `?token=${encodeURIComponent(getAuthToken())}`
    : ''
  const source = new EventSource(`${getBaseUrl()}/api/events${tokenQs}`)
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

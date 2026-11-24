import { afterEach, describe, expect, it, vi } from 'vitest'
import { connectEvents } from './sse'
import { setAuthToken, setSidecarPort } from './client'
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

afterEach(() => {
  setAuthToken('')
  vi.unstubAllGlobals()
})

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

  it('setAuthToken 后 EventSource URL 拼 ?token=（原生 ES 不能设 header）', () => {
    setSidecarPort(49152)
    setAuthToken('t'.repeat(64))
    vi.stubGlobal('EventSource', FakeEventSource)
    connectEvents(() => {}, () => {})
    expect(FakeEventSource.last!.url).toBe(
      `http://127.0.0.1:49152/api/events?token=${'t'.repeat(64)}`
    )
  })
})

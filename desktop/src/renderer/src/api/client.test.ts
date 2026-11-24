import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  approve,
  cancelTurn,
  getState,
  postTurn,
  setAuthToken,
  setSidecarPort
} from './client'

afterEach(() => {
  setAuthToken('')
  vi.unstubAllGlobals()
})

describe('api/client', () => {
  it('postTurn 202 → ok:true，请求体含可选 override 字段', async () => {
    setSidecarPort(49152)
    const fetchMock = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) =>
      new Response(null, { status: 202 }))
    vi.stubGlobal('fetch', fetchMock)
    const r = await postTurn({
      message: '干活',
      attachments: ['D:\\a.py'],
      route_mode: 'plan',
      profile: 'glm'
    })
    expect(r).toEqual({ ok: true })
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:49152/api/turn',
      expect.objectContaining({
        method: 'POST',
        body: expect.stringContaining('"route_mode":"plan"')
      })
    )
  })

  it('postTurn 422 提取 detail（服务端 422 语义，spec §4 增量 #2）', async () => {
    setSidecarPort(49152)
    vi.stubGlobal('fetch', vi.fn(async () =>
      new Response(JSON.stringify({ detail: 'route_mode 只许 auto/react/plan' }),
        { status: 422 })))
    const r = await postTurn({ message: 'x', route_mode: 'bogus' })
    expect(r).toEqual({
      ok: false,
      code: 422,
      detail: 'route_mode 只许 auto/react/plan'
    })
  })

  it('postTurn 409 非 JSON detail 兜底 HTTP 码（busy 双保险）', async () => {
    setSidecarPort(49152)
    vi.stubGlobal('fetch', vi.fn(async () => new Response('busy', { status: 409 })))
    const r = await postTurn({ message: 'x' })
    expect(r).toEqual({ ok: false, code: 409, detail: 'HTTP 409' })
  })

  it('getState 非 200 抛错；200 返回投影', async () => {
    setSidecarPort(49152)
    const snap = { busy: false, history: [], route_mode: 'auto',
      profile: 'glm', cum_prompt: 0, cum_completion: 0,
      route_modes: ['auto', 'react', 'plan'],
      available_profiles: ['glm'], pending_approval: null }
    vi.stubGlobal('fetch', vi.fn(async () =>
      new Response(JSON.stringify(snap), { status: 200 })))
    expect(await getState()).toMatchObject({ route_mode: 'auto' })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 500 })))
    await expect(getState()).rejects.toThrow(/500/)
  })

  it('approve 序列化 decision；cancelTurn POST 空 body', async () => {
    setSidecarPort(49152)
    const fetchMock = vi.fn(async () => new Response(null, { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    await approve('r1', 'allow_all')
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:49152/api/approve/r1',
      expect.objectContaining({ body: expect.stringContaining('allow_all') })
    )
    await cancelTurn()
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:49152/api/cancel',
      expect.objectContaining({ method: 'POST' })
    )
  })

  it('setAuthToken 后 fetch 带 Authorization Bearer（spec §6.1）', async () => {
    setSidecarPort(49152)
    setAuthToken('t'.repeat(64))
    const fetchMock = vi.fn(
      async (_url: RequestInfo | URL, init?: RequestInit) =>
        new Response(null, { status: 202 })
    )
    vi.stubGlobal('fetch', fetchMock)
    await postTurn({ message: 'x' })
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit
    expect((init.headers as Record<string, string>).Authorization).toBe(
      `Bearer ${'t'.repeat(64)}`
    )
  })
})

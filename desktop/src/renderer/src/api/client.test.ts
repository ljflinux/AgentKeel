import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  activateSession,
  approve,
  cancelTurn,
  createSession,
  deleteSession,
  getState,
  getSessions,
  getWorkspaceFile,
  getWorkspaceTree,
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

  // ── M2 sessions/workspace（spec §4.1） ──────────────────────────
  it('getSessions/createSession/activateSession/deleteSession 端点与载荷', async () => {
    setSidecarPort(49152)
    const snap = { sessions: [{ session_id: 'a', title: 'A', created_at: '',
      updated_at: '', busy: false }], active_id: 'a' }
    const fetchMock = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const u = String(url)
      if (u.endsWith('/api/sessions') && init?.method === 'POST')
        return new Response(JSON.stringify({ session_id: 'b', title: '新会话',
          created_at: '', updated_at: '', busy: false }), { status: 201 })
      return new Response(JSON.stringify(snap), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchMock)
    expect(await getSessions()).toEqual(snap)
    expect(await createSession()).toMatchObject({ session_id: 'b' })
    await activateSession('b')
    await deleteSession('b')
    const calls = fetchMock.mock.calls.map((c) => `${c[1]?.method ?? 'GET'} ${c[0]}`)
    expect(calls).toContain('POST http://127.0.0.1:49152/api/sessions')
    expect(calls).toContain('POST http://127.0.0.1:49152/api/sessions/b/activate')
    expect(calls).toContain('DELETE http://127.0.0.1:49152/api/sessions/b')
  })

  it('getState 可带 session_id；getWorkspaceTree/file 参数与类型', async () => {
    setSidecarPort(49152)
    const fetchMock = vi.fn(async (url: RequestInfo | URL) =>
      new Response(JSON.stringify(
        String(url).includes('workspace/file')
          ? { path: 'a.md', content: 'x', truncated: false }
          : String(url).includes('workspace/tree')
            ? { root: '/', nodes: [], truncated: false }
            : { busy: false, history: [], route_mode: 'auto', profile: 'p',
                cum_prompt: 0, cum_completion: 0, route_modes: [],
                available_profiles: [], pending_approval: null,
                session_id: 'a', file_activity: [] }),
        { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    await getState('a')
    await getWorkspaceTree()
    const fp = await getWorkspaceFile('a.md')
    expect(fp).toEqual({ path: 'a.md', content: 'x', truncated: false })
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain('session_id=a')
  })

  it('鉴权：getSessions 携 Bearer header（setAuthToken 注入）', async () => {
    setSidecarPort(49152)
    setAuthToken('t'.repeat(64))
    const fetchMock = vi.fn(
      async (_url: RequestInfo | URL, init?: RequestInit) =>
        new Response(JSON.stringify({ sessions: [], active_id: '' }), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    await getSessions()
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit
    expect((init.headers as Record<string, string>).Authorization)
      .toBe(`Bearer ${'t'.repeat(64)}`)
  })
})

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { DesktopApi, EventEnvelope, SidecarStatus } from '../../../shared/types'
import { createAgentStore } from '../stores/agentStore'
import { useUiStore } from '../stores/uiStore'
import { ChatApp } from './ChatApp'

class FakeEventSource {
  static last: FakeEventSource | null = null
  closed = false
  private listeners = new Map<string, ((e: MessageEvent) => void)[]>()
  constructor(public url: string) {
    FakeEventSource.last = this
  }
  addEventListener(type: string, cb: (e: MessageEvent) => void): void {
    const arr = this.listeners.get(type) ?? []
    arr.push(cb)
    this.listeners.set(type, arr)
  }
  emit(type: string, env: EventEnvelope): void {
    for (const cb of this.listeners.get(type) ?? []) {
      cb({ data: JSON.stringify(env) } as MessageEvent)
    }
  }
  close(): void {
    this.closed = true
  }
}

const SNAP1 = {
  busy: false,
  history: [
    { role: 'user', content: '早前问题' },
    { role: 'assistant', content: '早前回答' }
  ],
  route_mode: 'auto',
  profile: 'glm',
  cum_prompt: 5,
  cum_completion: 7,
  route_modes: ['auto', 'react', 'plan'],
  available_profiles: ['glm'],
  pending_approval: null
}
const SNAP2 = { ...SNAP1, route_mode: 'react' }

afterEach(() => {
  cleanup()
  delete (window as { api?: unknown }).api
  vi.unstubAllGlobals()
})

describe('ChatApp 装配', () => {
  beforeEach(() => {
    window.api = {
      pickFiles: vi.fn(async () => []),
      getStatus: vi.fn(async () => null),
      // 契约要求返回退订函数——桩给 no-op（同 Composer.test 口径）
      onSidecar: (_cb: (s: SidecarStatus) => void): (() => void) => () => {},
      retrySidecar: vi.fn(async () => {}),
      getToken: vi.fn(async () => '')
    } as DesktopApi
  })

  it('mount：setSidecarPort 生效 + 初次 refreshState（徽章 + 历史重放）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const fetchMock = vi.fn(
      async (_url: RequestInfo | URL) =>
        new Response(JSON.stringify(SNAP1), { status: 200 })
    )
    vi.stubGlobal('fetch', fetchMock)
    render(<ChatApp store={createAgentStore()} port={49152} />)
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    expect(FakeEventSource.last!.closed).toBe(false)
    // baseUrl 生效的证据链：fetch URL 指向注入端口（getState 走 getBaseUrl）
    expect(String(fetchMock.mock.calls[0][0])).toContain(':49152')
    expect(await screen.findByText('范式 auto')).toBeTruthy()
    expect(await screen.findByText('早前问题')).toBeTruthy()
    expect(screen.getByText('档案 glm')).toBeTruthy()
    expect(screen.getByText('早前回答')).toBeTruthy()
  })

  it('SSE 接线：message_delta → applyEvent → 流式气泡渲染', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify(SNAP1), { status: 200 }))
    )
    render(<ChatApp store={createAgentStore()} port={49152} />)
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    // emit 包 act：帧驱动 setState 同步落盘后再断言（testing-library 的
    // auto-act 只包 render/userEvent，不包裸事件回调）
    act(() => {
      FakeEventSource.last!.emit('message_delta', {
        type: 'message_delta',
        seq: 1,
        ts: '',
        data: { text: '流式回答' }
      })
    })
    expect(await screen.findByText(/流式回答/)).toBeTruthy()
  })

  it('turn_done → needsRefresh 消费 → 二次 /api/state → 徽章更新', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(SNAP1), { status: 200 }))
      .mockResolvedValue(new Response(JSON.stringify(SNAP2), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    render(<ChatApp store={createAgentStore()} port={49152} />)
    expect(await screen.findByText('范式 auto')).toBeTruthy()
    act(() => {
      FakeEventSource.last!.emit('turn_done', {
        type: 'turn_done',
        seq: 2,
        ts: '',
        data: {}
      })
    })
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    expect(await screen.findByText('范式 react')).toBeTruthy()
  })

  it('turn_error → turnOverride 归零（不走 refreshState 链，徽章标注同步终局）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const fetchMock = vi.fn(
      async () => new Response(JSON.stringify(SNAP1), { status: 200 })
    )
    vi.stubGlobal('fetch', fetchMock)
    const store = createAgentStore()
    render(<ChatApp store={store} port={49152} />)
    // 先等初次 refreshState 落地再置 override——否则 refreshState 会把它
    // 先洗成 null，断言失去判别力（测不出特判的有无）
    await screen.findByText('范式 auto')
    store.setState({ turnOverride: { routeMode: 'plan' } })
    act(() => {
      FakeEventSource.last!.emit('turn_error', {
        type: 'turn_error',
        seq: 3,
        ts: '',
        data: { reason: 'boom' }
      })
    })
    expect(store.getState().turnOverride).toBeNull()
  })

  it('unmount：EventSource close（不泄漏连接）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify(SNAP1), { status: 200 }))
    )
    const { unmount } = render(<ChatApp store={createAgentStore()} port={49152} />)
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    unmount()
    expect(FakeEventSource.last!.closed).toBe(true)
  })

  it('getToken 非空 → EventSource URL 带 ?token=（token 先于连接）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify(SNAP1), { status: 200 }))
    )
    vi.mocked(window.api.getToken).mockResolvedValue('t'.repeat(64))
    render(<ChatApp store={createAgentStore()} port={49152} />)
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    expect(FakeEventSource.last!.url).toContain(`?token=${'t'.repeat(64)}`)
  })

  it('approve 非 2xx → sendError 显示 detail（审批失败收口）', async () => {
    useUiStore.setState({ sendError: '' }) // uiStore 模块级残留清零
    vi.stubGlobal('EventSource', FakeEventSource)
    const snap = {
      ...SNAP1,
      pending_approval: { req_id: 'r1', name: 'rm -rf', diff_preview: '- x' }
    }
    // 按 URL 分流：/api/approve 返 409，/api/state 正常投影
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL) => {
        if (String(url).includes('/api/approve/')) {
          return new Response(JSON.stringify({ detail: 'conflict' }), { status: 409 })
        }
        return new Response(JSON.stringify(snap), { status: 200 })
      })
    )
    render(<ChatApp store={createAgentStore()} port={49152} />)
    const user = userEvent.setup()
    // modal 随 refreshState 落 pendingApproval 后出现，「允许」name 完整
    // 匹配，不误中「本会话全允许」
    await user.click(await screen.findByRole('button', { name: '允许' }))
    expect(await screen.findByText(/审批提交失败：conflict/)).toBeTruthy()
  })
})

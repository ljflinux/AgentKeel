import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { DesktopApi, EventEnvelope, SidecarStatus } from '../../../shared/types'
import { createAgentStore } from '../stores/agentStore'
import { createSessionStore } from '../stores/sessionStore'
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
  pending_approval: null,
  session_id: 's1',
  file_activity: []
}
const SNAP2 = { ...SNAP1, route_mode: 'react' }

const SESSIONS1 = {
  sessions: [
    { session_id: 's1', title: '会话 1', created_at: '', updated_at: '', busy: false }
  ],
  active_id: 's1'
}

// T12 起 RightPanel mount 真实发起 /api/workspace/tree——必须按形状分流
// 回 TreeResponse：SNAP（StateSnapshot）是 200 而非 reject，`tree.nodes`
// 为 undefined 会让 TreeView 的 nodes.map 崩溃卸掉整棵树
const WORKSPACE_TREE = { root: '/', nodes: [], truncated: false }

/** M2 mount 同时打 /api/state 与 /api/sessions——按 URL 分流，
 *  防止 SNAP 形状灌进 setSessions 崩掉 SessionList */
function mockFetch(snap = SNAP1, sessions = SESSIONS1) {
  return vi.fn(async (url: RequestInfo | URL) => {
    const u = String(url)
    if (u.endsWith('/api/sessions'))
      return new Response(JSON.stringify(sessions), { status: 200 })
    if (u.includes('/api/workspace/'))
      return new Response(JSON.stringify(WORKSPACE_TREE), { status: 200 })
    return new Response(JSON.stringify(snap), { status: 200 })
  })
}

afterEach(() => {
  cleanup()
  delete (window as { api?: unknown }).api
  vi.unstubAllGlobals()
})

describe('ChatApp 装配', () => {
  beforeEach(() => {
    useUiStore.setState({ viewMode: 'chat', sendError: '' }) // M3 中栏视图复位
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
    const fetchMock = mockFetch()
    vi.stubGlobal('fetch', fetchMock)
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    expect(FakeEventSource.last!.closed).toBe(false)
    // baseUrl 生效的证据链：首个 fetch（T12 起是 RightPanel 的 tree 请求，
    // 子 effect 先于父组件异步续体发起；串行双载的 /api/sessions 随后）
    // URL 已指向注入端口
    expect(String(fetchMock.mock.calls[0][0])).toContain(':49152')
    expect(await screen.findByText('范式 auto')).toBeTruthy()
    expect(await screen.findByText('早前问题')).toBeTruthy()
    expect(screen.getByText('档案 glm')).toBeTruthy()
    expect(screen.getByText('早前回答')).toBeTruthy()
  })

  it('SSE 接线：message_delta → applyEvent → 流式气泡渲染', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal('fetch', mockFetch())
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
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
    let stateCalls = 0
    const fetchMock = vi.fn(async (url: RequestInfo | URL) => {
      const u = String(url)
      if (u.endsWith('/api/sessions'))
        return new Response(JSON.stringify(SESSIONS1), { status: 200 })
      // workspace 分流在计数前：RightPanel 的树请求不得吃掉 stateCalls===1
      if (u.includes('/api/workspace/'))
        return new Response(JSON.stringify(WORKSPACE_TREE), { status: 200 })
      stateCalls += 1
      return new Response(
        JSON.stringify(stateCalls === 1 ? SNAP1 : SNAP2), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchMock)
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    expect(await screen.findByText('范式 auto')).toBeTruthy()
    act(() => {
      FakeEventSource.last!.emit('turn_done', {
        type: 'turn_done',
        seq: 2,
        ts: '',
        data: {}
      })
    })
    await vi.waitFor(() => expect(stateCalls).toBe(2))
    expect(await screen.findByText('范式 react')).toBeTruthy()
  })

  it('turn_error → turnOverride 归零（不走 refreshState 链，徽章标注同步终局）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal('fetch', mockFetch())
    const store = createAgentStore()
    render(<ChatApp store={store} sessionStore={createSessionStore()}
                    port={49152} />)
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
    vi.stubGlobal('fetch', mockFetch())
    const { unmount } = render(
      <ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
               port={49152} />)
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    unmount()
    expect(FakeEventSource.last!.closed).toBe(true)
  })

  it('getToken 非空 → EventSource URL 带 ?token=（token 先于连接）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal('fetch', mockFetch())
    vi.mocked(window.api.getToken).mockResolvedValue('t'.repeat(64))
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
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
    // 按 URL 分流：/api/approve 返 409，/api/state 正常投影，
    // /api/sessions 返快照（M2 mount 双初载都要喂），/api/workspace/* 返
    // 合法树（T12 起 RightPanel mount 真实打树端点，见 WORKSPACE_TREE 注）
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: RequestInfo | URL) => {
        const u = String(url)
        if (u.endsWith('/api/sessions'))
          return new Response(JSON.stringify(SESSIONS1), { status: 200 })
        if (u.includes('/api/workspace/'))
          return new Response(JSON.stringify(WORKSPACE_TREE), { status: 200 })
        if (u.includes('/api/approve/')) {
          return new Response(JSON.stringify({ detail: 'conflict' }), { status: 409 })
        }
        return new Response(JSON.stringify(snap), { status: 200 })
      })
    )
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    const user = userEvent.setup()
    // modal 随 refreshState 落 sessionStore.pending 后出现，「允许」name
    // 完整匹配，不误中「本会话全允许」
    await user.click(await screen.findByRole('button', { name: '允许' }))
    expect(await screen.findByText(/审批提交失败：conflict/)).toBeTruthy()
  })

  it('M2 切换：A 切 B 切 A，卡片视图整组恢复（timeline+tools+plan 同行）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const stateA = { ...SNAP1, session_id: 'sA', file_activity: [] }
    const stateB = { ...SNAP1, session_id: 'sB', file_activity: [] }
    const sessionsSnap = {
      sessions: [
        { session_id: 'sA', title: '会话 A', created_at: '', updated_at: '', busy: false },
        { session_id: 'sB', title: '会话 B', created_at: '', updated_at: '', busy: false }
      ],
      active_id: 'sA'
    }
    // mock 贴真实服务端语义：activate 改服务端活跃态，/api/sessions 投影
    // 跟随。静态 active_id 会让 switchTo 尾部 in-flight refreshSessions
    // 回包把本地 setActive 拉回旧值 → 下次 switchTo 因 sid===activeId 早退
    let activeNow = 'sA'
    const fetchMock = vi.fn(async (url: RequestInfo | URL) => {
      const u = String(url)
      if (u.endsWith('/api/sessions'))
        return new Response(
          JSON.stringify({ ...sessionsSnap, active_id: activeNow }),
          { status: 200 })
      if (u.includes('/api/workspace/'))
        return new Response(JSON.stringify(WORKSPACE_TREE), { status: 200 })
      if (u.includes('/activate')) {
        activeNow = u.includes('sB') ? 'sB' : 'sA'
        return new Response(null, { status: 204 })
      }
      if (u.includes('session_id=sB'))
        return new Response(JSON.stringify(stateB), { status: 200 })
      return new Response(JSON.stringify(stateA), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchMock)
    const store = createAgentStore()
    render(<ChatApp store={store} sessionStore={createSessionStore()}
                    port={49152} />)
    // sessions 快照已落地。within(nav) 窄化必选：'会话 A' 同时出现在左栏
    // 列表与 TitleBar 会话标题两处——裸 findByText 多命中直接抛错
    await within(screen.getByRole('navigation')).findByText('会话 A')
    // 串行双载下 state 晚于 sessions 落地——等初载重放渲染再推事件，
    // 否则守卫放行的合法 state 回包会把 emit 进来的工具卡洗掉
    await screen.findByText('早前问题')

    // A 活跃态推一帧工具事件（带 session_id，活跃 → 进时间线）
    act(() => {
      FakeEventSource.last!.emit('tool_call_started', {
        type: 'tool_call_started', seq: 1, ts: '',
        data: { call_index: 1, name: 'write_file',
                arguments: { path: 'a.txt' }, session_id: 'sA' }
      })
    })
    expect(store.getState().timeline.some((t) => t.kind === 'tool')).toBe(true)

    // 切到 B：A 视图 stow → activate → refreshState(B)
    fireEvent.click(
      within(screen.getByRole('navigation')).getByText('会话 B'))
    await vi.waitFor(() => {
      expect(store.getState().timeline.some((t) => t.kind === 'tool'))
        .toBe(false)
    })

    // 切回 A：缓存命中且不脏 → 整组灌回，工具卡载荷同行（串线钉死断言）
    fireEvent.click(
      within(screen.getByRole('navigation')).getByText('会话 A'))
    await vi.waitFor(() => {
      expect(store.getState().timeline.some((t) => t.kind === 'tool'))
        .toBe(true)
    })
    const tool = store.getState().timeline.find((t) => t.kind === 'tool')
    const idx = tool && 'callIndex' in tool ? tool.callIndex : -1
    expect(store.getState().tools[idx]?.name).toBe('write_file')
  })

  it('世代守卫：初载慢回包晚到，不覆盖已切换的 B 视图', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const stateA = { ...SNAP1, session_id: 'sA', file_activity: [] }
    const stateB = {
      ...SNAP1, session_id: 'sB', file_activity: [],
      history: [
        { role: 'user', content: 'B 的提问' },
        { role: 'assistant', content: 'B 的回答' }
      ]
    }
    const sessionsSnap = {
      sessions: [
        { session_id: 'sA', title: '会话 A', created_at: '', updated_at: '', busy: false },
        { session_id: 'sB', title: '会话 B', created_at: '', updated_at: '', busy: false }
      ],
      active_id: 'sA'
    }
    // mock 贴真实服务端语义（同 M2 切换用例）：activate 改服务端活跃态
    let activeNow = 'sA'
    let stateCalls = 0
    const fetchMock = vi.fn(async (url: RequestInfo | URL) => {
      const u = String(url)
      if (u.endsWith('/api/sessions'))
        return new Response(
          JSON.stringify({ ...sessionsSnap, active_id: activeNow }),
          { status: 200 })
      if (u.includes('/api/workspace/'))
        return new Response(JSON.stringify(WORKSPACE_TREE), { status: 200 })
      if (u.includes('/activate')) {
        activeNow = u.includes('sB') ? 'sB' : 'sA'
        return new Response(null, { status: 204 })
      }
      // workspace 分流在计数前：RightPanel 的树请求不得吃掉 stateCalls===1
      // 的慢回包（吃了则初载 state 变即时回包，竞态设计失效）
      stateCalls += 1
      if (stateCalls === 1) {
        // 初载 /api/state（串行双载下发起时 sid='sA'）拖 50ms——
        // 制造「回包晚到」竞态窗口
        return new Promise((resolve) => setTimeout(
          () => resolve(new Response(JSON.stringify(stateA), { status: 200 })), 50))
      }
      return new Response(JSON.stringify(stateB), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchMock)
    const store = createAgentStore()
    render(<ChatApp store={store} sessionStore={createSessionStore()}
                    port={49152} />)
    await within(screen.getByRole('navigation')).findByText('会话 A')

    // 窗口期内切到 B：B 的 /api/state 即时回包先落
    fireEvent.click(
      within(screen.getByRole('navigation')).getByText('会话 B'))
    await vi.waitFor(() => {
      const at = store.getState().timeline.find(
        (t) => t.kind === 'message' && !t.streaming)
      expect(at && 'content' in at && at.content === 'B 的提问').toBe(true)
    })

    // 放行 A 的慢回包：发起时 sid='sA'，现值 'sB'——守卫应整包丢弃
    await new Promise((resolve) => setTimeout(resolve, 80))
    const contents = store.getState().timeline
      .filter((t) => t.kind === 'message' && !t.streaming)
      .map((t) => ('content' in t ? t.content : ''))
    expect(contents).toContain('B 的提问')
    expect(contents).not.toContain('早前问题')
  })

  it('世代守卫：无点击变体——初载慢回包放行后首屏渲染活跃会话历史', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    let stateCalls = 0
    vi.stubGlobal('fetch', vi.fn(async (url: RequestInfo | URL) => {
      const u = String(url)
      if (u.endsWith('/api/sessions'))
        return new Response(JSON.stringify(SESSIONS1), { status: 200 })
      // workspace 分流在计数前：RightPanel 的树请求不得吃掉 stateCalls===1
      if (u.includes('/api/workspace/'))
        return new Response(JSON.stringify(WORKSPACE_TREE), { status: 200 })
      stateCalls += 1
      if (stateCalls === 1) {
        // 初载拖 50ms：sessions（即时回包）先落翻正 activeId='s1'，state
        // 晚到——若双初载并行发起，state 按旧值 '' 判代被守卫误杀 → 空首屏
        return new Promise((resolve) => setTimeout(
          () => resolve(new Response(JSON.stringify(SNAP1), { status: 200 })), 50))
      }
      return new Response(JSON.stringify(SNAP1), { status: 200 })
    }))
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    // 期间零点击：串行双载下 state 自带正确 sid 守卫放行 → 历史渲染；
    // 守卫误杀则 timeline 全空，此断言超时红
    expect(await screen.findByText('早前问题')).toBeTruthy()
    expect(screen.getByText('早前回答')).toBeTruthy()
  })

  it('M2 审批全局化：背景会话审批帧 → 模态弹出 + 来源标注；resolved 关闭', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const stateA = { ...SNAP1, session_id: 'sA', file_activity: [],
                     pending_approval: null }
    const sessionsSnap = {
      sessions: [
        { session_id: 'sA', title: '会话 A', created_at: '', updated_at: '', busy: false },
        { session_id: 'sB', title: '会话 B', created_at: '', updated_at: '', busy: false }
      ],
      active_id: 'sA'
    }
    vi.stubGlobal('fetch', vi.fn(async (url: RequestInfo | URL) => {
      const u = String(url)
      if (u.includes('/api/workspace/'))
        return new Response(JSON.stringify(WORKSPACE_TREE), { status: 200 })
      return new Response(JSON.stringify(
        u.endsWith('/api/sessions') ? sessionsSnap : stateA), { status: 200 })
    }))
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    // within(nav) 窄化：'会话 A' 同时出现在左栏列表与 TitleBar 会话标题两处
    await within(screen.getByRole('navigation')).findByText('会话 A')
    act(() => {
      FakeEventSource.last!.emit('approval_requested', {
        type: 'approval_requested', seq: 1, ts: '',
        data: { req_id: 'r1', name: 'write_file', diff_preview: '--- a',
                session_id: 'sB' }
      })
    })
    expect(await screen.findByText(/来自会话：会话 B/)).toBeTruthy()
    act(() => {
      FakeEventSource.last!.emit('approval_resolved', {
        type: 'approval_resolved', seq: 2, ts: '', data: { session_id: 'sB' }
      })
    })
    expect(screen.queryByText(/来自会话：会话 B/)).toBeNull()
  })

  it('终审 I-1 回归：审批挂起中切到无缓存会话，模态不被误清且 resolved 仍可清', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const stateA = { ...SNAP1, session_id: 'sA', file_activity: [],
                     pending_approval: null }
    // sC 快照：pending_approval=null（审批 owner 是 B，投影按 owner 门返回空）
    const stateC = { ...SNAP1, session_id: 'sC', file_activity: [],
                     pending_approval: null, history: [] }
    const sessionsSnap = {
      sessions: [
        { session_id: 'sA', title: '会话 A', created_at: '', updated_at: '', busy: false },
        { session_id: 'sB', title: '会话 B', created_at: '', updated_at: '', busy: false },
        { session_id: 'sC', title: '会话 C', created_at: '', updated_at: '', busy: false }
      ],
      active_id: 'sA'
    }
    // mock 贴真实服务端语义（同「M2 切换」用例）：activate 改服务端活跃态；
    // /api/state 按 session_id query 分流 sA/sC 返回不同快照——sC 的投影
    // 无审批正是终审指出的误清触发条件
    let activeNow = 'sA'
    vi.stubGlobal('fetch', vi.fn(async (url: RequestInfo | URL) => {
      const u = String(url)
      if (u.endsWith('/api/sessions'))
        return new Response(
          JSON.stringify({ ...sessionsSnap, active_id: activeNow }),
          { status: 200 })
      if (u.includes('/api/workspace/'))
        return new Response(JSON.stringify(WORKSPACE_TREE), { status: 200 })
      if (u.includes('/activate')) {
        activeNow = u.includes('sC') ? 'sC' : 'sA'
        return new Response(null, { status: 204 })
      }
      if (u.includes('session_id=sC'))
        return new Response(JSON.stringify(stateC), { status: 200 })
      return new Response(JSON.stringify(stateA), { status: 200 })
    }))
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    await within(screen.getByRole('navigation')).findByText('会话 A')
    await screen.findByText('早前问题')

    // 会话 B 的 turn 触发审批：SSE 帧（审批全局事件，不经跨会话过滤）→
    // pending = {sid: sB}，模态弹出
    act(() => {
      FakeEventSource.last!.emit('approval_requested', {
        type: 'approval_requested', seq: 1, ts: '',
        data: { req_id: 'r1', name: 'write_file', diff_preview: '--- a',
                session_id: 'sB' }
      })
    })
    expect(await screen.findByText(/来自会话：会话 B/)).toBeTruthy()

    // 切到本进程从未打开过的会话 C（sessions 列表有它、sessionStore 无
    // stow 缓存 → switchTo 走 refreshState 全量重建分支）。收窄前这里
    // 无条件 clearPending() 把 sB 的挂起审批清掉——模态必须仍在；
    // 等 sA 历史被 C 的空快照洗掉 = refreshState 的 pending 分支已执行
    // （分支在 store.setState 之前，此断言同时钉住时序）
    fireEvent.click(
      within(screen.getByRole('navigation')).getByText('会话 C'))
    await vi.waitFor(() => {
      expect(screen.queryByText('早前问题')).toBeNull()
    })
    expect(screen.queryByText(/来自会话：会话 B/)).toBeTruthy()

    // 正向清零路径不受收窄影响：决议帧照常清掉模态
    act(() => {
      FakeEventSource.last!.emit('approval_resolved', {
        type: 'approval_resolved', seq: 2, ts: '', data: { session_id: 'sB' }
      })
    })
    expect(screen.queryByText(/来自会话：会话 B/)).toBeNull()
  })

  it('竞态回归：turn_started 先于 202 落位，用户气泡仍插在流式槽之前', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    // /api/turn 用可控 promise 扣住 202 回包，复现「turn_started SSE 帧
    // 先到、202 HTTP 后到」的回环竞态窗口（live 验收缺陷 ④ 真实时序）
    let release202: ((r: Response) => void) | null = null
    const held202 = new Promise<Response>((resolve) => { release202 = resolve })
    vi.stubGlobal('fetch', vi.fn(async (url: RequestInfo | URL) => {
      const u = String(url)
      if (u.endsWith('/api/sessions'))
        return new Response(JSON.stringify(SESSIONS1), { status: 200 })
      if (u.includes('/api/workspace/'))
        return new Response(JSON.stringify(WORKSPACE_TREE), { status: 200 })
      if (u.endsWith('/api/turn')) return held202
      return new Response(JSON.stringify(SNAP1), { status: 200 })
    }))
    const store = createAgentStore()
    render(<ChatApp store={store} sessionStore={createSessionStore()}
                    port={49152} />)
    // 初载历史落地后再发送，防在飞 refreshState 回包把竞态现场洗掉
    await screen.findByText('早前问题')
    const user = userEvent.setup()
    await user.type(screen.getByRole('textbox'), '新问题')
    await user.type(screen.getByRole('textbox'), '{Enter}')
    // 202 resolve 之前先投递 turn_started → 流式槽已入列尾
    act(() => {
      FakeEventSource.last!.emit('turn_started', {
        type: 'turn_started', seq: 1, ts: '', data: { session_id: 's1' }
      })
    })
    await vi.waitFor(() => {
      expect(store.getState().timeline.some(
        (t) => t.kind === 'message' && t.streaming)).toBe(true)
    })
    // 放行 202：乐观插入必须落在末尾流式槽之前——修复前无条件追加会
    // 排到流式槽之后（回答显示在问题上面），turn_done 重建再「跳」回
    release202!(new Response(null, { status: 202 }))
    await vi.waitFor(() => {
      const tl = store.getState().timeline
      const userAt = tl.findIndex((t) => t.kind === 'message' && !t.streaming &&
        'content' in t && t.content === '新问题')
      const slotAt = tl.findIndex((t) => t.kind === 'message' && t.streaming)
      expect(userAt).toBeGreaterThan(-1)
      expect(slotAt).toBe(userAt + 1)
    })
    expect(store.getState().busy).toBe(true)
  })

  it('M3 欢迎态：空 timeline 渲染 hero；有内容切回对话流（spec §2.1）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal('fetch', mockFetch({ ...SNAP1, history: [] }))
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    expect(await screen.findByText('你好，今天要做点什么？')).toBeTruthy()
    expect(screen.getByRole('textbox')).toBeTruthy() // hero composer 可输入
    expect(screen.queryByText('早前问题')).toBeNull()
    // delta 进流式槽 → timeline 非空 → hero 隐、对话流现
    act(() => {
      FakeEventSource.last!.emit('message_delta', {
        type: 'message_delta', seq: 1, ts: '', data: { text: '开始回答' }
      })
    })
    expect(await screen.findByText('开始回答')).toBeTruthy()
    expect(screen.queryByText('你好，今天要做点什么？')).toBeNull()
    // 首发送焦点续接（M3 评审补强）：hero 卸载后焦点交回 dock 输入框
    expect(document.activeElement?.tagName).toBe('TEXTAREA')
  })

  it('M3 hero 发送链：hero 输入回车 → 乐观 user 气泡入 timeline、hero 退场 dock 现身', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    // /api/turn 显式 202 空回包（贴真实服务端语义，同竞态用例口径）：
    // send 的乐观插入与 busy 置真都走 r.ok 分支
    vi.stubGlobal('fetch', vi.fn(async (url: RequestInfo | URL) => {
      const u = String(url)
      if (u.endsWith('/api/sessions'))
        return new Response(JSON.stringify(SESSIONS1), { status: 200 })
      if (u.includes('/api/workspace/'))
        return new Response(JSON.stringify(WORKSPACE_TREE), { status: 200 })
      if (u.endsWith('/api/turn')) return new Response(null, { status: 202 })
      return new Response(JSON.stringify({ ...SNAP1, history: [] }), { status: 200 })
    }))
    const store = createAgentStore()
    render(<ChatApp store={store} sessionStore={createSessionStore()}
                    port={49152} />)
    // 空快照初载 → 欢迎态 hero（此刻 hero composer 是唯一 textbox）
    expect(await screen.findByText('你好，今天要做点什么？')).toBeTruthy()
    const user = userEvent.setup()
    await user.type(screen.getByRole('textbox'), 'hero 首问')
    await user.type(screen.getByRole('textbox'), '{Enter}')
    // 乐观插入：202 即入 timeline（不等 turn_started，与 dock 链路同一 send()）
    await vi.waitFor(() => {
      expect(store.getState().timeline.some(
        (t) => t.kind === 'message' && !t.streaming &&
          'content' in t && t.content === 'hero 首问')).toBe(true)
    })
    // timelineEmpty 翻假 → hero 退场、user 气泡上屏、dock composer 挂载
    expect(screen.queryByText('你好，今天要做点什么？')).toBeNull()
    expect(screen.getByText('hero 首问')).toBeTruthy()
    expect(document.querySelector('.hero-composer')).toBeNull()
    expect(document.querySelector('.composer:not(.hero-composer)')).not.toBeNull()
    // 首发送焦点续接（spec §2.1）：焦点落 dock 输入框
    expect(document.activeElement?.tagName).toBe('TEXTAREA')
  })

  it('M3 hero 反向：有内容会话切到空会话 → hero 重现、dock 退场', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const stateA = { ...SNAP1, session_id: 'sA', file_activity: [] }
    const stateB = { ...SNAP1, session_id: 'sB', file_activity: [], history: [] }
    const sessionsSnap = {
      sessions: [
        { session_id: 'sA', title: '会话 A', created_at: '', updated_at: '', busy: false },
        { session_id: 'sB', title: '会话 B', created_at: '', updated_at: '', busy: false }
      ],
      active_id: 'sA'
    }
    // mock 贴真实服务端语义（同「M2 切换」用例）：activate 改服务端活跃态；
    // /api/state 按 session_id query 分流，B 带空历史
    let activeNow = 'sA'
    vi.stubGlobal('fetch', vi.fn(async (url: RequestInfo | URL) => {
      const u = String(url)
      if (u.endsWith('/api/sessions'))
        return new Response(
          JSON.stringify({ ...sessionsSnap, active_id: activeNow }),
          { status: 200 })
      if (u.includes('/api/workspace/'))
        return new Response(JSON.stringify(WORKSPACE_TREE), { status: 200 })
      if (u.includes('/activate')) {
        activeNow = u.includes('sB') ? 'sB' : 'sA'
        return new Response(null, { status: 204 })
      }
      if (u.includes('session_id=sB'))
        return new Response(JSON.stringify(stateB), { status: 200 })
      return new Response(JSON.stringify(stateA), { status: 200 })
    }))
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    await within(screen.getByRole('navigation')).findByText('会话 A')
    await screen.findByText('早前问题') // A 有内容 → 对话流（非 hero）
    // 切到空会话 B：无缓存走 refreshState 全量重建 → timeline 清空
    fireEvent.click(
      within(screen.getByRole('navigation')).getByText('会话 B'))
    expect(await screen.findByText('你好，今天要做点什么？')).toBeTruthy()
    expect(screen.queryByText('早前问题')).toBeNull()
    expect(document.querySelector('.hero-composer')).not.toBeNull()
    expect(document.querySelector('.composer:not(.hero-composer)')).toBeNull()
  })

  it('M3 技能页：菜单进入 → 中栏替换、左右栏保留；Esc 回对话（spec §3.3）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal('fetch', mockFetch())
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    await within(screen.getByRole('navigation')).findByText('会话 1')
    await screen.findByText('早前问题')
    fireEvent.click(screen.getByRole('button', { name: 'AgentKeel 菜单' }))
    fireEvent.click(screen.getByRole('menuitem', { name: /技能与连接器/ }))
    expect(await screen.findByTestId('skills-page')).toBeTruthy()
    expect(screen.queryByText('早前问题')).toBeNull() // 中栏已替换
    expect(screen.getByRole('navigation')).toBeTruthy() // 左栏保留
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(await screen.findByText('早前问题')).toBeTruthy() // 回对话流
  })

  it('M3 busy 时技能与连接器入口置灰（agentStore busy 直通菜单）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal('fetch', mockFetch({ ...SNAP1, busy: true }))
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    await within(screen.getByRole('navigation')).findByText('会话 1')
    await screen.findByText('早前问题') // busy 随 refreshState 到位后再点菜单
    fireEvent.click(screen.getByRole('button', { name: 'AgentKeel 菜单' }))
    expect((screen.getByRole('menuitem', { name: /技能与连接器/ }) as HTMLButtonElement)
      .disabled).toBe(true)
  })
})

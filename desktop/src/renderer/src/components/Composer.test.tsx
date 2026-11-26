import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { DesktopApi, SidecarStatus } from '../../../shared/types'
import { createAgentStore } from '../stores/agentStore'
import { createSessionStore } from '../stores/sessionStore'
import { useUiStore } from '../stores/uiStore'
import { postTurn, cancelTurn } from '../api/client'
import { Composer } from './Composer'

// mock 而非 stub fetch：send 的 payload 组装逻辑（附件/override 条件键）
// 是本任务核心——在 api 边界断言比在 fetch 边界更贴近被测物
vi.mock('../api/client', () => ({
  postTurn: vi.fn(),
  cancelTurn: vi.fn()
}))
const postTurnMock = vi.mocked(postTurn)
const cancelTurnMock = vi.mocked(cancelTurn)

// 每用例新建会话档防串染（与 ChatApp.test 同纪律）；草稿 per-session，
// 组件默认读 activeId 会话的键——档内预置活跃 's1'
let ss: ReturnType<typeof createSessionStore>

beforeEach(() => {
  postTurnMock.mockReset()
  postTurnMock.mockResolvedValue({ ok: true })
  cancelTurnMock.mockReset()
  cancelTurnMock.mockResolvedValue({ ok: true })
  ss = createSessionStore()
  ss.getState().setActive('s1')
  useUiStore.setState({
    attachments: [],
    routeMode: '',
    profile: '',
    followBottom: true,
    sendError: ''
  })
  window.api = {
    pickFiles: vi.fn(async () => []),
    getStatus: vi.fn(async () => null),
    // 契约要求返回退订函数（评审修复 I2）——桩给 no-op 即可
    onSidecar: (_cb: (s: SidecarStatus) => void): (() => void) => () => {},
    retrySidecar: vi.fn(async () => {}),
    getToken: vi.fn(async () => 't'.repeat(64))
  } as DesktopApi
})

afterEach(() => {
  cleanup()
  delete (window as { api?: unknown }).api
  vi.unstubAllGlobals()
})

describe('Composer', () => {
  it('空 draft 发送禁用；输入后启用；三件套元素齐', async () => {
    render(<Composer store={createAgentStore()} sessionStore={ss} />)
    const send = screen.getByRole('button', { name: '发送' }) as HTMLButtonElement
    expect(send.disabled).toBe(true)
    expect(screen.getByRole('button', { name: '添加附件' })).toBeTruthy()
    expect(screen.getByRole('button', { name: /模式：/ })).toBeTruthy()
    expect(screen.getByRole('button', { name: /模型：/ })).toBeTruthy()
    await userEvent.setup().type(screen.getByRole('textbox'), 'hi')
    expect(send.disabled).toBe(false)
  })

  it('添加附件按钮 → pickFiles → chip 显示 basename；× 删除', async () => {
    vi.mocked(window.api.pickFiles).mockResolvedValue([
      'D:\\a\\b.py',
      '/tmp/note.md'
    ])
    render(<Composer store={createAgentStore()} sessionStore={ss} />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: '添加附件' }))
    await user.click(await screen.findByRole('menuitem', { name: '添加文件…' }))
    expect(await screen.findByText('b.py')).toBeTruthy()
    expect(screen.getByText('note.md')).toBeTruthy()
    await user.click(screen.getByRole('button', { name: '移除 b.py' }))
    expect(screen.queryByText('b.py')).toBeNull()
    expect(screen.getByText('note.md')).toBeTruthy()
  })

  it('Enter 发送：payload 带附件与 override；气泡提前入 timeline；draft 清空', async () => {
    const store = createAgentStore()
    store.setState({
      selectorLists: {
        routeModes: ['auto', 'react', 'plan'],
        availableProfiles: ['glm', 'b']
      }
    })
    const user = userEvent.setup()
    render(<Composer store={store} sessionStore={ss} />)
    await user.type(screen.getByRole('textbox'), '干活')
    await user.click(screen.getByRole('button', { name: '模式：跟随全局' }))
    await user.click(await screen.findByRole('menuitemradio', { name: 'plan' }))
    expect(screen.queryByTestId('mode-menu')).toBeNull()
    await user.click(screen.getByRole('button', { name: '模型：跟随全局' }))
    await user.click(await screen.findByRole('menuitemradio', { name: 'glm' }))
    useUiStore.getState().addAttachments(['D:\\a.py'])
    await user.type(screen.getByRole('textbox'), '{Enter}')
    await vi.waitFor(() => {
      expect(postTurnMock).toHaveBeenCalledWith({
        message: '干活',
        attachments: ['D:\\a.py'],
        route_mode: 'plan',
        profile: 'glm'
      })
    })
    // 用户气泡提前：202 即入 timeline，不等 turn_started（chunk 3 决策 #3）
    expect(store.getState().timeline).toEqual([
      { kind: 'message', streaming: false, role: 'user', content: '干活' }
    ])
    expect(store.getState().busy).toBe(true)
    expect(store.getState().turnOverride).toEqual({
      routeMode: 'plan',
      profile: 'glm'
    })
    expect(ss.getState().getDraft('s1')).toBe('')
    expect(useUiStore.getState().attachments).toEqual([])
    // 选择器保留（下一轮继续用同档），气泡入列后 sendError 不出现
    expect(useUiStore.getState().routeMode).toBe('plan')
    expect(useUiStore.getState().sendError).toBe('')
  })

  it("选择器保持 ''（跟随全局）→ payload 只含 message，turnOverride null", async () => {
    const store = createAgentStore()
    const user = userEvent.setup()
    render(<Composer store={store} sessionStore={ss} />)
    await user.type(screen.getByRole('textbox'), 'hi')
    await user.type(screen.getByRole('textbox'), '{Enter}')
    await vi.waitFor(() => {
      // toHaveBeenCalledWith 全量精确匹配——多一个键都不行（chunk 3 决策 #4）
      expect(postTurnMock).toHaveBeenCalledWith({ message: 'hi' })
    })
    expect(store.getState().turnOverride).toBeNull()
  })

  it('postTurn 非 ok → sendError 显示 detail；不插气泡、busy/turnOverride 不置', async () => {
    const store = createAgentStore()
    store.setState({
      selectorLists: {
        routeModes: ['auto', 'react', 'plan'],
        availableProfiles: ['glm']
      }
    })
    postTurnMock.mockResolvedValueOnce({
      ok: false,
      code: 409,
      detail: '已有任务在执行'
    })
    const user = userEvent.setup()
    render(<Composer store={store} sessionStore={ss} />)
    await user.type(screen.getByRole('textbox'), 'hi')
    await user.click(screen.getByRole('button', { name: '模式：跟随全局' }))
    await user.click(await screen.findByRole('menuitemradio', { name: 'plan' }))
    await user.type(screen.getByRole('textbox'), '{Enter}')
    expect(await screen.findByText('已有任务在执行')).toBeTruthy()
    expect(store.getState().timeline).toEqual([])
    expect(store.getState().busy).toBe(false)
    // 被拒时 override 不闪出（置位在 202 之后——否则徽章残留（本轮）标注）
    expect(store.getState().turnOverride).toBeNull()
  })

  it('busy 态发送键变「停止」→ 点击调 cancelTurn', async () => {
    const store = createAgentStore()
    store.setState({ busy: true })
    const user = userEvent.setup()
    render(<Composer store={store} sessionStore={ss} />)
    expect(screen.queryByRole('button', { name: '发送' })).toBeNull()
    await user.click(screen.getByRole('button', { name: '停止' }))
    expect(cancelTurnMock).toHaveBeenCalledTimes(1)
  })

  it('cancelTurn 失败 → sendError 显示 detail（㉗ 收口）', async () => {
    const store = createAgentStore()
    store.setState({ busy: true })
    cancelTurnMock.mockResolvedValue({ ok: false, code: 0, detail: 'boom' })
    const user = userEvent.setup()
    render(<Composer store={store} sessionStore={ss} />)
    await user.click(screen.getByRole('button', { name: '停止' }))
    expect(await screen.findByText(/取消失败：boom/)).toBeTruthy()
  })

  it('弹层互斥：开模式再点模型 → 模式关模型开（spec §2.2）', async () => {
    const store = createAgentStore()
    store.setState({
      selectorLists: { routeModes: ['auto', 'plan'], availableProfiles: ['glm'] }
    })
    const user = userEvent.setup()
    render(<Composer store={store} sessionStore={ss} />)
    await user.click(screen.getByRole('button', { name: '模式：跟随全局' }))
    expect(screen.getByTestId('mode-menu')).toBeTruthy()
    expect(screen.getByTestId('mode-menu').style.bottom).not.toBe('') // top-start 向上展开，底部锚点防视口外
    await user.click(screen.getByRole('button', { name: '模型：跟随全局' }))
    expect(screen.queryByTestId('mode-menu')).toBeNull()
    expect(screen.getByTestId('model-menu')).toBeTruthy()
  })

  it('busy 时模式/模型触发钮禁用（弹层禁开），添加附件仍可用', async () => {
    const store = createAgentStore()
    store.setState({ busy: true })
    const user = userEvent.setup()
    render(<Composer store={store} sessionStore={ss} />)
    expect((screen.getByRole('button', { name: /模式：/ }) as HTMLButtonElement)
      .disabled).toBe(true)
    expect((screen.getByRole('button', { name: /模型：/ }) as HTMLButtonElement)
      .disabled).toBe(true)
    await user.click(screen.getByRole('button', { name: /模式：/ }))
    expect(screen.queryByTestId('mode-menu')).toBeNull()
    expect((screen.getByRole('button', { name: '添加附件' }) as HTMLButtonElement)
      .disabled).toBe(false)
    await user.click(screen.getByRole('button', { name: '添加附件' }))
    expect(screen.getByTestId('plus-menu')).toBeTruthy()
  })

  it('↑↓ 历史：↑ 召回最近定稿；继续 ↑ 上翻；↓ 到底回草稿；编辑脱离', async () => {
    const store = createAgentStore()
    store.setState({
      timeline: [
        { kind: 'message', streaming: false, role: 'user', content: '第一问' },
        { kind: 'message', streaming: false, role: 'assistant', content: '答' },
        { kind: 'message', streaming: false, role: 'user', content: '第二问' }
      ]
    })
    const user = userEvent.setup()
    render(<Composer store={store} sessionStore={ss} />)
    const ta = screen.getByRole('textbox') as HTMLTextAreaElement
    await user.type(ta, '{arrowup}')
    expect(ta.value).toBe('第二问')
    await user.type(ta, '{arrowup}')
    expect(ta.value).toBe('第一问')
    await user.type(ta, '{arrowdown}')
    expect(ta.value).toBe('第二问')
    await user.type(ta, '{arrowdown}')
    expect(ta.value).toBe('')
    // 编辑脱离：召回后输入 → 回草稿态；再 ↑ 回到最近一条
    await user.type(ta, '{arrowup}')
    expect(ta.value).toBe('第二问')
    await user.type(ta, 'x')
    expect(ta.value).toBe('第二问x')
    await user.type(ta, '{arrowup}')
    expect(ta.value).toBe('第二问')
  })

  it('切换会话重置历史态（回到目标会话草稿）', async () => {
    const store = createAgentStore()
    store.setState({
      timeline: [
        { kind: 'message', streaming: false, role: 'user', content: '第一问' },
        { kind: 'message', streaming: false, role: 'user', content: '第二问' }
      ]
    })
    const user = userEvent.setup()
    render(<Composer store={store} sessionStore={ss} />)
    const ta = screen.getByRole('textbox') as HTMLTextAreaElement
    await user.type(ta, '{arrowup}')
    expect(ta.value).toBe('第二问')
    act(() => ss.getState().setActive('s2')) // 同步 DOM 断言须在 act 内落定
    expect(ta.value).toBe('') // s2 无草稿、历史态已随 activeId 重置
    // 判别力：若无 reset effect，hist 残留 index 0，此处 ↑ 会移到 index 1 显
    // 示「第一问」；有 reset 时 hist 已归草稿态，draft「第二问」非空且光标在
    // 末行，↑ 放行光标移动，值保持「第二问」
    act(() => ss.getState().setActive('s1'))
    await user.type(ta, '{arrowup}')
    expect(ta.value).toBe('第二问')
  })

  it('hero 形态：wrapper 类换 hero-composer（皮肤归 CSS）', () => {
    const { container } = render(
      <Composer store={createAgentStore()} sessionStore={ss} hero />)
    expect(container.querySelector('.composer.hero-composer')).toBeTruthy()
  })
})

import { describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createAgentStore } from '../stores/agentStore'
import type { AgentState } from '../stores/agentStore'
import { createSessionStore } from '../stores/sessionStore'
import { TitleBar } from './TitleBar'
import { ConversationView, MsgActions, stripContent } from './ConversationView'
import { ToolCard } from './ToolCard'
import { PlanCard } from './PlanCard'
import { ApprovalModal } from './ApprovalModal'

function storeWith(partial: Partial<AgentState>) {
  const st = createAgentStore()
  st.setState(partial)
  return st
}

// AgentState 类型只读可见——组件 props 收 store 实例，避免模块级单例耦合
describe('TitleBar', () => {
  it('徽章：范式 / 档案 / tokens（含「估」标记）/ 连接点', () => {
    const st = storeWith({
      badge: { routeMode: 'auto', profile: 'glm', cumPrompt: 120,
               cumCompletion: 45, est: true },
      connected: true
    })
    render(<TitleBar store={st} sessionStore={createSessionStore()} />)
    expect(screen.getByText(/范式 auto/)).toBeTruthy()
    expect(screen.getByText(/档案 glm/)).toBeTruthy()
    expect(screen.getByText(/120.*45.*（估）/)).toBeTruthy()
    expect(screen.getByTitle('已连接')).toBeTruthy()
  })

  it('本轮 override 显示 (本轮) 标注', () => {
    const st = storeWith({
      badge: { routeMode: 'auto', profile: 'glm', cumPrompt: 0,
               cumCompletion: 0, est: false },
      turnOverride: { routeMode: 'plan', profile: 'b' }
    })
    render(<TitleBar store={st} sessionStore={createSessionStore()} />)
    expect(screen.getByText(/范式 plan（本轮）/)).toBeTruthy()
    expect(screen.getByText(/档案 b（本轮）/)).toBeTruthy()
  })
})

describe('ToolCard', () => {
  it('running 显示执行中；done 显示耗时，失败自动展开', () => {
    const running = render(<ToolCard tool={{
      call_index: 0, name: 'list_dir', arguments: { path: '.' },
      status: 'running'
    }} />)
    expect(running.getByText(/list_dir.*执行中/)).toBeTruthy()
    running.unmount()
    const okCard = render(<ToolCard tool={{
      call_index: 1, name: 'list_dir', arguments: {},
      status: 'done', ok: true, duration_ms: 2100, result: 'ok'
    }} />)
    expect(okCard.getByText(/2\.1s/)).toBeTruthy()
    expect((okCard.container.querySelector('details') as HTMLDetailsElement).open).toBe(false)
    okCard.unmount()
    const fail = render(<ToolCard tool={{
      call_index: 2, name: 'read_file', arguments: {},
      status: 'done', ok: false, duration_ms: 5, result: 'PermissionError'
    }} />)
    expect((fail.container.querySelector('details') as HTMLDetailsElement).open).toBe(true)
  })
})

describe('PlanCard', () => {
  it('quiet：<details> 默认收起；summary 带完成计数，展开区含 ◻▶☑ 步骤', () => {
    const { container } = render(<PlanCard plan={[
      { id: 's1', task: '调研', status: 'done' },
      { id: 's2', task: '实现', status: 'running' },
      { id: 's3', task: '验证', status: 'pending' }
    ]} />)
    const d = container.querySelector('details') as HTMLDetailsElement
    expect(d).toBeTruthy()
    expect(d.open).toBe(false) // 默认收起（spec §5.2 quiet 化）
    expect(screen.getByText('计划（1/3 完成）')).toBeTruthy()
    // jsdom 不做可见性裁剪：收起态的展开区仍可查文本——状态机断言保留
    expect(screen.getByText('☑ 调研')).toBeTruthy()
    expect(screen.getByText('▶ 实现')).toBeTruthy()
    expect(screen.getByText('◻ 验证')).toBeTruthy()
    expect(d.getAttribute('data-kind')).toBe('plan') // timeline 保序锚点
  })
})

describe('ApprovalModal', () => {
  it('diff 预览 + 三按钮各发对 decision', async () => {
    const approve = vi.fn()
    render(<ApprovalModal payload={{
      req_id: 'r1', name: 'write_file', diff_preview: '--- a\n+++ b'
    }} onApprove={approve} />)
    expect(screen.getByText(/请求执行：write_file/)).toBeTruthy()
    expect(screen.getByText(/\+\+\+ b/)).toBeTruthy()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: '允许' }))
    expect(approve).toHaveBeenCalledWith('r1', 'allow')
    await user.click(screen.getByRole('button', { name: '拒绝' }))
    expect(approve).toHaveBeenCalledWith('r1', 'deny')
    await user.click(screen.getByRole('button', { name: '本会话全允许' }))
    expect(approve).toHaveBeenCalledWith('r1', 'allow_all')
  })

  it('fromTitle 有值时显示来源会话标注', () => {
    render(<ApprovalModal payload={{
      req_id: 'r1', name: 'write_file', diff_preview: 'd'
    }} onApprove={vi.fn()} fromTitle="会话 B" />)
    expect(screen.getByText(/来自会话：会话 B/)).toBeTruthy()
  })
})

describe('ConversationView', () => {
  it('timeline 交错保序：消息/流式槽/工具卡按序渲染', () => {
    const st = storeWith({
      timeline: [
        { kind: 'message', streaming: false, role: 'assistant', content: '第一问答案' },
        { kind: 'tool', callIndex: 0 },
        { kind: 'message', streaming: true, text: '' }
      ],
      tools: { 0: { call_index: 0, name: 'list_dir', arguments: {},
                    status: 'running' } }
    })
    const { container } = render(<ConversationView store={st} />)
    const order = Array.from(
      container.querySelectorAll<HTMLElement>(
        '[data-kind="message"],[data-kind="tool"]'
      )
    ).map((el) => el.dataset.kind)
    // timeline 三项全数进断言：流式槽也带 data-kind="message"（与定稿
    // 同标）——少断言一项会漏掉「流式槽丢 data-kind」这类回归
    expect(order).toEqual(['message', 'tool', 'message'])
    expect(screen.getByText('第一问答案')).toBeTruthy()
  })

  it('流式槽实时走 react-markdown：未闭合围栏已渲染为代码块、源码反引号不直出（spec §5.3）', () => {
    const st = storeWith({
      timeline: [
        { kind: 'message', streaming: true, text: '写代码：\n\n```py\nprint(1' }
      ]
    })
    const { container } = render(<ConversationView store={st} />)
    expect(container.querySelector('.bubble.md')).toBeTruthy()
    expect(container.querySelector('pre code')).toBeTruthy()
    expect(container.textContent).not.toContain('```')
  })

  it('user/assistant 定稿消息按 role 显示 who；定稿走 react-markdown', () => {
    const st = storeWith({
      timeline: [
        { kind: 'message', streaming: false, role: 'user', content: '帮我看看' },
        { kind: 'message', streaming: false, role: 'assistant',
          content: '看：\n\n```py\nprint(1)\n```' }
      ]
    })
    const { container } = render(<ConversationView store={st} />)
    expect(screen.getByText('你')).toBeTruthy()
    expect(container.querySelectorAll('.msg.assistant')).toHaveLength(1)
    expect(container.querySelector('pre code')).toBeTruthy()
  })

  it('滚动浮标：距底 >120px 显示，点击回底后消失（§5.6）', () => {
    const st = storeWith({
      timeline: [
        { kind: 'message', streaming: false, role: 'user', content: '早前' }
      ]
    })
    const { container } = render(<ConversationView store={st} />)
    const feed = container.querySelector('.feed') as HTMLElement
    // jsdom 无布局引擎——scrollHeight/clientHeight/scrollTop 手工定值
    Object.defineProperty(feed, 'scrollHeight', {
      value: 1000,
      configurable: true
    })
    Object.defineProperty(feed, 'clientHeight', {
      value: 400,
      configurable: true
    })
    let scrollTop = 0
    Object.defineProperty(feed, 'scrollTop', {
      get: () => scrollTop,
      set: (v: number) => {
        scrollTop = v
      },
      configurable: true
    })
    expect(screen.queryByText('↓ 最新')).toBeNull() // 跟随态无浮标
    fireEvent.scroll(feed) // dist = 1000 - 0 - 400 = 600 > 120 → 浮标现
    expect(screen.getByText('↓ 最新')).toBeTruthy()
    fireEvent.click(screen.getByText('↓ 最新')) // 回底：scrollTop → 1000
    expect(feed.scrollTop).toBe(1000)
    fireEvent.scroll(feed) // dist = 1000 - 1000 - 400 ≤ 120 → 浮标消失
    expect(screen.queryByText('↓ 最新')).toBeNull()
  })

  // 思考条文案是纯函数 → 直接单测三档优先级，不必架组件
  describe('stripContent 思考条三档优先级（spec §5.1）', () => {
    const tool = (n: number, name: string, args: Record<string, unknown>) => ({
      call_index: n, name, arguments: args, status: 'running' as const
    })
    it('① 最新工具卡摘要：name + 参数 JSON 截断 48', () => {
      const s = stripContent(
        { 2: tool(2, 'write_file', { path: 'a'.repeat(60) }) },
        [{ id: 's1', task: '写文件', status: 'running' }]
      )
      expect(s).toContain('write_file')
      expect(s.startsWith('write_file ')).toBe(true)
      expect(s.endsWith('…')).toBe(true)
    })
    it('② 无工具 → plan ▶ running 步骤', () => {
      expect(stripContent({}, [
        { id: 's1', task: '调研', status: 'done' },
        { id: 's2', task: '实现', status: 'running' }
      ])).toBe('▶ 实现')
    })
    it('③ 都无 → 思考中…', () => {
      expect(stripContent({}, null)).toBe('思考中…')
    })
    it('④ arguments 缺失时不抛(stringify undefined 兜底空对象)', () => {
      const bad = { call_index: 2, name: 'write_file', status: 'running' as const }
      // 类型上 arguments 必填，元组不可按 string 索引（TS2537）→
      // 改为整张 map 走 unknown 双段 cast 构造缺字段形状
      expect(stripContent(
        { 2: bad } as unknown as Parameters<typeof stripContent>[0],
        null
      )).toBe('write_file {}')
    })
  })

  it('思考条：空文本流式槽只渲染条；有文本时条附在气泡下方（spec §5.1）', () => {
    const st = storeWith({
      timeline: [
        { kind: 'message', streaming: true, text: '' },
        { kind: 'tool', callIndex: 0 },
        { kind: 'message', streaming: true, text: '来了' }
      ],
      tools: { 0: { call_index: 0, name: 'list_dir', arguments: {},
                    status: 'running' } }
    })
    const { container } = render(<ConversationView store={st} />)
    const strips = container.querySelectorAll('.activity-strip')
    expect(strips).toHaveLength(2)
    expect(strips[0].textContent).toContain('list_dir') // ① 工具卡优先
    expect(container.querySelectorAll('.thinking-hint')).toHaveLength(0)
  })
})

describe('MsgActions 消息复制栏（M4 spec §3.4）', () => {
  it('点击复制写入剪贴板并短暂切换 Check 图标后还原', async () => {
    vi.useFakeTimers()
    try {
      const writeText = vi.fn().mockResolvedValue(undefined)
      // jsdom 31 的 navigator.clipboard 是原型上 getter-only 属性，
      // Object.assign 赋值会抛 TypeError → 改用 defineProperty 在
      // 实例上覆写（shadow 原型 getter，configurable 便于重定义）
      Object.defineProperty(navigator, 'clipboard', {
        value: { writeText },
        configurable: true
      })
      // 本文件无 afterEach(cleanup) 且 vitest 无 globals/setupFiles，
      // RTL 自动清理不激活、上方用例的「复制」钮残留在 body——
      // render 解构出的 getByRole 也绑 body（baseElement 兜底），必须
      // 用 within(container) 圈定本组件，防撞残留钮
      const { container } = render(<MsgActions content="hello world" />)
      await fireEvent.click(within(container).getByRole('button', { name: '复制' }))
      expect(writeText).toHaveBeenCalledWith('hello world')
      expect(within(container).getByRole('button', { name: '复制' })).toBeTruthy() // aria 不变
      act(() => { vi.advanceTimersByTime(200) }) // --dur-base 后还原（spec §3.4）
      expect(container.querySelector('svg.lucide-copy')).toBeTruthy() // 已切回 Copy
    } finally {
      vi.useRealTimers() // 本文件其余用例走 userEvent，假定时器泄漏会误伤
    }
  })
})

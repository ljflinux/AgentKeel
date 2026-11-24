import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createSessionStore } from '../stores/sessionStore'
import { SessionList } from './SessionList'

// globals 未开（vitest.config）→ RTL 自动 cleanup 不生效，显式收尾
// （ChatApp.test 同款口径）
afterEach(cleanup)

let st: ReturnType<typeof createSessionStore>

beforeEach(() => {
  st = createSessionStore()
})

function mount(onSwitch = vi.fn(), onNew = vi.fn()) {
  return render(<SessionList store={st} onSwitch={onSwitch} onNew={onNew} />)
}

describe('SessionList', () => {
  it('渲染会话标题，active 高亮', () => {
    st.getState().setSessions({
      sessions: [
        { session_id: 'a', title: '会话 A', created_at: '', updated_at: '', busy: false },
        { session_id: 'b', title: '会话 B', created_at: '', updated_at: '', busy: false }
      ],
      active_id: 'a'
    })
    mount()
    const a = screen.getByText('会话 A').closest('button')
    expect(a?.className).toContain('active')
    expect(screen.getByText('会话 B').closest('button')?.className).not.toContain('active')
  })

  it('点击回调 onSwitch(sid)', () => {
    st.getState().setSessions({
      sessions: [
        { session_id: 'b', title: '会话 B', created_at: '', updated_at: '', busy: false }
      ],
      active_id: ''
    })
    const onSwitch = vi.fn()
    mount(onSwitch)
    fireEvent.click(screen.getByText('会话 B'))
    expect(onSwitch).toHaveBeenCalledWith('b')
  })

  it('busy 与 dirty 徽章', () => {
    st.getState().setSessions({
      sessions: [
        { session_id: 'a', title: '会话 A', created_at: '', updated_at: '', busy: false }
      ],
      active_id: 'a'
    })
    st.getState().setMark('a', { dirty: true, busy: true })
    mount()
    expect(screen.getByTitle('运行中')).toBeTruthy()
    expect(screen.getByTitle('有未读更新')).toBeTruthy()
  })

  it('新建按钮回调 onNew', () => {
    const onNew = vi.fn()
    mount(vi.fn(), onNew)
    fireEvent.click(screen.getByText('＋ 新会话'))
    expect(onNew).toHaveBeenCalledTimes(1)
  })
})

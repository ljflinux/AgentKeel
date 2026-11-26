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

function mount(
  onSwitch = vi.fn(),
  onNew = vi.fn(),
  busy = false,
  onOpenSkills = vi.fn()
) {
  return render(
    <SessionList store={st} busy={busy} onSwitch={onSwitch} onNew={onNew}
                 onOpenSkills={onOpenSkills} />
  )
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
    fireEvent.click(screen.getByRole('button', { name: '新会话' }))
    expect(onNew).toHaveBeenCalledTimes(1)
  })
})

describe('SessionList 应用菜单（spec §3.1）', () => {
  it('⚓ 开菜单：设置置灰；技能与连接器回调；关于开卡显版本', () => {
    st.getState().setSessions({ sessions: [], active_id: '' })
    const onOpenSkills = vi.fn()
    mount(vi.fn(), vi.fn(), false, onOpenSkills)
    fireEvent.click(screen.getByRole('button', { name: 'AgentKeel 菜单' }))
    expect(screen.getByTestId('app-menu')).toBeTruthy()
    expect((screen.getByRole('menuitem', { name: /设置/ }) as HTMLButtonElement)
      .disabled).toBe(true)
    fireEvent.click(screen.getByRole('menuitem', { name: /技能与连接器/ }))
    expect(onOpenSkills).toHaveBeenCalledTimes(1)
    expect(screen.queryByTestId('app-menu')).toBeNull() // 点完即关
    fireEvent.click(screen.getByRole('button', { name: 'AgentKeel 菜单' }))
    fireEvent.click(screen.getByRole('menuitem', { name: /关于/ }))
    expect(screen.getByTestId('about-card')).toBeTruthy()
    expect(screen.getByText(/版本/)).toBeTruthy() // vitest 兜底 'dev'
  })

  it('busy 时技能与连接器置灰（spec §3.3 idle 才可进）', () => {
    st.getState().setSessions({ sessions: [], active_id: '' })
    const onOpenSkills = vi.fn()
    mount(vi.fn(), vi.fn(), true, onOpenSkills)
    fireEvent.click(screen.getByRole('button', { name: 'AgentKeel 菜单' }))
    const item = screen.getByRole('menuitem',
      { name: /技能与连接器/ }) as HTMLButtonElement
    expect(item.disabled).toBe(true)
    fireEvent.click(item)
    expect(onOpenSkills).not.toHaveBeenCalled()
  })
})

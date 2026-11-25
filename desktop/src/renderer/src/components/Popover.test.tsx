import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useRef, useState } from 'react'
import { Popover } from './Popover'

afterEach(cleanup)

/** 受控 Harness：锚点按钮 toggle 弹层（真实消费形态） */
function Harness({ placement }: { placement?: 'top-start' | 'bottom-start' }) {
  const [open, setOpen] = useState(false)
  const anchor = useRef<HTMLButtonElement>(null)
  return (
    <>
      <button ref={anchor} onClick={() => setOpen((o) => !o)}>锚点</button>
      <Popover anchor={anchor} open={open} placement={placement}
               onClose={() => setOpen(false)} testId="pop">
        <button role="menuitem" onClick={() => {}}>菜单项</button>
      </Popover>
    </>
  )
}

describe('Popover（spec §2.2）', () => {
  it('open=false 不挂载；锚点 toggle 开合', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    expect(screen.queryByTestId('pop')).toBeNull()
    await user.click(screen.getByText('锚点'))
    expect(screen.getByTestId('pop')).toBeTruthy()
    expect(screen.getByTestId('pop').style.top).not.toBe('') // 默认 bottom-start：top 定位非空
    await user.click(screen.getByText('锚点'))
    expect(screen.queryByTestId('pop')).toBeNull()
  })

  it('Esc 关闭', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    await user.click(screen.getByText('锚点'))
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByTestId('pop')).toBeNull()
  })

  it('外部 mousedown 关闭；内部与锚点 mousedown 不关', async () => {
    const user = userEvent.setup()
    render(
      <>
        <Harness />
        <button>外部</button>
      </>
    )
    await user.click(screen.getByText('锚点'))
    // 锚点 mousedown 不算外部——toggle 语义归调用方
    // (fireEvent 事件键为 camelCase:mouseDown 派发的 DOM 事件类型即 mousedown)
    fireEvent.mouseDown(screen.getByText('锚点'))
    expect(screen.getByTestId('pop')).toBeTruthy()
    fireEvent.mouseDown(screen.getByRole('menuitem', { name: '菜单项' }))
    expect(screen.getByTestId('pop')).toBeTruthy()
    fireEvent.mouseDown(screen.getByText('外部'))
    expect(screen.queryByTestId('pop')).toBeNull()
  })

  it('top-start：向上展开（bottom 定位非空）', async () => {
    const user = userEvent.setup()
    render(<Harness placement="top-start" />)
    await user.click(screen.getByText('锚点'))
    expect(screen.getByTestId('pop').style.bottom).not.toBe('')
  })
})

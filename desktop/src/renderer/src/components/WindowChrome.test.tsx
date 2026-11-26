import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { APP_VERSION } from '../version'
import { WindowChrome } from './WindowChrome'

afterEach(cleanup) // vitest 无 globals/setupFiles → RTL 自动清理不生效，按 house 惯例手动挂

// 窗口 chrome 顶条（M4 spec §6.3）：品牌三件套 + 版本号；零交互控件
// （drag 区语义纯粹，窗口控制全归 OS overlay——spec §6.5 零 IPC）
describe('WindowChrome（M4 spec §6.3）', () => {
  it('渲染 Anchor 图标 + AgentKeel 字标 + 版本号', () => {
    render(<WindowChrome />)
    expect(screen.getByText('AgentKeel')).toBeTruthy()
    expect(document.querySelector('.window-chrome svg')).not.toBeNull()
    expect(document.querySelector('.brand-version')?.textContent)
      .toBe(APP_VERSION) // vitest 无 define → APP_VERSION 兜底 'dev'，钉死同源契约
  })
})

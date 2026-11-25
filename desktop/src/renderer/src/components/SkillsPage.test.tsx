import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { SkillsPage } from './SkillsPage'

afterEach(cleanup)

describe('SkillsPage（spec §3.3 静态壳）', () => {
  it('默认技能 tab：三张静态卡', () => {
    render(<SkillsPage onBack={vi.fn()} />)
    expect(screen.getByTestId('skills-page')).toBeTruthy()
    expect(screen.getByText('网页阅读')).toBeTruthy()
    expect(screen.getByText('文档解析')).toBeTruthy()
    expect(screen.getByText('代码检索')).toBeTruthy()
  })

  it('切连接器 tab：空态卡', () => {
    render(<SkillsPage onBack={vi.fn()} />)
    fireEvent.click(screen.getByRole('tab', { name: '连接器' }))
    expect(screen.getByTestId('connectors-empty')).toBeTruthy()
    expect(screen.queryByText('网页阅读')).toBeNull()
  })

  it('Esc 与返回按钮都回调 onBack', () => {
    const onBack = vi.fn()
    render(<SkillsPage onBack={onBack} />)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(onBack).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByText('← 返回对话'))
    expect(onBack).toHaveBeenCalledTimes(2)
  })
})

// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { buildWindowOptions } from './windowOptions'

// 三平台窗口选项分支（M4 spec §6.1）：纯函数抽出便于主进程 vitest
// （先例 previewHandler.test）。overlay 字面量与 tokens --bg-chrome
// 人工锚定（overlay 不支持 CSS 变量，spec §6.1 注释要求）
describe('buildWindowOptions 三平台分支（M4 spec §6.1）', () => {
  it('win32：hidden + overlay 40px', () => {
    const o = buildWindowOptions('win32')
    expect(o.titleBarStyle).toBe('hidden')
    expect(o.titleBarOverlay).toMatchObject({ height: 40 })
  })

  it('darwin：hiddenInset 无 overlay', () => {
    const o = buildWindowOptions('darwin')
    expect(o.titleBarStyle).toBe('hiddenInset')
    expect(o.titleBarOverlay).toBeUndefined()
  })

  it('linux：默认 frame 兜底', () => {
    const o = buildWindowOptions('linux')
    expect(o.titleBarStyle).toBeUndefined()
    expect(o.titleBarOverlay).toBeUndefined()
  })

  it('三平台共同安全基线不回退（M2 §3.3）', () => {
    for (const p of ['win32', 'darwin', 'linux'] as const) {
      const o = buildWindowOptions(p)
      expect(o.webPreferences).toMatchObject({
        sandbox: true, contextIsolation: true, nodeIntegration: false
      })
    }
  })
})

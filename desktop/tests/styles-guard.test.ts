// @vitest-environment node
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// css 静态守卫（M4 spec §1.5 由 M3 styles-guard 迁移）：消费文件集
// （base/layout/components）零 hex + 零 font-size px 字面量。tokens.css
// 是字面量合法居所，不扫（但读它做档值锚点断言，spec §7.2 项 1）。
// 守卫是文本层红线：注释命中同算违规。
// supersede 记录（spec §1.5）：M3 的「.titlebar border-bottom / .composer
// border-top 必须存在」分隔线守卫随 M4 去线化废止，由 border 白名单守卫
// 替代（Task 4 落地）；M3 的 feed 渐隐 mask 断言迁到消费文件集保留。
const REN = '../src/renderer/src'
const CONSUMERS = ['base.css', 'layout.css', 'components.css']
const read = (f: string): string =>
  readFileSync(fileURLToPath(new URL(`${REN}/${f}`, import.meta.url)), 'utf8')

const HEX = /#[0-9a-fA-F]{3,8}\b/g
const FS_PX = /font(?:-size)?:\s*[\d.]+\s*px/gi

describe('css 消费文件静态守卫（M4 spec §1.5/§7.2）', () => {
  it('零 hex 字面量——颜色一律走 tokens.css', () => {
    const css = CONSUMERS.map(read).join('\n')
    const hits = css.match(HEX) ?? []
    expect(hits, `发现 hex 字面量：${hits.join(', ')}`).toEqual([])
  })

  it('零 font-size px 字面量——字号一律走 --font-size-*', () => {
    const css = CONSUMERS.map(read).join('\n')
    const hits = css.match(FS_PX) ?? []
    expect(hits, `发现字号字面量：${hits.join(', ')}`).toEqual([])
  })

  it('token 档值锚点（spec §1.1/§1.2/§1.4/§7.2 项 1：五档灰面/字号/圆角/动效/宽度）', () => {
    const t = read('tokens.css')
    expect(t).toContain('--bg-page: #141414')
    expect(t).toContain('--bg-chrome: #1e1e1e')
    expect(t).toContain('--bg-raised: #242424')
    expect(t).toContain('--bg-active: #2c2c2c')
    expect(t).toContain('--bg-strong: #383838')
    expect(t).toContain('--bg-code: #1a1a1a')
    expect(t).toContain('--font-size-md: 14px')
    expect(t).toContain('--radius-card: 14px')
    expect(t).toContain('--radius-hero: 24px')
    expect(t).toContain('--dur-fast: 150ms')
    expect(t).toContain('--dur-base: 200ms')
    expect(t).toContain('--ease-standard: cubic-bezier(0.2, 0, 0, 1)')
    expect(t).toContain('--width-session-list: 260px')
    expect(t).toContain('--width-right-panel: 320px')
  })

  it('feed 底部渐隐 mask 保留（M3 §2.4 沿革，防误删）', () => {
    const css = CONSUMERS.map(read).join('\n')
    expect(css).toMatch(/\.feed\s*\{[^}]*mask-image:\s*linear-gradient/)
  })
})

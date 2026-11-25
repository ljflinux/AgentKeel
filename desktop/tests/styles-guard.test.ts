// @vitest-environment node
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// styles.css 静态守卫（spec §1.3 / §6.1）：零 hex 字面量 + 零 font-size px
// 字面量——M-2 复发防护。tokens.css 是字面量的合法居所，不检查。
// 守卫是文本层红线：注释里出现 hex 同样算违规（防「注释不算」滑坡）。
// 已知误报面：全 hex 字符的 id 选择器/字符串（如 #add、#face）会被
// HEX 命中——当前 styles.css 无此形态，出现时改守卫而非绕守卫。
const cssPath = fileURLToPath(
  new URL('../src/renderer/src/styles.css', import.meta.url)
)
const css = readFileSync(cssPath, 'utf8')

const HEX = /#[0-9a-fA-F]{3,8}\b/g
const FS_PX = /font(?:-size)?:\s*[\d.]+\s*px/gi

describe('styles.css 静态守卫（spec §1.3）', () => {
  it('零 hex 字面量——颜色一律走 tokens.css', () => {
    const hits = css.match(HEX) ?? []
    expect(hits, `发现 hex 字面量：${hits.join(', ')}`).toEqual([])
  })

  it('零 font-size px 字面量——字号一律走 --font-size-*', () => {
    const hits = css.match(FS_PX) ?? []
    expect(hits, `发现字号字面量：${hits.join(', ')}`).toEqual([])
  })

  it('分隔线消费 --border（评审 BLOCKING ② 防复发）', () => {
    expect(css).toMatch(/\.titlebar[^}]*border-bottom:\s*1px solid var\(--border\)/)
    expect(css).toMatch(/\.composer[^}]*border-top:\s*1px solid var\(--border\)/)
  })

  it('.feed 渐隐 mask 声明存在（spec §2.4 防误删；真实视觉归批末 live）', () => {
    expect(css).toMatch(/\.feed[^}]*mask-image:\s*linear-gradient/)
  })
})

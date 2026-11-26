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

// 误报政策：全 hex 字符的 id 选择器/字符串（如 #add、#face）会被 HEX 命中——出现时改守卫而非绕守卫
const HEX = /#[0-9a-fA-F]{3,8}\b/g
const FS_PX = /font(?:-size)?:\s*[\d.]+\s*px/gi

/** border 白名单（spec §2.4，M3 分隔线守卫的替代规则）：全消费 css
 *  仅这四个选择器可持描边。谓词：声明含 border、非 border-radius、
 *  非 box-sizing（border-box 是盒模型关键字，不是描边）、值非 none/0
 *  （复位与圆角不算描边——naive /border/ 行匹配会把全站圆角误判）。
 *  块注释先剥离：components.css 的守卫说明注释本身含「border」字样 */
const WHITELIST = new Set(['.modal pre', '.bubble.md pre', '.preview pre', '.sep'])

function judge(sel: string, chunk: string, bad: string[]): void {
  for (const part of chunk.split(';')) {
    const d = part.trim()
    if (!d || !d.includes('border') || d.includes('border-radius')) continue
    if (d.includes('box-sizing')) continue
    if (/:\s*(none|0)$/.test(d)) continue
    if (!WHITELIST.has(sel)) bad.push(`${sel} :: ${d}`)
  }
}

/** 逐行 tokenizer：先剥块注释再处理同行「选择器{声明」、单行规则、
 *  @media 头 */
function borderViolations(text: string): string[] {
  const bad: string[] = []
  let sel = ''
  const src = text.replace(/\/\*[\s\S]*?\*\//g, ' ')
  for (const raw of src.split('\n')) {
    let line = raw.trim()
    if (line.startsWith('@media')) line = line.replace(/^[^{]+\{/, '').trim()
    while (line) {
      const i = line.indexOf('{')
      const j = line.indexOf('}')
      if (i !== -1 && (j === -1 || i < j)) {
        sel = line.slice(0, i).trim()
        line = line.slice(i + 1).trim()
        continue
      }
      if (j !== -1) {
        judge(sel, line.slice(0, j), bad)
        line = line.slice(j + 1).trim()
        continue
      }
      judge(sel, line, bad)
      line = ''
    }
  }
  return bad
}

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

  it('border 白名单（spec §2.4；替代 M3 分隔线守卫）', () => {
    const css = CONSUMERS.map(read).join('\n')
    expect(borderViolations(css), '白名单外描边').toEqual([])
  })

  it('滚动条 4px 胶囊规则存在（spec §2.5）', () => {
    const base = read('base.css')
    expect(base).toMatch(/::-webkit-scrollbar\s*\{[^}]*width:\s*4px/)
    expect(base).toMatch(/::-webkit-scrollbar-thumb[^}]*var\(--scrollbar-thumb\)/)
  })
})

// @vitest-environment node
import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// css 文件集与导入序守卫（M4 spec §2.1/§7.2）：按域拆分四件套 +
// main.tsx 按序导入。防「拆完又把规则写回去」的回退。
const REN = '../src/renderer/src'
const dir = (f: string): string =>
  fileURLToPath(new URL(`${REN}/${f}`, import.meta.url))

describe('css 文件集与导入顺序（M4 spec §7.2）', () => {
  it('拆分四件套存在、styles.css 退役', () => {
    for (const f of ['tokens.css', 'base.css', 'layout.css', 'components.css'])
      expect(existsSync(dir(f)), `${f} 应存在`).toBe(true)
    expect(existsSync(dir('styles.css')), 'styles.css 应已退役').toBe(false)
  })

  it('main.tsx 按序导入 tokens→base→layout→components', () => {
    const main = readFileSync(dir('main.tsx'), 'utf8')
    const idx = (name: string): number => main.indexOf(`'./${name}'`)
    expect(idx('tokens.css')).toBeGreaterThan(-1)
    expect(idx('base.css')).toBeGreaterThan(idx('tokens.css'))
    expect(idx('layout.css')).toBeGreaterThan(idx('base.css'))
    expect(idx('components.css')).toBeGreaterThan(idx('layout.css'))
  })
})

// @vitest-environment node
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { basename, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// emoji 黑名单守卫（M4 spec §5.3）：图标一律 lucide-react，禁表情图形
// emoji 当 UI chrome。口径（spec §5.3）：黑名单=表情图形类；排版符号
// （● × ↑ ↓ ← ▶ ☑ ◻ 等）不在批内范围。扫描 renderer 源码 ts/tsx，
// 排除 *.test.*（fixture 不在扫描范围）与 applyEvent.ts（时间线消息
// 正文属内容层——spec §5.3 范围排除，架构「无业务逻辑改动」保持）。
const ROOT = fileURLToPath(new URL('../src/renderer/src', import.meta.url))
const BLACKLIST = ['⚓', '⚙', '🧩', 'ℹ', '＋', '🔒', '🔧', '❌', '✅', '🚀', '💡']

function walk(dir: string): string[] {
  const out: string[] = []
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) out.push(...walk(p))
    else if (/\.(ts|tsx)$/.test(name) && !/\.test\./.test(name)) out.push(p)
  }
  return out
}

describe('emoji 黑名单守卫（spec §5.3）', () => {
  it('renderer 源码零黑名单 emoji（下限集，盘点后只增不减）', () => {
    const hits: string[] = []
    for (const f of walk(ROOT)) {
      if (basename(f) === 'applyEvent.ts') continue
      const text = readFileSync(f, 'utf8')
      for (const e of BLACKLIST) if (text.includes(e)) hits.push(`${f}: ${e}`)
    }
    expect(hits, '发现黑名单 emoji').toEqual([])
  })
})

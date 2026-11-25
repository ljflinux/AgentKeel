import { beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createSessionStore } from '../stores/sessionStore'
import { RightPanel } from './RightPanel'

const TREE = {
  root: '/',
  nodes: [
    { name: 'src', path: 'src', type: 'dir', children: [
      { name: 'main.py', path: 'src/main.py', type: 'file' }
    ] },
    // 树文件取名 tree-a.md（不与活动时间线的 a.md 同文案）：getByText/
    // findByText 多命中直接抛错，fixture 两个来源必须文案可区分
    { name: 'tree-a.md', path: 'tree-a.md', type: 'file' },
    { name: 'page.html', path: 'page.html', type: 'file' }
  ],
  truncated: false
}

// 计划注合并版：按 URL 分流（workspace/file → 预览载荷，其余 → 树），
// 同时返回 mock 引用供调用计数断言（用例 2 的「免 fetch」钉死）
function stubFetch(opts?: { content?: string; truncated?: boolean }) {
  const m = vi.fn(async (url: RequestInfo | URL) => {
    const u = String(url)
    const body = u.includes('workspace/file')
      // baseUrl 为空串时 fetch 收到相对串（/api/workspace/file?path=…）——
      // new URL 必须带 base，否则 TypeError（绝对 URL 时 base 被忽略）
      ? { path: new URL(u, 'http://localhost').searchParams.get('path')
            ?? 'tree-a.md',
          content: opts?.content ?? '# 标题',
          truncated: opts?.truncated ?? false }
      : TREE
    return new Response(JSON.stringify(body), { status: 200 })
  })
  vi.stubGlobal('fetch', m)
  return m
}

beforeEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function mount() {
  const st = createSessionStore()
  st.getState().setActive('s1')
  st.getState().setActivity('s1', [
    { ts: 't1', name: 'write_file', path: 'a.md', ok: true,
      diff_preview: '--- a\n+++ b\n+hello' },
    { ts: 't2', name: 'write_file', path: 'b.txt', ok: false, diff_preview: '' }
  ])
  return render(<RightPanel sessionStore={st} />)
}

describe('RightPanel', () => {
  it('文件活动时间线：条目 name/path + 失败红标', async () => {
    stubFetch()
    mount()
    expect(await screen.findByText('a.md')).toBeTruthy()
    expect(screen.getByText(/b\.txt/)).toBeTruthy()
    expect(screen.getByTitle('执行失败')).toBeTruthy()
  })

  it('点活动条目 → diff_preview 上屏（免 fetch）', async () => {
    const fetchMock = stubFetch()
    mount()
    fireEvent.click(await screen.findByText('a.md'))
    expect(screen.getByText(/\+hello/)).toBeTruthy()
    expect(fetchMock.mock.calls).toHaveLength(1) // 仅 mount 的 tree 请求，点条目零新增
  })

  it('点树文件 → fetch 全文预览 + truncated 标注 + 返回钮', async () => {
    stubFetch({ content: '正文', truncated: true })
    mount()
    fireEvent.click(await screen.findByText('tree-a.md'))
    expect(await screen.findByText('正文')).toBeTruthy()
    expect(screen.getByText(/已截断/)).toBeTruthy()
    fireEvent.click(screen.getByText('← 返回'))
    expect(screen.getByText(/文件活动/)).toBeTruthy() // 回列表视图
  })

  it('M3 html 文件 → iframe 预览（akeel-preview URL、sandbox 无 same-origin）', async () => {
    stubFetch({ content: '<p>hi</p>' })
    mount()
    fireEvent.click(await screen.findByText('page.html'))
    const frame = (await screen.findByTitle('page.html')) as HTMLIFrameElement
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts') // 无 allow-same-origin（spec §4.2）
    expect(frame.src.startsWith('akeel-preview://local/?p=')).toBe(true)
    expect(frame.src).not.toContain('Bearer') // token 不进 iframe URL（spec §4.2）
  })
})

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
    { name: 'tree-a.md', path: 'tree-a.md', type: 'file' }
  ],
  truncated: false
}

// 计划注合并版：按 URL 分流（workspace/file → 预览载荷，其余 → 树），
// 同时返回 mock 引用供调用计数断言（用例 2 的「免 fetch」钉死）
function stubFetch(opts?: { content?: string; truncated?: boolean }) {
  const m = vi.fn(async (url: RequestInfo | URL) =>
    new Response(JSON.stringify(
      String(url).includes('workspace/file')
        ? { path: 'tree-a.md', content: opts?.content ?? '# 标题',
            truncated: opts?.truncated ?? false }
        : TREE),
      { status: 200 }))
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
})

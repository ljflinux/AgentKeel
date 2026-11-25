// @vitest-environment node
import { describe, expect, it, vi } from 'vitest'
import { PREVIEW_CSP } from '../shared/preview'
import { fetchPreviewPage, type PreviewHandlerDeps } from './previewHandler'

const token = 't'.repeat(64)
const deps = (fetchImpl: unknown, port: number | null = 49152):
  PreviewHandlerDeps => ({
  getPort: () => port,
  getAuthHeader: () => ({ Authorization: `Bearer ${token}` }),
  fetchImpl: fetchImpl as PreviewHandlerDeps['fetchImpl']
})
const ok = (): typeof fetch =>
  vi.fn(async () => new Response('', { status: 200 })) as unknown as typeof fetch

describe('previewHandler（spec §4.2，注入式纯函数）', () => {
  it('200（大小写不敏感 PAGE.HTML）：回源 Bearer 等值 + 显式 CSP 与 text/html 响应头 + path 走 query', async () => {
    const f = vi.fn(async (url: string, init?: { headers: Record<string, string> }) =>
      new Response(JSON.stringify(
        { path: 'PAGE.HTML', content: '<p>hi</p>', truncated: false }),
        { status: 200 }))  // sidecar 回 JSON 信封，非裸 html
    const res = await fetchPreviewPage(
      'akeel-preview://local/?p=PAGE.HTML', deps(f))
    expect(res.status).toBe(200)
    expect(await res.text()).toBe('<p>hi</p>')   // 只透 content 字段
    expect(res.headers.get('Content-Security-Policy')).toBe(PREVIEW_CSP)
    expect(res.headers.get('Content-Type')).toContain('text/html')
    expect(f.mock.calls[0]?.[0]).toBe(
      'http://127.0.0.1:49152/api/workspace/file?path=PAGE.HTML')
    expect(f.mock.calls[0]?.[1]?.headers.Authorization).toBe(`Bearer ${token}`)
  })

  it('非 .html/.htm（含大写 .MD）→ 404 且零回源', async () => {
    const f = ok()
    expect((await fetchPreviewPage(
      'akeel-preview://local/?p=notes.md', deps(f))).status).toBe(404)
    expect((await fetchPreviewPage(
      'akeel-preview://local/?p=NOTES.MD', deps(f))).status).toBe(404)
    expect(f).not.toHaveBeenCalled()
  })

  it('无参 URL / 端口未就绪 → 503 且零回源', async () => {
    const f = ok()
    expect((await fetchPreviewPage(
      'akeel-preview://local/', deps(f))).status).toBe(503)
    expect((await fetchPreviewPage(
      'akeel-preview://local/?p=a.html', deps(f, null))).status).toBe(503)
    expect(f).not.toHaveBeenCalled()
  })

  it('回源 404 → 404 透传', async () => {
    const f = vi.fn(async () => new Response('nf', { status: 404 }))
    expect((await fetchPreviewPage(
      'akeel-preview://local/?p=gone.html', deps(f))).status).toBe(404)
  })

  it('回源 reject → 502 sidecar unreachable', async () => {
    const f = vi.fn(async () => {
      throw new Error('boom')
    })
    expect((await fetchPreviewPage(
      'akeel-preview://local/?p=a.html', deps(f))).status).toBe(502)
  })
})

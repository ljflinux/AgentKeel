import { describe, expect, it } from 'vitest'
import { PREVIEW_CSP, isHtmlPath, parsePreviewPath, previewUrl } from './preview'

describe('preview 纯函数（spec §4.2）', () => {
  it('isHtmlPath 大小写不敏感且只认 .html/.htm', () => {
    expect(isHtmlPath('a.html')).toBe(true)
    expect(isHtmlPath('report.HTML')).toBe(true)
    expect(isHtmlPath('index.HtM')).toBe(true)
    expect(isHtmlPath('a.htm')).toBe(true)
    expect(isHtmlPath('a.md')).toBe(false)
    expect(isHtmlPath('a.html.bak')).toBe(false)
    expect(isHtmlPath('html')).toBe(false)
  })

  it('previewUrl：路径进 query，中文与 # 不破坏 URL 且可往返', () => {
    const u = previewUrl('docs/页面#1.html')
    expect(u.startsWith('akeel-preview://local/?p=')).toBe(true)
    expect(parsePreviewPath(u)).toBe('docs/页面#1.html')
  })

  it('previewUrl 往返：反斜杠与盘符路径不丢段', () => {
    expect(parsePreviewPath(previewUrl('sub\\dir\\x.htm'))).toBe('sub\\dir\\x.htm')
    expect(parsePreviewPath(previewUrl('D:\\ws\\a.html'))).toBe('D:\\ws\\a.html')
  })

  it('parsePreviewPath：无参/坏 URL 返回 null', () => {
    expect(parsePreviewPath('akeel-preview://local/')).toBeNull()
    expect(parsePreviewPath('not a url :://')).toBeNull()
  })

  it('PREVIEW_CSP 锁 default-src none 且无 frame-src', () => {
    expect(PREVIEW_CSP).toContain("default-src 'none'")
    expect(PREVIEW_CSP).toContain("script-src 'unsafe-inline'")
    expect(PREVIEW_CSP).not.toContain('frame-src')
  })
})

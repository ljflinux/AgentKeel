import { describe, expect, it } from 'vitest'
import { externalOpenable, isLocalUrl } from '../src/main/url-gate'

// C1 评审修复的测试：导航门不得用 startsWith 前缀匹配判 URL——
// userinfo 注入（http://127.0.0.1:1@evil.example）能伪造前缀、真实主机
// 是远程站点；必须 new URL 解析后按 hostname 严格相等判本地。
describe('isLocalUrl', () => {
  it('拒绝 userinfo 注入：真实主机是 evil.example，不是 127.0.0.1', () => {
    expect(isLocalUrl('http://127.0.0.1:1@evil.example/x')).toBe(false)
  })

  it('拒绝子域伪装：localhost.evil.example / 127.0.0.1.evil.example', () => {
    expect(isLocalUrl('http://localhost.evil.example/')).toBe(false)
    expect(isLocalUrl('http://127.0.0.1.evil.example/')).toBe(false)
  })

  it('放行合法 loopback 任意端口', () => {
    expect(isLocalUrl('http://127.0.0.1:8321/api/state')).toBe(true)
    expect(isLocalUrl('http://localhost:5173/')).toBe(true)
    expect(isLocalUrl('http://localhost:51730/')).toBe(true) // 前缀串陷阱：非 5173 端口也是本地
    expect(isLocalUrl('http://127.0.0.1')).toBe(true) // 缺省端口
    expect(isLocalUrl('https://localhost/x')).toBe(true) // https 同判
  })

  it('scheme 大小写不敏感（URL 规范化兜底）', () => {
    expect(isLocalUrl('HTTP://LOCALHOST:5173/x')).toBe(true)
  })

  it('放行 file:（钉死语义，含 UNC 形态——导航门只拦远程 http）', () => {
    expect(isLocalUrl('file:///D:/repo/main.py')).toBe(true)
    expect(isLocalUrl('file://evil-host/share')).toBe(true)
  })

  it('拒绝远程 http(s)', () => {
    expect(isLocalUrl('https://example.com/')).toBe(false)
    expect(isLocalUrl('http://evil.example/')).toBe(false)
  })

  it('拒绝非 http(s) scheme', () => {
    expect(isLocalUrl('ms-msdt:msteams')).toBe(false)
    expect(isLocalUrl('search-ms:query=x')).toBe(false)
  })

  it('畸形 URL 返回 false（catch 兜底，不抛）', () => {
    expect(isLocalUrl('not a url')).toBe(false)
    expect(isLocalUrl('http://[::1')).toBe(false)
    expect(isLocalUrl('')).toBe(false)
  })
})

describe('externalOpenable', () => {
  it('仅 http/https 放行', () => {
    expect(externalOpenable('https://example.com/')).toBe(true)
    expect(externalOpenable('http://127.0.0.1:1@evil.example/x')).toBe(true) // 凭据注入在系统浏览器地址栏暴露真实主机，可外抛
  })

  it('拒绝 handler 劫持向量：ms-msdt: / search-ms:', () => {
    expect(externalOpenable('ms-msdt:msteams')).toBe(false)
    expect(externalOpenable('search-ms:query=x')).toBe(false)
  })

  it('拒绝 file:（UNC 形态 file://host/share 不得交系统浏览器）', () => {
    expect(externalOpenable('file:///D:/repo/main.py')).toBe(false)
    expect(externalOpenable('file://evil-host/share')).toBe(false)
  })

  it('畸形 URL 返回 false（catch 兜底，不抛）', () => {
    expect(externalOpenable('not a url')).toBe(false)
    expect(externalOpenable('')).toBe(false)
  })
})

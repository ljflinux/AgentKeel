import { describe, expect, it } from 'vitest'
import { externalOpenable, isLocalUrl, isSelfPageUrl } from '../src/main/url-gate'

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

// M2 will-navigate 收窄（spec §6.2，挂账 52）：prod 态只放行自身页面。
// isLocalUrl 对 file: 恒 true 的语义不变（那是给 setWindowOpenHandler
// 和 dev 态用的）——收窄靠新函数，不动旧函数
describe('isSelfPageUrl', () => {
  const cur = 'file:///D:/repo/out/renderer/index.html'

  it('放行自身页面：同 file: + 同 pathname + 同 search（hash 变化也放行）', () => {
    expect(isSelfPageUrl(cur, cur)).toBe(true)
    expect(isSelfPageUrl(cur + '#hash', cur)).toBe(true)
    expect(isSelfPageUrl(cur + '?x=1', cur)).toBe(false) // search 不同即拦
  })

  it('拦截同协议不同路径的本地 file:（挂账 52 主场景）', () => {
    expect(isSelfPageUrl('file:///C:/Windows/notepad.exe', cur)).toBe(false)
    expect(isSelfPageUrl('file:///D:/repo/other.html', cur)).toBe(false)
  })

  it('拦截不同 host 的 file:（UNC/SMB 形态，host 盲区回归钉）', () => {
    expect(isSelfPageUrl('file://evil-share/D:/repo/out/renderer/index.html', cur)).toBe(false)
  })

  it('盘符大小写与段内 %2E 编码不等同自身页（pathname 严格比较，fail-closed）', () => {
    expect(isSelfPageUrl('file:///d:/repo/out/renderer/index.html', cur)).toBe(false)
    expect(isSelfPageUrl('file:///D:/repo/out/renderer/index%2Ehtml', cur)).toBe(false)
  })

  it('拦截远程 http(s)', () => {
    expect(isSelfPageUrl('https://example.com/', cur)).toBe(false)
  })

  it('当前 URL 不可解析（初载前 getURL()==""）一律拦截（fail-closed）', () => {
    expect(isSelfPageUrl(cur, '')).toBe(false)
  })

  it('畸形 URL 返回 false（catch 兜底，不抛）', () => {
    expect(isSelfPageUrl('not a url', cur)).toBe(false)
  })
})

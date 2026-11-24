/** URL 导航门纯函数（评审 C1 修复）：零 electron import——vitest 可直测。
 *  禁用 startsWith 前缀匹配：`http://127.0.0.1:1@evil.example/x` 的真实
 *  主机是 evil.example，前缀串（localhost:51730）也能伪装命中 5173。
 *  语义钉死：
 *  - isLocalUrl：file: 放行；http/https 且 hostname 严格等于 127.0.0.1 或
 *    localhost（任意端口）放行；解析失败一律 false。
 *  - externalOpenable：仅 http/https 放行——挡 file: UNC、ms-msdt:、
 *    search-ms: 等 handler 劫持 / 凭据泄漏向量。 */

function parse(u: string): URL | null {
  try {
    return new URL(u)
  } catch {
    return null
  }
}

export function isLocalUrl(u: string): boolean {
  const parsed = parse(u)
  if (!parsed) return false
  if (parsed.protocol === 'file:') return true
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return false
  return parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost'
}

export function externalOpenable(u: string): boolean {
  const parsed = parse(u)
  if (!parsed) return false
  return parsed.protocol === 'http:' || parsed.protocol === 'https:'
}

/** M2 will-navigate 收窄（spec §6.2，挂账 52）：prod 态只放行应用自身
 *  页面——file: 协议且 host+pathname+search 与当前页一致（hash 变化放
 *  行）。host 必比：file://evil-share/…（UNC/SMB 形态）pathname 可与自
 *  身页完全一致，漏比即放行远程共享路径。正常 loadFile 两侧 host 均空
 *  串，零假阴性。isLocalUrl 不动（setWindowOpenHandler 与 dev 态仍用，
 *  语义钉死）。 */
export function isSelfPageUrl(url: string, currentUrl: string): boolean {
  try {
    const next = new URL(url)
    const cur = new URL(currentUrl)
    return (
      next.protocol === 'file:' &&
      cur.protocol === 'file:' &&
      next.host === cur.host &&
      next.pathname === cur.pathname &&
      next.search === cur.search
    )
  } catch {
    return false
  }
}

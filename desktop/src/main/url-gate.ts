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

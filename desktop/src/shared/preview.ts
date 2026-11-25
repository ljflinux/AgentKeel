/** akeel-preview:// 协议共享纯函数（spec §4.2）：renderer 造 iframe src、
 *  main handler 解析——两端共用一份事实源。零依赖纯 TS，vitest 直接可测 */

export const PREVIEW_SCHEME = 'akeel-preview'

/** iframe 响应显式 CSP：default-src 'none' 锁死一切外联；脚本/样式仅内联
 *  （静态导出页形态）；图片放 data:；form-action 'none' 防表单外提。
 *  刻意无 frame-src——预览页自身不嵌框。自导航（location.href /
 *  meta refresh / base+链接）不在响应 CSP 射程内，由消费端 iframe
 *  sandbox（无 allow-same-origin）+ 主进程远程内容外抛姿态缓解 */
export const PREVIEW_CSP =
  "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; form-action 'none'"

/** 大小写不敏感 .html/.htm 判定（spec §4.2） */
export function isHtmlPath(p: string): boolean {
  return /\.html?$/i.test(p)
}

/** workspace 相对路径 → iframe src。路径进 query 而非 pathname：
 *  绕开盘符/反斜杠/中文/井号的 URL 解析歧义 */
export function previewUrl(p: string): string {
  return `${PREVIEW_SCHEME}://local/?p=${encodeURIComponent(p)}`
}

/** 协议入口 URL → workspace 相对路径；无参或坏 URL 返回 null */
export function parsePreviewPath(url: string): string | null {
  try {
    return new URL(url).searchParams.get('p')
  } catch {
    return null
  }
}

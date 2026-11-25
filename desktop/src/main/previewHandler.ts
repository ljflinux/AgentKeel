import { PREVIEW_CSP, isHtmlPath, parsePreviewPath } from '../shared/preview'

export interface PreviewHandlerDeps {
  getPort(): number | null
  getAuthHeader(): Record<string, string>
  /** 收窄为 string 入参：装配侧（net.fetch）与测试 mock 都只按两参结构
   *  匹配——typeof fetch 的宽并集会掩盖装配处丢 init 的静默 bug */
  fetchImpl: (url: string, init?: RequestInit) => Promise<Response>
}

export async function fetchPreviewPage(
  url: string,
  deps: PreviewHandlerDeps
): Promise<Response> {
  const p = parsePreviewPath(url)
  const port = deps.getPort()
  if (!p || port === null) {
    return new Response('preview unavailable', { status: 503 })
  }
  // 非 html 直接 404（spec §4.2 之 3）：协议入口不服务任意 workspace 文件。
  // 目录穿越防御委托 sidecar 单点（api_workspace_file pathlib.resolve
  // 解 symlink + 统一 404，pytest 已钉死）——主进程不复制词法校验
  if (!isHtmlPath(p)) {
    return new Response('not found', { status: 404 })
  }
  try {
    const r = await deps.fetchImpl(
      `http://127.0.0.1:${port}/api/workspace/file?path=${encodeURIComponent(p)}`,
      { headers: deps.getAuthHeader() }
    )
    if (!r.ok) return new Response('not found', { status: 404 })
    // sidecar 回 JSON 信封 {path, content, truncated}（api_workspace_file）
    // ——只取 content 字段进 iframe（spec §4.2 之 2），整包透传会渲染 JSON
    const j = (await r.json()) as { content?: string }
    return new Response(j.content ?? '', {
      headers: { 'Content-Type': 'text/html; charset=utf-8',
                 'Content-Security-Policy': PREVIEW_CSP }
    })
  } catch {
    return new Response('sidecar unreachable', { status: 502 })
  }
}

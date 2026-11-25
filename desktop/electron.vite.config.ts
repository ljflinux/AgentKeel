import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig, externalizeDepsPlugin } from 'electron-vite'
import react from '@vitejs/plugin-react'
import type { Plugin } from 'vite'

// CSP 多策略取交集（W3C 规格）：dev 下 index.html 的严格 meta 与主进程注入
// 的宽松响应头并存，交集会把 HMR 掐死——serve 时摘 meta，build 保留（评审 I1）
const stripCspMetaInDev = (): Plugin => ({
  name: 'strip-csp-meta-in-dev',
  transformIndexHtml(html, ctx) {
    if (!ctx.server) return html
    return html.replace(
      /<meta\s+http-equiv="Content-Security-Policy"[^>]*>/i,
      '<!-- CSP 由 dev 响应头注入（宽松值）；生产 build 保留 meta 严格值 -->'
    )
  }
})

const pkg = JSON.parse(
  readFileSync(fileURLToPath(new URL('./package.json', import.meta.url)),
               'utf8')) as { version: string }

export default defineConfig({
  main: { plugins: [externalizeDepsPlugin()] },
  preload: { plugins: [externalizeDepsPlugin()] },
  renderer: {
    plugins: [react(), stripCspMetaInDev()],
    // 关于卡版本号构建期注入（spec §3.2）；vitest 侧由 version.ts 兜底
    define: { VITE_APP_VERSION: JSON.stringify(pkg.version) }
  }
})

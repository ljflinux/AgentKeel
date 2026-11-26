import { app, BrowserWindow, dialog, ipcMain, Menu, net, protocol,
         session, shell } from 'electron'
import { join } from 'node:path'
import { homedir } from 'node:os'
import { SidecarManager } from './sidecar'
import { generateToken } from './token'
import { externalOpenable, isLocalUrl, isSelfPageUrl } from './url-gate'
import { PREVIEW_SCHEME } from '../shared/preview'
import { fetchPreviewPage } from './previewHandler'
import { buildWindowOptions } from './windowOptions'
import type { SidecarStatus } from '../shared/types'

const isDev = !!process.env.ELECTRON_RENDERER_URL // electron-vite 约定
const DEV_URL = process.env.ELECTRON_RENDERER_URL

// 会话 token（spec §6.1）：主进程生成一次，spawn env 注入与 IPC 下发共用
const sessionToken = generateToken()

// 去英文默认菜单（M4 spec §6.2）：应用菜单整体移除；devtools 快捷键在
// createWindow 内 !app.isPackaged 分支补注册（打包版不注册）
Menu.setApplicationMenu(null)

/** html 预览协议（spec §4.2）：standard 的真实收益在 renderer 侧 iframe
 *  文档语义（规整 origin、location.search 可用）；协议注册必须在 app
 *  ready 前 */
protocol.registerSchemesAsPrivileged([
  {
    scheme: PREVIEW_SCHEME,
    privileges: { standard: true, secure: true, supportFetchAPI: true, stream: true }
  }
])

/** sidecar 端口（handler 闭包读变量拿最新值，restart 换端口不需重注册；
 *  null = sidecar 未就绪，预览一律 503） */
let sidecarPort: number | null = null

let win: BrowserWindow | null = null
let manager: SidecarManager | null = null
let quitting = false

/** 系统浏览器外抛门（评审 I1/M4）：仅 http/https——file: UNC、ms-msdt:、
 *  search-ms: 等一律静默丢弃；Windows 无协议处理器时 openExternal 会
 *  reject，catch 吞掉防 unhandled rejection。 */
function openExternally(url: string): void {
  if (!externalOpenable(url)) return
  void shell.openExternal(url).catch(() => {})
}

function createWindow(): void {
  // 闭包持有局部 w（评审 M2）：closed 时若模块级 win 仍指向本实例才置
  // null——不再捕获可能已陈旧的模块引用
  const w = new BrowserWindow(buildWindowOptions(process.platform))
  win = w

  // 默认菜单已移除，devtools 快捷键补注册（仅 dev；spec §6.2）
  if (!app.isPackaged) {
    w.webContents.on('before-input-event', (e, input) => {
      if (input.type !== 'keyDown') return
      const isDevtools = input.key === 'F12' ||
        (input.control && input.shift && input.key.toLowerCase() === 'i')
      if (isDevtools) {
        w.webContents.toggleDevTools()
        e.preventDefault()
      }
    })
  }

  // 外链导航门（spec §3.3 + 评审 C1）：LLM 回答带 URL 是常态，链接点击
  // 不得让窗口导航到远程内容。判本地用 url-gate 的 URL 解析（hostname
  // 严格相等，userinfo 注入/前缀串骗不过 startsWith）。新窗口一律拒：
  // 本地链接静默 deny；非本地交系统浏览器后 deny
  w.webContents.setWindowOpenHandler(({ url }) => {
    if (!isLocalUrl(url)) openExternally(url)
    return { action: 'deny' }
  })
  w.webContents.on('will-navigate', (e, url) => {
    // M2 收窄（spec §6.2，挂账 52）：prod 态（file: 加载）只放行自身页面
    // ——同页 hash 变化/程序性 reload 放行，其余一律 preventDefault；
    // 可外抛的（http/https）交系统浏览器，file: 等不可外抛的直接拦死。
    // dev 态（5173 HMR reload）行为不变：isLocalUrl 判本地
    if (isDev && DEV_URL) {
      if (!isLocalUrl(url)) {
        e.preventDefault()
        openExternally(url)
      }
      return
    }
    if (!isSelfPageUrl(url, w.webContents.getURL())) {
      e.preventDefault()
      if (externalOpenable(url)) openExternally(url)
    }
  })

  if (isDev && DEV_URL) {
    w.loadURL(DEV_URL)
  } else {
    w.loadFile(join(__dirname, '../renderer/index.html'))
  }
  // 时序缝防护（评审 I3）：sidecar 起得快时 ready 推送可能早于页面 load
  // 完成——did-finish-load 补发一次；renderer mount 侧另有 getStatus 主动
  // 拉初值，两道互补（补发缺帧场景由 getStatus 兜住）
  w.webContents.on('did-finish-load', () => {
    if (lastStatus && win && !win.isDestroyed()) {
      win.webContents.send('sidecar:status', lastStatus)
    }
  })
  w.on('closed', () => {
    if (win === w) win = null
  })
}

/** dev HMR 的 CSP：renderer/index.html 的 meta 只管生产（file://）；
 *  dev 页面由 5173 服务，响应头可挂——对 dev 响应注入宽松值（React
 *  refresh preamble 是 inline script，严格 meta 会掐死 HMR）。 */
function installDevCsp(): void {
  session.defaultSession.webRequest.onHeadersReceived(
    { urls: ['http://localhost:5173/*'] },
    (details, callback) => {
      callback({
        responseHeaders: {
          ...details.responseHeaders,
          'Content-Security-Policy': [
            "default-src 'self'; script-src 'self' 'unsafe-inline' http://localhost:5173; style-src 'self' 'unsafe-inline'; connect-src 'self' http://127.0.0.1:* http://localhost:5173 ws://localhost:5173; img-src 'self' data:; frame-src akeel-preview:"
          ]
        }
      })
    }
  )
}

let lastStatus: SidecarStatus | null = null

function pushStatus(s: SidecarStatus): void {
  lastStatus = s
  if (win && !win.isDestroyed()) win.webContents.send('sidecar:status', s) // 评审 M1
}

app.whenReady().then(async () => {
  // html 预览 handler（spec §4.2）：逻辑本体在 previewHandler.ts（注入式
  // 纯函数、vitest 直测）；此处只装配 electron 件与 token——token 永不进
  // iframe URL，renderer 拿到的只是 akeel-preview:// 地址
  protocol.handle(PREVIEW_SCHEME, (req) =>
    fetchPreviewPage(req.url, {
      getPort: () => sidecarPort,
      getAuthHeader: () => ({ Authorization: `Bearer ${sessionToken}` }),
      fetchImpl: (u, init) => net.fetch(u, init)
    }))
  if (isDev) installDevCsp()
  createWindow()

  // dev：desktop/ 的上一级是仓库根（main.py 所在处）；打包形态归第二批
  const repoRoot = join(app.getAppPath(), '..')
  manager = new SidecarManager({
    cwd: repoRoot,
    workspace: process.env.AGENTKEEL_WORKSPACE || homedir(),
    token: sessionToken,
    onStatus: pushStatus
  })

  // 初值兜底（评审 I3）：推送与 renderer effect 注册之间有时序缝，mount
  // 时主动拉一次 lastStatus
  ipcMain.handle('sidecar:status:get', () => lastStatus)

  // token 是必发件（spec §6.1）：渲染端拿不到时直接让 IPC 抛错，不设降级
  ipcMain.handle('auth:token:get', () => sessionToken)

  ipcMain.handle('sidecar:retry', async () => {
    if (!manager) return
    try {
      sidecarPort = await manager.restart() // 失败时 onStatus 已推 error
    } catch {
      // 失败即作废旧端口：防 Bearer 发往抢占端口的陌生进程，预览回 503 未就绪
      sidecarPort = null
      /* 已推送，此处只兜住 reject 不炸主进程 */
    }
  })

  ipcMain.handle('dialog:pickFiles', async () => {
    if (!win || win.isDestroyed()) return [] // 评审 M1：销毁后调用其方法会抛
    const r = await dialog.showOpenDialog(win, {
      properties: ['openFile', 'multiSelections'],
      filters: [
        {
          name: '文本/代码文件',
          extensions: [
            'txt', 'md', 'py', 'ts', 'tsx', 'js', 'jsx', 'json',
            'yaml', 'yml', 'toml', 'csv', 'html', 'css', 'java',
            'go', 'rs', 'sh', 'sql', 'log', 'xml'
          ]
        },
        { name: '全部文件', extensions: ['*'] }
      ]
    })
    return r.canceled ? [] : r.filePaths
  })

  try {
    sidecarPort = await manager.start()
  } catch {
    // 失败即作废旧端口：防 Bearer 发往抢占端口的陌生进程，预览回 503 未就绪
    sidecarPort = null
    /* start 内部已推 error 状态，renderer 错误屏接管（含重试按钮） */
  }
})

app.on('window-all-closed', () => app.quit())

app.on('before-quit', (e) => {
  if (quitting || !manager) return
  // quit 事件里做异步收尾的 Electron 惯用法：先拦、收完树、再真退
  e.preventDefault()
  quitting = true
  void manager.stop().finally(() => app.quit())
})

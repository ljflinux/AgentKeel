import { app, BrowserWindow, dialog, ipcMain, session, shell } from 'electron'
import { join } from 'node:path'
import { homedir } from 'node:os'
import { SidecarManager } from './sidecar'
import type { SidecarStatus } from '../shared/types'

const isDev = !!process.env.ELECTRON_RENDERER_URL // electron-vite 约定
const DEV_URL = process.env.ELECTRON_RENDERER_URL

let win: BrowserWindow | null = null
let manager: SidecarManager | null = null
let quitting = false

function createWindow(): void {
  win = new BrowserWindow({
    width: 1200,
    height: 800,
    minWidth: 900,
    minHeight: 600,
    title: 'AgentKeel',
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      // 三开关显式写——默认值虽同，显式是安全基线的自文档（spec §3.3）
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false
    }
  })

  // 外链导航门（spec §3.3）：LLM 回答带 URL 是常态，链接点击不得让窗口
  // 导航到远程内容——新窗口一律拒、非本地导航一律交系统浏览器
  const isLocalUrl = (u: string): boolean =>
    u.startsWith('file:') ||
    u.startsWith('http://127.0.0.1:') ||
    u.startsWith('http://localhost:5173')
  win.webContents.setWindowOpenHandler(({ url }) => {
    void shell.openExternal(url)
    return { action: 'deny' }
  })
  win.webContents.on('will-navigate', (e, url) => {
    if (!isLocalUrl(url)) {
      e.preventDefault()
      void shell.openExternal(url)
    }
  })

  if (isDev && DEV_URL) {
    win.loadURL(DEV_URL)
  } else {
    win.loadFile(join(__dirname, '../renderer/index.html'))
  }
  // 时序缝防护（评审 I3）：sidecar 起得快时 ready 推送可能早于页面 load
  // 完成——did-finish-load 补发一次；renderer mount 侧另有 getStatus 主动
  // 拉初值，两道互补（补发缺帧场景由 getStatus 兜住）
  win.webContents.on('did-finish-load', () => {
    if (lastStatus) win?.webContents.send('sidecar:status', lastStatus)
  })
  win.on('closed', () => {
    win = null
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
            "default-src 'self'; script-src 'self' 'unsafe-inline' http://localhost:5173; style-src 'self' 'unsafe-inline'; connect-src 'self' http://127.0.0.1:* http://localhost:5173 ws://localhost:5173; img-src 'self' data:"
          ]
        }
      })
    }
  )
}

let lastStatus: SidecarStatus | null = null

function pushStatus(s: SidecarStatus): void {
  lastStatus = s
  win?.webContents.send('sidecar:status', s)
}

app.whenReady().then(async () => {
  if (isDev) installDevCsp()
  createWindow()

  // dev：desktop/ 的上一级是仓库根（main.py 所在处）；打包形态归第二批
  const repoRoot = join(app.getAppPath(), '..')
  manager = new SidecarManager({
    cwd: repoRoot,
    workspace: process.env.AGENTKEEL_WORKSPACE || homedir(),
    onStatus: pushStatus
  })

  // 初值兜底（评审 I3）：推送与 renderer effect 注册之间有时序缝，mount
  // 时主动拉一次 lastStatus
  ipcMain.handle('sidecar:status:get', () => lastStatus)

  ipcMain.handle('sidecar:retry', async () => {
    if (!manager) return
    try {
      await manager.restart() // 失败时 onStatus 已推 error
    } catch {
      /* 已推送，此处只兜住 reject 不炸主进程 */
    }
  })

  ipcMain.handle('dialog:pickFiles', async () => {
    if (!win) return []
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
    await manager.start()
  } catch {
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

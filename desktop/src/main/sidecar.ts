import { spawn, type ChildProcess } from 'node:child_process'
import { createServer } from 'node:net'
import type { SidecarStatus } from '../shared/types'

export interface SidecarOptions {
  command?: string // 默认 "python"
  args?: string[] // 默认 ["main.py", "--web"]
  cwd: string // 仓库根（main.py 所在处）——electron 侧事实由调用方算好传入
  workspace: string // AGENT_WORKSPACE（tools 沙箱 / bash cwd / prompt 三处效应）
  port?: number // 注入端口（测试确定性）；缺省取系统空闲端口
  readinessTimeoutMs?: number // 默认 60_000（MCP 冷启动可超 30s，spec §3.2）
  onStatus?: (s: SidecarStatus) => void
}

const sleep = (ms: number): Promise<void> =>
  new Promise((r) => setTimeout(r, ms))

async function getFreePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = createServer()
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address() as { port: number }
      srv.close(() => resolve(port))
    })
    srv.on('error', reject)
  })
}

/** Python sidecar 生命周期：spawn → 健康探测 → taskkill 收树。
 *  刻意只用 node API、不 import electron——vitest 直接可测（单测 mock
 *  child_process + stub fetch 即可，无需起真 Electron）。 */
export class SidecarManager {
  private child: ChildProcess | null = null
  private readonly command: string
  private readonly args: string[]
  private readonly cwd: string
  private readonly workspace: string
  private readonly port?: number
  private readonly readinessTimeoutMs: number
  private readonly onStatus?: (s: SidecarStatus) => void

  constructor(opts: SidecarOptions) {
    this.command = opts.command ?? 'python'
    this.args = opts.args ?? ['main.py', '--web']
    this.cwd = opts.cwd
    this.workspace = opts.workspace
    this.port = opts.port
    this.readinessTimeoutMs = opts.readinessTimeoutMs ?? 60_000
    this.onStatus = opts.onStatus
  }

  /** 运行时探测（spec §3.2.5）：先 spawn 一个 `python --version`，error
   *  事件（ENOENT）或非零退出都判缺失——宁可提前失败，也不 spawn 主进程
   *  后干等 60s 超时。探测进程 stdio ignore、瞬时即逝，不收树。 */
  private probeRuntime(): Promise<void> {
    return new Promise((resolve, reject) => {
      const p = spawn(this.command, ['--version'], {
        stdio: 'ignore',
        windowsHide: true
      })
      p.on('error', (e) =>
        reject(new Error(`Python 运行时不可用：${e.message}`))
      )
      p.on('exit', (code) => {
        if (code === 0) resolve()
        else reject(new Error(`Python 运行时不可用（--version 退出码 ${code}）`))
      })
    })
  }

  async start(): Promise<number> {
    try {
      await this.probeRuntime()
    } catch (e) {
      this.onStatus?.({ phase: 'error', error: String(e) })
      throw e
    }
    const port = this.port ?? (await getFreePort())
    this.onStatus?.({ phase: 'starting', port })
    // env 只覆盖两键、其余继承——PATH 必须继承，否则 Windows 找不到 python
    const child = spawn(this.command, this.args, {
      cwd: this.cwd,
      env: {
        ...process.env,
        WEB_PORT: String(port),
        AGENT_WORKSPACE: this.workspace
      },
      stdio: 'inherit', // dev 期 sidecar 日志直通终端；打包后无控制台静默无害
      windowsHide: true
    })
    this.child = child
    // spawn 失败（ENOENT → 'error'）与进程早亡（'exit'）必须即时失败——
    // 否则要干等 60s 就绪超时才知道 spawn 根本没起来。事件直接驱动 race
    // 支 reject（无轮询间隙）；race 已 settle 后再 reject 是 no-op，
    // start 成功后 stop() 触发的正常 exit 同样无副作用
    try {
      await Promise.race([
        this.waitReady(port),
        new Promise<never>((_, reject) => {
          child.on('error', (e) =>
            reject(e instanceof Error ? e : new Error(String(e)))
          )
          child.on('exit', () =>
            reject(new Error('sidecar 进程在就绪探测期间退出'))
          )
        })
      ])
    } catch (e) {
      this.child = null
      this.onStatus?.({ phase: 'error', port, error: String(e) })
      throw e
    }
    this.onStatus?.({ phase: 'ready', port })
    return port
  }

  async restart(): Promise<number> {
    await this.stop()
    return this.start()
  }

  /** Windows 主场：taskkill /T /F 杀整棵树——真正会泄漏的孙进程是 MCP
   *  server 子树（mcp.py Popen 的 client→cmd.exe→uvx 多层），child.kill()
   *  只杀直接子进程。/F 跳过 python 侧 finally（mcp.shutdown()），由 /T
   *  兜住子树，可接受（spec §3.2 同款取舍）。非 win 分支只求不炸。 */
  async stop(): Promise<void> {
    const child = this.child
    this.child = null
    if (!child?.pid) return
    if (process.platform === 'win32') {
      await new Promise<void>((resolve) => {
        const killer = spawn(
          'taskkill',
          ['/pid', String(child.pid), '/T', '/F'],
          { windowsHide: true, stdio: 'ignore' }
        )
        killer.on('exit', () => resolve())
        killer.on('error', () => resolve()) // taskkill 不存在也不卡退出
      })
    } else {
      child.kill('SIGTERM')
    }
  }

  /** 轮询 GET /api/state 直到 200（M1 就绪口径）。500ms 间隔、deadline
   *  上限；连接拒绝与 5xx 同等对待（都算「未就绪」继续等）。 */
  private async waitReady(port: number): Promise<void> {
    const url = `http://127.0.0.1:${port}/api/state`
    const deadline = Date.now() + this.readinessTimeoutMs
    while (Date.now() < deadline) {
      try {
        const r = await fetch(url)
        if (r.ok) return
      } catch {
        /* 未起或未就绪，继续轮询 */
      }
      await sleep(500)
    }
    throw new Error(
      `sidecar 未在 ${this.readinessTimeoutMs}ms 内就绪（GET ${url}）`
    )
  }
}

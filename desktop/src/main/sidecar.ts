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

/** 活性判据（评审 C1）：pid 存在且 exitCode/signalCode 均为 null 才算
 *  活着——ENOENT 无 pid、早亡已置 exitCode/signalCode，任一不满足即跳过
 *  收树，避免对 pid 复用者空杀/误杀。谓词顺带把 pid 收窄成 number，
 *  调用方无需再判 undefined。 */
function isAlive(
  child: ChildProcess | null
): child is ChildProcess & { pid: number } {
  return !!child?.pid && child.exitCode === null && child.signalCode === null
}

/** Python sidecar 生命周期：spawn → 健康探测 → taskkill 收树。
 *  刻意只用 node API、不 import electron——vitest 直接可测（单测 mock
 *  child_process + stub fetch 即可，无需起真 Electron）。 */
export class SidecarManager {
  private child: ChildProcess | null = null
  /** I3 世代守卫：start/stop 每次进出都推进；in-flight start 在关键点
   *  比对世代，被 stop/restart 打断即放弃，不与后续生命周期打架 */
  private epoch = 0
  /** M1 轮询取消：start 失败/被打断置位，waitReady 每轮循环开头检查，
   *  置位即返回——输家不再对死端口空轮到 deadline */
  private pollCancelled = false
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
    // I3 隐式清理：上一个 child 若还活着先收树——顺序双 start 不再覆盖泄漏
    if (isAlive(this.child)) await this.killTree(this.child.pid)
    this.child = null
    this.pollCancelled = false
    const myEpoch = ++this.epoch
    try {
      await this.probeRuntime()
    } catch (e) {
      this.onStatus?.({ phase: 'error', error: String(e) })
      throw e
    }
    // 世代已变（stop/restart 插入）→ 放弃；sidecar 尚未起，直接 throw
    if (myEpoch !== this.epoch) {
      throw new Error('start 已被 stop/restart 打断（探测后放弃）')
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
          // I2：打包态无控制台，退出码/信号是唯一取证，必须进错误文案
          child.on('exit', (code, signal) =>
            reject(
              new Error(
                `sidecar 进程在就绪探测期间退出（code=${code}, signal=${signal}）`
              )
            )
          )
        })
      ])
    } catch (e) {
      // C1：超时/异常路径活性清理——树还活着就收掉再放弃，否则 python +
      // MCP 子树全泄漏，且句柄置 null 后 stop() 变 no-op、消费方无自救。
      // 用局部 child（不读 this.child——后者可能已被并发改写）
      this.pollCancelled = true // M1：输家 waitReady 即刻停轮
      if (isAlive(child)) await this.killTree(child.pid)
      this.child = null
      this.onStatus?.({ phase: 'error', port, error: String(e) })
      throw e
    }
    // race settle 后世代已变（stop 打断）→ C1 同款活性清理 + 放弃
    if (myEpoch !== this.epoch) {
      this.pollCancelled = true
      if (isAlive(child)) await this.killTree(child.pid)
      this.child = null
      throw new Error('start 已被 stop/restart 打断（就绪后放弃）')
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
   *  兜住子树，可接受（spec §3.2 同款取舍）。非 win 分支只求不炸。
   *  stop() 与 start() 的失败清理共用本方法（评审 C1）。 */
  private killTree(pid: number): Promise<void> {
    return new Promise<void>((resolve) => {
      const killer = spawn(
        'taskkill',
        ['/pid', String(pid), '/T', '/F'],
        { windowsHide: true, stdio: 'ignore' }
      )
      killer.on('exit', () => resolve())
      killer.on('error', () => resolve()) // taskkill 不存在也不卡退出
    })
  }

  async stop(): Promise<void> {
    this.epoch++ // I3：推进世代，打断 in-flight start
    const child = this.child
    this.child = null
    if (!child?.pid) return
    if (process.platform === 'win32') {
      await this.killTree(child.pid)
    } else {
      child.kill('SIGTERM')
    }
  }

  /** 轮询 GET /api/state 直到 200（M1 就绪口径）。500ms 间隔、deadline
   *  上限；连接拒绝、5xx 与单请求超时 abort 同等对待（都算「未就绪」
   *  继续等）；start 已失败/被打断时循环取消标志即时停轮（评审 M1）。 */
  private async waitReady(port: number): Promise<void> {
    const url = `http://127.0.0.1:${port}/api/state`
    const deadline = Date.now() + this.readinessTimeoutMs
    while (Date.now() < deadline) {
      if (this.pollCancelled) return
      try {
        // I1：单请求 2s 硬超时——单个挂死请求不再击穿整体 deadline
        const r = await fetch(url, { signal: AbortSignal.timeout(2000) })
        if (r.ok) return
      } catch {
        /* 未起/未就绪/单请求 abort，继续轮询 */
      }
      await sleep(500)
    }
    throw new Error(
      `sidecar 未在 ${this.readinessTimeoutMs}ms 内就绪（GET ${url}）`
    )
  }
}

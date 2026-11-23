// @vitest-environment node
// SidecarManager 单测：mock node:child_process + stub 全局 fetch。
// 真实 spawn/uvicorn 路径由 Chunk 4 E2E 覆盖，本文件只管逻辑。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// vi.hoisted：vi.mock 工厂被提升到文件顶，其内引用的外部变量须同提升，
// 否则 "Cannot access before initialization"（vitest 惯用法）
const spawnMock = vi.hoisted(() => vi.fn())
vi.mock('node:child_process', () => ({
  spawn: (...a: unknown[]) => spawnMock(...a)
}))

import { SidecarManager } from '../src/main/sidecar'
import type { SidecarStatus } from '../src/shared/types'

/** 可触发事件的假进程：on 注册 / fire 手动触发。
 *  exitCode/signalCode 补齐真实 ChildProcess 字段——实现的活性判据
 *  （pid + 双 null）靠它们区分「活着」与「早亡/ENOENT」（评审 C1）。
 *  实现有三类 spawn 要分流：运行时探测（args[0]==='--version'）、
 *  工作 spawn（['main.py','--web']）与收树 taskkill（args[0]==='/pid'）；
 *  error/exit 路径靠 fire 驱动 */
function fakeProcess() {
  const handlers = new Map<string, Array<(...a: unknown[]) => void>>()
  return {
    pid: 4321 as number | undefined,
    killed: false,
    exitCode: null as number | null,
    signalCode: null as string | null,
    kill: vi.fn(),
    on: (ev: string, cb: (...a: unknown[]) => void) => {
      const arr = handlers.get(ev) ?? []
      arr.push(cb)
      handlers.set(ev, arr)
    },
    fire: (ev: string, ...rest: unknown[]) => {
      for (const cb of handlers.get(ev) ?? []) cb(...rest)
    }
  }
}

/** 默认桩：探测异步 exit(0)（通过）；工作 spawn 正常起、不发事件；
 *  taskkill 异步 exit(0)（收树即返回，killTree 才能兑现） */
function stubHappyPath(): void {
  spawnMock.mockImplementation((_cmd: unknown, args: string[]) => {
    const p = fakeProcess()
    if (args[0] === '--version') queueMicrotask(() => p.fire('exit', 0))
    if (args[0] === '/pid') queueMicrotask(() => p.fire('exit', 0))
    return p
  })
}

const baseOpts = {
  cwd: 'D:/repo',
  workspace: 'C:/Users/me',
  port: 49152,
  readinessTimeoutMs: 500
}

describe('SidecarManager', () => {
  beforeEach(() => {
    spawnMock.mockReset()
    // 健康探测默认通过
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200 })))
  })
  afterEach(() => vi.unstubAllGlobals())

  it('spawn 带 WEB_PORT / AGENT_WORKSPACE env 且 windowsHide；onStatus 序列 starting→ready', async () => {
    stubHappyPath()
    const statuses: SidecarStatus[] = []
    const m = new SidecarManager({ ...baseOpts, onStatus: (s) => statuses.push(s) })
    await expect(m.start()).resolves.toBe(49152)
    expect(statuses.map((s) => s.phase)).toEqual(['starting', 'ready'])
    expect(statuses[1].port).toBe(49152)
    expect(spawnMock).toHaveBeenCalledWith(
      'python',
      ['main.py', '--web'],
      expect.objectContaining({
        cwd: 'D:/repo',
        windowsHide: true,
        env: expect.objectContaining({
          WEB_PORT: '49152',
          AGENT_WORKSPACE: 'C:/Users/me'
        })
      })
    )
  })

  it('非 200 响应继续轮询，200 才就绪', async () => {
    stubHappyPath()
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, status: 500 })
      .mockResolvedValueOnce({ ok: true, status: 200 })
    vi.stubGlobal('fetch', fetchMock)
    // deadline 必须容下两次轮询：首次 500 后 sleep 500ms 再试，
    // 500ms 的 deadline 会在第二次 fetch 前到期（评审 B1 时序核算）
    const m = new SidecarManager({ ...baseOpts, readinessTimeoutMs: 3000 })
    await expect(m.start()).resolves.toBe(49152)
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('超时未就绪 → start reject 且 onStatus(error)', async () => {
    stubHappyPath()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('fetch failed') // 模拟 ECONNREFUSED
      })
    )
    const statuses: SidecarStatus[] = []
    const m = new SidecarManager({
      ...baseOpts,
      readinessTimeoutMs: 100,
      onStatus: (s) => statuses.push(s)
    })
    await expect(m.start()).rejects.toThrow(/就绪/)
    expect(statuses.at(-1)).toMatchObject({ phase: 'error' })
  })

  it('超时 reject 后活性清理：taskkill 收整棵树（评审 C1 泄漏修复）', async () => {
    stubHappyPath()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('fetch failed')
      })
    )
    const m = new SidecarManager({ ...baseOpts, readinessTimeoutMs: 100 })
    await expect(m.start()).rejects.toThrow(/就绪/)
    // 假进程 pid 4321 且双 null（活）——超时放弃前必须收树，
    // 否则 python + MCP 子树全泄漏（评审 C1 主场景）
    expect(spawnMock).toHaveBeenCalledWith(
      'taskkill',
      ['/pid', '4321', '/T', '/F'],
      expect.objectContaining({ windowsHide: true })
    )
  })

  it('python --version 探测失败 → start reject 且不触工作 spawn（spec §3.2.5）', async () => {
    spawnMock.mockImplementation((_cmd: unknown, args: string[]) => {
      const p = fakeProcess()
      if (args[0] === '--version') queueMicrotask(() => p.fire('exit', 9009))
      return p
    })
    const statuses: SidecarStatus[] = []
    const m = new SidecarManager({ ...baseOpts, onStatus: (s) => statuses.push(s) })
    await expect(m.start()).rejects.toThrow(/Python/)
    expect(statuses.at(-1)).toMatchObject({ phase: 'error' })
    const workSpawns = spawnMock.mock.calls.filter(
      (c) => (c[1] as string[])[0] === 'main.py'
    )
    expect(workSpawns).toHaveLength(0)
  })

  it('spawn ENOENT（child error 事件）→ start reject 而非 uncaught 崩溃', async () => {
    stubHappyPath()
    // Node 语义：spawn 失败发 child 'error' 事件，无监听者即 uncaught
    // exception——评审 I2 的主进程崩溃点，此用例钉住「有监听者」。
    // 真 ENOENT 的 child 无 pid（句柄不可杀），活性判据必须据此跳过收树
    spawnMock.mockImplementation((_cmd: unknown, args: string[]) => {
      const p = fakeProcess()
      if (args[0] === '--version') queueMicrotask(() => p.fire('exit', 0))
      else {
        p.pid = undefined
        queueMicrotask(() => p.fire('error', new Error('spawn python ENOENT')))
      }
      return p
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('fetch failed')
      })
    )
    const statuses: SidecarStatus[] = []
    const m = new SidecarManager({ ...baseOpts, onStatus: (s) => statuses.push(s) })
    await expect(m.start()).rejects.toThrow(/ENOENT/)
    expect(statuses.at(-1)).toMatchObject({ phase: 'error' })
    // C1：ENOENT 无 pid——绝不空杀（taskkill /pid undefined 误伤无辜进程）
    expect(spawnMock.mock.calls.filter((c) => c[0] === 'taskkill')).toHaveLength(0)
  })

  it('工作进程早亡（exit）→ reject 带退出码取证且不误杀（I2 + C1 活性判据）', async () => {
    spawnMock.mockImplementation((_cmd: unknown, args: string[]) => {
      const p = fakeProcess()
      if (args[0] === '--version') queueMicrotask(() => p.fire('exit', 0))
      else {
        // 早亡：先置 exitCode 再发事件——真实 Node 语义；活性判据必须
        // 据此跳过收树（该 pid 可能已被复用，误杀就是杀别人）
        queueMicrotask(() => {
          p.exitCode = 1
          p.fire('exit', 1, null)
        })
      }
      return p
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('fetch failed')
      })
    )
    const statuses: SidecarStatus[] = []
    const m = new SidecarManager({
      ...baseOpts,
      readinessTimeoutMs: 3000,
      onStatus: (s) => statuses.push(s)
    })
    // I2：打包态无控制台，退出码/信号是唯一取证，必须进错误文案
    await expect(m.start()).rejects.toThrow(/code=1/)
    expect(statuses.at(-1)).toMatchObject({ phase: 'error' })
    expect(spawnMock.mock.calls.filter((c) => c[0] === 'taskkill')).toHaveLength(0)
  })

  it('顺序双 start：第二次先 taskkill 收掉第一个 child 再起（I3 隐式清理）', async () => {
    stubHappyPath()
    const m = new SidecarManager({ ...baseOpts })
    await m.start()
    spawnMock.mockClear()
    // 不 stop 直接再 start——上一个 child 若不先收掉就是覆盖泄漏
    await expect(m.start()).resolves.toBe(49152)
    expect(spawnMock).toHaveBeenCalledWith(
      'taskkill',
      ['/pid', '4321', '/T', '/F'],
      expect.objectContaining({ windowsHide: true })
    )
  })

  it('stop 用 taskkill /T /F 杀整棵树（Windows 主场）', async () => {
    stubHappyPath()
    const m = new SidecarManager({ ...baseOpts })
    await m.start()
    spawnMock.mockClear()
    // taskkill 假进程：on('exit') 立即回调，stop() 才能返回
    spawnMock.mockImplementation(() => ({
      on: (ev: string, cb: () => void) => {
        if (ev === 'exit') cb()
      }
    }))
    await m.stop()
    expect(spawnMock).toHaveBeenCalledWith(
      'taskkill',
      ['/pid', '4321', '/T', '/F'],
      expect.objectContaining({ windowsHide: true })
    )
  })

  it('未 start 时 stop 幂等（不 spawn taskkill）', async () => {
    const m = new SidecarManager({ ...baseOpts })
    await m.stop()
    expect(spawnMock).not.toHaveBeenCalled()
  })
})

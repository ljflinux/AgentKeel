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

/** 宏任务 tick：冲刷全部挂起微任务，把 start 推进到指定 await 点。
 *  C2 用例靠它控制「旧 child exit 相对新 start 的送达时机」 */
const tick = (): Promise<void> => new Promise((r) => setTimeout(r, 0))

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

  it('旧 start 的取消令牌不得毒化新 start——stop 后再起必须真探测（C2 假 ready 钉）', async () => {
    // fetch 受控：serverUp=false 时全部 not-ok，把 start#1 钉在 in-flight 轮询
    let serverUp = false
    const fetchMock = vi.fn(async () => ({
      ok: serverUp,
      status: serverUp ? 200 : 500
    }))
    vi.stubGlobal('fetch', fetchMock)

    // probe 挂起：pendingProbes 逐个手动放行，精确制造「旧 child exit
    // 落在新 start 探测 await 窗口内」的毒化时序（评审 C2 主场景）
    const pendingProbes: Array<() => void> = []
    let child1: ReturnType<typeof fakeProcess> | null = null
    spawnMock.mockImplementation((_cmd: unknown, args: string[]) => {
      const p = fakeProcess()
      if (args[0] === '--version') pendingProbes.push(() => p.fire('exit', 0))
      else if (args[0] === '/pid') queueMicrotask(() => p.fire('exit', 0))
      else if (!child1) child1 = p // 第一个工作 spawn 即 child#1
      return p
    })

    const m = new SidecarManager({ ...baseOpts, readinessTimeoutMs: 5000 })
    const start1 = m.start()
    await tick()
    pendingProbes.shift()!() // 放行 probe#1 → child#1 注册、waitReady#1 轮询
    await tick()
    await m.stop() // 杀 child#1；start#1 仍 in-flight（fetch 未就绪）
    const start2 = m.start() // 新 start：卡在 probe#2 await 窗口
    await tick()
    // 窗口内送达 child#1 的 exit → 旧 start 的失败收尾此刻执行（毒化源）
    child1!.exitCode = 1
    child1!.fire('exit', 1, null)
    await expect(start1).rejects.toThrow(/退出|就绪/)
    // 关键断言：新 start 必须真探测过——清零计数后至少一次 fetch。
    // 共享取消标志若被旧收尾毒化，waitReady 首轮即退 → 零探测假 ready → 此断言红
    fetchMock.mockClear()
    serverUp = true
    pendingProbes.shift()!() // 放行 probe#2
    await expect(start2).resolves.toBe(49152)
    expect(fetchMock).toHaveBeenCalled()
  })

  it('陈旧 catch 不得清掉新 child 注册——最终 stop 仍能收树（C2 句柄守卫钉）', async () => {
    let serverUp = false
    const fetchMock = vi.fn(async () => ({
      ok: serverUp,
      status: serverUp ? 200 : 500
    }))
    vi.stubGlobal('fetch', fetchMock)

    const pendingProbes: Array<() => void> = []
    let child1: ReturnType<typeof fakeProcess> | null = null
    spawnMock.mockImplementation((_cmd: unknown, args: string[]) => {
      const p = fakeProcess()
      if (args[0] === '--version') pendingProbes.push(() => p.fire('exit', 0))
      else if (args[0] === '/pid') queueMicrotask(() => p.fire('exit', 0))
      else if (!child1) child1 = p
      return p
    })

    const statuses: SidecarStatus[] = []
    const m = new SidecarManager({
      ...baseOpts,
      readinessTimeoutMs: 5000,
      onStatus: (s) => statuses.push(s)
    })
    const start1 = m.start()
    await tick()
    pendingProbes.shift()!()
    await tick() // child#1 注册、waitReady#1 轮询中
    await m.stop() // taskkill#1（pid 4321）
    const start2 = m.start()
    await tick()
    pendingProbes.shift()!() // 放行 probe#2 → child#2 注册（窄窗变体前置）
    await tick()
    // 此刻才送达 child#1 的 exit——陈旧 catch 落在 child#2 注册之后：
    // 无条件 this.child = null 会清掉 child#2 注册 → 后续 stop 变 no-op
    child1!.exitCode = 1
    child1!.fire('exit', 1, null)
    await expect(start1).rejects.toThrow(/退出|就绪/)
    // 被打断的 start 终态序列钉：start#1 只出 starting+error（无 ready），
    // start#2 出 starting+ready；窄窗时序下 starting(2) 先于 error(1)
    serverUp = true
    await expect(start2).resolves.toBe(49152)
    expect(statuses.map((s) => s.phase)).toEqual([
      'starting',
      'starting',
      'error',
      'ready'
    ])
    // 句柄守卫行为验证：最终 stop 必须还能收树（第 2 次 taskkill）——
    // 注册被陈旧 catch 清掉即此断言红（C1 型泄漏后门回归）
    await m.stop()
    const taskkills = spawnMock.mock.calls.filter((c) => c[0] === 'taskkill')
    expect(taskkills).toHaveLength(2)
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

  it('waitReady 就绪探测携带 Bearer token（spec §6.1：无 header 则被 401 挡死）', async () => {
    stubHappyPath()
    const fetchMock = vi.fn(
      async (_url: string | URL, init?: RequestInit) => ({
        ok: true,
        status: 200
      })
    )
    vi.stubGlobal('fetch', fetchMock)
    const m = new SidecarManager({ ...baseOpts, token: 'a'.repeat(64) })
    await expect(m.start()).resolves.toBe(49152)
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit | undefined
    const headers = init?.headers as Record<string, string> | undefined
    expect(headers?.Authorization).toBe(`Bearer ${'a'.repeat(64)}`)
  })

  it('无 token：探测请求不带 Authorization 头（手动启动形态兼容）', async () => {
    stubHappyPath()
    const fetchMock = vi.fn(
      async (_url: string | URL, init?: RequestInit) => ({
        ok: true,
        status: 200
      })
    )
    vi.stubGlobal('fetch', fetchMock)
    const m = new SidecarManager({ ...baseOpts })
    await expect(m.start()).resolves.toBe(49152)
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit | undefined
    const headers = init?.headers as Record<string, string> | undefined
    expect(headers?.Authorization).toBeUndefined()
  })
})

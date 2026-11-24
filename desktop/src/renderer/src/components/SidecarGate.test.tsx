import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { DesktopApi, SidecarStatus } from '../../../shared/types'
import { SidecarGate } from './SidecarGate'

type Listener = (s: SidecarStatus) => void

function stubApi(
  getStatus: () => Promise<SidecarStatus | null> = async () => null
) {
  const listeners: Listener[] = []
  const retrySidecar = vi.fn(async () => {})
  window.api = {
    pickFiles: vi.fn(async () => []),
    getStatus: vi.fn(getStatus),
    // 契约要求返回退订函数（评审修复 I2）——桩给 no-op 即可（单测不测退订）
    onSidecar: (cb: Listener): (() => void) => {
      listeners.push(cb)
      return () => {}
    },
    retrySidecar,
    getToken: vi.fn(async () => 't'.repeat(64))
  } as DesktopApi
  return {
    // React 19 自动批处理下 emit 需包 act，同步断言才可见（执行期实测修订）
    emit: (s: SidecarStatus) => act(() => { listeners.forEach((cb) => cb(s)) }),
    retrySidecar
  }
}

beforeEach(() => {
  delete (window as { api?: unknown }).api
})

describe('SidecarGate', () => {
  it('starting 态显示启动占位，render prop 不调用（不渲染 children）', () => {
    stubApi()
    render(<SidecarGate>{() => <div>对话区</div>}</SidecarGate>)
    expect(screen.getByText(/正在启动/)).toBeTruthy()
    expect(screen.queryByText('对话区')).toBeNull()
  })

  it('error 态渲染错误屏 + 重试按钮，点击调 retrySidecar', async () => {
    const { emit, retrySidecar } = stubApi()
    render(<SidecarGate>{() => <div>对话区</div>}</SidecarGate>)
    emit({ phase: 'error', error: 'sidecar 未在 60000ms 内就绪' })
    expect(screen.getByText(/启动失败/)).toBeTruthy()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: '重试' }))
    expect(retrySidecar).toHaveBeenCalledTimes(1)
    expect(screen.queryByText('对话区')).toBeNull()
  })

  it('ready 态以 port 调用 render prop（端口单向下放，chunk 3 决策 #5）', () => {
    const { emit } = stubApi()
    render(<SidecarGate>{(p) => <div>对话区:{p}</div>}</SidecarGate>)
    emit({ phase: 'ready', port: 49152 })
    expect(screen.getByText('对话区:49152')).toBeTruthy()
  })

  it('mount 时 getStatus 已 ready → 直接放行（推送早于 effect 注册的兜底，评审 I3）', async () => {
    stubApi(async () => ({ phase: 'ready', port: 49160 }))
    render(<SidecarGate>{(p) => <div>对话区:{p}</div>}</SidecarGate>)
    // getStatus 是异步 promise——findBy 等 resolve 后的渲染
    expect(await screen.findByText('对话区:49160')).toBeTruthy()
  })
})

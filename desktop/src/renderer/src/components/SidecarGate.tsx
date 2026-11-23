import { useEffect, useState, type ReactNode } from 'react'
import type { SidecarStatus } from '../../../shared/types'

/** 壳内门面：sidecar starting 占位 / error 错误屏+重试 / ready 以 port
 *  调用 render prop（端口单向下放——ChatApp 据此建立 api baseUrl）。
 *  状态由主进程经 IPC 推送（preload 极小面的 onSidecar）。 */
export function SidecarGate({
  children
}: {
  children: (port: number) => ReactNode
}) {
  const [status, setStatus] = useState<SidecarStatus>({ phase: 'starting' })

  useEffect(() => {
    let alive = true
    // 推送可能早于本 effect 注册（主进程 did-finish-load 补发也追不上
    // React effect 时序）——mount 先拉一次初值兜底（评审 I3），再订推送；
    // onSidecar 契约返回退订函数（评审修复 I2），cleanup 调用防重复订阅
    void window.api.getStatus().then((s) => {
      if (alive && s) setStatus(s)
    })
    const unsubscribe = window.api.onSidecar(setStatus)
    return () => {
      alive = false
      unsubscribe()
    }
  }, [])

  if (status.phase === 'ready' && typeof status.port === 'number') {
    return <>{children(status.port)}</>
  }

  if (status.phase === 'error') {
    return (
      <div className="gate gate-error">
        <p>Sidecar 启动失败：{status.error ?? '未知错误'}</p>
        <button onClick={() => void window.api.retrySidecar()}>重试</button>
      </div>
    )
  }

  return <div className="gate">正在启动 sidecar…</div>
}

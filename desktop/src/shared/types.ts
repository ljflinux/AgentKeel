// 三端共享类型（main / preload / renderer 仅 import type，编译期擦除）
// 注：'stopped' 不在 phase 里——stop() 是收尾动作，无 UI 态；不造死类型
export type SidecarPhase = 'starting' | 'ready' | 'error'

export interface SidecarStatus {
  phase: SidecarPhase
  port?: number
  error?: string
}

/** preload 暴露面（spec §3.3 极小面，钉死四件——系统边框，无窗口控制）。
 *  getStatus 是竞态兜底：推送（ipcRenderer.on）早于 React effect 注册的
 *  帧会丢，mount 时 request 一次初值（评审 I3） */
export interface DesktopApi {
  pickFiles(): Promise<string[]>
  getStatus(): Promise<SidecarStatus | null>
  /** 订阅 sidecar 状态推送；返回退订函数（effect cleanup 调用，防重复订阅） */
  onSidecar(cb: (s: SidecarStatus) => void): () => void
  retrySidecar(): Promise<void>
}

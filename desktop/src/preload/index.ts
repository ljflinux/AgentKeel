import { contextBridge, ipcRenderer } from 'electron'
import type { IpcRendererEvent } from 'electron'
import type { DesktopApi, SidecarStatus } from '../shared/types'

// 实现共享的 DesktopApi 接口——形状单一事实源在 shared/types.ts
const api: DesktopApi = {
  pickFiles: (): Promise<string[]> => ipcRenderer.invoke('dialog:pickFiles'),
  getStatus: () => ipcRenderer.invoke('sidecar:status:get'),
  // 包一层具名 listener 才能退订（评审 I2）：裸 on 的匿名回调无法 off
  onSidecar: (cb): (() => void) => {
    const wrapped = (_e: IpcRendererEvent, s: SidecarStatus): void => cb(s)
    ipcRenderer.on('sidecar:status', wrapped)
    return () => {
      ipcRenderer.off('sidecar:status', wrapped)
    }
  },
  retrySidecar: (): Promise<void> => ipcRenderer.invoke('sidecar:retry'),
  getToken: (): Promise<string> => ipcRenderer.invoke('auth:token:get')
}

contextBridge.exposeInMainWorld('api', api)

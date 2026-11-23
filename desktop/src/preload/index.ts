import { contextBridge, ipcRenderer } from 'electron'
import type { DesktopApi } from '../shared/types'

// 实现共享的 DesktopApi 接口——形状单一事实源在 shared/types.ts
const api: DesktopApi = {
  pickFiles: (): Promise<string[]> => ipcRenderer.invoke('dialog:pickFiles'),
  getStatus: () => ipcRenderer.invoke('sidecar:status:get'),
  onSidecar: (cb): void => {
    ipcRenderer.on('sidecar:status', (_e, s) => cb(s))
  },
  retrySidecar: (): Promise<void> => ipcRenderer.invoke('sidecar:retry')
}

contextBridge.exposeInMainWorld('api', api)

import { create } from 'zustand'

export interface Attachment {
  path: string
  name: string
}

interface UiState {
  attachments: Attachment[]
  /** 中栏视图（spec §3.3）：chat=对话流 / skills=技能与连接器页；
   *  临时态不落盘（重启即回 chat） */
  viewMode: 'chat' | 'skills'
  /** '' = 跟随全局（不传 override）；显式选项含 auto（chunk 头决策 #4） */
  routeMode: string
  profile: string
  followBottom: boolean
  sendError: string
  setViewMode(m: 'chat' | 'skills'): void
  addAttachments(paths: string[]): void
  removeAttachment(path: string): void
  setRouteMode(m: string): void
  setProfile(p: string): void
  setFollowBottom(b: boolean): void
  setSendError(e: string): void
}

export const useUiStore = create<UiState>((set) => ({
  attachments: [],
  routeMode: '',
  profile: '',
  followBottom: true,
  sendError: '',
  viewMode: 'chat',
  addAttachments: (paths) =>
    set((s) => ({
      attachments: [
        ...s.attachments,
        ...paths
          .filter((p) => !s.attachments.some((a) => a.path === p))
          .map((p) => ({ path: p, name: p.split(/[\\/]/).pop() ?? p }))
      ]
    })),
  removeAttachment: (path) =>
    set((s) => ({ attachments: s.attachments.filter((a) => a.path !== path) })),
  setRouteMode: (m) => set({ routeMode: m }),
  setProfile: (p) => set({ profile: p }),
  setFollowBottom: (b) => set({ followBottom: b }),
  setViewMode: (m) => set({ viewMode: m }),
  setSendError: (e) => set({ sendError: e })
}))

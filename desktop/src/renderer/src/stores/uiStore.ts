import { create } from 'zustand'

export interface Attachment {
  path: string
  name: string
}

interface UiState {
  draft: string
  attachments: Attachment[]
  /** '' = 跟随全局（不传 override）；显式选项含 auto（chunk 头决策 #4） */
  routeMode: string
  profile: string
  followBottom: boolean
  sendError: string
  setDraft(d: string): void
  addAttachments(paths: string[]): void
  removeAttachment(path: string): void
  setRouteMode(m: string): void
  setProfile(p: string): void
  setFollowBottom(b: boolean): void
  setSendError(e: string): void
}

export const useUiStore = create<UiState>((set) => ({
  draft: '',
  attachments: [],
  routeMode: '',
  profile: '',
  followBottom: true,
  sendError: '',
  setDraft: (d) => set({ draft: d }),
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
  setSendError: (e) => set({ sendError: e })
}))

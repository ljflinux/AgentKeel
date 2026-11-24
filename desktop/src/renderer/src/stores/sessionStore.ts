import { create } from 'zustand'
import type {
  ApprovalPayload,
  FileActivityEntry,
  PlanStep,
  SessionSummary
} from '../../../shared/types'
import type { TimelineItem, ToolMap } from './agentStore'

/** 卡片视图缓存整组捆（spec §5.2）：timeline 只携带 callIndex 引用，
 *  tools 载荷与 plan 是 agentStore 全局单份——缓存必须三件一起走，
 *  否则非 dirty 切回会拿别的会话同名 call_index 载荷渲染（串线）。 */
export interface CachedView {
  timeline: TimelineItem[]
  tools: ToolMap
  plan: PlanStep[] | null
}

export interface SessionMarks {
  busy: boolean
  /** 后台会话有未读终局（三事件置位，spec §5.3），切回时强制重刷 */
  dirty: boolean
}

export interface SessionState {
  sessions: SessionSummary[]
  activeId: string
  marks: Record<string, SessionMarks>
  /** 每会话输入草稿（text-only，spec §5.2 YAGNI：附件暂全局） */
  drafts: Record<string, string>
  /** 全局审批（服务端 WebConfirm 单份 ⇒ 同一时刻至多一个，spec §5.3） */
  pending: { sid: string; payload: ApprovalPayload } | null
  cache: Record<string, CachedView>
  activityBySession: Record<string, FileActivityEntry[]>
  setSessions(snap: { sessions: SessionSummary[]; active_id: string }): void
  setActive(id: string): void
  setDraft(sid: string, text: string): void
  getDraft(sid: string): string
  setPending(sid: string, payload: ApprovalPayload): void
  clearPending(): void
  setMark(sid: string, patch: Partial<SessionMarks>): void
  stow(sid: string, view: CachedView): void
  /** 读不清（缓存常驻，LRU 不设——human-scale 接受，spec §5.2） */
  peek(sid: string): CachedView | undefined
  setActivity(sid: string, items: FileActivityEntry[]): void
}

export function createSessionStore() {
  return create<SessionState>((set, get) => ({
    sessions: [],
    activeId: '',
    marks: {},
    drafts: {},
    pending: null,
    cache: {},
    activityBySession: {},
    setSessions: (snap) =>
      set((s) => {
        const marks = { ...s.marks }
        for (const it of snap.sessions) {
          marks[it.session_id] = {
            ...marks[it.session_id],
            busy: it.busy || marks[it.session_id]?.busy === true,
            dirty: marks[it.session_id]?.dirty ?? false
          }
        }
        return { sessions: snap.sessions, activeId: snap.active_id, marks }
      }),
    setActive: (id) => set({ activeId: id }),
    setDraft: (sid, text) =>
      set((s) => ({ drafts: { ...s.drafts, [sid]: text } })),
    getDraft: (sid) => get().drafts[sid] ?? '',
    setPending: (sid, payload) => set({ pending: { sid, payload } }),
    clearPending: () => set({ pending: null }),
    setMark: (sid, patch) =>
      set((s) => ({
        marks: {
          ...s.marks,
          [sid]: {
            busy: s.marks[sid]?.busy ?? false,
            dirty: s.marks[sid]?.dirty ?? false,
            ...patch
          }
        }
      })),
    stow: (sid, view) => set((s) => ({ cache: { ...s.cache, [sid]: view } })),
    peek: (sid) => get().cache[sid],
    setActivity: (sid, items) =>
      set((s) => ({
        activityBySession: { ...s.activityBySession, [sid]: items }
      }))
  }))
}

/** 应用单例（工厂同理由：测试自建实例防串染） */
export const useSessionStore = createSessionStore()

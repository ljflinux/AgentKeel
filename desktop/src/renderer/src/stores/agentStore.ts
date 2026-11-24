import { create } from 'zustand'
import type {
  ApprovalPayload,
  HistoryMessage,
  PlanStep,
  ToolCallPayload
} from '../../../shared/types'

// ── timeline 统一保序模型（chunk 头落地决策 #1） ────────────────────
export interface StreamingMsgItem {
  kind: 'message'
  streaming: true
  text: string
  hasHint: boolean // thinking-hint 呼吸占位（§5.5：静默期防「卡住」感知）
}
export interface DoneMsgItem {
  kind: 'message'
  streaming: false
  /** 定稿消息必有角色：user 来自历史重放，assistant 来自事件定稿 */
  role: 'user' | 'assistant'
  content: string
}
export interface ToolItem {
  kind: 'tool'
  callIndex: number
}
export interface PlanItem {
  kind: 'plan'
}
export type TimelineItem =
  | StreamingMsgItem
  | DoneMsgItem
  | ToolItem
  | PlanItem

/** call_index → 卡片详情；timeline 里的 ToolItem 只持引用保序。
 *  具名导出供 sessionStore 的 CachedView 镜像同一形态（spec §5.2） */
export type ToolMap = Record<
  number,
  ToolCallPayload & { status: 'running' | 'done' }
>

export interface Badge {
  routeMode: string
  profile: string
  cumPrompt: number
  cumCompletion: number
  est: boolean
}

export interface AgentState {
  timeline: TimelineItem[]
  /** call_index → 卡片详情；timeline 里的 ToolItem 只持引用保序 */
  tools: ToolMap
  plan: PlanStep[] | null
  pendingApproval: ApprovalPayload | null
  busy: boolean
  /** applyEvent 置位 → 装配层消费后执行 refreshState（chunk 头决策 #2） */
  needsRefresh: boolean
  badge: Badge
  selectorLists: { routeModes: string[]; availableProfiles: string[] }
  connected: boolean
  /** 本轮 override（spec §4.2：仅前端本地显示，不改事件协议） */
  turnOverride: { routeMode?: string; profile?: string } | null
}

export const initialAgentState: AgentState = {
  timeline: [],
  tools: {},
  plan: null,
  pendingApproval: null,
  busy: false,
  needsRefresh: false,
  badge: {
    routeMode: '',
    profile: '',
    cumPrompt: 0,
    cumCompletion: 0,
    est: false
  },
  selectorLists: { routeModes: [], availableProfiles: [] },
  connected: false,
  turnOverride: null
}

/** 工厂（每测试新实例防串染；应用用单例 useAgentStore）。
 *  展开是浅拷贝：badge/selectorLists 等嵌套对象仍共享引用——applyEvent
 *  全程不可变更新（slice/map/spread，从不原地改）故安全；若有人改成
 *  可变更新，这里会变成跨实例串染点（纪律：applyEvent 保持不可变） */
export function createAgentStore() {
  return create<AgentState>(() => ({ ...initialAgentState }))
}

export const useAgentStore = createAgentStore()

export function historyToTimeline(history: HistoryMessage[]): TimelineItem[] {
  return history.map((m) => ({
    kind: 'message',
    streaming: false,
    role: m.role,
    content: m.content
  }))
}

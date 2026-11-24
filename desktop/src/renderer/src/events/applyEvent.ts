import type {
  AgentState,
  DoneMsgItem,
  StreamingMsgItem,
  TimelineItem
} from '../stores/agentStore'
import { initialAgentState } from '../stores/agentStore'
import type {
  ApprovalPayload,
  EventEnvelope,
  PlanStep,
  ToolCallPayload
} from '../../../shared/types'

type Store = {
  setState: (partial: Partial<AgentState>) => void
  getState: () => AgentState
}

/** 最后一个流式消息槽的下标；-1 = 无 */
function lastStreamingIndex(timeline: TimelineItem[]): number {
  for (let i = timeline.length - 1; i >= 0; i--) {
    const it = timeline[i]
    if (it.kind === 'message' && it.streaming) return i
  }
  return -1
}

/** 清流式槽的 thinking-hint（§5.5：delta/工具卡/计划卡到达时清）。
 *  只在有槽时有意义——无槽返回原数组（M1 streamingEl?.hint 同款语义） */
function withHintCleared(timeline: TimelineItem[]): TimelineItem[] {
  const i = lastStreamingIndex(timeline)
  if (i === -1) return timeline
  const it = timeline[i]
  if (it.kind !== 'message' || !it.streaming) return timeline
  const next = timeline.slice()
  next[i] = { ...it, hasHint: false }
  return next
}

/** 把下标 i 的流式槽替换为定稿消息（本函数处理的定稿路径全是 assistant；
 *  user 气泡两条进入路径：send() 202 乐观插入（chunk 头决策 #3）与历史
 *  重放 historyToTimeline） */
function finalizeAt(
  timeline: TimelineItem[],
  i: number,
  content: string
): TimelineItem[] {
  const next = timeline.slice()
  const done: DoneMsgItem = {
    kind: 'message',
    streaming: false,
    role: 'assistant',
    content
  }
  next[i] = done
  return next
}

export interface ApplyOpts {
  /** 当前活跃会话 id——env.data.session_id 与它不同的事件转 onBackground */
  activeId: string
  onBackground?: (env: EventEnvelope) => void
}

/**
 * 16 事件 → store 分发（纯函数，spec §5.4 表逐行对齐；refreshState 类
 * 事件置 needsRefresh 信号，由装配层消费——本函数绝不 fetch）
 */
export function applyEvent(store: Store, env: EventEnvelope,
                           opts?: ApplyOpts): void {
  // 服务端 emit 闭包统一注入 session_id（spec §3.3）；resync 哨兵由
  // bus 层直发不经 emit，无 session_id——按活跃处理（全清语义本就全局）
  const sid = (env.data as { session_id?: string }).session_id
  if (opts && sid && sid !== opts.activeId) {
    opts.onBackground?.(env)
    return
  }
  const s = store.getState()
  switch (env.type) {
    case 'turn_started': {
      // hasSlot 去重是与 M1 webapp 的有意偏差（M1 turn_started 无条件
      // beginAssistant 开新气泡，webapp/index.html:247）——此处去重防
      // 重放/双连接场景下的 M1 式双空气泡；后人勿「修」回无条件开槽
      const hasSlot = lastStreamingIndex(s.timeline) !== -1
      // busy: true 是与 M1 webapp 的有意偏差（M1 在 send() 202 后置、此事件
      // 不碰）——桌面端 SSE 丢帧时 202 置位可能没发生，事件侧兜底；后人勿「修」
      store.setState({
        busy: true,
        timeline: hasSlot
          ? s.timeline
          : [
              ...s.timeline,
              { kind: 'message', streaming: true, text: '', hasHint: true }
            ]
      })
      break
    }
    case 'message_delta': {
      const text = (env.data as { text?: string }).text ?? ''
      const i = lastStreamingIndex(s.timeline)
      if (i === -1) {
        // 防御：无槽现开（M1 appendDelta 同款；hint 直接 false——已有内容）
        const slot: StreamingMsgItem = {
          kind: 'message', streaming: true, text, hasHint: false
        }
        store.setState({ timeline: [...s.timeline, slot] })
        break
      }
      const it = s.timeline[i]
      if (it.kind !== 'message' || !it.streaming) break
      const next = s.timeline.slice()
      next[i] = { ...it, text: it.text + text, hasHint: false }
      store.setState({ timeline: next })
      break
    }
    case 'message_done': {
      // truthiness 兜底与 M1 finishMessage 逐字对齐：?? 接不住空串 text
      // （空串不是 nullish），而补发路径可能只带空 text——必须用 ||
      const content =
        (env.data as { text?: string }).text ||
        (s.timeline[lastStreamingIndex(s.timeline)] as
          | StreamingMsgItem
          | undefined)?.text ||
        ''
      const i = lastStreamingIndex(s.timeline)
      const done: DoneMsgItem = {
        kind: 'message',
        streaming: false,
        role: 'assistant',
        content
      }
      store.setState({
        timeline:
          i === -1 ? [...s.timeline, done] : finalizeAt(s.timeline, i, content)
      })
      break
    }
    case 'turn_done':
      store.setState({ busy: false, needsRefresh: true })
      break
    case 'turn_error': {
      const reason = (env.data as { reason?: string }).reason ?? '未知错误'
      const i = lastStreamingIndex(s.timeline)
      store.setState({
        busy: false,
        timeline:
          i === -1
            ? [
                ...s.timeline,
                {
                  kind: 'message',
                  streaming: false,
                  role: 'assistant',
                  content: `❌ ${reason}`
                }
              ]
            : finalizeAt(s.timeline, i, `❌ ${reason}`)
      })
      break
    }
    case 'turn_interrupted': {
      const i = lastStreamingIndex(s.timeline)
      store.setState({
        busy: false,
        needsRefresh: true,
        // 有 message_done 先到（槽已清）则不动 timeline——防双气泡（M1 同款）
        timeline:
          i === -1
            ? s.timeline
            : finalizeAt(s.timeline, i, '（用户中断）')
      })
      break
    }
    case 'tool_call_started': {
      const p = env.data as unknown as ToolCallPayload
      store.setState({
        timeline: withHintCleared([
          ...s.timeline,
          { kind: 'tool', callIndex: p.call_index }
        ]),
        tools: { ...s.tools, [p.call_index]: { ...p, status: 'running' } }
      })
      break
    }
    case 'tool_call_finished': {
      const p = env.data as unknown as ToolCallPayload
      const prev = s.tools[p.call_index]
      if (!prev) break // 未见 started——重放缺口防御（M1 toolCards 同款）
      store.setState({
        tools: {
          ...s.tools,
          [p.call_index]: { ...prev, ...p, status: 'done' }
        }
      })
      break
    }
    case 'phase_started':
      break // M1 同款忽略
    case 'plan_created': {
      const steps = (env.data as { steps?: Array<{ id: string; task: string }> })
        .steps ?? []
      const plan: PlanStep[] = steps.map((st) => ({
        ...st,
        status: 'pending'
      }))
      // hasPlan 去重是与 M1 的有意偏差（M1 每次 plan_created 都 append 新
      // 卡）——桌面端 plan 是单槽（PlanCard 读 s.plan），重复事件不加卡；
      // 后人勿「修」
      const hasPlan = s.timeline.some((it) => it.kind === 'plan')
      store.setState({
        plan,
        timeline: withHintCleared(
          hasPlan ? s.timeline : [...s.timeline, { kind: 'plan' }]
        )
      })
      break
    }
    case 'step_started':
    case 'step_finished': {
      const { id } = env.data as { id?: string }
      if (!s.plan || !id) break
      const status = env.type === 'step_started' ? 'running' : 'done'
      store.setState({
        plan: s.plan.map((st) => (st.id === id ? { ...st, status } : st))
      })
      break
    }
    case 'budget_update': {
      const d = env.data as {
        cum_prompt?: number
        cum_completion?: number
        est?: boolean
      }
      store.setState({
        badge: {
          ...s.badge,
          cumPrompt: d.cum_prompt ?? s.badge.cumPrompt,
          cumCompletion: d.cum_completion ?? s.badge.cumCompletion,
          est: d.est ?? s.badge.est
        }
      })
      break
    }
    case 'approval_requested':
      store.setState({ pendingApproval: env.data as unknown as ApprovalPayload })
      break
    case 'approval_resolved':
      store.setState({ pendingApproval: null })
      break
    case 'resync':
      // 全清重建（M1 historyLen=-1 + refreshState 同款）；连接态与选择器
      // 列表保留——重建瞬间不闪空
      store.setState({
        ...initialAgentState,
        needsRefresh: true,
        connected: s.connected,
        selectorLists: s.selectorLists
      })
      break
    default:
      break // 未知事件静默忽略（服务端向前演进）
  }
}

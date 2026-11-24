import { describe, expect, it } from 'vitest'
import { createAgentStore } from '../stores/agentStore'
import type { AgentState } from '../stores/agentStore'
import { applyEvent } from './applyEvent'
import type { EventEnvelope } from '../../../shared/types'

type Store = ReturnType<typeof createAgentStore>

function env(type: string, data: Record<string, unknown> = {}): EventEnvelope {
  return { type, seq: 1, ts: '', data } // ts 是 ISO 字符串（events.py 同构）
}

/** 便捷断言：最后一个 timeline item */
function last(s: AgentState) {
  return s.timeline[s.timeline.length - 1]
}

describe('applyEvent 16 事件矩阵', () => {
  it('turn_started：busy=true + 开流式槽（thinking-hint 占位）', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    const s = st.getState()
    expect(s.busy).toBe(true)
    expect(last(s)).toEqual({
      kind: 'message', streaming: true, text: '', hasHint: true
    })
  })

  it('turn_started 幂等：已有流式槽不重复开', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('turn_started'))
    expect(st.getState().timeline).toHaveLength(1)
  })

  it('message_delta：追加文本并清 hint', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_delta', { text: '你' }))
    applyEvent(st, env('message_delta', { text: '好' }))
    const s = st.getState()
    expect(last(s)).toMatchObject({ kind: 'message', streaming: true,
      text: '你好', hasHint: false })
  })

  it('message_delta 防御：无流式槽时现开槽（M1 appendDelta 同款）', () => {
    const st = createAgentStore()
    applyEvent(st, env('message_delta', { text: 'x' }))
    expect(last(st.getState())).toMatchObject({ streaming: true, text: 'x' })
  })

  it('message_done：流式槽定稿为正式消息', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_delta', { text: '答案' }))
    applyEvent(st, env('message_done', { text: '答案定稿' }))
    const s = st.getState()
    expect(s.timeline).toEqual([
      { kind: 'message', streaming: false, role: 'assistant', content: '答案定稿' }
    ])
  })

  it('message_done 防御：无流式槽现开槽再定稿（plan 档一次性答案，M1 同款）', () => {
    const st = createAgentStore()
    applyEvent(st, env('message_done', { text: '一次性回答' }))
    expect(st.getState().timeline).toEqual([
      { kind: 'message', streaming: false, role: 'assistant', content: '一次性回答' }
    ])
  })

  it('message_done：text 显式空串时兜底取流式槽文本（|| 链防 ?? 回归）', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_delta', { text: '槽内已有' }))
    applyEvent(st, env('message_done', { text: '' }))
    expect(st.getState().timeline).toEqual([
      { kind: 'message', streaming: false, role: 'assistant', content: '槽内已有' }
    ])
  })

  it('turn_done：busy=false + needsRefresh=true', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_done', { text: 'a' }))
    applyEvent(st, env('turn_done'))
    const s = st.getState()
    expect(s.busy).toBe(false)
    expect(s.needsRefresh).toBe(true)
  })

  it('turn_error：错误定稿 + busy=false（有流式槽则覆盖）', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_delta', { text: '半截' }))
    applyEvent(st, env('turn_error', { reason: 'API 超时' }))
    const s = st.getState()
    expect(s.busy).toBe(false)
    expect(s.timeline).toEqual([
      { kind: 'message', streaming: false, role: 'assistant', content: '❌ API 超时' }
    ])
  })

  it('turn_interrupted：流式槽在 → 中断标记 + busy=false + needsRefresh', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_delta', { text: '写到一半' }))
    applyEvent(st, env('turn_interrupted'))
    const s = st.getState()
    expect(s.busy).toBe(false)
    expect(s.needsRefresh).toBe(true)
    expect(s.timeline).toEqual([
      { kind: 'message', streaming: false, role: 'assistant', content: '（用户中断）' }
    ])
  })

  it('turn_interrupted：message_done 先到（槽已清）→ 只改状态不加双气泡', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_done', { text: '已完成' }))
    applyEvent(st, env('turn_interrupted'))
    const s = st.getState()
    expect(s.timeline).toEqual([
      { kind: 'message', streaming: false, role: 'assistant', content: '已完成' }
    ])
    expect(s.busy).toBe(false)
    expect(s.needsRefresh).toBe(true)
  })

  it('tool_call_started：清 hint + tools[call_index] running + timeline 插卡', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('tool_call_started', {
      call_index: 0, name: 'list_dir', arguments: { path: '.' }
    }))
    const s = st.getState()
    expect(s.tools[0]).toMatchObject({ name: 'list_dir', status: 'running' })
    expect(last(s)).toEqual({ kind: 'tool', callIndex: 0 })
    expect(s.timeline[0]).toMatchObject({ streaming: true, hasHint: false })
  })

  it('tool_call_finished：定稿耗时/结果/失败态', () => {
    const st = createAgentStore()
    applyEvent(st, env('tool_call_started',
      { call_index: 3, name: 'read_file', arguments: {} }))
    applyEvent(st, env('tool_call_finished', {
      call_index: 3, name: 'read_file', ok: false,
      duration_ms: 1200, result: 'PermissionError: 沙箱外'
    }))
    const t = st.getState().tools[3]
    expect(t).toMatchObject({ status: 'done', ok: false, duration_ms: 1200 })
  })

  it('tool_call_finished：未见 started 的 index 忽略（重放缺口防御，M1 同款）', () => {
    const st = createAgentStore()
    applyEvent(st, env('tool_call_finished',
      { call_index: 9, name: 'x', ok: true, duration_ms: 1 }))
    expect(st.getState().tools[9]).toBeUndefined()
  })

  it('phase_started：忽略（M1 同款）', () => {
    const st = createAgentStore()
    applyEvent(st, env('phase_started', { phase: 'react' }))
    expect(st.getState().timeline).toEqual([])
  })

  it('plan_created：清 hint + 计划清单 pending + timeline 插 plan 槽', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('plan_created', {
      steps: [{ id: 's1', task: '调研' }, { id: 's2', task: '实现' }]
    }))
    const s = st.getState()
    expect(s.plan).toEqual([
      { id: 's1', task: '调研', status: 'pending' },
      { id: 's2', task: '实现', status: 'pending' }
    ])
    expect(last(s)).toEqual({ kind: 'plan' })
    expect(s.timeline[0]).toMatchObject({ streaming: true, hasHint: false })
  })

  it('step_started / step_finished：步骤状态机 ▶ / ☑', () => {
    const st = createAgentStore()
    applyEvent(st, env('plan_created',
      { steps: [{ id: 's1', task: 'a' }] }))
    applyEvent(st, env('step_started', { id: 's1', task: 'a' }))
    expect(st.getState().plan?.[0].status).toBe('running')
    applyEvent(st, env('step_finished', { id: 's1', task: 'a' }))
    expect(st.getState().plan?.[0].status).toBe('done')
  })

  it('budget_update：徽章 tokens 更新（含「估」标记）', () => {
    const st = createAgentStore()
    applyEvent(st, env('budget_update', {
      cum_prompt: 120, cum_completion: 45, est: true
    }))
    expect(st.getState().badge).toEqual({
      routeMode: '', profile: '',
      cumPrompt: 120, cumCompletion: 45, est: true
    })
  })

  it('approval_requested / approval_resolved：模态数据进出', () => {
    const st = createAgentStore()
    applyEvent(st, env('approval_requested', {
      req_id: 'r1', name: 'write_file', diff_preview: '--- a\n+++ b'
    }))
    expect(st.getState().pendingApproval).toMatchObject({ req_id: 'r1' })
    applyEvent(st, env('approval_resolved', { req_id: 'r1' }))
    expect(st.getState().pendingApproval).toBeNull()
  })

  it('resync：全清 + needsRefresh=true + 保留 connected 与选择器列表', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started'))
    applyEvent(st, env('message_delta', { text: 'x' }))
    st.setState({
      connected: true,
      selectorLists: { routeModes: ['auto'], availableProfiles: ['glm'] }
    })
    applyEvent(st, env('resync'))
    const s = st.getState()
    expect(s.timeline).toEqual([])
    expect(s.tools).toEqual({})
    expect(s.needsRefresh).toBe(true)
    expect(s.connected).toBe(true)
    expect(s.selectorLists.availableProfiles).toEqual(['glm'])
  })

  it('未知事件类型：静默忽略（服务端向前兼容）', () => {
    const st = createAgentStore()
    expect(() => applyEvent(st, env('future_event'))).not.toThrow()
    expect(st.getState().timeline).toEqual([])
  })
})

// ── M2 跨会话过滤（spec §5.3） ──────────────────────────────────
describe('applyEvent 跨会话过滤', () => {
  it('非活跃会话事件转 onBackground，store 零变更', () => {
    const st = createAgentStore()
    const bg: string[] = []
    applyEvent(st, env('message_delta', { text: 'x', session_id: 'B' }),
      { activeId: 'A', onBackground: (e) => bg.push(e.type) })
    const s = st.getState()
    expect(s.timeline).toHaveLength(0)
    expect(bg).toEqual(['message_delta'])
  })

  it('活跃会话事件照常进 store（session_id 匹配）', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started', { session_id: 'A' }),
      { activeId: 'A' })
    expect(st.getState().busy).toBe(true)
    expect(st.getState().timeline).toHaveLength(1)
  })

  it('无 session_id 的事件（resync 哨兵等）按活跃处理不过滤', () => {
    const st = createAgentStore()
    applyEvent(st, env('resync'), { activeId: 'A', onBackground: () => {
      throw new Error('不该进背景路径')
    } })
    expect(st.getState().needsRefresh).toBe(true)
  })
})

import { beforeEach, describe, expect, it } from 'vitest'
import { createSessionStore, type CachedView } from './sessionStore'
import type { SessionSummary } from '../../../shared/types'

function sum(sid: string, busy = false): SessionSummary {
  return { session_id: sid, title: `T-${sid}`, created_at: '',
           updated_at: sid, busy }
}

const viewA: CachedView = {
  timeline: [{ kind: 'tool', callIndex: 1 }],
  tools: { 1: { call_index: 1, name: 'write_file',
                arguments: { path: 'a.txt', content: 'x' }, status: 'done' } },
  plan: [{ id: 'p1', task: '做事', status: 'done' }]
}

describe('sessionStore', () => {
  let st: ReturnType<typeof createSessionStore>
  beforeEach(() => { st = createSessionStore() })

  it('setSessions 落快照并同步 busy 标记（两级 busy 的快照级）', () => {
    st.getState().setSessions({ sessions: [sum('a', true), sum('b')],
                                active_id: 'a' })
    const s = st.getState()
    expect(s.sessions).toHaveLength(2)
    expect(s.activeId).toBe('a')
    expect(s.marks.a?.busy).toBe(true)
    expect(s.marks.b?.busy).toBe(false)
  })

  it('草稿按会话隔离，缺省空串', () => {
    st.getState().setDraft('a', 'A 的草稿')
    st.getState().setDraft('b', 'B 的草稿')
    expect(st.getState().getDraft('a')).toBe('A 的草稿')
    expect(st.getState().getDraft('c')).toBe('')
  })

  it('setMark 合并 patch（busy/dirty 互不覆盖）', () => {
    st.getState().setMark('a', { dirty: true })
    st.getState().setMark('a', { busy: true })
    expect(st.getState().marks.a).toEqual({ busy: true, dirty: true })
  })

  it('卡片视图缓存整组捆：stow/peek 往返带 tools 载荷与 plan（串线防线）', () => {
    st.getState().stow('a', viewA)
    const back = st.getState().peek('a')
    expect(back?.tools[1]?.name).toBe('write_file')   // 载荷随行
    expect(back?.plan).toEqual(viewA.plan)
    expect(back?.timeline).toEqual(viewA.timeline)
    expect(st.getState().peek('ghost')).toBeUndefined()
  })

  it('pending 审批态：setPending 落 sid+payload，clearPending 清空', () => {
    st.getState().setPending('a', { req_id: 'r1', name: 'write_file',
                                    diff_preview: '--- a' })
    expect(st.getState().pending?.sid).toBe('a')
    expect(st.getState().pending?.payload.req_id).toBe('r1')
    st.getState().clearPending()
    expect(st.getState().pending).toBeNull()
  })

  it('setActivity 按 session_id 分键', () => {
    st.getState().setActivity('a', [{ ts: '', name: 'write_file',
      path: 'a.txt', ok: true, diff_preview: '' }])
    expect(st.getState().activityBySession.a).toHaveLength(1)
  })
})

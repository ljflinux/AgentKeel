import { describe, expect, it } from 'vitest'
import {
  INITIAL_HISTORY, historyDown, historyUp, historyValue, userMessages
} from './inputHistory'
import type { TimelineItem } from '../stores/agentStore'

describe('inputHistory（spec §2.3）', () => {
  it('↑：空草稿 + 有历史 → 进历史态（index 0）', () => {
    expect(historyUp(INITIAL_HISTORY, '', ['第二条', '第一条'], true))
      .toEqual({ index: 0, stash: '' })
  })
  it('↑：非空草稿但光标在首行 → 也进历史态并暂存草稿', () => {
    expect(historyUp(INITIAL_HISTORY, '草稿', ['m1'], true))
      .toEqual({ index: 0, stash: '草稿' })
  })
  it('↑：非空草稿且光标不在首行 → null 放行换行', () => {
    expect(historyUp(INITIAL_HISTORY, '草稿', ['m1'], false)).toBeNull()
  })
  it('↑：无历史 → null', () => {
    expect(historyUp(INITIAL_HISTORY, '', [], true)).toBeNull()
  })
  it('↑ 历史态内再按：index 上移，钳到末条', () => {
    expect(historyUp({ index: 0, stash: '草稿' }, '', ['m1', 'm0'], true))
      .toEqual({ index: 1, stash: '草稿' })
    expect(historyUp({ index: 1, stash: '草稿' }, '', ['m1', 'm0'], true))
      .toEqual({ index: 1, stash: '草稿' })
  })
  it('↓：历史态 index 0 → 回草稿态（吐还暂存）；草稿态/非末行 → null', () => {
    expect(historyDown({ index: 0, stash: '草稿' }, true))
      .toEqual(INITIAL_HISTORY)
    expect(historyDown(INITIAL_HISTORY, true)).toBeNull()
    expect(historyDown({ index: 1, stash: '' }, false)).toBeNull()
  })
  it('↓：历史态下移一条', () => {
    expect(historyDown({ index: 2, stash: '' }, true))
      .toEqual({ index: 1, stash: '' })
  })
  it('historyValue：历史态取消息、草稿态取暂存', () => {
    expect(historyValue({ index: 1, stash: 'x' }, ['m1', 'm0'])).toBe('m0')
    expect(historyValue(INITIAL_HISTORY, ['m1'])).toBe('')
  })
  it('userMessages：仅 user 定稿、最新在前；流式槽/助手消息/工具卡剔除', () => {
    const tl: TimelineItem[] = [
      { kind: 'message', streaming: false, role: 'user', content: '第一问' },
      { kind: 'message', streaming: false, role: 'assistant', content: '答' },
      { kind: 'tool', callIndex: 0 },
      // 无 hasHint 键：T3 已删 StreamingMsgItem.hasHint（spec §5.3）——本用例
      // 按 T8 执行时点的类型形态书写，勿按当前 agentStore 补 hasHint: false
      { kind: 'message', streaming: true, text: '写一半' },
      { kind: 'message', streaming: false, role: 'user', content: '第二问' }
    ]
    expect(userMessages(tl)).toEqual(['第二问', '第一问'])
  })
})

import type { DoneMsgItem, TimelineItem } from '../stores/agentStore'

/** ↑↓ 输入历史（spec §2.3）纯函数。状态机：index=-1 = 草稿态（stash 存
 *  进入历史态前的草稿）；index>=0 = 历史态（显示 userMsgs[index]）。
 *  userMsgs 由调用方传「最新在前」的定稿用户消息数组 */

export interface HistoryState {
  index: number
  stash: string
}

export const INITIAL_HISTORY: HistoryState = { index: -1, stash: '' }

/** ↑：草稿为空或光标在首行且存在历史才拦截（返回新状态）；否则 null 放行。
 *  进历史态时暂存当前草稿；已在历史态则上移（钳到末条） */
export function historyUp(
  hist: HistoryState,
  draft: string,
  userMsgs: string[],
  caretAtFirstLine: boolean
): HistoryState | null {
  if (userMsgs.length === 0) return null
  if (hist.index === -1) {
    if (draft !== '' && !caretAtFirstLine) return null
    return { index: 0, stash: draft }
  }
  return { ...hist, index: Math.min(hist.index + 1, userMsgs.length - 1) }
}

/** ↓：非历史态或光标不在末行 → null 放行；index 0 → 回草稿态（吐还暂存）；
 *  否则下移一条
 *  hist 态内 ↑ 不看光标、↓ 要求末行是有意的不对称：召回文本由 value setter
 *  置光标于末尾，↓ 末行判定恒成立，↑ 无需判定（现状语义，勿当缺陷改） */
export function historyDown(
  hist: HistoryState,
  caretAtLastLine: boolean
): HistoryState | null {
  if (hist.index === -1 || !caretAtLastLine) return null
  if (hist.index === 0) return INITIAL_HISTORY
  return { ...hist, index: hist.index - 1 }
}

/** 当前应显示的文本：历史态取历史消息，草稿态取暂存草稿 */
export function historyValue(hist: HistoryState, userMsgs: string[]): string {
  return hist.index === -1 ? hist.stash : userMsgs[hist.index]
}

/** 编辑脱离历史态（onChange 调） */
export function historyReset(): HistoryState {
  return INITIAL_HISTORY
}

/** 从 timeline 提取定稿用户消息，最新在前。源 = timeline 的 user 定稿
 *  （spec §2.3）：202 乐观插入与历史重放同构，一条路径覆盖两来源 */
export function userMessages(timeline: TimelineItem[]): string[] {
  return timeline
    .filter(
      (t): t is DoneMsgItem =>
        t.kind === 'message' && !t.streaming && t.role === 'user'
    )
    .map((t) => t.content)
    .reverse()
}

import type { KeyboardEvent } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { AgentState, DoneMsgItem } from '../stores/agentStore'
import { lastStreamingIndex } from '../events/applyEvent'
import { useUiStore } from '../stores/uiStore'
import { useSessionStore } from '../stores/sessionStore'
import type { SessionState } from '../stores/sessionStore'
import { postTurn, cancelTurn } from '../api/client'
import type { TurnRequestPayload } from '../api/client'

/** Composer 三件套（spec §5.2）：＋添加文件（路径注入，spec §2 决策）、
 *  模式/模型 per-turn 下拉（'' = 跟随全局不传字段）、发送/停止双态键。
 *  busy 禁发不禁输（chunk 4 决策）：textarea 恒可输入，仅键受控。
 *  草稿 per-session（spec §5.3）：注入点同 ChatApp（测试隔离），附件/
 *  routeMode/profile/sendError 仍全局 uiStore（§5.2 YAGNI）。 */
export function Composer({
  store,
  sessionStore = useSessionStore
}: {
  store: StoreApi<AgentState>
  sessionStore?: StoreApi<SessionState>
}) {
  const busy = useStore(store, (s) => s.busy)
  const selectorLists = useStore(store, (s) => s.selectorLists)
  const activeId = useStore(sessionStore, (s) => s.activeId)
  // ?? '' 兜底是字符串字面量——空串恒等稳定，无重渲染循环
  const draft = useStore(sessionStore, (s) => s.drafts[s.activeId] ?? '')
  const { attachments, routeMode, profile, sendError } = useUiStore()

  const send = async (): Promise<void> => {
    const text = draft.trim()
    if (!text || busy) return
    useUiStore.getState().setSendError('')
    const payload: TurnRequestPayload = { message: text }
    const paths = attachments.map((a) => a.path)
    if (paths.length) payload.attachments = paths
    const ov: { routeMode?: string; profile?: string } = {}
    if (routeMode !== '') ov.routeMode = routeMode
    if (profile !== '') ov.profile = profile
    if (ov.routeMode) payload.route_mode = ov.routeMode
    if (ov.profile) payload.profile = ov.profile
    const r = await postTurn(payload)
    if (r.ok && (ov.routeMode || ov.profile)) {
      // 本轮 override（spec §4.2：仅前端本地显示与随请求传参，不改事件协议）
      // ——置位须在 202 之后：请求被拒（409/422）时徽章不该闪出（本轮）标注
      store.setState({ turnOverride: ov })
    }
    if (r.ok) {
      // 用户气泡提前：202 即入 timeline，不等 turn_started（chunk 3 决策
      // #3；applyEvent 的 turn_started 只开槽 hint、不插用户气泡，与此
      // 约定配套——历史重放场景由 refreshState 重建补回）。
      // 竞态背景（live 验收缺陷 ④）：turn_started SSE 帧可能先于 202 回
      // 包落位（回环网络谁先到不定）——届时末尾已有流式槽，无条件追加会
      // 把用户气泡排到回答之后，turn_done 重建再「跳」回正确位置（可见
      // 跳变）。故插到最后一个流式槽之前保序；busy 门控保证发送时至多一
      // 个在飞槽（上轮必已终局定稿），插入点语义唯一
      const s = store.getState()
      const user: DoneMsgItem = {
        kind: 'message',
        streaming: false,
        role: 'user',
        content: text
      }
      const at = lastStreamingIndex(s.timeline)
      store.setState({
        timeline:
          at === -1
            ? [...s.timeline, user]
            : [...s.timeline.slice(0, at), user, ...s.timeline.slice(at)],
        busy: true
      })
      sessionStore.getState().setDraft(activeId, '')
      useUiStore.setState({ attachments: [] })
    } else {
      // 409 双保险 / 422 挡不住的 API 直发兜底——错误一行显示，对话流不动
      useUiStore.getState().setSendError(r.detail)
    }
  }

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>): void => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void send()
    }
  }

  return (
    <div className="composer">
      <div className="att-row">
        {attachments.map((a) => (
          <span className="chip" key={a.path} title={`${a.path}（以文本读入）`}>
            {a.name}
            <button
              className="chip-x"
              onClick={() => useUiStore.getState().removeAttachment(a.path)}
            >
              ×
            </button>
          </span>
        ))}
        <button
          className="add"
          onClick={() => void window.api.pickFiles().then((paths) => {
            if (paths.length) useUiStore.getState().addAttachments(paths)
          })}
        >
          ＋ 添加文件
        </button>
      </div>
      <div className="input-row">
        <textarea
          value={draft}
          onChange={(e) =>
            sessionStore.getState().setDraft(activeId, e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="输入任务，Enter 发送，Shift+Enter 换行"
        />
        <select
          aria-label="模式"
          value={routeMode}
          disabled={busy}
          onChange={(e) => useUiStore.getState().setRouteMode(e.target.value)}
        >
          <option value="">跟随全局</option>
          {selectorLists.routeModes.map((m) => (
            <option key={m} value={m}>{m}</option>
          ))}
        </select>
        <select
          aria-label="模型"
          value={profile}
          disabled={busy}
          onChange={(e) => useUiStore.getState().setProfile(e.target.value)}
        >
          <option value="">跟随全局</option>
          {selectorLists.availableProfiles.map((p) => (
            <option key={p} value={p}>{p}</option>
          ))}
        </select>
        {busy ? (
          <button
            className="danger"
            onClick={() =>
              void cancelTurn().then((res) => {
                if (!res.ok) {
                  useUiStore.getState().setSendError(`取消失败：${res.detail}`)
                }
              })
            }
          >
            停止
          </button>
        ) : (
          <button
            className="primary"
            disabled={!draft.trim()}
            onClick={() => void send()}
          >
            发送
          </button>
        )}
      </div>
      {sendError && <div className="send-error">{sendError}</div>}
    </div>
  )
}

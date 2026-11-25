import type { KeyboardEvent } from 'react'
import { useEffect, useRef, useState } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { AgentState, DoneMsgItem } from '../stores/agentStore'
import { lastStreamingIndex } from '../events/applyEvent'
import { useUiStore } from '../stores/uiStore'
import { useSessionStore } from '../stores/sessionStore'
import type { SessionState } from '../stores/sessionStore'
import { postTurn, cancelTurn } from '../api/client'
import type { TurnRequestPayload } from '../api/client'
import { Popover } from './Popover'

type MenuKind = 'plus' | 'mode' | 'model' | null

/** Composer 三件套弹层化（spec §2.2）：＋（文件弹层）、模式/模型 per-turn
 *  弹层（'' = 跟随全局不传字段）、发送/停止双态键。busy 禁发不禁输；
 *  两形态触发钮 busy 禁用（旧 select disabled 语义平移），＋不禁（纯本地）。
 *  草稿 per-session（spec §5.3）；附件/routeMode/profile/sendError 全局
 *  uiStore。弹层互斥由 menu 单态实现（menu===kind 才 open）。 */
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
  const [menu, setMenu] = useState<MenuKind>(null)
  const plusRef = useRef<HTMLButtonElement>(null)
  const modeRef = useRef<HTMLButtonElement>(null)
  const modelRef = useRef<HTMLButtonElement>(null)
  // busy 置真时收掉已开弹层——「busy 禁开」语义对已开弹层同样收口
  useEffect(() => {
    if (busy) setMenu(null)
  }, [busy])
  const close = (): void => setMenu(null)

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
      // 用户气泡提前：202 即入 timeline，不等 turn_started。竞态背景（live
      // 验收缺陷 ④）：turn_started SSE 帧可能先于 202 回包落位——届时末尾
      // 已有流式槽，无条件追加会把用户气泡排到回答之后。故插到最后一个流
      // 式槽之前保序；busy 门控保证发送时至多一个在飞槽，插入点语义唯一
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

  const pickFiles = (): void => {
    close()
    void window.api.pickFiles().then((paths) => {
      if (paths.length) useUiStore.getState().addAttachments(paths)
    })
  }

  /** 弹层选项列：跟随全局（''）置顶，menuitemradio + aria-checked */
  const optionList = (
    value: string,
    options: string[],
    onPick: (v: string) => void
  ) => (
    <>
      {['', ...options].map((v) => (
        <button
          key={v || '_global'}
          role="menuitemradio"
          aria-checked={v === value}
          onClick={() => { onPick(v); close() }}
        >
          {v === '' ? '跟随全局' : v}
        </button>
      ))}
    </>
  )

  return (
    <div className="composer">
      <div className="att-row">
        {attachments.map((a) => (
          <span className="chip" key={a.path} title={`${a.path}（以文本读入）`}>
            {a.name}
            <button
              className="chip-x"
              aria-label={`移除 ${a.name}`}
              onClick={() => useUiStore.getState().removeAttachment(a.path)}
            >
              ×
            </button>
          </span>
        ))}
        <button
          ref={plusRef}
          className="add"
          onClick={() => setMenu(menu === 'plus' ? null : 'plus')}
        >
          ＋
        </button>
        <Popover anchor={plusRef} open={menu === 'plus'} onClose={close}
                 testId="plus-menu">
          <button role="menuitem" onClick={pickFiles}>添加文件…</button>
        </Popover>
      </div>
      <div className="input-row">
        <textarea
          value={draft}
          onChange={(e) =>
            sessionStore.getState().setDraft(activeId, e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="输入任务，Enter 发送，Shift+Enter 换行"
        />
        <button
          ref={modeRef}
          className="ctl"
          disabled={busy}
          onClick={() => setMenu(menu === 'mode' ? null : 'mode')}
        >
          模式：{routeMode === '' ? '跟随全局' : routeMode}
        </button>
        <Popover anchor={modeRef} open={menu === 'mode'} onClose={close}
                 testId="mode-menu" placement="top-start">
          {optionList(routeMode, selectorLists.routeModes,
            (v) => useUiStore.getState().setRouteMode(v))}
        </Popover>
        <button
          ref={modelRef}
          className="ctl"
          disabled={busy}
          onClick={() => setMenu(menu === 'model' ? null : 'model')}
        >
          模型：{profile === '' ? '跟随全局' : profile}
        </button>
        <Popover anchor={modelRef} open={menu === 'model'} onClose={close}
                 testId="model-menu" placement="top-start">
          {optionList(profile, selectorLists.availableProfiles,
            (v) => useUiStore.getState().setProfile(v))}
        </Popover>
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

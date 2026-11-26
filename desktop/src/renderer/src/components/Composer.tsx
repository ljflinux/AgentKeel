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
import { ArrowUp, ChevronDown, Plus, Square } from 'lucide-react'
import {
  INITIAL_HISTORY, historyDown, historyReset, historyUp,
  historyValue, userMessages
} from '../lib/inputHistory'
import type { HistoryState } from '../lib/inputHistory'

type MenuKind = 'plus' | 'mode' | 'model' | null

/** Composer 三件套弹层化 + ↑↓ 输入历史（spec §2.2/§2.3）：加号钮（文件弹层）、模式/模型 per-turn
 *  弹层（'' = 跟随全局不传字段）、发送/停止双态键。busy 禁发不禁输；
 *  两形态触发钮 busy 禁用（旧 select disabled 语义平移），加号钮不禁（纯本地）。
 *  草稿 per-session（spec §5.3）；附件/routeMode/profile/sendError 全局
 *  uiStore。弹层互斥由 menu 单态实现（menu===kind 才 open）。 */
export function Composer({
  store,
  sessionStore = useSessionStore,
  hero = false
}: {
  store: StoreApi<AgentState>
  sessionStore?: StoreApi<SessionState>
  /** 欢迎态（spec §2.1）：换 hero-composer 皮肤，逻辑零差异 */
  hero?: boolean
}) {
  const busy = useStore(store, (s) => s.busy)
  const selectorLists = useStore(store, (s) => s.selectorLists)
  const activeId = useStore(sessionStore, (s) => s.activeId)
  // ?? '' 兜底是字符串字面量——空串恒等稳定，无重渲染循环
  const draft = useStore(sessionStore, (s) => s.drafts[s.activeId] ?? '')
  const timeline = useStore(store, (s) => s.timeline)
  const { attachments, routeMode, profile, sendError } = useUiStore()
  const [menu, setMenu] = useState<MenuKind>(null)
  // ↑↓ 历史态（spec §2.3）：会话切换即重置（历史源是本会话 timeline）
  const [hist, setHist] = useState<HistoryState>(INITIAL_HISTORY)
  const plusRef = useRef<HTMLButtonElement>(null)
  const modeRef = useRef<HTMLButtonElement>(null)
  const modelRef = useRef<HTMLButtonElement>(null)
  // busy 置真时收掉已开弹层——「busy 禁开」语义对已开弹层同样收口
  useEffect(() => {
    if (busy) setMenu(null)
  }, [busy])
  useEffect(() => {
    setHist(INITIAL_HISTORY) // 切会话：历史态作废（spec §2.3 编辑脱离的会话级版本）
  }, [activeId])
  const close = (): void => setMenu(null)
  const recall = (h: HistoryState): void => {
    setHist(h)
    // ?? '' 兜底：resync 清 timeline 不触发会话重置 effect，hist 残留时 index 可悬空
    sessionStore.getState().setDraft(activeId, historyValue(h, userMessages(timeline)) ?? '')
  }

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
      setHist(INITIAL_HISTORY) // 发送后回草稿态（spec §2.3）
      useUiStore.setState({ attachments: [] })
    } else {
      // 409 双保险 / 422 挡不住的 API 直发兜底——错误一行显示，对话流不动
      useUiStore.getState().setSendError(r.detail)
    }
  }

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>): void => {
    // IME 组合态放行：候选翻页 ↑↓ 与候选提交 Enter 不劫持（isComposing 覆盖 Chromium 组合期 keydown）
    if (e.nativeEvent.isComposing || e.keyCode === 229) return
    const ta = e.currentTarget
    if (e.key === 'ArrowUp') {
      // 首行判定：光标前无换行 = 在首行 → 劫持翻历史；非首行 ↑ 交给光标移动不劫持（spec §2.3）
      const before = ta.value.slice(0, ta.selectionStart)
      const next = historyUp(hist, ta.value, userMessages(timeline),
                             !before.includes('\n'))
      if (next) {
        e.preventDefault()
        recall(next)
        return
      }
    }
    if (e.key === 'ArrowDown') {
      const after = ta.value.slice(ta.selectionStart)
      const next = historyDown(hist, !after.includes('\n'))
      if (next) {
        e.preventDefault()
        recall(next)
        return
      }
    }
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
    <div className={hero ? 'composer hero-composer' : 'composer'}>
      <textarea
        value={draft}
        onChange={(e) => {
          if (hist.index !== -1) setHist(historyReset()) // 编辑脱离历史态
          sessionStore.getState().setDraft(activeId, e.target.value)
        }}
        onKeyDown={onKeyDown}
        placeholder="描述你的任务，/ 可调用技能，Shift+Enter 换行"
      />
      {attachments.length > 0 && (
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
        </div>
      )}
      {/* 下行工具栏（spec §3.2）：加号钮/模式/模型 ghost + 尾部圆形发送。
          弹层锚点随钮移动，fixed 定位不受容器变化影响 */}
      <div className="composer-toolbar">
        <button
          ref={plusRef}
          className="add"
          aria-label="添加附件"
          onClick={() => setMenu(menu === 'plus' ? null : 'plus')}
        >
          <Plus size={18} strokeWidth={1.75} />
        </button>
        <Popover anchor={plusRef} open={menu === 'plus'} onClose={close}
                 testId="plus-menu">
          <button role="menuitem" onClick={pickFiles}>添加文件…</button>
        </Popover>
        <button
          ref={modeRef}
          className="ctl"
          disabled={busy}
          onClick={() => setMenu(menu === 'mode' ? null : 'mode')}
        >
          模式：{routeMode === '' ? '跟随全局' : routeMode}
          <ChevronDown size={14} strokeWidth={1.75} />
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
          <ChevronDown size={14} strokeWidth={1.75} />
        </button>
        <Popover anchor={modelRef} open={menu === 'model'} onClose={close}
                 testId="model-menu" placement="top-start">
          {optionList(profile, selectorLists.availableProfiles,
            (v) => useUiStore.getState().setProfile(v))}
        </Popover>
        <span className="spacer" />
        {busy ? (
          <button
            className="round-btn stop-btn"
            aria-label="停止"
            onClick={() =>
              void cancelTurn().then((res) => {
                if (!res.ok) {
                  useUiStore.getState().setSendError(`取消失败：${res.detail}`)
                }
              })
            }
          >
            <Square size={18} strokeWidth={1.75} />
          </button>
        ) : (
          <button
            className="round-btn send-btn"
            aria-label="发送"
            disabled={!draft.trim()}
            onClick={() => void send()}
          >
            <ArrowUp size={18} strokeWidth={1.75} />
          </button>
        )}
      </div>
      {sendError && <div className="send-error">{sendError}</div>}
    </div>
  )
}

import { useEffect, useRef } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { ApprovalPayload } from '../../../shared/types'
import type { AgentState } from '../stores/agentStore'
import { historyToTimeline } from '../stores/agentStore'
import { useSessionStore } from '../stores/sessionStore'
import type { SessionState } from '../stores/sessionStore'
import { applyEvent } from '../events/applyEvent'
import {
  approve, getState, getSessions, createSession, activateSession,
  setSidecarPort, setAuthToken
} from '../api/client'
import { connectEvents, type EventsConnection } from '../api/sse'
import { useUiStore } from '../stores/uiStore'
import { TitleBar } from './TitleBar'
import { ConversationView } from './ConversationView'
import { ApprovalModal } from './ApprovalModal'
import { Composer } from './Composer'
import { SessionList } from './SessionList'
import { SkillsPage } from './SkillsPage'
import { RightPanel } from './RightPanel'

/** 装配层（M2 三栏，spec §5.1）：SSE 帧 → applyEvent（跨会话过滤）→
 *  store → 各组件纯消费。switchTo 是会话切换唯一入口：当前视图整组
 *  stow → activate → 目标缓存命中且不脏则灌回，否则全量重建（dirty
 *  强刷，spec §5.3）。背景会话事件置 busy 翻转 + 终局 dirty（spec §5.2
 *  两级 busy 的事件级）。
 *  已知窄窗口（M1 同水位，接受）：turn_done 置 busy=false 到 refreshState
 *  在飞完成的间隙可发新问——在飞重建可能盖掉新气泡；真关闭需
 *  「needsRefresh 未消费期禁发」，M1 YAGNI 后置，第二批随重建去抖一起做。 */
export function ChatApp({
  store,
  sessionStore = useSessionStore,
  port
}: {
  store: StoreApi<AgentState>
  /** 注入点（测试隔离）；缺省应用单例 */
  sessionStore?: StoreApi<SessionState>
  port: number
}) {
  const pending = useStore(sessionStore, (s) => s.pending)
  const needsRefresh = useStore(store, (s) => s.needsRefresh)
  const timelineEmpty = useStore(store, (s) => s.timeline.length === 0)
  const busy = useStore(store, (s) => s.busy)
  const viewMode = useUiStore((s) => s.viewMode)

  // 首发送焦点续接（spec §2.1）：hero 态输入回车发送 → timelineEmpty 翻假 →
  // hero 卸载、dock 挂载，dock textarea 无 autoFocus，焦点会落 body——键盘
  // 连续性回归（v0.19 纯 dock 下焦点本就保留在输入框）。此刻 hero 已卸载，
  // querySelector 只会命中 dock 的输入框，无歧义
  const prevEmpty = useRef(true)
  useEffect(() => {
    if (prevEmpty.current && !timelineEmpty) {
      document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus()
    }
    prevEmpty.current = timelineEmpty
  }, [timelineEmpty])

  // 端口同步落位（render 期、同值幂等）：RightPanel 子 effect 先于本组件
  // 的异步续体发起首个 workspace/tree fetch——setSidecarPort 若留在续体
  // await 之后，首载树请求会打出无端口的相对路径（fetch file:// 失败 →
  // 「工作空间不可用」且无重试）。token 仍走 IPC await（授权语义不变）
  setSidecarPort(port)

  const refreshState = async (): Promise<void> => {
    const sid = sessionStore.getState().activeId
    const snap = await getState(sid || undefined)
    // 晚到回包守卫：await 期间用户已切换会话时丢弃本包，防旧会话快照
    // 整包灌进新活跃视图（覆盖 mount 初载 / needsRefresh / switchTo 三路径）
    if ((sessionStore.getState().activeId || '') !== (sid || '')) return
    if (sid) sessionStore.getState().setActivity(sid, snap.file_activity) // 无活跃会话（初装）不写 activity 键
    // 审批态迁 sessionStore（spec §5.3），置于世代守卫之后——被守卫丢弃
    // 的回包不落 pending，语义与视图整包丢弃一致
    if (snap.pending_approval) {
      sessionStore.getState().setPending(sid, snap.pending_approval)
    } else if (sessionStore.getState().pending?.sid === sid) {
      // 审批全局单份（sessionStore.pending 跨会话共享）：投影无审批只在
      // pending 属于当前刷新会话时才清——切到无缓存会话的全量重建不得
      // 误清其他会话的挂起审批（终审 I-1）；决议后的恢复路径
      // （approval_resolved 短路清 / owner 匹配时的投影重投影）均不受影响
      sessionStore.getState().clearPending()
    }
    store.setState({
      busy: snap.busy,
      badge: { routeMode: snap.route_mode, profile: snap.profile,
               cumPrompt: snap.cum_prompt, cumCompletion: snap.cum_completion,
               est: false },
      selectorLists: { routeModes: snap.route_modes,
                       availableProfiles: snap.available_profiles },
      timeline: historyToTimeline(snap.history),
      tools: {},
      plan: null,
      needsRefresh: false,
      turnOverride: null
    })
  }

  const refreshSessions = async (): Promise<void> => {
    sessionStore.getState().setSessions(await getSessions())
  }

  /** 视图整组打捞（切换/新建共用）——三件同行，见 sessionStore.CachedView */
  const stowCurrent = (sid: string): void => {
    const v = store.getState()
    sessionStore.getState().stow(sid, {
      timeline: v.timeline, tools: v.tools, plan: v.plan
    })
  }

  const switchTo = async (sid: string): Promise<void> => {
    const ss = sessionStore.getState()
    if (sid === ss.activeId) return
    stowCurrent(ss.activeId)
    try {
      await activateSession(sid)
    } catch (e) {
      // e.message 形态与审批失败路径对齐——String(e) 会带 'Error: ' 内部前缀
      useUiStore.getState().setSendError(
        `切换失败：${e instanceof Error ? e.message : String(e)}`)
      return
    }
    ss.setActive(sid)
    const cached = ss.peek(sid)
    const dirty = ss.marks[sid]?.dirty ?? false
    if (cached && !dirty) {
      // 缓存整组灌回（Round 2 钉死：timeline+tools+plan 同行）
      store.setState({ timeline: cached.timeline, tools: cached.tools,
                       plan: cached.plan,
                       // 本地 sticky busy 只是丢帧兜底，服务端 sessions 投影
                       // 才是权威——防 SSE 丢帧楔死的 busy 把切回会话的发送
                       // 键灰死（与 SessionList 渲染的双源口径一致）
                       busy: ss.sessions.find((x) => x.session_id === sid)?.busy ??
                             ss.marks[sid]?.busy ?? false,
                       needsRefresh: false,
                       turnOverride: null })
      ss.setMark(sid, { dirty: false })
    } else {
      await refreshState()
      // 重刷即消费 dirty：不清零则该会话此后每次切回都走全量重建，缓存永久失效
      ss.setMark(sid, { dirty: false })
    }
    void refreshSessions()
  }

  const handleNew = async (): Promise<void> => {
    try {
      const rec = await createSession()
      const ss = sessionStore.getState()
      if (ss.activeId) stowCurrent(ss.activeId)
      ss.setActive(rec.session_id)
      // 新会话 marks 显式清零：防 refreshSessions 网络回包窗口期内残键带脏徽章
      ss.setMark(rec.session_id, { busy: false, dirty: false })
      store.setState({ timeline: [], tools: {}, plan: null, busy: false,
                       needsRefresh: false,
                       turnOverride: null })
      void refreshSessions()
    } catch (e) {
      useUiStore.getState().setSendError(`新建会话失败：${String(e)}`)
    }
  }

  // SSE 接线（M2：跨会话过滤 + 背景标记 + 双初载）。Task 7 (h) 异步续体
  // 的直接扩展——token 先落位再建连接；端口流动（重试换端口）时重建
  useEffect(() => {
    let conn: EventsConnection | null = null
    let disposed = false
    void (async () => {
      try {
        const t = await window.api.getToken()
        if (!disposed) setAuthToken(t)
      } catch {
        if (!disposed) setAuthToken('') // IPC 失败 = 无 token 模式，不阻断装配
      }
      if (disposed) return
      conn = connectEvents(
        (e) => {
          const sid = (e.data as { session_id?: string }).session_id
          // 「本轮」标注只随活跃会话的失败轮归零（sid 缺席=resync 帧按
          // 活跃算）——后台会话失败轮不得清掉用户当前看着的标注
          if (e.type === 'turn_error' &&
              (!sid || sid === sessionStore.getState().activeId)) {
            store.setState({ turnOverride: null })
          }
          // 审批特判（applyEvent 之前短路）：审批是全局事件（服务端
          // WebConfirm 单份），不经跨会话过滤——背景会话审批帧也须弹模态
          if (e.type === 'approval_requested') {
            // 无 session_id 的帧兜底活跃会话（emit 注入保证有，防御性）
            const aSid = (e.data as { session_id?: string }).session_id ??
              sessionStore.getState().activeId
            sessionStore.getState().setPending(
              aSid, e.data as unknown as ApprovalPayload)
            return
          }
          if (e.type === 'approval_resolved') {
            sessionStore.getState().clearPending()
            return
          }
          applyEvent(store, e, {
            activeId: sessionStore.getState().activeId,
            onBackground: (bg) => {
              const bgSid = (bg.data as { session_id?: string }).session_id
              if (!bgSid) return
              const terminal =
                bg.type === 'turn_done' || bg.type === 'turn_error' ||
                bg.type === 'turn_interrupted'
              // dirty 只认三终态（spec §5.3）：无条件 dirty 会让 switchTo
              // 缓存命中分支永不触发，整组捆缓存死掉
              sessionStore.getState().setMark(bgSid, {
                busy: !terminal,
                dirty: terminal
              })
            }
          })
        },
        (connected) => store.setState({ connected })
      )
      // 初次双载（串行）：sessions（轻端点）先落——activeId 从服务端投影
      // 翻正，随后 state（重端点）自带正确 sid，晚到守卫自然放行正确首屏；
      // 并行则 sessions 回包先翻 activeId，state 守卫按发起时旧值误杀首屏
      try {
        await refreshSessions() // 会话列表失败不阻断首屏对话
      } catch {
        /* 沉默：列表拉不到时首屏仍按无活跃会话装配 */
      }
      if (disposed) return // await 窗口期已卸载/换端口时不再发后续请求
      void refreshState() // 活跃会话历史重放 + 徽章
    })()
    return () => {
      disposed = true
      conn?.close()
    }
  }, [port, store, sessionStore])

  // needsRefresh 消费：applyEvent 置位 → 此处异步拉全量投影；
  // 会话列表随行补刷（E2E T14 依赖）——后台会话轮次终局后标题/忙碌态
  // 落左栏，无需手动切换会话
  useEffect(() => {
    if (needsRefresh) {
      void refreshState().then(() => void refreshSessions())
    }
  }, [needsRefresh])

  return (
    <div className="app shell3">
      <SessionList store={sessionStore} busy={busy}
                   onSwitch={(sid) => void switchTo(sid)}
                   onNew={() => void handleNew()}
                   onOpenSkills={() =>
                     useUiStore.getState().setViewMode('skills')} />
      <div className="chat-col">
        <TitleBar store={store} sessionStore={sessionStore} />
        {viewMode === 'skills' ? (
          <SkillsPage onBack={() => useUiStore.getState().setViewMode('chat')} />
        ) : timelineEmpty ? (
          <div className="hero">
            <h1>你好，今天要做点什么？</h1>
            <Composer store={store} hero />
          </div>
        ) : (
          <ConversationView store={store} />
        )}
        {pending && (
          <ApprovalModal
            payload={pending.payload}
            fromTitle={
              // getState() 读而非订阅：sessions 刷新时模态标注不实时更新
              // 可接受（生命周期短）；订阅会让整个 ChatApp 随列表重渲染
              sessionStore.getState().sessions.find(
                (x) => x.session_id === pending.sid)?.title
            }
            onApprove={(reqId, d) => {
              // 组件契约（components.test.tsx 钉死）：onApprove(req_id, decision) 双参
              void approve(reqId, d).then((res) => {
                if (!res.ok) {
                  useUiStore.getState().setSendError(
                    `审批提交失败：${res.detail}`)
                }
              })
            }}
          />
        )}
        {!timelineEmpty && <Composer store={store} />}
      </div>
      <aside className="right-panel">
        <RightPanel sessionStore={sessionStore} />
      </aside>
    </div>
  )
}

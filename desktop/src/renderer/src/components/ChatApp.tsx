import { useEffect } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { AgentState } from '../stores/agentStore'
import { historyToTimeline } from '../stores/agentStore'
import { useUiStore } from '../stores/uiStore'
import { applyEvent } from '../events/applyEvent'
import { approve, getState, setAuthToken, setSidecarPort } from '../api/client'
import type { ApprovalDecision } from '../api/client'
import { connectEvents } from '../api/sse'
import type { EventsConnection } from '../api/sse'
import { TitleBar } from './TitleBar'
import { ConversationView } from './ConversationView'
import { ApprovalModal } from './ApprovalModal'
import { Composer } from './Composer'

/** 装配层（spec §5.1 布局 + §3.1 直连）：port 从 SidecarGate render prop
 *  落进 api 层；SSE 帧 → applyEvent → store → 各组件纯消费。
 *  refreshState 是唯一重建点：初次 mount + needsRefresh 信号（turn_done/
 *  turn_interrupted/resync 置位）——M1 webapp refreshState 同构，历史全清
 *  重放（工具卡/计划不入 history，turn 收尾随重建消失，M1 同款简化）。
 *  已知窄窗口（M1 同水位，接受）：turn_done 置 busy=false 到 refreshState
 *  在飞完成的间隙可发新问——在飞重建可能盖掉新气泡；真关闭需
 *  「needsRefresh 未消费期禁发」，M1 YAGNI 后置，第二批随重建去抖一起做。 */
export function ChatApp({
  store,
  port
}: {
  store: StoreApi<AgentState>
  port: number
}) {
  const pendingApproval = useStore(store, (s) => s.pendingApproval)
  const needsRefresh = useStore(store, (s) => s.needsRefresh)

  const refreshState = async (): Promise<void> => {
    const snap = await getState()
    store.setState((s) => ({
      busy: snap.busy,
      badge: {
        routeMode: snap.route_mode,
        profile: snap.profile,
        cumPrompt: snap.cum_prompt,
        cumCompletion: snap.cum_completion,
        est: false
      },
      selectorLists: {
        routeModes: snap.route_modes,
        availableProfiles: snap.available_profiles
      },
      pendingApproval: snap.pending_approval,
      timeline: historyToTimeline(snap.history),
      tools: {},
      plan: null,
      needsRefresh: false, // 消费即清——防 effect 循环
      turnOverride: null // 新一轮开始，本轮标注归零（TitleBar 回落全局徽章）
    }))
  }

  // SSE 接线：mount 一次；token 经 IPC 落位后才建连接（同一 async 续体
  // 保证 EventSource 构造时 authToken 已就绪——then 式独立 effect 按声明
  // 序执行会输给同步 connect，401 死锁）；端口流动（重试换端口）时重建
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
      setSidecarPort(port)
      conn = connectEvents(
        (e) => {
          // turn_error 不走 refreshState 链（applyEvent 不置 needsRefresh，M1
          // 同水位）——但「本轮」标注随本轮终局归零是统一不变量：成功轮/
          // 中断轮经 refreshState 归零，失败轮在此特判（评审 I-1：否则
          // turnOverride 残留，徽章（本轮）标注跨轮说谎）
          if (e.type === 'turn_error') store.setState({ turnOverride: null })
          applyEvent(store, e)
        },
        (connected) => store.setState({ connected })
      )
      void refreshState() // 初次：历史重放 + 徽章 + 选择器列表
    })()
    return () => {
      disposed = true
      conn?.close()
    }
  }, [port, store])

  // needsRefresh 消费：applyEvent 置位 → 此处异步拉全量投影
  useEffect(() => {
    if (needsRefresh) void refreshState()
  }, [needsRefresh])

  return (
    <div className="app">
      <TitleBar store={store} />
      <ConversationView store={store} />
      {pendingApproval && (
        <ApprovalModal
          payload={pendingApproval}
          onApprove={(reqId, d: ApprovalDecision) => {
            void approve(reqId, d).then((res) => {
              if (!res.ok) {
                useUiStore.getState().setSendError(`审批提交失败：${res.detail}`)
              }
            })
          }}
        />
      )}
      <Composer store={store} />
    </div>
  )
}

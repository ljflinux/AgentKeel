import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { AgentState } from '../stores/agentStore'
import type { SessionState } from '../stores/sessionStore'

/** 中栏 header（M4 spec §2.3/§6.4）：去线去 brand 降级为内容级——
 *  会话标题 + 徽章 + 连接状态点。品牌落位窗口 chrome 顶条（WindowChrome）；
 *  旧「系统边框，不自绘窗口控制」决策已被 M4 spec §0 D6 显式推翻
 *  （titleBarOverlay 路线，OS 绘制窗口控制，零新增 IPC 面） */
export function TitleBar({ store, sessionStore }: {
  store: StoreApi<AgentState>
  sessionStore: StoreApi<SessionState>
}) {
  const { badge, connected, turnOverride } = useStore(store)
  const sessions = useStore(sessionStore, (s) => s.sessions)
  const activeId = useStore(sessionStore, (s) => s.activeId)
  const title = sessions.find((x) => x.session_id === activeId)?.title ?? ''
  const route = turnOverride?.routeMode ?? badge.routeMode
  const profile = turnOverride?.profile ?? badge.profile
  const mark = (isOverride: boolean) => (isOverride ? '（本轮）' : '')
  return (
    <header className="titlebar">
      {title && <span className="session-title">{title}</span>}
      <span className="badge">
        范式 {route}
        {mark(turnOverride?.routeMode != null)}
      </span>
      <span className="badge">
        档案 {profile}
        {mark(turnOverride?.profile != null)}
      </span>
      <span className="badge">
        tokens {badge.cumPrompt}↑/{badge.cumCompletion}↓
        {badge.est ? '（估）' : ''}
      </span>
      <span
        className={`dot ${connected ? 'ok' : 'bad'}`}
        title={connected ? '已连接' : '连接断开（自动重连中）'}
      />
    </header>
  )
}

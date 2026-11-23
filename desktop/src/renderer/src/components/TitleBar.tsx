import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { AgentState } from '../stores/agentStore'

/** 顶栏徽章区（spec §5.1）。系统边框，不自绘窗口控制——TitleBar 只是
 *  徽章 + 连接状态点（spec §3.3 安全基线的必然结果） */
export function TitleBar({ store }: { store: StoreApi<AgentState> }) {
  const { badge, connected, turnOverride } = useStore(store)
  const route = turnOverride?.routeMode ?? badge.routeMode
  const profile = turnOverride?.profile ?? badge.profile
  const mark = (isOverride: boolean) => (isOverride ? '（本轮）' : '')
  return (
    <header className="titlebar">
      <b className="brand">AgentKeel</b>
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

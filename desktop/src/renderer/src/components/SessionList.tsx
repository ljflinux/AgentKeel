import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { SessionMarks, SessionState } from '../stores/sessionStore'

/** 左栏会话列表（spec §5.1）。store 经 props 注入（测试自建实例隔离） */
export function SessionList({
  store,
  onSwitch,
  onNew
}: {
  store: StoreApi<SessionState>
  onSwitch: (sid: string) => void
  onNew: () => void
}) {
  const sessions = useStore(store, (s) => s.sessions)
  const activeId = useStore(store, (s) => s.activeId)
  const marks = useStore(store, (s) => s.marks)
  return (
    <nav className="session-list" aria-label="会话列表">
      <button className="new-session" onClick={onNew}>＋ 新会话</button>
      <ul>
        {sessions.map((s) => {
          const m: SessionMarks | undefined = marks[s.session_id]
          const busy = m?.busy || s.busy
          const dirty = m?.dirty ?? false
          return (
            <li key={s.session_id}>
              <button
                className={s.session_id === activeId ? 's-item active' : 's-item'}
                onClick={() => onSwitch(s.session_id)}
                title={s.title}
              >
                <span className="s-title">{s.title}</span>
                {busy && <span className="dot busy" title="运行中" />}
                {dirty && <span className="dirty-mark" title="有未读更新">●</span>}
              </button>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}

import { useRef, useState } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { SessionMarks, SessionState } from '../stores/sessionStore'
import { Popover } from './Popover'
import { APP_VERSION } from '../version'
import { Anchor, ChevronDown, Info, Puzzle, Plus, Settings } from 'lucide-react'

/** 左栏会话列表 + 左下角应用菜单（spec §3.1）。busy 经 props 注入（
 *  agentStore 归 ChatApp 持有）：技能页入口 busy 时置灰（§3.3 idle 才可进） */
export function SessionList({
  store, busy, onSwitch, onNew, onOpenSkills
}: {
  store: StoreApi<SessionState>
  busy: boolean
  onSwitch: (sid: string) => void
  onNew: () => void
  onOpenSkills: () => void
}) {
  const sessions = useStore(store, (s) => s.sessions)
  const activeId = useStore(store, (s) => s.activeId)
  const marks = useStore(store, (s) => s.marks)
  const [menuOpen, setMenuOpen] = useState(false)
  const [aboutOpen, setAboutOpen] = useState(false)
  const menuBtnRef = useRef<HTMLButtonElement>(null)
  return (
    <nav className="session-list" aria-label="会话列表">
      <button className="new-session" aria-label="新会话" onClick={onNew}>
        <Plus size={16} strokeWidth={1.75} />
        新会话
      </button>
      <ul>
        {sessions.map((s) => {
          const m: SessionMarks | undefined = marks[s.session_id]
          const busyNow = m?.busy || s.busy
          const dirty = m?.dirty ?? false
          return (
            <li key={s.session_id}>
              <button
                className={s.session_id === activeId ? 's-item active' : 's-item'}
                onClick={() => onSwitch(s.session_id)}
                title={s.title}
              >
                <span className="s-title">{s.title}</span>
                {busyNow && <span className="dot busy" title="运行中" />}
                {dirty && <span className="dirty-mark" title="有未读更新">●</span>}
              </button>
            </li>
          )
        })}
      </ul>
      <div className="app-menu">
        <button
          ref={menuBtnRef}
          className="app-menu-btn"
          aria-label="AgentKeel 菜单"
          onClick={() => { setAboutOpen(false); setMenuOpen((o) => !o) }}
        >
          <Anchor size={18} strokeWidth={1.75} />
          AgentKeel
          <ChevronDown size={14} strokeWidth={1.75} className="chev" />
        </button>
        <Popover anchor={menuBtnRef} open={menuOpen}
                 onClose={() => setMenuOpen(false)} placement="top-start"
                 testId="app-menu">
          <button role="menuitem" disabled title="后续批次接入">
            <Settings size={18} strokeWidth={1.75} />
            设置
          </button>
          <button
            role="menuitem"
            disabled={busy}
            title={busy ? '任务执行中暂不可进' : undefined}
            onClick={() => { setMenuOpen(false); onOpenSkills() }}
          >
            <Puzzle size={18} strokeWidth={1.75} />
            技能与连接器
          </button>
          <button role="menuitem"
                  onClick={() => { setMenuOpen(false); setAboutOpen(true) }}>
            <Info size={18} strokeWidth={1.75} />
            关于
            <span className="menu-extra">{APP_VERSION}</span>
          </button>
        </Popover>
        <Popover anchor={menuBtnRef} open={aboutOpen}
                 onClose={() => setAboutOpen(false)} placement="top-start"
                 testId="about-pop">
          <div className="about-card" data-testid="about-card">
            <div className="about-name">
              <Anchor size={16} strokeWidth={1.75} />
              AgentKeel
            </div>
            <div className="about-version">版本 {APP_VERSION}</div>
            <button role="menuitem" onClick={() => setAboutOpen(false)}>关闭</button>
          </div>
        </Popover>
      </div>
    </nav>
  )
}

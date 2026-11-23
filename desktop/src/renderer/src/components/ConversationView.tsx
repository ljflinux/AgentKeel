import { useEffect, useRef, useState } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import ReactMarkdown from 'react-markdown'
import type { AgentState } from '../stores/agentStore'
import type { DoneMsgItem } from '../stores/agentStore'
import { ToolCard } from './ToolCard'
import { PlanCard } from './PlanCard'

const FOLLOW_THRESHOLD_PX = 120

/** 定稿消息：user 气泡纯文本（历史重放），assistant 走 react-markdown */
function DoneMessage({ item }: { item: DoneMsgItem }) {
  if (item.role === 'user') {
    return (
      <div className="msg user" data-kind="message">
        <div className="who">你</div>
        <div className="bubble">{item.content}</div>
      </div>
    )
  }
  return (
    <div className="msg assistant" data-kind="message">
      <div className="who">Agent</div>
      <div className="bubble md">
        <ReactMarkdown>{item.content}</ReactMarkdown>
      </div>
    </div>
  )
}

/** 对话流：timeline 保序渲染 + §5.6 滚动跟随（距底 >120px 暂停 + 浮标） */
export function ConversationView({ store }: { store: StoreApi<AgentState> }) {
  const timeline = useStore(store, (s) => s.timeline)
  const tools = useStore(store, (s) => s.tools)
  const plan = useStore(store, (s) => s.plan)
  const [follow, setFollow] = useState(true)
  const [showJump, setShowJump] = useState(false)
  const feedRef = useRef<HTMLDivElement>(null)

  const onScroll = () => {
    const el = feedRef.current
    if (!el) return
    const dist = el.scrollHeight - el.scrollTop - el.clientHeight
    setFollow(dist <= FOLLOW_THRESHOLD_PX)
    setShowJump(dist > FOLLOW_THRESHOLD_PX)
  }

  useEffect(() => {
    if (follow && feedRef.current) {
      feedRef.current.scrollTop = feedRef.current.scrollHeight
    }
  }, [timeline, tools, plan, follow])

  return (
    <div className="conv-wrap">
      <div className="feed" ref={feedRef} onScroll={onScroll}>
        {timeline.map((item, i) => {
          if (item.kind === 'tool') {
            const t = tools[item.callIndex]
            return t ? <ToolCard key={`t${i}`} tool={t} /> : null
          }
          if (item.kind === 'plan') {
            return plan ? <PlanCard key={`p${i}`} plan={plan} /> : null
          }
          if (item.streaming) {
            return (
              <div className="msg assistant" data-kind="message" key={`s${i}`}>
                <div className="who">Agent</div>
                <div className="bubble">
                  {item.hasHint && item.text === '' ? (
                    <span className="thinking-hint">（思考中…）</span>
                  ) : (
                    <span className="pre">{item.text}</span>
                  )}
                </div>
              </div>
            )
          }
          return <DoneMessage key={`m${i}`} item={item} />
        })}
      </div>
      {showJump && (
        <button className="jump" onClick={() => {
          setFollow(true)
          const el = feedRef.current
          if (el) el.scrollTop = el.scrollHeight
        }}>
          ↓ 最新
        </button>
      )}
    </div>
  )
}

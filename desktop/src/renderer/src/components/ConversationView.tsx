import { memo, useEffect, useRef, useState } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import ReactMarkdown from 'react-markdown'
import { Check, Copy } from 'lucide-react'
import type { AgentState, DoneMsgItem, ToolMap } from '../stores/agentStore'
// PlanStep 从 shared/types 来（agentStore 不再导出它，误从那里 import 会 TS2305）
import type { PlanStep } from '../../../shared/types'
import { ToolCard } from './ToolCard'
import { PlanCard } from './PlanCard'

const FOLLOW_THRESHOLD_PX = 120

/** 思考条文案（spec §5.1 三档优先级；纯函数便于测试）：
 *  1) call_index 最大的工具卡（任意状态）→「🔧 name 参数摘要」
 *  2) 计划有 running 步骤 →「▶ 步骤名」
 *  3) 兜底 →「思考中…」 */
export function stripContent(
  tools: ToolMap,
  plan: PlanStep[] | null
): string {
  const indices = Object.keys(tools).map(Number)
  if (indices.length > 0) {
    const t = tools[Math.max(...indices)]
    // 兜底守卫：载荷缺 arguments 字段时 stringify(undefined) 返回 undefined，
    // .length 会抛 TypeError 崩整棵渲染树（评审 Minor）
    const args = JSON.stringify(t.arguments) ?? '{}'
    const brief = args.length > 48 ? `${args.slice(0, 48)}…` : args
    return `🔧 ${t.name} ${brief}`
  }
  const running = plan?.find((s) => s.status === 'running')
  if (running) return `▶ ${running.task}`
  return '思考中…'
}

const COPY_RESET_MS = 200 // = --dur-base（spec §3.4 还原口径）

/** 消息操作栏（M4 spec §3.4）：AI 定稿消息下方唯一真实可用钮。
 *  只做复制（赞/踩/重生成无行为支撑，YAGNI）；成功后短暂切 Check 还原 */
export function MsgActions({ content }: { content: string }) {
  const [copied, setCopied] = useState(false)
  const onCopy = (): void => {
    void navigator.clipboard.writeText(content).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), COPY_RESET_MS)
    })
  }
  return (
    <div className="msg-actions">
      <button className="icon-btn" aria-label="复制" title="复制" onClick={onCopy}>
        {copied
          ? <Check size={16} strokeWidth={1.75} />
          : <Copy size={16} strokeWidth={1.75} />}
      </button>
    </div>
  )
}

/** 定稿消息：user 气泡纯文本（历史重放），assistant 走 react-markdown。
 *  memo：每 delta 重渲染时跳过已定稿项的全量 markdown 重解析——定稿项
 *  引用在 applyEvent 不可变更新下稳定，浅比较即命中，成本只剩流式槽 */
const DoneMessage = memo(function DoneMessage({ item }: { item: DoneMsgItem }) {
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
      <MsgActions content={item.content} />
    </div>
  )
})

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
            const strip = (
              <div className="activity-strip">{stripContent(tools, plan)}</div>
            )
            if (item.text === '') {
              // 空文本槽：思考条是该槽唯一渲染物（spec §5.1 槽位归属）
              // Task 3→5 交接：Task 3 中间态此槽曾短暂渲染空气泡，Task 5 起由思考条接管
              return (
                <div className="msg assistant" data-kind="message" key={`s${i}`}>
                  {strip}
                </div>
              )
            }
            return (
              <div className="msg assistant" data-kind="message" key={`s${i}`}>
                <div className="who">Agent</div>
                <div className="bubble md">
                  <ReactMarkdown>{item.text}</ReactMarkdown>
                </div>
                {strip}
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

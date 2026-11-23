import type { PlanStep } from '../../../shared/types'

const MARK = { pending: '◻', running: '▶', done: '☑' } as const

/** 计划卡（spec §5.4：◻▶☑ 状态机） */
export function PlanCard({ plan }: { plan: PlanStep[] }) {
  return (
    <div className="plan-steps">
      <span>计划：</span>
      {plan.map((st) => (
        <div key={st.id} className={st.status === 'done' ? 'done' : ''}>
          {MARK[st.status]} {st.task}
        </div>
      ))}
    </div>
  )
}

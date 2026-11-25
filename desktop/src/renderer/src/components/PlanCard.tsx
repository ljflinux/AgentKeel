import type { PlanStep } from '../../../shared/types'

const MARK = { pending: '◻', running: '▶', done: '☑' } as const

/** 计划卡（spec §5.4 ◻▶☑ 状态机；M3 §5.2 quiet 化：<details> 默认收起，
 *  summary 一行完成计数，展开才见步骤明细） */
export function PlanCard({ plan }: { plan: PlanStep[] }) {
  const done = plan.filter((s) => s.status === 'done').length
  return (
    <details className="plan-card" data-kind="plan">
      <summary>计划（{done}/{plan.length} 完成）</summary>
      <div className="plan-steps">
        {plan.map((st) => (
          <div key={st.id} className={st.status === 'done' ? 'done' : ''}>
            {MARK[st.status]} {st.task}
          </div>
        ))}
      </div>
    </details>
  )
}

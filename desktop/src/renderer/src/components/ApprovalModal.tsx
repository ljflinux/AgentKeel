import type { ApprovalPayload } from '../../../shared/types'
import type { ApprovalDecision } from '../api/client'

const ACTIONS: Array<[ApprovalDecision, string, string]> = [
  ['allow', '允许', 'primary'],
  ['deny', '拒绝', 'danger'],
  ['allow_all', '本会话全允许', 'ok']
]

/** 审批模态（spec §5.4：diff 预览 + 三按钮；决策经 api 层上送） */
export function ApprovalModal({
  payload,
  onApprove
}: {
  payload: ApprovalPayload
  onApprove: (reqId: string, d: ApprovalDecision) => void
}) {
  return (
    <div className="modal">
      <div className="card">
        <h3>🔒 请求执行：{payload.name}</h3>
        <pre>{payload.diff_preview}</pre>
        <div className="row">
          {ACTIONS.map(([d, label, cls]) => (
            <button key={d} className={cls}
                    onClick={() => onApprove(payload.req_id, d)}>
              {label}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}

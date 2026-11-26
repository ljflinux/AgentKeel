import { Lock } from 'lucide-react'
import type { ApprovalPayload } from '../../../shared/types'
import type { ApprovalDecision } from '../api/client'

const ACTIONS: Array<[ApprovalDecision, string, string]> = [
  ['allow', '允许', 'primary'],
  ['deny', '拒绝', 'danger'],
  ['allow_all', '本会话全允许', 'ok']
]

/** 审批模态（spec §5.4：diff 预览 + 三按钮；决策经 api 层上送）。
 *  fromTitle：审批归属会话的标题标注（spec §5.3 全局模态）——背景会话
 *  审批也会弹，用户须知道替谁点头 */
export function ApprovalModal({
  payload,
  onApprove,
  fromTitle
}: {
  payload: ApprovalPayload
  onApprove: (reqId: string, d: ApprovalDecision) => void
  fromTitle?: string
}) {
  return (
    <div className="modal">
      <div className="card">
        <h3 style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '0 0 8px' }}>
          <Lock size={18} strokeWidth={1.75} />
          请求执行：{payload.name}
        </h3>
        {fromTitle && <p className="from-session">来自会话：{fromTitle}</p>}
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

import { Wrench } from 'lucide-react'
import type { ToolCallPayload } from '../../../shared/types'

type ToolState = ToolCallPayload & { status: 'running' | 'done' }

/** 工具卡（spec §5.4：执行中… / 耗时+失败态；失败自动展开——M1 同款） */
export function ToolCard({ tool }: { tool: ToolState }) {
  const running = tool.status === 'running'
  const summary = running
    ? `${tool.name}（执行中…）`
    : `${tool.name}（${((tool.duration_ms ?? 0) / 1000).toFixed(1)}s${tool.ok ? '' : ' · 失败'}）`
  return (
    <details className={`tool ${tool.ok === false ? 'fail' : ''}`}
             data-kind="tool"
             open={!running && tool.ok === false}>
      <summary>
        <Wrench size={14} strokeWidth={1.75} />
        {summary}
      </summary>
      <div className="body">
        <div className="args">
          {JSON.stringify(tool.arguments, null, 2)}
        </div>
        {!running && <div className="res">{tool.result ?? ''}</div>}
      </div>
    </details>
  )
}

import { useEffect, useRef, useState } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type {
  FileActivityEntry, FilePreviewResponse, TreeNode, TreeResponse
} from '../../../shared/types'
import { getWorkspaceFile, getWorkspaceTree } from '../api/client'
import { isHtmlPath, previewUrl } from '../../../shared/preview'
import type { SessionState } from '../stores/sessionStore'

/** 预览两态：活动条目直接带 diff_preview（免 fetch）；树文件走全文 fetch */
type Preview =
  | { kind: 'activity'; entry: FileActivityEntry }
  | { kind: 'file'; path: string; content: string; truncated: boolean }
  | { kind: 'html'; path: string; url: string; truncated: boolean }
  | { kind: 'loading'; path: string }

function TreeView({ nodes, onOpen }: {
  nodes: TreeNode[]
  onOpen: (p: string) => void
}) {
  return (
    <ul className="tree">
      {nodes.map((n) =>
        n.type === 'dir' ? (
          <li key={n.path} className="tree-dir">📁 {n.name}
            {n.children && <TreeView nodes={n.children} onOpen={onOpen} />}
          </li>
        ) : (
          <li key={n.path}>
            <button className="tree-file" onClick={() => onOpen(n.path)}>
              {n.name}
            </button>
          </li>
        )
      )}
    </ul>
  )
}

/** 右面板三区（spec §5.4）。activityBySession selector 返回 undefined 时
 *  组件内兜底 []——不能用 `?? []` 写进 selector（每次新引用 → 重渲染循环） */
export function RightPanel({ sessionStore }: {
  sessionStore: StoreApi<SessionState>
}) {
  const activeId = useStore(sessionStore, (s) => s.activeId)
  const activity = useStore(sessionStore, (s) => s.activityBySession[s.activeId])
  const items = activity ?? []
  const [tree, setTree] = useState<TreeResponse | null>(null)
  const [preview, setPreview] = useState<Preview | null>(null)
  const reqSeq = useRef(0)

  useEffect(() => {
    let alive = true
    getWorkspaceTree()
      .then((t) => { if (alive) setTree(t) })
      .catch(() => { if (alive) setTree(null) })
    return () => { alive = false }
  }, [])

  const openFile = (path: string): void => {
    setPreview({ kind: 'loading', path })
    const seq = ++reqSeq.current // staleness 序号：连点两文件时旧回包不得覆盖新预览
    getWorkspaceFile(path)
      .then((r: FilePreviewResponse) => {
        if (seq !== reqSeq.current) return
        // html 走协议 iframe（spec §4.2）：仅换渲染形态，同一回包顺带
        // 验证了文件存在与 truncated——iframe 内容由主进程另行回源
        if (isHtmlPath(r.path)) {
          setPreview({ kind: 'html', path: r.path,
                       url: previewUrl(r.path), truncated: r.truncated })
        } else {
          setPreview({ kind: 'file', path: r.path, content: r.content,
                       truncated: r.truncated })
        }
      })
      .catch(() => { if (seq === reqSeq.current) setPreview(null) })
  }

  return (
    <div className="right-inner">
      {preview ? (
        <div className="preview">
          <button className="back" onClick={() => setPreview(null)}>← 返回</button>
          {preview.kind === 'activity' && (
            <>
              <h4>{preview.entry.name} · {preview.entry.path}</h4>
              {!preview.entry.ok && <span className="bad-badge">执行失败</span>}
              <pre className="diff">{preview.entry.diff_preview || '（无预览）'}</pre>
            </>
          )}
          {preview.kind === 'file' && (
            <>
              <h4>{preview.path}</h4>
              {preview.truncated && <span className="warn-badge">已截断</span>}
              <pre>{preview.content}</pre>
            </>
          )}
          {preview.kind === 'html' && (
            <>
              <h4>{preview.path}</h4>
              {preview.truncated && <span className="warn-badge">已截断</span>}
              {/* sandbox 只放脚本：无 same-origin → 预览页碰不到父页
                  store/token；CSP frame-src 已把可嵌来源钉死为协议（spec §4.2） */}
              <iframe className="html-frame" sandbox="allow-scripts"
                      src={preview.url} title={preview.path} />
            </>
          )}
          {preview.kind === 'loading' && <p>加载中…</p>}
        </div>
      ) : (
        <>
          <section className="ra-section">
            <h4>文件活动</h4>
            <ul className="file-activity">
              {items.length === 0 && <li className="muted">本会话尚无文件变更</li>}
              {items.map((it, i) => (
                <li key={`${it.ts}-${i}`}>
                  <button
                    className="fa-item"
                    onClick={() => setPreview({ kind: 'activity', entry: it })}
                  >
                    <span className="fa-name">{it.name}</span>
                    <span className="fa-path">{it.path}</span>
                    {!it.ok && <span className="bad-badge" title="执行失败">✕</span>}
                  </button>
                </li>
              ))}
            </ul>
          </section>
          <section className="ra-section">
            <h4>工作空间文件树</h4>
            {tree
              ? <TreeView nodes={tree.nodes} onOpen={openFile} />
              : <p className="muted">工作空间不可用</p>}
            {tree?.truncated && <p className="muted">（列表已截断）</p>}
          </section>
        </>
      )}
    </div>
  )
}

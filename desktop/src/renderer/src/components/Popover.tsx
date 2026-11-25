import { useEffect, useRef } from 'react'
import type { CSSProperties, ReactNode, RefObject } from 'react'

/** 共用弹层（spec §2.2）：锚点定位 + 外部 mousedown/Esc 关闭。
 *  open=false 返回 null 不挂载；锚点内部 mousedown 不算外部（toggle 语义
 *  归调用方 onClick）。fixed 定位基于锚点视口矩形；jsdom 矩形为 0 不影响
 *  行为断言。左下角菜单用 top-start 向上展开
 *  外部 mousedown 关闭后，外部元素自身的 click 仍会派发（「关闭+动作」
 *  双生效，菜单场景期望行为）；弹层开着期间不跟随锚点移动/滚动（消费方
 *  锚点均为静止形态） */
export function Popover({
  anchor, open, onClose, children, testId, placement = 'bottom-start'
}: {
  anchor: RefObject<HTMLElement | null>
  open: boolean
  onClose: () => void
  children: ReactNode
  testId?: string
  placement?: 'top-start' | 'bottom-start'
}) {
  // onClose 引用转发：父组件流式重渲染常传内联箭头，收敛 deps 避免弹层
  // 开启期间高频摘挂全局 listener
  const onCloseRef = useRef(onClose)
  useEffect(() => {
    onCloseRef.current = onClose
  }, [onClose])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') onCloseRef.current()
    }
    const onDown = (e: MouseEvent): void => {
      const t = e.target as Node
      const a = anchor.current
      const inPop = t instanceof Element && t.closest('[data-popover]')
      if (a?.contains(t) || inPop) return
      onCloseRef.current()
    }
    window.addEventListener('keydown', onKey)
    window.addEventListener('mousedown', onDown)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('mousedown', onDown)
    }
  }, [open, anchor])

  if (!open) return null
  const r = anchor.current?.getBoundingClientRect()
  const style: CSSProperties = !r
    ? { position: 'fixed', left: 0, top: 0 }
    : placement === 'top-start'
      ? { position: 'fixed', left: r.left,
          bottom: window.innerHeight - r.top + 4 }
      : { position: 'fixed', left: r.left, top: r.bottom + 4 }
  return (
    <div className="popover" data-popover style={style}
         role="menu" data-testid={testId}>
      {children}
    </div>
  )
}

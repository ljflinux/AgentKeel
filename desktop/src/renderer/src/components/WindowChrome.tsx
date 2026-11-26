import { Anchor } from 'lucide-react'
import { APP_VERSION } from '../version'

/** 窗口 chrome 顶条（M4 spec §6.3）：drag 区 + 品牌锚点 + 版本号。
 *  品牌唯一落位在此（SessionList 不再设品牌区，防双品牌同屏；左下
 *  app-menu-btn 字标为控件文案，spec §4.2 豁免）；品牌左对齐，右上
 *  WCO 区靠短内容天然避让（无 CSS 强制，overlay 仅 win32）；零交互
 *  控件零 IPC——窗口控制全归 OS overlay（spec §6.5）。图标色走 CSS
 *  currentColor（lucide 默认 stroke=currentColor，var() 不能进 SVG 属性） */
export function WindowChrome() {
  return (
    <div className="window-chrome">
      <Anchor size={16} strokeWidth={1.75} aria-hidden />
      <span className="brand-name">AgentKeel</span>
      <span className="brand-version">{APP_VERSION}</span>
    </div>
  )
}

import { join } from 'node:path'
import type { BrowserWindowConstructorOptions } from 'electron'

/** 窗口选项按平台分支（M4 spec §6.1 纯函数）。
 *  win32 走 titleBarOverlay：窗口控制由 OS 绘制与处理——零新增 IPC 面
 *  （比 WorkBuddy 全自绘更小的安全面，spec §0 D6）；overlay 色不支持
 *  CSS 变量，字面量与 tokens.css --bg-chrome(#1e1e1e)/--fg-primary(#e4e4e4)
 *  人工锚定。linux 无 overlay 机制，维持默认 frame 兜底。 */
export function buildWindowOptions(
  platform: NodeJS.Platform
): BrowserWindowConstructorOptions {
  const base: BrowserWindowConstructorOptions = {
    width: 1200,
    height: 800,
    minWidth: 900,
    minHeight: 600,
    title: 'AgentKeel',
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      // 三开关显式写——默认值虽同，显式是安全基线的自文档（M2 spec §3.3）
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false
    }
  }
  if (platform === 'win32') {
    return {
      ...base,
      titleBarStyle: 'hidden',
      // #1e1e1e=--bg-chrome / #d8d8d8≈--fg-primary 调暗一档（WCO 图标）
      titleBarOverlay: { color: '#1e1e1e', symbolColor: '#d8d8d8', height: 40 }
    }
  }
  if (platform === 'darwin') return { ...base, titleBarStyle: 'hiddenInset' }
  return base
}

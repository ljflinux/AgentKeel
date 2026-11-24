import { randomBytes } from 'node:crypto'

/** Sidecar 会话 token（spec §6.1）：32 字节随机 → 64 hex 字符。spawn 时
 *  以 AGENTKEEL_TOKEN env 注入 sidecar；渲染端经 IPC 拿同一值。 */
export function generateToken(): string {
  return randomBytes(32).toString('hex')
}

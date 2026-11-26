/** 构建期由 electron-vite define 注入 package.json version（spec §3.2，
 *  消费点=关于卡 + WindowChrome 顶条，M4 §6.3 同源要求）；vitest 无
 *  define → 兜底 'dev'，测试断言不依赖构建产物（live ① 看真值） */
declare const VITE_APP_VERSION: string | undefined
export const APP_VERSION: string =
  typeof VITE_APP_VERSION === 'string' ? VITE_APP_VERSION : 'dev'

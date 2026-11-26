import { expect, test, _electron, type ElectronApplication, type Page } from '@playwright/test'
import { spawn, type ChildProcess } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createServer } from 'node:net'

let fakeLlm: ChildProcess | null = null
let app: ElectronApplication | null = null
let page: Page | null = null
let workdir = ''

test.beforeAll(async () => {
  // 空闲端口：listen(0) 拿到即释放——进程间有极小抢占窗口，单机 E2E 可接受
  const fakePort = await new Promise<number>((resolve) => {
    const srv = createServer()
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address() as { port: number }
      srv.close(() => resolve(port))
    })
  })
  fakeLlm = spawn('python', ['tests/e2e/fake_llm_server.py', String(fakePort)], {
    stdio: 'ignore',
    env: { ...process.env, PYTHONUTF8: '1' }
  })
  // spawn 的 error 事件（python 不在 PATH）无人接则 beforeAll 以难读堆栈炸
  fakeLlm.on('error', (e) => {
    throw new Error(`fake LLM spawn 失败：${String(e)}（python 在 PATH？）`)
  })
  workdir = mkdtempSync(join(tmpdir(), 'agentkeel-e2e-'))
  // 装配源隔离件（chunk 5 头决策 ④）：空 MCP 配置 + 空 extensions 目录
  writeFileSync(join(workdir, 'mcp.json'), '{"mcpServers": {}}')
  mkdirSync(join(workdir, 'empty_ext'))
  // 探活：假 LLM 就绪才 launch（error 事件在 PATH 缺失时不一定即时，
  // 探活给出确定失败点；POST 任意 body 即可，假件不校验）
  const fakeProbe = async (): Promise<boolean> => {
    try {
      const r = await fetch(`http://127.0.0.1:${fakePort}/v1/chat/completions`, {
        method: 'POST'
      })
      return r.ok
    } catch {
      return false
    }
  }
  let fakeReady = false
  for (let t = 0; t < 50 && !fakeReady; t++) {
    fakeReady = await fakeProbe()
    if (!fakeReady) await new Promise((r) => setTimeout(r, 200))
  }
  if (!fakeReady) throw new Error('假 LLM 探活超时 10s——python 在 PATH？端口被抢？')
  // env 四道防线（chunk 5 头决策）经 electron.launch → 主进程 process.env
  // → SidecarManager spawn env 继承，全链传导到 sidecar
  app = await _electron.launch({
    // 目录启动（package.json "main" 解析）——不能用文件路径启动：那形态下
    // app.getAppPath() 是主脚本路径，Task 10 的 repoRoot = join(appPath,'..')
    // 会算错、sidecar cwd 错、python 找不到 main.py；目录启动 appPath=desktop/
    args: ['.'],
    env: {
      ...process.env,
      LLM_PROFILES: '',
      LLM_BASE_URL: `http://127.0.0.1:${fakePort}/v1`,
      LLM_MODEL: 'fake',
      LLM_API_KEY: 'sk-fake-dummy',
      AGENT_MEMORY_DB: join(workdir, 'e2e_mem.db'),
      AGENTKEEL_WORKSPACE: workdir,
      AGENTKEEL_MCP_CONFIG: join(workdir, 'mcp.json'),
      AGENTKEEL_EXTENSIONS_DIR: join(workdir, 'empty_ext')
    } as Record<string, string> // LaunchOptions.env 是 {[key:string]:string}（严格）——process.env 运行时值恒为 string，类型层收窄断言
  })
  page = await app.firstWindow()
  await page.waitForLoadState('domcontentloaded')
})

test.afterAll(async () => {
  await app?.close() // before-quit → taskkill /T /F 收树（Task 10 链路）
  fakeLlm?.kill()
  // 防 Defender 短暂持句柄（sidecar 收树后句柄释放与删除间有窗口，EPERM/EBUSY
  // 是现实干扰源，force 只吞 ENOENT）：250ms 退避重试 3 次；仍失败放弃清理
  // （OS tmp 迟早回收）——清理噪声不翻红，retries:0 下 afterAll 抛错会把
  // 全绿测试归账成失败
  for (let t = 0; t < 3; t++) {
    try {
      rmSync(workdir, { recursive: true, force: true })
      return
    } catch {
      await new Promise((r) => setTimeout(r, 250))
    }
  }
  console.warn(`[e2e] workdir 清理失败（EPERM/EBUSY 持续），放弃：${workdir}`)
})

test('冒烟：窗口 → sidecar 就绪 → 对话一轮 → 假回答流式上屏 → busy 回落', async () => {
  if (!page) throw new Error('page 未初始化')
  // gate 放行的标志：TitleBar 徽章出现（refreshState 完成才有文案）；
  // sidecar 60s 探测上限与 spec §3.2 对齐
  await expect(page.getByText(/范式/)).toBeVisible({ timeout: 60_000 })
  await page.getByRole('textbox').fill('你好')
  await page.getByRole('textbox').press('Enter')
  // 假 LLM 单字流式 → message_done → react-markdown 定稿上屏
  await expect(page.getByText(/链路全通/)).toBeVisible({ timeout: 30_000 })
  // turn 收尾：busy=false → 停止键回发送键
  await expect(
    page.getByRole('button', { name: '发送' })
  ).toBeVisible({ timeout: 30_000 })
})

test('M2 多会话：A/B 互不串线（切换后各见各的对话）', async () => {
  if (!page) throw new Error('page 未初始化')
  const nav = page.locator('.session-list')
  // 第 1 条已让会话 1 完成一轮：列表出现其标题（=message[:24]）
  await expect(nav.getByText('你好')).toBeVisible({ timeout: 15_000 })

  // 新建会话 B 并对话一轮
  await page.getByRole('button', { name: '新会话' }).click()
  // 等新建会话落位再发消息：列表出现 B 行（标题暂为「新会话」）意味着
  // createSession 回包 → setActive(B) → 列表补刷已全部完成；否则紧随的
  // fill+Enter 会在活跃仍是 A 时发出——POST /api/turn 只带 message，
  // sidecar 缺省按自身 active_id 落库（webserver.py:465，渲染层无切换中
  // 守卫），createSession 回包前活跃仍是 A，消息串进 A、B 恒为空态（实测踩中）
  await expect(
    nav.locator('.s-item', { hasText: '新会话' })
  ).toBeVisible({ timeout: 15_000 })
  await page.getByRole('textbox').fill('消息B')
  await page.getByRole('textbox').press('Enter')
  await expect(
    page.getByRole('button', { name: '发送' })
  ).toBeVisible({ timeout: 30_000 })
  // turn 收尾补刷列表（Task 13）后 B 标题从「新会话」变「消息B」
  await expect(nav.getByText('消息B')).toBeVisible({ timeout: 15_000 })

  // 切回 A：feed 限定断言（TitleBar 也显示标题，page 级查询会双命中）
  await nav.getByText('你好').click()
  const feed = page.locator('.feed')
  await expect(feed.getByText('你好')).toBeVisible({ timeout: 15_000 })
  await expect(feed.getByText('链路全通')).toBeVisible()
  await expect(feed.getByText('消息B')).toHaveCount(0)

  // 切到 B：只见 B 的内容，A 的不串入
  await nav.getByText('消息B').click()
  await expect(feed.getByText('消息B')).toBeVisible({ timeout: 15_000 })
  await expect(feed.getByText('链路全通')).toBeVisible() // B 也有（固定回复）
  await expect(feed.getByText('你好')).toHaveCount(0)
})

test('M3 菜单与技能页：开菜单 → 技能与连接器替换中栏 → Esc 回对话', async () => {
  if (!page) throw new Error('page 未初始化')
  await page.getByRole('button', { name: 'AgentKeel 菜单' }).click()
  await expect(page.getByTestId('app-menu')).toBeVisible()
  // busy 已回落（上一条以「发送」键可见收尾），入口不置灰
  await page.getByRole('menuitem', { name: /技能与连接器/ }).click()
  await expect(page.getByTestId('skills-page')).toBeVisible({ timeout: 10_000 })
  // 左栏保留（spec §3.3：中栏替换，三栏壳不拆）
  await expect(page.locator('.session-list')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('skills-page')).toHaveCount(0)
})

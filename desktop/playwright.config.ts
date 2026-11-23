import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: 'tests/e2e',
  timeout: 120_000, // sidecar 冷启动 + uvicorn 装配，60s 探测上限外留余量
  workers: 1,
  retries: 0,
  reporter: 'line'
})

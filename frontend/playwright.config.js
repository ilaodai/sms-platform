import { defineConfig, devices } from '@playwright/test'

// E2E 目标地址：默认本地 FastAPI（同源托管 frontend/dist），CI 中通过 E2E_BASE_URL 指向临时后端
const baseURL = (process.env.E2E_BASE_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')

// 跨浏览器矩阵：chromium 为主流程（CI 快跑），firefox / webkit 覆盖兼容性回归。
// 可用 PW_PROJECTS=chromium 只跑单一浏览器，便于本地快速验证。
const ALL_PROJECTS = ['chromium', 'firefox', 'webkit']
const selected = (process.env.PW_PROJECTS || '')
  .split(',')
  .map((item) => item.trim())
  .filter((item) => ALL_PROJECTS.includes(item))
const projects = selected.length ? selected : ALL_PROJECTS

const projectConfigs = {
  chromium: {
    name: 'chromium',
    use: { ...devices['Desktop Chrome'] }
  },
  firefox: {
    name: 'firefox',
    use: { ...devices['Desktop Firefox'] }
  },
  webkit: {
    name: 'webkit',
    use: { ...devices['Desktop Safari'] }
  }
}

export default defineConfig({
  testDir: './e2e',
  // 顺序执行：用例之间共享演示数据（会员、任务、审核队列），并发会互相干扰
  workers: 1,
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: [['list'], ['html', { outputFolder: 'playwright-report', open: 'never' }]],
  outputDir: 'test-results',
  // 通过接口登录 demo / admin，把 localStorage token 写入 e2e/.auth 供各用例复用
  globalSetup: './e2e/global-setup.js',
  use: {
    baseURL,
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off'
  },
  // chromium 为默认（第一个）project
  projects: projects.map((name) => projectConfigs[name])
})

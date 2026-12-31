import { defineConfig, devices } from '@playwright/test'


/**
 * Playwright E2E 配置
 * 本地无真实后端时，前端依赖 VITE 代理到后端；CI 中启动 dev server 后运行。
 * 若后端不可用，failOnStatusCode 关闭以避免 HTML 兜底页误报。
 */
export default defineConfig({
  testDir: './e2e',
  timeout: 30000,
  expect: { timeout: 10000 },
  fullyParallel: true,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['html', { open: 'never' }], ['list']] : 'list',
  use: {
    baseURL: 'http://localhost:5173',
    trace: 'on-first-retry',
  },
  projects: [
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        // 本地可通过 PW_CHANNEL=msedge 复用系统浏览器；CI 仍使用 Playwright Chromium。
        ...(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {}),
      },
    },
  ],
  webServer: {
    command: 'npm run dev',
    url: 'http://localhost:5173',
    reuseExistingServer: !process.env.CI,
    timeout: 120000,
  },
})

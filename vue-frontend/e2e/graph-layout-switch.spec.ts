import { test, expect, type Page } from '@playwright/test'

const graph = {
  nodes: [
    { id: 'root', label: '计算机网络', type: '概念', structure_level: 0 },
    { id: 'physical', label: '物理层', type: '概念', structure_level: 1 },
    { id: 'link', label: '数据链路层', type: '概念', structure_level: 1 },
    { id: 'signal', label: '信号', type: '概念', structure_level: 2 },
    { id: 'code', label: '编码', type: '概念', structure_level: 2 },
    { id: 'frame', label: '帧', type: '概念', structure_level: 2 },
    { id: 'mac', label: 'MAC 地址', type: '概念', structure_level: 2 },
  ],
  edges: [
    { id: 'e1', source: 'root', target: 'physical', relation: 'CONTAINS' },
    { id: 'e2', source: 'root', target: 'link', relation: 'CONTAINS' },
    { id: 'e3', source: 'physical', target: 'signal', relation: 'CONTAINS' },
    { id: 'e4', source: 'physical', target: 'code', relation: 'CONTAINS' },
    { id: 'e5', source: 'link', target: 'frame', relation: 'CONTAINS' },
    { id: 'e6', source: 'link', target: 'mac', relation: 'CONTAINS' },
    { id: 'e7', source: 'code', target: 'frame', relation: 'PREREQUISITE' },
  ],
}

async function mockGraphApis(page: Page) {
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (!path.startsWith('/api/')) {
      await route.continue()
      return
    }
    if (path === '/api/teacher/graph/1') {
      await route.fulfill({ json: graph })
      return
    }
    if (path === '/api/teacher/graph/1/publish-status') {
      await route.fulfill({
        json: {
          version: null,
          published_at: null,
          draft_updated_at: null,
          dirty: false,
          published: false,
          quality: { ready: true, score: 100, blockers: [], warnings: [] },
        },
      })
      return
    }
    await route.fulfill({ json: [] })
  })
}

async function selectLayout(page: Page, label: string) {
  // Element Plus 的可见选中项覆盖在 readonly input 上，点击组件外壳更符合真实操作。
  await page.locator('.layout-select').click()
  await page.getByRole('option', { name: label, exact: true }).click()
  await expect(page.getByText(/7\s*\/\s*7\s*节点/)).toBeVisible()
  await expect(page.locator('.graph-loading-card')).toBeHidden()
  await page.waitForTimeout(200)
}

test('连续切换不同图谱布局无需刷新即可显示', async ({ page }) => {
  await page.addInitScript(() => {
    const payload = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }))
      .replace(/=/g, '').replace(/\+/g, '-').replace(/\//g, '_')
    localStorage.setItem('token', `e2e.${payload}.signature`)
    localStorage.setItem('role', 'teacher')
    localStorage.setItem('userId', '2')
    localStorage.setItem('username', 'e2e-teacher')
    localStorage.setItem('kg_view_v4_1_teacher', JSON.stringify({
      expanded: ['root', 'physical', 'link'],
      relations: ['CONTAINS', 'PREREQUISITE'],
      layout: 'clustered-v2',
    }))
  })
  await mockGraphApis(page)

  let reloadCount = 0
  page.on('framenavigated', (frame) => {
    if (frame === page.mainFrame() && new URL(frame.url()).pathname === '/teacher/course/1') {
      reloadCount += 1
    }
  })

  await page.goto('/teacher/course/1')
  await expect(page.getByText(/7\s*\/\s*7\s*节点/)).toBeVisible()

  const graphShell = page.locator('.graph-shell')
  const canvas = graphShell.locator('canvas').first()
  await expect(canvas).toBeVisible()
  await page.waitForTimeout(200)
  const navigationCountBeforeSwitch = reloadCount

  const screenshots: Buffer[] = [await canvas.screenshot()]
  for (const layout of [
    '层级瀑布图（纵向分层）',
    '紧凑思维环（权重径向）',
    '同心层级图（等角圆环）',
    '清晰扇面图（层级扇区）',
    '疏朗章节星群图（分区展开）',
    '自由关系网（力导向）',
  ]) {
    await selectLayout(page, layout)
    const currentCanvas = graphShell.locator('canvas').first()
    await expect(currentCanvas).toBeVisible()
    screenshots.push(await currentCanvas.screenshot())
  }

  for (let index = 1; index < screenshots.length; index += 1) {
    expect(screenshots[index].equals(screenshots[index - 1])).toBe(false)
  }
  expect(reloadCount).toBe(navigationCountBeforeSwitch)
})

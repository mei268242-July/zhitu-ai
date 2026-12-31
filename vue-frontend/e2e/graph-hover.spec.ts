import { test, expect } from '@playwright/test'

test('章节星系图的高亮只在鼠标悬停期间存在', async ({ page }) => {
  await page.addInitScript(() => {
    const payload = btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }))
      .replace(/=/g, '').replace(/\+/g, '-').replace(/\//g, '_')
    localStorage.setItem('token', `e2e.${payload}.signature`)
    localStorage.setItem('role', 'teacher')
    localStorage.setItem('userId', '2')
    localStorage.setItem('username', 'e2e-teacher')
    // 把单节点固定在画布内部，分别验证圆的左半、文字中心和右半都能触发。
    localStorage.setItem('kg_view_v4_1_teacher', JSON.stringify({
      expanded: ['root'],
      relations: ['CONTAINS', 'SUB_CONCEPT', 'HAS_FEATURE', 'PREREQUISITE', 'RELATED', 'APPLICATION', 'EXTENDS_FROM', 'CONTRASTS_WITH'],
      layout: 'clustered-v2',
    }))
    localStorage.setItem('kg_layout_v3_1_teacher_clustered-v2', JSON.stringify({
      fp: 'root',
      positions: { root: { x: 420, y: 260 } },
    }))
  })

  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (!path.startsWith('/api/')) {
      await route.continue()
      return
    }
    if (path === '/api/teacher/graph/1') {
      await route.fulfill({
        json: {
          nodes: [{ id: 'root', label: '物理层', type: '概念', structure_level: 0 }],
          edges: [],
        },
      })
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
    if (path === '/api/teacher/chapter/1/with-nodes') {
      await route.fulfill({ json: [] })
      return
    }
    if (path === '/api/teacher/documents/1/parsed-list') {
      await route.fulfill({ json: [] })
      return
    }
    await route.fulfill({ json: [] })
  })

  await page.goto('/teacher/course/1')
  await expect(page.getByText(/1\s*\/\s*1\s*节点/)).toBeVisible()

  const canvas = page.locator('.graph-shell canvas').first()
  await expect(canvas).toBeVisible()
  const box = await canvas.boundingBox()
  expect(box).not.toBeNull()
  if (!box) return

  // 首次 fitView 与 Canvas 字体栅格化完成后再记录基准，避免把初始化帧误判为状态残留。
  await page.waitForTimeout(200)
  const baseline = await canvas.screenshot()
  for (const offsetX of [-24, 0, 24]) {
    await page.mouse.move(box.x + 420 + offsetX, box.y + 260)
    await page.waitForTimeout(80)
    const hovered = await canvas.screenshot()
    expect(hovered.equals(baseline)).toBe(false)

    await page.mouse.move(box.x + box.width - 10, box.y + box.height - 10)
    await page.waitForTimeout(80)
    const restored = await canvas.screenshot()
    expect(restored.equals(baseline)).toBe(true)
  }
})

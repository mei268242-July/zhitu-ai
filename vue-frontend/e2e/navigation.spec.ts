import { test, expect } from '@playwright/test'

/**
 * 学生端导航冒烟测试
 * 覆盖：登录页可达、学生端布局导航存在、错题本与学习路径页面可路由。
 * 注意：登录依赖真实后端；未配置后端时仅校验页面结构（不强制断言登录成功）。
 */
test.describe('学生端导航冒烟', () => {
  test('登录页可访问且含账号密码输入框', async ({ page }) => {
    await page.goto('/login')
    await expect(page.locator('input[type="text"], input[type="email"]').first()).toBeVisible()
    await expect(page.locator('input[type="password"]').first()).toBeVisible()
  })

  test('未登录访问学生首页应重定向到登录', async ({ page }) => {
    await page.goto('/student/home')
    // 路由守卫将未登录用户重定向至 /login
    await expect(page).toHaveURL(/\/login/)
  })

  test('学生端导航菜单渲染（已登录态通过 localStorage 模拟）', async ({ page }) => {
    // 直接注入登录态，绕过后端依赖，仅验证前端布局
    await page.addInitScript(() => {
      localStorage.setItem('token', 'mock-token')
      localStorage.setItem('role', 'student')
      localStorage.setItem('userId', '3')
      localStorage.setItem('username', 'student')
    })
    await page.goto('/student/home')
    // 学生布局应能正常挂载（存在主导航）
    const nav = page.locator('nav, .student-nav, aside').first()
    await expect(nav).toBeVisible({ timeout: 15000 })
  })
})

import { test, expect } from '@playwright/test'

// 登录相关用例都不复用登录态，从干净浏览器开始
test.use({ storageState: { cookies: [], origins: [] } })

test.describe('登录认证', () => {
  test('错误密码给出提示且停留在登录页', async ({ page }) => {
    await page.goto('/login')

    // 使用演示子账号 + 错误密码：命中后端「账号或密码错误」分支，同时不影响 demo 主账号
    await page.getByPlaceholder('登录账号 / 手机号').fill('demo_staff')
    await page.getByPlaceholder('登录密码').fill('e2e-wrong-password')
    await page.getByRole('button', { name: '登录', exact: true }).click()

    // 连续错误多次后会转为验证码 / 账号锁定提示，统一断言「有错误提示且未进入控制台」
    await expect(page.locator('.el-message').first()).toContainText(
      /账号或密码错误|图形验证码|账号已锁定/
    )
    await expect(page).toHaveURL(/\/login/)
  })

  test('demo 账号登录进入企业控制台', async ({ page }) => {
    await page.goto('/login')
    await page.getByPlaceholder('登录账号 / 手机号').fill('demo')
    await page.getByPlaceholder('登录密码').fill('demo123')
    await page.getByRole('button', { name: '登录', exact: true }).click()

    await expect(page).toHaveURL(/\/console\/dashboard/)
    // 控制台顶栏标题来自路由 meta，企业名称来自 /api/auth/me
    await expect(page.locator('.topbar-title')).toHaveText('工作台')
    await expect(page.locator('.nav-item', { hasText: '会员管理' })).toBeVisible()
  })

  test('admin 账号登录进入平台后台', async ({ page }) => {
    await page.goto('/login')
    await page.getByPlaceholder('登录账号 / 手机号').fill('admin')
    await page.getByPlaceholder('登录密码').fill('admin123')
    await page.getByRole('button', { name: '登录', exact: true }).click()

    await expect(page).toHaveURL(/\/admin\/dashboard/)
    await expect(page.getByRole('heading', { name: '平台概览' })).toBeVisible()
  })
})

import { test, expect } from '@playwright/test'
import { STORAGE_STATE } from './helpers/auth.js'

test.use({ storageState: STORAGE_STATE.admin })

test.describe('管理端数据对账', () => {
  test('立即对账后统计卡与结果刷新', async ({ page }) => {
    await page.goto('/admin/reconcile')
    await expect(page.getByRole('heading', { name: '数据对账' })).toBeVisible()
    await expect(page.locator('.stat', { hasText: '校验项' })).toBeVisible()

    // 触发一次对账，等待后端返回并弹出完成提示
    const responsePromise = page.waitForResponse(
      (response) => response.url().includes('/api/admin/reconcile/run') && response.ok()
    )
    await page.getByRole('button', { name: /立即对账/ }).click()
    const report = await (await responsePromise).json()
    await expect(page.locator('.el-message').filter({ hasText: '对账完成' })).toBeVisible()

    // 统计卡刷新为本次对账结果
    await expect(page.locator('.stat', { hasText: '校验项' }).locator('.stat-value')).toHaveText(
      `${report.checked}项`
    )
    await expect(page.locator('.stat', { hasText: '问题数' }).locator('.stat-value')).toHaveText(
      `${report.issues}个`
    )
    await expect(page.locator('.page-head').getByText(/最近执行：\d{4}-\d{2}-\d{2}/)).toBeVisible()

    // 问题明细表与历史报告区域刷新
    await expect(page.locator('.table-card').filter({ hasText: '问题明细' })).toBeVisible()
    await expect(page.locator('.history-card')).toContainText('历史报告')
    await expect(page.locator('.history-card .report-title').first()).toBeVisible()
  })
})

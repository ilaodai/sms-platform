import { test, expect } from '@playwright/test'
import { STORAGE_STATE } from './helpers/auth.js'

test.use({ storageState: STORAGE_STATE.admin })

test.describe('管理端备份与恢复', () => {
  test('立即备份、校验、恢复演练与删除', async ({ page }) => {
    await page.goto('/admin/backups')
    await expect(page.getByRole('heading', { name: '备份与恢复' })).toBeVisible()
    await expect(page.getByText(/仅保留最近 14 个备份文件/)).toBeVisible()

    // 立即备份
    const runResponse = page.waitForResponse(
      (response) => response.url().includes('/api/admin/backups/run') && response.ok()
    )
    await page.getByRole('button', { name: /立即备份/ }).click()
    const created = await (await runResponse).json()
    await expect(page.locator('.el-message').filter({ hasText: '备份完成' })).toBeVisible()
    const row = page.locator('.el-table__row', { hasText: created.name })
    await expect(row).toBeVisible()

    // 校验
    const verifyResponse = page.waitForResponse(
      (response) =>
        response.url().includes(`/api/admin/backups/${created.name}/verify`) && response.ok()
    )
    await row.getByRole('button', { name: '校验' }).click()
    await verifyResponse
    await expect(page.locator('.el-message').filter({ hasText: '校验通过' })).toBeVisible()
    await expect(page.locator('.el-table__row', { hasText: created.name })).toContainText('已校验')

    // 恢复演练：弹窗展示临时库校验结果与耗时
    const drillResponse = page.waitForResponse(
      (response) =>
        response.url().includes(`/api/admin/backups/${created.name}/restore-drill`) &&
        response.ok()
    )
    await row.getByRole('button', { name: '恢复演练' }).click()
    await drillResponse
    const dialog = page.locator('.el-dialog', { hasText: '恢复演练结果' })
    await expect(dialog).toBeVisible()
    await expect(dialog).toContainText(created.name)
    await expect(dialog).toContainText('演练通过')
    await dialog.getByRole('button', { name: '关闭', exact: true }).click()
    await expect(dialog).toBeHidden()

    // 删除（二次确认）
    const deleteResponse = page.waitForResponse(
      (response) =>
        response.url().includes(`/api/admin/backups/${created.name}`) &&
        response.request().method() === 'DELETE' &&
        response.ok()
    )
    await row.getByRole('button', { name: '删除' }).click()
    const confirm = page.locator('.el-message-box')
    await expect(confirm).toContainText(created.name)
    await confirm.getByRole('button', { name: '确定' }).click()
    await deleteResponse
    await expect(page.locator('.el-message').filter({ hasText: '已删除' })).toBeVisible()
    await expect(page.locator('.el-table__row', { hasText: created.name })).toHaveCount(0)
  })
})

import { test, expect } from '@playwright/test'
import { STORAGE_STATE } from './helpers/auth.js'

test.use({ storageState: STORAGE_STATE.enterprise })

test.describe('数据报表', () => {
  test('切换维度与日期区间后图表与表格正常渲染', async ({ page }) => {
    await page.goto('/console/reports')
    await expect(page.getByRole('heading', { name: '数据报表' })).toBeVisible()

    // 1. 发送趋势图（ECharts）渲染出 canvas
    const trendCard = page.locator('.card').filter({ hasText: '发送趋势' }).first()
    await expect(trendCard.locator('canvas').first()).toBeVisible()

    // 2. 维度分析默认按模板聚合，表格应有数据行
    const dimensionCard = page.locator('.card').filter({ hasText: '维度分析' }).first()
    await expect(dimensionCard.locator('.el-table__row').first()).toBeVisible()
    await expect(dimensionCard.locator('.el-table__header')).toContainText('模板')

    // 3. 切换维度为「按签名」，列头与数据同步刷新
    await dimensionCard.locator('.el-tabs__item').filter({ hasText: '按签名' }).click()
    await expect(dimensionCard.locator('.el-table__header')).toContainText('签名')
    await expect(dimensionCard.locator('.el-table__row').first()).toBeVisible()

    // 4. 切换日期区间为近 7 天，等待接口以 days=7 重新拉取后图表与表格仍可用
    const reloaded = page.waitForResponse(
      (response) =>
        response.url().includes('/api/console/reports/overview') &&
        response.url().includes('days=7') &&
        response.ok()
    )
    await page.getByText('近 7 天', { exact: true }).click()
    await reloaded
    await expect(trendCard.locator('canvas').first()).toBeVisible()
    await expect(trendCard).toContainText('至')
    await expect(dimensionCard.locator('.el-table__row').first()).toBeVisible()

    // 5. 顶部统计卡展示发送总量等指标
    await expect(page.locator('.stat', { hasText: '发送总量' })).toBeVisible()
    await expect(page.locator('.stat', { hasText: '发送总量' }).locator('.stat-value')).not.toHaveText('0条')
  })
})

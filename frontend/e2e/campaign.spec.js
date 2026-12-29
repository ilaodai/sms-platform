import { test, expect } from '@playwright/test'
import { BASE_URL, STORAGE_STATE, randomPhone, randomSuffix } from './helpers/auth.js'
import { enterpriseApi, findMemberByPhone, purgeCampaign, purgeMember } from './helpers/api.js'

test.use({ storageState: STORAGE_STATE.enterprise })

test.describe('群发任务与审核', () => {
  test('创建群发任务 → 平台审核通过 → 企业端显示已通过/已排队', async ({ page, browser }) => {
    const suffix = randomSuffix()
    const title = `E2E群发任务${suffix}`
    const phone = randomPhone()
    const content = `E2E自动化测试短信 ${suffix}，请忽略。`
    const api = await enterpriseApi()
    let memberId = null
    let campaignId = null

    try {
      // 准备测试会员：用接口快速创建，作为本次任务的收件人
      const created = await api.post('/api/console/members', {
        data: { name: `E2E收件人${suffix}`, phone }
      })
      expect(created.ok()).toBeTruthy()
      memberId = (await findMemberByPhone(api, phone))?.id || (await created.json()).id

      // 1. 打开新建任务页，填写名称、签名（默认选中已审核签名）与内容
      await page.goto('/console/campaigns/create')
      await expect(page.getByRole('heading', { name: '新建群发任务' })).toBeVisible()
      await page.getByPlaceholder('如：双十一会员预热').fill(title)
      await expect(page.locator('.signature-card.active')).toBeVisible()
      await page.getByPlaceholder(/请输入短信内容/).fill(content)

      // 2. 手动输入收件人手机号，等待右侧「发送预估」识别到 1 个有效收件人
      await page.locator('.el-radio-button', { hasText: '手动输入' }).click()
      await page.getByPlaceholder(/每行一个手机号/).fill(phone)
      const receiverRow = page.locator('.summary .row-between').filter({ hasText: '有效收件人' })
      await expect(receiverRow.locator('b')).toHaveText('1 人')

      // 3. 审核开启时按钮为「提交审核」，确认后进入待审核状态
      await page.locator('.summary').getByRole('button', { name: '提交审核' }).click()
      const submitBox = page.locator('.el-message-box')
      await expect(submitBox).toBeVisible()
      await submitBox.getByRole('button', { name: '确定' }).click()

      await page.waitForURL(/\/console\/campaigns\/\d+/)
      campaignId = Number(page.url().match(/\/console\/campaigns\/(\d+)/)[1])
      await expect(page.getByRole('heading', { name: title })).toBeVisible()
      // 提交后应为待初审，而不是草稿
      await expect(page.locator('.page-head .el-tag').first()).toHaveText('待初审')

      // 4. 平台管理员（独立浏览器上下文 + admin storageState）在审核中心通过该任务
      const adminContext = await browser.newContext({
        baseURL: BASE_URL,
        storageState: STORAGE_STATE.admin
      })
      const adminPage = await adminContext.newPage()
      try {
        // 平台默认单级审核（audit_levels=1）：待初审列表中点「通过」即进入发送队列
        const row = adminPage.locator('.el-table__row').filter({ hasText: title }).first()
        const listLoaded = adminPage.waitForResponse(
          (response) => response.url().includes('/api/admin/audits/campaign') && response.ok()
        )
        await adminPage.goto('/admin/audits?type=campaign')
        await listLoaded
        await expect(row).toBeVisible()
        await row.getByRole('button', { name: '通过' }).click()
        const approveBox = adminPage.locator('.el-message-box')
        await expect(approveBox).toBeVisible()
        await approveBox.getByRole('button', { name: '确定' }).click()
        await expect(adminPage.locator('.el-message').filter({ hasText: '已通过' })).toBeVisible()
        // 审核通过后任务离开待审核列表
        await expect(row).toBeHidden()
      } finally {
        await adminContext.close()
      }

      // 5. 企业端任务详情：状态不再是草稿，审核记录中能看到「通过」
      await page.reload()
      await expect(page.locator('.page-head .el-tag').first()).toHaveText(
        /排队中|发送中|已完成/
      )
      await expect(page.getByText(/第 \d 级通过/).first()).toBeVisible()
    } finally {
      // 数据清理：取消/删除任务并彻底清除，同时删除临时收件人会员
      await purgeCampaign(api, campaignId)
      await purgeMember(api, memberId)
      await api.dispose()
    }
  })
})

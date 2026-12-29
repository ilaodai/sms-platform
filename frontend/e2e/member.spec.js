import { test, expect } from '@playwright/test'
import { STORAGE_STATE, randomPhone, randomSuffix } from './helpers/auth.js'
import { enterpriseApi, findMemberByPhone, purgeMember } from './helpers/api.js'

test.use({ storageState: STORAGE_STATE.enterprise })

test.describe('会员管理', () => {
  test('新增会员 → 搜索 → 删除到回收站 → 恢复', async ({ page }) => {
    const suffix = randomSuffix()
    const name = `E2E会员${suffix}`
    const phone = randomPhone()
    const api = await enterpriseApi()
    let memberId = null

    try {
      // 1. 新增会员（随机手机号与姓名，避免与演示数据冲突）
      await page.goto('/console/members')
      await page.getByRole('button', { name: '新增会员' }).click()

      const dialog = page.getByRole('dialog').filter({ hasText: '新增会员' })
      await dialog.getByPlaceholder('会员姓名').fill(name)
      await dialog.getByPlaceholder('11 位手机号').fill(phone)
      await dialog.getByRole('button', { name: '保存' }).click()

      await expect(page.locator('.el-message').filter({ hasText: '会员已添加' })).toBeVisible()

      // 记录会员 id，供 finally 中彻底清理
      memberId = (await findMemberByPhone(api, phone))?.id || null
      expect(memberId).toBeTruthy()

      // 2. 列表默认按 id 倒序，新建会员应出现在首行
      const createdRow = page.locator('.el-table__row').filter({ hasText: name }).first()
      await expect(createdRow).toBeVisible()

      // 3. 通过手机号搜索命中该会员
      const search = page.getByPlaceholder('搜索姓名 / 手机号')
      await search.fill(phone)
      await search.press('Enter')
      const searchedRow = page.locator('.el-table__row').filter({ hasText: name }).first()
      await expect(searchedRow).toBeVisible()
      await expect(page.locator('.el-table__row')).toHaveCount(1)

      // 4. 删除：移入回收站（软删除）
      await searchedRow.getByRole('button', { name: '删除' }).click()
      const confirmBox = page.locator('.el-message-box')
      await expect(confirmBox).toBeVisible()
      await confirmBox.getByRole('button', { name: '确定' }).click()
      await expect(page.locator('.el-message').filter({ hasText: '已删除' })).toBeVisible()
      await expect(page.locator('.el-table__row')).toHaveCount(0)

      // 5. 回收站「会员」标签页可见该记录，并恢复
      await page.goto('/console/recycle')
      await page.locator('.el-tabs__item').filter({ hasText: /^会员$/ }).click()
      const recycledRow = page.locator('.el-table__row').filter({ hasText: name }).first()
      await expect(recycledRow).toBeVisible()
      await recycledRow.getByRole('button', { name: '恢复' }).click()
      const restoreBox = page.locator('.el-message-box')
      await expect(restoreBox).toBeVisible()
      await restoreBox.getByRole('button', { name: '确定' }).click()
      await expect(page.locator('.el-message').filter({ hasText: '已恢复' })).toBeVisible()
      await expect(recycledRow).toBeHidden()

      // 6. 恢复后回到会员列表应能再次搜到
      await page.goto('/console/members')
      await page.getByPlaceholder('搜索姓名 / 手机号').fill(phone)
      await page.getByPlaceholder('搜索姓名 / 手机号').press('Enter')
      await expect(page.locator('.el-table__row').filter({ hasText: name }).first()).toBeVisible()
    } finally {
      // 数据清理：软删除进回收站，再从回收站彻底删除，避免污染演示数据
      await purgeMember(api, memberId)
      await api.dispose()
    }
  })
})

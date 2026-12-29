import { test, expect } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import { STORAGE_STATE } from './helpers/auth.js'

// 只有 serious / critical 视为失败；minor / moderate 打印出来供后续优化
const BLOCKING_IMPACTS = new Set(['serious', 'critical'])

// 企业端页面清单（亮色全量扫描）
const ENTERPRISE_PAGES = [
  ['发送明细', '/console/records'],
  ['群发任务', '/console/campaigns'],
  ['新建群发', '/console/campaigns/create'],
  ['短信模板', '/console/templates'],
  ['短信签名', '/console/signatures'],
  ['数据报表', '/console/reports'],
  ['账户充值', '/console/billing'],
  ['套餐管理', '/console/packages'],
  ['我的工单', '/console/tickets'],
  ['操作日志', '/console/logs'],
  ['消息中心', '/console/notifications'],
  ['下载中心', '/console/downloads'],
  ['定时任务', '/console/schedules'],
  ['短链管理', '/console/links'],
  ['上行会话', '/console/inbound'],
  ['发票管理', '/console/invoices'],
  ['报表订阅', '/console/subscriptions'],
  ['接口密钥', '/console/api-keys'],
  ['接口文档', '/console/api-docs'],
  ['团队成员', '/console/team'],
  ['企业设置', '/console/settings'],
  ['回收站', '/console/recycle'],
  ['标签规则', '/console/tag-rules'],
  ['黑名单', '/console/blacklist'],
  ['素材库', '/console/materials']
]

// 平台后台页面清单（亮色全量扫描）
const ADMIN_PAGES = [
  ['企业管理', '/admin/enterprises'],
  ['审核中心', '/admin/audits'],
  ['平台财务', '/admin/finance'],
  ['工单处理', '/admin/tickets'],
  ['操作审计', '/admin/logs'],
  ['平台设置', '/admin/settings'],
  ['告警中心', '/admin/alerts'],
  ['运营大屏', '/admin/screen', { shell: false }],
  ['通道管理', '/admin/channels'],
  ['敏感词', '/admin/words'],
  ['接口日志', '/admin/api-logs'],
  ['套餐配置', '/admin/packages'],
  ['支付记录', '/admin/payments'],
  ['发票审核', '/admin/invoices'],
  ['短信明细', '/admin/messages'],
  ['上行记录', '/admin/inbound'],
  ['对账中心', '/admin/reconcile'],
  ['通知模板', '/admin/notify-templates'],
  ['管理员', '/admin/admins']
]

// 暗色模式抽查（其余页面以亮色为主，避免用例数量与时长翻倍）
const DARK_PAGES = {
  enterprise: [
    ['发送明细', '/console/records'],
    ['新建群发', '/console/campaigns/create'],
    ['接口文档', '/console/api-docs']
  ],
  admin: [
    ['审核中心', '/admin/audits'],
    ['平台设置', '/admin/settings']
  ]
}

/**
 * 等待页面稳定：布局页以主内容容器 + 页面 h1 出现为准；
 * 全屏页与登录 / 注册页没有控制台布局，只等待 h1。
 * 再尽力等待网络空闲，避免图表 / 表格尚未渲染就扫描。
 */
async function waitReady(page, { shell = true } = {}) {
  if (shell) {
    await expect(page.locator('#main-content')).toBeVisible()
    await expect(page.locator('#main-content h1').first()).toBeVisible()
  } else {
    await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible()
  }
  await page.waitForLoadState('networkidle').catch(() => {})
}

/** 对单个页面运行 axe 扫描，断言无 serious / critical 违规 */
async function scanPage(page, name, path, { mode = 'light', shell = true } = {}) {
  // 主题在应用启动时读取 localStorage，必须在导航前写入
  await page.addInitScript((value) => localStorage.setItem('sms_theme', value), mode)
  await page.goto(path)
  await waitReady(page, { shell })

  const results = await new AxeBuilder({ page }).analyze()
  const blocking = results.violations.filter((v) => BLOCKING_IMPACTS.has(v.impact))
  const rest = results.violations.filter((v) => !BLOCKING_IMPACTS.has(v.impact))

  const describe = (v) => `  - [${v.impact}] ${v.id} × ${v.nodes.length}：${v.help}`
  console.log(`\n[axe] ${name}（${path} / ${mode}）blocking=${blocking.length} other=${rest.length}`)
  ;[...blocking, ...rest].forEach((v) => {
    console.log(describe(v))
    // 输出前几个违规节点，便于定位到具体元素
    v.nodes.slice(0, 4).forEach((n) => console.log(`      · ${n.target.join(' ')} ${n.failureSummary || ''}`.replace(/\n/g, ' ')))
  })

  expect(blocking.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length }))).toEqual([])
}

test.describe('无障碍扫描：登录页', () => {
  test.use({ storageState: { cookies: [], origins: [] } })

  test('/login 无 serious/critical 违规', async ({ page }) => {
    await scanPage(page, '登录页', '/login', { shell: false })
  })

  test('/register 无 serious/critical 违规', async ({ page }) => {
    await scanPage(page, '入驻申请', '/register', { shell: false })
  })
})

test.describe('无障碍扫描：企业控制台', () => {
  test.use({ storageState: STORAGE_STATE.enterprise })

  for (const [name, path] of ENTERPRISE_PAGES) {
    test(`${path} 无 serious/critical 违规`, async ({ page }) => {
      await scanPage(page, name, path)
    })
  }
})

test.describe('无障碍扫描：平台后台', () => {
  test.use({ storageState: STORAGE_STATE.admin })

  for (const [name, path, options] of ADMIN_PAGES) {
    test(`${path} 无 serious/critical 违规`, async ({ page }) => {
      await scanPage(page, name, path, options)
    })
  }

  test('企业详情无 serious/critical 违规', async ({ page }) => {
    // 详情页需要真实企业 id：借当前登录态调用接口取列表首条
    await page.goto('/admin/enterprises')
    const enterpriseId = await page.evaluate(async () => {
      const token = localStorage.getItem('sms_token')
      const response = await fetch('/api/admin/enterprises?page=1&size=1', {
        headers: { Authorization: `Bearer ${token}` }
      })
      const data = await response.json()
      return data?.items?.[0]?.id
    })
    expect(enterpriseId).toBeTruthy()
    await scanPage(page, '企业详情', `/admin/enterprises/${enterpriseId}`)
  })
})

test.describe('无障碍扫描：暗色模式抽查', () => {
  test.use({ storageState: STORAGE_STATE.enterprise })

  for (const [name, path] of DARK_PAGES.enterprise) {
    test(`${path} 暗色无 serious/critical 违规`, async ({ page }) => {
      await scanPage(page, name, path, { mode: 'dark' })
    })
  }
})

test.describe('无障碍扫描：暗色模式抽查（平台后台）', () => {
  test.use({ storageState: STORAGE_STATE.admin })

  for (const [name, path] of DARK_PAGES.admin) {
    test(`${path} 暗色无 serious/critical 违规`, async ({ page }) => {
      await scanPage(page, name, path, { mode: 'dark' })
    })
  }
})

test.describe('键盘可达与焦点管理', () => {
  test.use({ storageState: STORAGE_STATE.enterprise })

  test('首个 Tab 命中「跳到主要内容」并聚焦主内容区', async ({ page }) => {
    await page.goto('/console/members')
    await expect(page.locator('#main-content')).toBeVisible()

    // 页面刚打开时焦点在 body，第一次 Tab 应落到跳过导航链接
    await page.keyboard.press('Tab')
    const skipLink = page.locator('.skip-link')
    await expect(skipLink).toBeFocused()
    await expect(skipLink).toBeVisible()
    await expect(skipLink).toHaveText('跳到主要内容')

    // 回车后焦点移交主内容容器（tabindex="-1"）
    await page.keyboard.press('Enter')
    await expect(page.locator('#main-content')).toBeFocused()
  })

  test('顶栏主题按钮可用键盘切换', async ({ page }) => {
    await page.goto('/console/dashboard')
    const themeButton = page.getByRole('button', { name: '主题' })
    await expect(themeButton).toBeVisible()

    await themeButton.focus()
    await expect(themeButton).toBeFocused()

    const isDark = () => page.evaluate(() => document.documentElement.classList.contains('dark'))
    const before = await isDark()
    await page.keyboard.press('Enter')
    await expect.poll(isDark).toBe(!before)

    // 还原主题，避免影响其它用例
    await page.keyboard.press('Enter')
    await expect.poll(isDark).toBe(before)
  })

  test('弹窗打开后焦点在弹窗内，Esc 关闭后焦点回到触发按钮', async ({ page }) => {
    await page.goto('/console/members')

    const trigger = page.getByRole('button', { name: '新增会员' })
    await expect(trigger).toBeVisible()
    await trigger.focus()
    await page.keyboard.press('Enter')

    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    // Element Plus 默认把焦点交给弹窗容器，且焦点不会跑到弹窗之外
    await expect
      .poll(() => page.evaluate(() => Boolean(document.activeElement?.closest('.el-dialog'))))
      .toBe(true)

    await page.keyboard.press('Escape')
    await expect(dialog).toBeHidden()
    await expect(trigger).toBeFocused()
  })

  test('表格行内操作按钮保持键盘可达', async ({ page }) => {
    await page.goto('/console/members')
    const row = page.locator('.el-table__row').first()
    await expect(row).toBeVisible()

    // 行内操作使用原生 button（el-button link），可通过 Tab 顺序获得焦点并回车触发
    const editButton = row.getByRole('button', { name: '编辑' })
    await expect(editButton).toBeVisible()
    await editButton.focus()
    await expect(editButton).toBeFocused()
  })

  test('分页「每页条数」下拉具备可访问名称', async ({ page }) => {
    await page.goto('/console/records')
    const pagerSize = page.locator('.el-pagination__sizes')
    await expect(pagerSize).toBeVisible()
    // 全局补丁为 Element Plus 分页下拉补的 aria-label
    await expect(page.locator('.el-pagination__sizes .el-select__input')).toHaveAttribute('aria-label', '每页条数')
  })
})

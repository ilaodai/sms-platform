import { watch } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import { ElMessage } from 'element-plus'
import http from '../api'
import { adminPerms, applyImpersonation, auth, can, fetchMe, homePath, mustChangeRedirect } from '../stores/auth'
import i18n, { setDocumentTitle } from '../i18n'

const routes = [
  { path: '/', redirect: '/login' },
  { path: '/login', component: () => import('../views/Login.vue'), meta: { public: true } },
  { path: '/register', component: () => import('../views/Register.vue'), meta: { public: true } },
  {
    path: '/console',
    component: () => import('../layouts/ConsoleLayout.vue'),
    meta: { role: 'enterprise' },
    children: [
      { path: '', redirect: '/console/dashboard' },
      { path: 'dashboard', component: () => import('../views/console/Dashboard.vue'), meta: { title: '工作台' } },
      { path: 'notifications', component: () => import('../views/console/Notifications.vue'), meta: { title: '消息中心' } },
      { path: 'members', component: () => import('../views/console/Members.vue'), meta: { title: '会员管理', perm: 'member:read' } },
      { path: 'tag-rules', component: () => import('../views/console/TagRules.vue'), meta: { title: '标签规则', perm: 'member:read' } },
      { path: 'blacklist', component: () => import('../views/console/Blacklist.vue'), meta: { title: '黑名单管理', perm: 'blacklist:read' } },
      { path: 'campaigns', component: () => import('../views/console/Campaigns.vue'), meta: { title: '短信任务', perm: 'campaign:read' } },
      { path: 'campaigns/create', component: () => import('../views/console/CampaignCreate.vue'), meta: { title: '新建群发任务', perm: 'campaign:write' } },
      { path: 'campaigns/:id', component: () => import('../views/console/CampaignDetail.vue'), meta: { title: '任务详情', perm: 'campaign:read' } },
      { path: 'send', component: () => import('../views/console/SendWizard.vue'), meta: { title: '发送向导', perm: 'campaign:write' } },
      { path: 'records', component: () => import('../views/console/Records.vue'), meta: { title: '发送记录', perm: 'campaign:read' } },
      { path: 'schedules', component: () => import('../views/console/Schedules.vue'), meta: { title: '周期任务', perm: 'campaign:read' } },
      { path: 'links', component: () => import('../views/console/Links.vue'), meta: { title: '短链管理', perm: 'campaign:read' } },
      { path: 'inbound', component: () => import('../views/console/Inbound.vue'), meta: { title: '上行回复', perm: 'inbound:read' } },
      { path: 'templates', component: () => import('../views/console/Templates.vue'), meta: { title: '短信模板', perm: 'template:read' } },
      { path: 'materials', component: () => import('../views/console/Materials.vue'), meta: { title: '素材库', perm: 'template:read' } },
      { path: 'compliance', component: () => import('../views/console/Compliance.vue'), meta: { title: '内容合规', perm: 'template:read' } },
      { path: 'signatures', component: () => import('../views/console/Signatures.vue'), meta: { title: '短信签名', perm: 'signature:read' } },
      { path: 'billing', component: () => import('../views/console/Billing.vue'), meta: { title: '账户充值', perm: 'billing:read' } },
      { path: 'packages', component: () => import('../views/console/Packages.vue'), meta: { title: '套餐中心', perm: 'billing:read' } },
      { path: 'invoices', component: () => import('../views/console/Invoices.vue'), meta: { title: '发票管理', perm: 'invoice:read' } },
      { path: 'reports', component: () => import('../views/console/Reports.vue'), meta: { title: '数据报表', perm: 'report:read' } },
      { path: 'subscriptions', component: () => import('../views/console/Subscriptions.vue'), meta: { title: '报表订阅', perm: 'report:read' } },
      { path: 'downloads', component: () => import('../views/console/Downloads.vue'), meta: { title: '下载中心', perm: 'report:read' } },
      { path: 'api-keys', component: () => import('../views/console/ApiKeys.vue'), meta: { title: '开放接口', perm: 'apikey:read' } },
      { path: 'api-docs', component: () => import('../views/console/ApiDocs.vue'), meta: { title: '接口文档', perm: 'apikey:read' } },
      { path: 'channels', component: () => import('../views/console/Channels.vue'), meta: { title: '通道绑定', perm: 'billing:read' } },
      { path: 'team', component: () => import('../views/console/Team.vue'), meta: { title: '子账号管理', perm: 'team:read' } },
      { path: 'logs', component: () => import('../views/console/Logs.vue'), meta: { title: '操作日志', perm: 'log:read' } },
      { path: 'recycle', component: () => import('../views/console/Recycle.vue'), meta: { title: '回收站', perm: 'campaign:read' } },
      { path: 'tickets', component: () => import('../views/console/Tickets.vue'), meta: { title: '我的工单', perm: 'ticket:read' } },
      { path: 'settings', component: () => import('../views/console/Settings.vue'), meta: { title: '账号设置' } }
    ]
  },
  {
    path: '/admin',
    component: () => import('../layouts/AdminLayout.vue'),
    meta: { role: 'admin' },
    children: [
      { path: '', redirect: '/admin/dashboard' },
      { path: 'dashboard', component: () => import('../views/admin/Dashboard.vue'), meta: { title: '平台概览', adminModule: 'dashboard' } },
      { path: 'screen', component: () => import('../views/admin/Screen.vue'), meta: { title: '运营大屏', adminModule: 'dashboard', fullscreen: true } },
      { path: 'enterprises', component: () => import('../views/admin/Enterprises.vue'), meta: { title: '企业管理', adminModule: 'enterprise' } },
      { path: 'enterprises/:id', component: () => import('../views/admin/EnterpriseDetail.vue'), meta: { title: '企业详情', adminModule: 'enterprise' } },
      { path: 'audits', component: () => import('../views/admin/Audits.vue'), meta: { title: '审核中心', adminModule: 'audit' } },
      { path: 'channels', component: () => import('../views/admin/Channels.vue'), meta: { title: '短信通道', adminModule: 'channel' } },
      { path: 'words', component: () => import('../views/admin/Words.vue'), meta: { title: '敏感词库', adminModule: 'word' } },
      { path: 'api-logs', component: () => import('../views/admin/ApiLogs.vue'), meta: { title: '开放接口', adminModule: 'log' } },
      { path: 'finance', component: () => import('../views/admin/Finance.vue'), meta: { title: '财务流水', adminModule: 'finance' } },
      { path: 'packages', component: () => import('../views/admin/Packages.vue'), meta: { title: '套餐管理', adminModule: 'finance' } },
      { path: 'payments', component: () => import('../views/admin/Payments.vue'), meta: { title: '支付订单', adminModule: 'payment' } },
      { path: 'invoices', component: () => import('../views/admin/Invoices.vue'), meta: { title: '发票管理', adminModule: 'invoice' } },
      { path: 'messages', component: () => import('../views/admin/Messages.vue'), meta: { title: '短信记录', adminModule: 'message' } },
      { path: 'inbound', component: () => import('../views/admin/Inbound.vue'), meta: { title: '上行短信', adminModule: 'inbound' } },
      { path: 'logs', component: () => import('../views/admin/Logs.vue'), meta: { title: '操作日志', adminModule: 'log' } },
      { path: 'monitor', component: () => import('../views/admin/Monitor.vue'), meta: { title: '运维监控', adminModule: 'monitor' } },
      { path: 'health', component: () => import('../views/admin/Health.vue'), meta: { title: '企业健康度', adminModule: 'monitor' } },
      { path: 'reconcile', component: () => import('../views/admin/Reconcile.vue'), meta: { title: '数据对账', adminModule: 'monitor' } },
      { path: 'client-errors', component: () => import('../views/admin/ClientErrors.vue'), meta: { title: '前端错误', adminModule: 'monitor' } },
      { path: 'alerts', component: () => import('../views/admin/Alerts.vue'), meta: { title: '告警中心', adminModule: 'alert' } },
      { path: 'tickets', component: () => import('../views/admin/Tickets.vue'), meta: { title: '工单处理', adminModule: 'ticket' } },
      { path: 'settings', component: () => import('../views/admin/Settings.vue'), meta: { title: '系统设置', adminModule: 'setting' } },
      { path: 'backups', component: () => import('../views/admin/Backups.vue'), meta: { title: '备份与恢复', adminModule: 'setting' } },
      { path: 'notify-templates', component: () => import('../views/admin/NotifyTemplates.vue'), meta: { title: '通知模板', adminModule: 'setting' } },
      { path: 'admins', component: () => import('../views/admin/Admins.vue'), meta: { title: '管理员', adminModule: 'admin_account' } },
      // 平台管理员账号设置：改密（生产环境用默认口令登录会被强制跳到这里）
      { path: 'account', component: () => import('../views/admin/Account.vue'), meta: { title: '账号设置' } }
    ]
  },
  { path: '/:pathMatch(.*)*', redirect: '/login' }
]

const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior: () => ({ top: 0 })
})

router.beforeEach(async (to) => {
  // 代登录入口：URL 只带一次性票据，兑换成功后立即从地址栏移除并进入企业端
  if (to.query.imp_ticket) {
    try {
      const data = await http.post(
        '/auth/impersonate',
        { ticket: String(to.query.imp_ticket) },
        { silent: true }
      )
      applyImpersonation(data)
      const query = { ...to.query }
      delete query.imp_ticket
      return { path: '/console', query }
    } catch (error) {
      ElMessage.error(error.response?.data?.detail || i18n.global.t('console.impersonate.failed'))
      // imp_failed 让登录页在这种场景下不被「已登录自动跳转」逻辑带走
      return { path: '/login', query: { imp_failed: '1' } }
    }
  }
  if (to.meta.public) {
    if (auth.token && to.path === '/login' && !to.query.imp_failed) return homePath()
    return true
  }
  if (!auth.token) return `/login?redirect=${encodeURIComponent(to.fullPath)}`
  if (!auth.loaded) {
    try {
      await fetchMe()
    } catch {
      return '/login'
    }
  }
  // 强制改密：生产环境平台超管仍用内置默认口令时，改密完成前只能待在账号设置页
  const forcedPath = mustChangeRedirect(to.path)
  if (forcedPath) {
    ElMessage.warning(i18n.global.t('security.mustChangePassword'))
    return forcedPath
  }
  const role = to.matched.find((item) => item.meta.role)?.meta.role
  if (role && auth.user?.role !== role) return homePath()
  const perm = [...to.matched].reverse().find((item) => item.meta.perm)?.meta.perm
  if (perm && !can(perm) && to.path !== '/console/dashboard') return '/console/dashboard'
  const adminModule = [...to.matched].reverse().find((item) => item.meta.adminModule)?.meta.adminModule
  if (adminModule && !adminPerms(adminModule)) {
    if (to.path === '/admin/dashboard') return true
    ElMessage.warning('当前管理员角色无权访问该模块')
    return '/admin/dashboard'
  }
  return true
})

// 浏览器标题按当前路由与语言更新（未收录的页面回退 meta.title）
router.afterEach((to) => setDocumentTitle(to))
watch(i18n.global.locale, () => setDocumentTitle(router.currentRoute.value))

export default router

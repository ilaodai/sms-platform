import { createI18n } from 'vue-i18n'
import zhCN from './locales/zh-CN'
import enUS from './locales/en-US'

// 支持的语言列表：value 同时用于 localStorage 与 Element Plus 语言包
export const LOCALES = [
  { value: 'zh-CN', label: '中文', short: '中' },
  { value: 'en-US', label: 'English', short: 'EN' }
]

const STORAGE_KEY = 'sms_lang'
const DEFAULT_LOCALE = 'zh-CN'

/** 读取本地保存的语言，非法值或缺省时使用中文 */
function readLocale() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY)
    if (saved && LOCALES.some((item) => item.value === saved)) return saved
  } catch {
    /* 隐私模式等场景下忽略存储异常 */
  }
  return DEFAULT_LOCALE
}

export const i18n = createI18n({
  legacy: false,
  globalInjection: true,
  locale: readLocale(),
  // 英文缺失时自动回退中文，业务页面正文不受影响
  fallbackLocale: DEFAULT_LOCALE,
  messages: {
    'zh-CN': zhCN,
    'en-US': enUS
  }
})

/** 切换语言并持久化，页面无需刷新（文案为响应式） */
export function setLocale(value) {
  if (!LOCALES.some((item) => item.value === value)) return
  i18n.global.locale.value = value
  try {
    localStorage.setItem(STORAGE_KEY, value)
  } catch {
    /* 忽略存储异常 */
  }
}

export function currentLocale() {
  return i18n.global.locale.value
}

// 路由 path 与页面标题 key 的对应关系，用于 document.title
const TITLE_KEYS = {
  '/login': 'page.login',
  '/register': 'page.register',
  '/console/dashboard': 'menu.console.dashboard',
  '/console/notifications': 'menu.console.notifications',
  '/console/members': 'menu.console.members',
  '/console/tag-rules': 'menu.console.tagRules',
  '/console/blacklist': 'menu.console.blacklist',
  '/console/campaigns': 'menu.console.campaigns',
  '/console/campaigns/create': 'menu.console.campaignCreate',
  '/console/send': 'menu.console.sendWizard',
  '/console/records': 'menu.console.records',
  '/console/schedules': 'menu.console.schedules',
  '/console/links': 'menu.console.links',
  '/console/inbound': 'menu.console.inbound',
  '/console/templates': 'menu.console.templates',
  '/console/materials': 'menu.console.materials',
  '/console/compliance': 'menu.console.compliance',
  '/console/signatures': 'menu.console.signatures',
  '/console/billing': 'menu.console.billing',
  '/console/packages': 'menu.console.packages',
  '/console/invoices': 'menu.console.invoices',
  '/console/reports': 'menu.console.reports',
  '/console/subscriptions': 'menu.console.subscriptions',
  '/console/downloads': 'menu.console.downloads',
  '/console/api-keys': 'menu.console.apiKeys',
  '/console/api-docs': 'menu.console.apiDocs',
  '/console/channels': 'menu.console.channels',
  '/console/team': 'menu.console.team',
  '/console/logs': 'menu.console.logs',
  '/console/recycle': 'menu.console.recycle',
  '/console/tickets': 'menu.console.tickets',
  '/console/settings': 'menu.console.settings',
  '/admin/dashboard': 'menu.admin.dashboard',
  '/admin/screen': 'menu.admin.screen',
  '/admin/enterprises': 'menu.admin.enterprises',
  '/admin/audits': 'menu.admin.audits',
  '/admin/channels': 'menu.admin.channels',
  '/admin/words': 'menu.admin.words',
  '/admin/api-logs': 'menu.admin.apiLogs',
  '/admin/finance': 'menu.admin.finance',
  '/admin/packages': 'menu.admin.packages',
  '/admin/payments': 'menu.admin.payments',
  '/admin/invoices': 'menu.admin.invoices',
  '/admin/messages': 'menu.admin.messages',
  '/admin/inbound': 'menu.admin.inbound',
  '/admin/logs': 'menu.admin.logs',
  '/admin/monitor': 'menu.admin.monitor',
  '/admin/health': 'menu.admin.health',
  '/admin/reconcile': 'menu.admin.reconcile',
  '/admin/client-errors': 'menu.admin.clientErrors',
  '/admin/alerts': 'menu.admin.alerts',
  '/admin/tickets': 'menu.admin.tickets',
  '/admin/settings': 'menu.admin.settings',
  '/admin/backups': 'menu.admin.backups',
  '/admin/notify-templates': 'menu.admin.notifyTemplates',
  '/admin/admins': 'menu.admin.admins',
  '/admin/account': 'menu.admin.account'
}

// 带参数的路由无法直接查表，用正则匹配
const TITLE_PATTERNS = [
  [/^\/console\/campaigns\/\d+$/, 'menu.console.campaignDetail'],
  [/^\/admin\/enterprises\/\d+$/, 'menu.admin.enterpriseDetail']
]

/** 按路由 path 解析标题文案 key，未收录的页面返回空字符串 */
export function resolveRouteTitleKey(path) {
  if (TITLE_KEYS[path]) return TITLE_KEYS[path]
  const matched = TITLE_PATTERNS.find(([pattern]) => pattern.test(path || ''))
  return matched ? matched[1] : ''
}

/** 按当前语言与路由计算 document.title */
export function setDocumentTitle(route) {
  const { t } = i18n.global
  const key = resolveRouteTitleKey(route?.path)
  // 未收录的页面回退路由 meta.title（业务页面保持中文）
  const pageTitle = key ? t(key) : route?.meta?.title || ''
  const appName = t('app.name')
  document.title = pageTitle ? `${pageTitle} · ${appName}` : appName
}

export default i18n

import { reactive } from 'vue'
import http from '../api'
import {
  clearImpersonation,
  impToken,
  readImpJson,
  saveImpersonation
} from '../utils/impersonation'

function read(key, fallback = null) {
  try {
    const raw = localStorage.getItem(key)
    return raw ? JSON.parse(raw) : fallback
  } catch {
    return fallback
  }
}

// 代登录标签页：用户、权限、企业与发起管理员全部取自 sessionStorage 的 imp_* 键
const impersonating = Boolean(impToken())

// 强制改密标记：生产环境平台超管仍用内置默认口令时为 true，改完密码前不允许离开账号设置页
const MUST_CHANGE_KEY = 'sms_must_change'

function readMustChange() {
  try {
    return localStorage.getItem(MUST_CHANGE_KEY) === '1'
  } catch {
    return false
  }
}

export const auth = reactive({
  token: impersonating ? impToken() : localStorage.getItem('sms_token') || '',
  user: impersonating ? readImpJson('imp_user') : read('sms_user'),
  permissions: impersonating ? readImpJson('imp_permissions', []) : read('sms_permissions', []),
  enterprise: impersonating ? readImpJson('imp_enterprise') : read('sms_enterprise'),
  // 代登录信息：{admin_id, admin_username, expires_at}，普通登录时为 null
  impersonation: impersonating ? readImpJson('imp_admin') : null,
  mustChangePassword: readMustChange(),
  settings: {},
  loaded: false
})

/** 更新「强制改密」标记（登录响应 / 账号设置改密成功后调用） */
export function setMustChangePassword(flag) {
  auth.mustChangePassword = Boolean(flag)
  try {
    if (auth.mustChangePassword) localStorage.setItem(MUST_CHANGE_KEY, '1')
    else localStorage.removeItem(MUST_CHANGE_KEY)
  } catch {
    /* 隐私模式下忽略存储异常 */
  }
}

/** 强制改密页（平台超管与企业账号各自的账号设置页） */
export function mustChangePath() {
  return auth.user?.role === 'admin' ? '/admin/account' : '/console/settings'
}

/**
 * 强制改密守卫：返回空串表示放行，否则返回应当跳转的账号设置页路径。
 * 路由守卫与登录页跳转都走这里，保证「改密完成前不允许访问其他页面」只有一处判断。
 */
export function mustChangeRedirect(path) {
  if (!auth.mustChangePassword) return ''
  const target = mustChangePath()
  return path === target ? '' : target
}

/** 当前标签页是否处于代登录态（以 sessionStorage 里是否存在 imp_token 为准） */
export function isImpersonating() {
  return Boolean(impToken())
}

export function can(perm) {
  if (!perm) return true
  return auth.permissions.includes('*') || auth.permissions.includes(perm)
}

// 平台管理员模块权限：owner（permissions 为 *）视为拥有全部模块
export function adminPerms(module) {
  if (!module) return true
  if (auth.permissions.includes('*')) return true
  return auth.permissions.includes(module)
}

// labelKey 供管理员账号页按当前语言渲染角色文案，label 保留中文兜底
export const ADMIN_ROLES = [
  { value: 'owner', label: '超级管理员', labelKey: 'status.adminRole.owner' },
  { value: 'ops', label: '运营', labelKey: 'status.adminRole.ops' },
  { value: 'support', label: '客服', labelKey: 'status.adminRole.support' },
  { value: 'finance', label: '财务', labelKey: 'status.adminRole.finance' }
]

function persist(data) {
  auth.token = data.token || auth.token
  auth.user = data.user
  auth.permissions = data.permissions || []
  auth.enterprise = data.enterprise || null
  if (auth.token) localStorage.setItem('sms_token', auth.token)
  if (auth.user) localStorage.setItem('sms_user', JSON.stringify(auth.user))
  localStorage.setItem('sms_permissions', JSON.stringify(auth.permissions))
  if (auth.enterprise) localStorage.setItem('sms_enterprise', JSON.stringify(auth.enterprise))
  else localStorage.removeItem('sms_enterprise')
}

/** 当前标签页会话落库：代登录写 sessionStorage 的 imp_*，普通登录写 localStorage */
function persistCurrent() {
  if (!isImpersonating()) {
    if (auth.user) localStorage.setItem('sms_user', JSON.stringify(auth.user))
    localStorage.setItem('sms_permissions', JSON.stringify(auth.permissions))
    if (auth.enterprise) localStorage.setItem('sms_enterprise', JSON.stringify(auth.enterprise))
    else localStorage.removeItem('sms_enterprise')
    return
  }
  saveImpersonation({
    token: auth.token,
    user: auth.user,
    permissions: auth.permissions,
    enterprise: auth.enterprise,
    impersonation: auth.impersonation
  })
}

/** 代登录兑换成功后调用：写入 sessionStorage 并同步内存状态 */
export function applyImpersonation(data) {
  saveImpersonation(data)
  auth.token = data.token || ''
  auth.user = data.user || null
  auth.permissions = data.permissions || []
  auth.enterprise = data.enterprise || null
  auth.impersonation = data.impersonation || null
  auth.loaded = true
  return data
}

// 登录成功的统一收尾：账号密码直登与 TOTP 第二步共用
function completeLogin(data) {
  // 已开启二次验证时第一步只返回票据，此时不落库，等动态码校验通过再统一处理
  if (data?.totp_required) return data
  // 生产环境平台超管仍用内置默认口令：后端带回该字段，锁定到账号设置页直到改密完成
  setMustChangePassword(Boolean(data?.must_change_password))
  persist(data)
  auth.loaded = true
  return data
}

export async function login(username, password, captchaId = '', captcha = '') {
  const data = await http.post('/auth/login', {
    username,
    password,
    captcha_id: captchaId,
    captcha
  })
  return completeLogin(data)
}

/** 二次验证第二步：票据 + 6 位动态码，成功后的处理与账号密码登录完全一致 */
export async function loginTotp(ticket, code) {
  const data = await http.post('/auth/login/totp', { ticket, code })
  return completeLogin(data)
}

export async function fetchMe() {
  const data = await http.get('/auth/me')
  auth.user = data.user
  auth.permissions = data.permissions || []
  auth.enterprise = data.enterprise || null
  auth.settings = data.settings || {}
  // 刷新页面后与服务端状态对齐：改密完成后后端不再返回该字段，标记同步清除
  setMustChangePassword(Boolean(data.must_change_password))
  auth.loaded = true
  persistCurrent()
  return data
}

export function refreshEnterprise(enterprise) {
  auth.enterprise = enterprise
  if (isImpersonating()) {
    saveImpersonation({
      token: auth.token,
      user: auth.user,
      permissions: auth.permissions,
      enterprise: auth.enterprise,
      impersonation: auth.impersonation
    })
  } else {
    localStorage.setItem('sms_enterprise', JSON.stringify(enterprise))
  }
}

/** 退出代登录：只清空本标签页的 imp_*，管理员平台登录态保持不动 */
export function logoutImpersonation() {
  clearImpersonation()
  auth.token = ''
  auth.user = null
  auth.permissions = []
  auth.enterprise = null
  auth.impersonation = null
  auth.loaded = false
  setMustChangePassword(false)
}

export function logout() {
  if (isImpersonating()) {
    logoutImpersonation()
    return
  }
  localStorage.removeItem('sms_token')
  localStorage.removeItem('sms_user')
  localStorage.removeItem('sms_permissions')
  localStorage.removeItem('sms_enterprise')
  auth.token = ''
  auth.user = null
  auth.permissions = []
  auth.enterprise = null
  auth.impersonation = null
  auth.loaded = false
  setMustChangePassword(false)
}

export function homePath() {
  return auth.user?.role === 'admin' ? '/admin/dashboard' : '/console/dashboard'
}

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

export const auth = reactive({
  token: impersonating ? impToken() : localStorage.getItem('sms_token') || '',
  user: impersonating ? readImpJson('imp_user') : read('sms_user'),
  permissions: impersonating ? readImpJson('imp_permissions', []) : read('sms_permissions', []),
  enterprise: impersonating ? readImpJson('imp_enterprise') : read('sms_enterprise'),
  // 代登录信息：{admin_id, admin_username, expires_at}，普通登录时为 null
  impersonation: impersonating ? readImpJson('imp_admin') : null,
  settings: {},
  loaded: false
})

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
}

export function homePath() {
  return auth.user?.role === 'admin' ? '/admin/dashboard' : '/console/dashboard'
}

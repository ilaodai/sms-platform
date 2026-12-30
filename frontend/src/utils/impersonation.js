/**
 * 代登录（客服代登录）会话存储。
 *
 * 只使用 sessionStorage：不同浏览器标签页各自独立，新标签页里的代登录态
 * 不会覆盖也不依赖管理员在 localStorage 里的登录信息；关闭标签页即失效。
 */
export const IMP_KEYS = ['imp_token', 'imp_user', 'imp_permissions', 'imp_enterprise', 'imp_admin']

function readRaw(key) {
  try {
    return sessionStorage.getItem(key)
  } catch {
    return null
  }
}

function writeRaw(key, value) {
  try {
    sessionStorage.setItem(key, value)
  } catch {
    /* 隐私模式等场景下忽略存储异常 */
  }
}

function removeRaw(key) {
  try {
    sessionStorage.removeItem(key)
  } catch {
    /* 忽略存储异常 */
  }
}

export function readImpJson(key, fallback = null) {
  const raw = readRaw(key)
  if (!raw) return fallback
  try {
    return JSON.parse(raw)
  } catch {
    return fallback
  }
}

/** 当前标签页是否处于代登录态 */
export function impToken() {
  return readRaw('imp_token') || ''
}

/** 写入代登录会话：token / 用户 / 权限 / 企业 / 发起管理员 */
export function saveImpersonation(data) {
  writeRaw('imp_token', data.token || '')
  writeRaw('imp_user', JSON.stringify(data.user || null))
  writeRaw('imp_permissions', JSON.stringify(data.permissions || []))
  writeRaw('imp_enterprise', JSON.stringify(data.enterprise || null))
  writeRaw('imp_admin', JSON.stringify(data.impersonation || null))
}

/** 清空全部代登录键（退出代登录 / 代登录失效时调用） */
export function clearImpersonation() {
  IMP_KEYS.forEach(removeRaw)
}

/** 把后端返回的本地时间（YYYY-MM-DD HH:mm:ss）解析成 Date */
export function parseLocalTime(text) {
  if (!text) return null
  const date = new Date(String(text).replace(' ', 'T'))
  return Number.isNaN(date.getTime()) ? null : date
}

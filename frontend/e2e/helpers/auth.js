import fs from 'node:fs'
import path from 'node:path'

// 演示账号（由 backend/app/seed.py 在空库启动时创建）
export const ENTERPRISE_ACCOUNT = { username: 'demo', password: 'demo123' }
export const ADMIN_ACCOUNT = { username: 'admin', password: 'admin123' }

// 与 playwright.config.js 中的 baseURL 保持一致，CI 用 E2E_BASE_URL 指向临时后端
export const BASE_URL = (process.env.E2E_BASE_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')

// 接口登录后写出的浏览器登录态（仅需 sms_token，路由守卫会用 /api/auth/me 补全用户信息）
export const STORAGE_STATE = {
  enterprise: path.join('e2e', '.auth', 'enterprise.json'),
  admin: path.join('e2e', '.auth', 'admin.json')
}

/**
 * 构造 Playwright storageState：把 token 直接写进 localStorage。
 * 相比 UI 登录更快也更稳定，避免验证码 / 登录限流影响用例。
 */
export function storageStateOf(token) {
  return {
    cookies: [],
    origins: [
      {
        origin: BASE_URL,
        localStorage: [{ name: 'sms_token', value: token }]
      }
    ]
  }
}

/** 把登录态落盘，返回文件路径 */
export function writeStorageState(file, token) {
  fs.mkdirSync(path.dirname(file), { recursive: true })
  fs.writeFileSync(file, JSON.stringify(storageStateOf(token), null, 2), 'utf8')
  return file
}

/** 随机 11 位手机号（199 号段，符合后端 ^1[3-9]\d{9}$ 校验且不易与种子数据冲突） */
export function randomPhone() {
  const tail = String(Math.floor(Math.random() * 100_000_000)).padStart(8, '0')
  return `199${tail}`
}

/** 随机名称后缀，用于会员姓名 / 任务标题，避免多次执行互相干扰 */
export function randomSuffix() {
  return `${Date.now().toString(36)}${Math.floor(Math.random() * 1000)}`
}

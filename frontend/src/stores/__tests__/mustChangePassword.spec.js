import { beforeEach, describe, expect, it } from 'vitest'
import {
  auth,
  mustChangePath,
  mustChangeRedirect,
  setMustChangePassword
} from '../auth'

// 「强制改密」流程：后端在登录响应 / /auth/me 里带 must_change_password 时，
// 前端把标记落到本地存储，路由守卫据此把所有页面重定向到账号设置页，改密完成前无法离开。
function loginAs(role) {
  auth.token = 'qa-token'
  auth.user = { id: 1, username: role === 'admin' ? 'admin' : 'demo', role }
  auth.permissions = role === 'admin' ? ['*'] : ['*']
  auth.loaded = true
}

describe('强制改密标记', () => {
  beforeEach(() => {
    localStorage.clear()
    setMustChangePassword(false)
  })

  it('开启后写入本地存储，清除后同步移除', () => {
    setMustChangePassword(true)
    expect(auth.mustChangePassword).toBe(true)
    expect(localStorage.getItem('sms_must_change')).toBe('1')

    setMustChangePassword(false)
    expect(auth.mustChangePassword).toBe(false)
    expect(localStorage.getItem('sms_must_change')).toBe(null)
  })

  it('平台超管跳 /admin/account，企业账号跳 /console/settings', () => {
    loginAs('admin')
    expect(mustChangePath()).toBe('/admin/account')
    loginAs('enterprise')
    expect(mustChangePath()).toBe('/console/settings')
  })
})

describe('强制改密路由守卫', () => {
  beforeEach(() => {
    localStorage.clear()
    setMustChangePassword(false)
    loginAs('admin')
  })

  it('标记为 true 时，访问其他页面一律被重定向到账号设置', () => {
    setMustChangePassword(true)
    expect(mustChangeRedirect('/admin/dashboard')).toBe('/admin/account')
    expect(mustChangeRedirect('/admin/enterprises')).toBe('/admin/account')
    expect(mustChangeRedirect('/admin/settings')).toBe('/admin/account')
  })

  it('账号设置页本身放行，避免死循环重定向', () => {
    setMustChangePassword(true)
    expect(mustChangeRedirect('/admin/account')).toBe('')
  })

  it('改密成功后标记清除，其他页面恢复可访问', () => {
    setMustChangePassword(true)
    expect(mustChangeRedirect('/admin/dashboard')).toBe('/admin/account')

    setMustChangePassword(false)
    expect(mustChangeRedirect('/admin/dashboard')).toBe('')
    expect(mustChangeRedirect('/admin/account')).toBe('')
  })
})

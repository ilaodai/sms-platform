import { beforeEach, describe, expect, it } from 'vitest'
import { adminPerms, auth, can } from '../auth'

// 仅调整内存中的权限集合，不发任何网络请求
function setPerms(perms) {
  auth.permissions = perms
}

describe('adminPerms 平台管理员模块权限', () => {
  beforeEach(() => {
    setPerms([])
  })

  it('未指定模块时视为放行', () => {
    expect(adminPerms()).toBe(true)
    expect(adminPerms('')).toBe(true)
  })

  it('通配符 * 视为拥有全部模块权限', () => {
    setPerms(['*'])
    expect(adminPerms('dashboard')).toBe(true)
    expect(adminPerms('finance')).toBe(true)
    expect(adminPerms('any_module')).toBe(true)
  })

  it('按模块列表精确判断', () => {
    setPerms(['dashboard', 'ticket'])
    expect(adminPerms('dashboard')).toBe(true)
    expect(adminPerms('ticket')).toBe(true)
    expect(adminPerms('finance')).toBe(false)
    expect(adminPerms('dashboard ')).toBe(false)
  })

  it('空权限列表不包含任何模块', () => {
    expect(adminPerms('dashboard')).toBe(false)
  })
})

describe('can 企业端权限点判断', () => {
  beforeEach(() => {
    setPerms([])
  })

  it('未指定权限点时放行，* 表示全量权限', () => {
    expect(can()).toBe(true)
    setPerms(['*'])
    expect(can('campaign:read')).toBe(true)
  })

  it('按权限点精确匹配', () => {
    setPerms(['campaign:read', 'report:read'])
    expect(can('campaign:read')).toBe(true)
    expect(can('campaign:write')).toBe(false)
  })
})

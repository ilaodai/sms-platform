import { request } from '@playwright/test'
import { BASE_URL, ENTERPRISE_ACCOUNT } from './auth.js'

/** 用演示账号创建一个带 token 的接口上下文，供数据准备与清理使用 */
export async function enterpriseApi() {
  const anonymous = await request.newContext({ baseURL: BASE_URL })
  const login = await anonymous.post('/api/auth/login', { data: ENTERPRISE_ACCOUNT })
  const { token } = await login.json()
  await anonymous.dispose()
  return request.newContext({
    baseURL: BASE_URL,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` }
  })
}

/** 按手机号查询会员，返回匹配的第一条（用于拿到新建会员的 id） */
export async function findMemberByPhone(api, phone) {
  const response = await api.get('/api/console/members', { params: { keyword: phone, size: 20 } })
  if (!response.ok()) return null
  const { items } = await response.json()
  return (items || []).find((item) => item.phone === phone) || null
}

/**
 * 彻底清理会员：先软删除进回收站，再从回收站物理删除。
 * 记录不存在（404）或已在回收站（400）都视为已清理，保证清理动作幂等。
 */
export async function purgeMember(api, memberId) {
  if (!memberId) return
  await api.delete(`/api/console/members/${memberId}`)
  await api.delete(`/api/console/recycle/member/${memberId}`)
}

/**
 * 彻底清理群发任务：先取消（排队/发送中状态不能直接删除），再软删除并物理清除。
 * 任务同时会被后端清理发送明细，避免污染演示报表。
 */
export async function purgeCampaign(api, campaignId) {
  if (!campaignId) return
  await api.post(`/api/console/campaigns/${campaignId}/cancel`)
  await api.delete(`/api/console/campaigns/${campaignId}`)
  await api.delete(`/api/console/recycle/campaign/${campaignId}`)
}

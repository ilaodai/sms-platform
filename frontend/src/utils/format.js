export const campaignStatus = {
  draft: { text: '草稿', type: 'info' },
  pending_review: { text: '待初审', type: 'warning' },
  pending_final: { text: '待终审', type: 'warning' },
  rejected: { text: '审核驳回', type: 'danger' },
  queued: { text: '排队中', type: 'primary' },
  sending: { text: '发送中', type: 'primary' },
  paused: { text: '已暂停', type: 'warning' },
  finished: { text: '已完成', type: 'success' },
  canceled: { text: '已取消', type: 'info' }
}

export const messageStatus = {
  pending: { text: '待发送', type: 'info' },
  sending: { text: '发送中', type: 'primary' },
  success: { text: '发送成功', type: 'primary' },
  delivered: { text: '已送达', type: 'success' },
  failed: { text: '发送失败', type: 'danger' }
}

export const enterpriseStatus = {
  pending: { text: '待审核', type: 'warning' },
  active: { text: '正常合作', type: 'success' },
  disabled: { text: '已停用', type: 'danger' },
  rejected: { text: '已驳回', type: 'info' }
}

export const auditStatus = {
  pending: { text: '待审核', type: 'warning' },
  approved: { text: '已通过', type: 'success' },
  rejected: { text: '已驳回', type: 'danger' },
  draft: { text: '草稿', type: 'info' }
}

export const recordStatus = {
  pending: { text: '待处理', type: 'warning' },
  approved: { text: '已通过', type: 'success' },
  rejected: { text: '已驳回', type: 'danger' }
}

export const txType = {
  recharge: { text: '充值', type: 'success' },
  consume: { text: '消费', type: 'primary' },
  adjust: { text: '调账', type: 'warning' },
  refund: { text: '退款', type: 'info' }
}

export const paymentStatus = {
  pending: { text: '待支付', type: 'warning' },
  paid: { text: '已支付', type: 'success' },
  canceled: { text: '已取消', type: 'info' }
}

export const invoiceStatus = {
  pending: { text: '待开票', type: 'warning' },
  approved: { text: '已开票', type: 'success' },
  rejected: { text: '已驳回', type: 'danger' },
  canceled: { text: '已取消', type: 'info' }
}

export const ticketStatus = {
  open: { text: '待处理', type: 'warning' },
  processing: { text: '处理中', type: 'primary' },
  resolved: { text: '已解决', type: 'success' },
  closed: { text: '已关闭', type: 'info' }
}

export const ticketPriority = {
  low: { text: '低', type: 'info' },
  normal: { text: '普通', type: 'primary' },
  high: { text: '紧急', type: 'danger' }
}

export const ticketCategory = {
  send: '发送问题',
  billing: '计费充值',
  technical: '接口技术',
  other: '其他'
}

// 工单 SLA 状态：正常 / 即将超时 / 已超时
export const ticketSla = {
  ok: { text: '正常', type: 'success' },
  warning: { text: '即将超时', type: 'warning' },
  overdue: { text: '已超时', type: 'danger' }
}

// 状态文案的 i18n key：与上面的状态映射一一对应，页面传入 t 时改用多语言文案
export const campaignStatusKeys = {
  draft: 'status.campaign.draft',
  pending_review: 'status.campaign.pendingReview',
  pending_final: 'status.campaign.pendingFinal',
  rejected: 'status.campaign.rejected',
  queued: 'status.campaign.queued',
  sending: 'status.campaign.sending',
  paused: 'status.campaign.paused',
  finished: 'status.campaign.finished',
  canceled: 'status.campaign.canceled'
}

export const messageStatusKeys = {
  pending: 'status.message.pending',
  sending: 'status.message.sending',
  success: 'status.message.success',
  delivered: 'status.message.delivered',
  failed: 'status.message.failed'
}

export const enterpriseStatusKeys = {
  pending: 'status.enterprise.pending',
  active: 'status.enterprise.active',
  disabled: 'status.enterprise.disabled',
  rejected: 'status.enterprise.rejected'
}

export const auditStatusKeys = {
  pending: 'status.audit.pending',
  approved: 'status.audit.approved',
  rejected: 'status.audit.rejected',
  draft: 'status.audit.draft'
}

export const recordStatusKeys = {
  pending: 'status.record.pending',
  approved: 'status.record.approved',
  rejected: 'status.record.rejected'
}

export const txTypeKeys = {
  recharge: 'status.tx.recharge',
  consume: 'status.tx.consume',
  adjust: 'status.tx.adjust',
  refund: 'status.tx.refund'
}

export const paymentStatusKeys = {
  pending: 'status.payment.pending',
  paid: 'status.payment.paid',
  canceled: 'status.payment.canceled'
}

export const invoiceStatusKeys = {
  pending: 'status.invoice.pending',
  approved: 'status.invoice.approved',
  rejected: 'status.invoice.rejected',
  canceled: 'status.invoice.canceled'
}

export const ticketStatusKeys = {
  open: 'status.ticket.open',
  processing: 'status.ticket.processing',
  resolved: 'status.ticket.resolved',
  closed: 'status.ticket.closed'
}

export const ticketPriorityKeys = {
  low: 'status.ticketPriority.low',
  normal: 'status.ticketPriority.normal',
  high: 'status.ticketPriority.high'
}

export const ticketCategoryKeys = {
  send: 'status.ticketCategory.send',
  billing: 'status.ticketCategory.billing',
  technical: 'status.ticketCategory.technical',
  other: 'status.ticketCategory.other'
}

export const ticketSlaKeys = {
  ok: 'status.ticketSla.ok',
  warning: 'status.ticketSla.warning',
  overdue: 'status.ticketSla.overdue'
}

export function money(value) {
  return Number(value || 0).toFixed(2)
}

export function percent(part, total) {
  if (!total) return '0%'
  return `${((part / total) * 100).toFixed(1)}%`
}

export function shortDate(value) {
  return value ? String(value).slice(5, 16) : '-'
}

/**
 * 取状态标签配置：传入 keys（如 campaignStatusKeys）与 t 时文案走 i18n，
 * 不传时沿用映射内的中文原文，保证既有调用与单测输出不变。
 */
export function statusOf(map, key, keys, t) {
  const item = map[key]
  if (!item) return { text: key || '-', type: 'info' }
  const i18nKey = keys ? keys[key] : ''
  return { text: i18nKey && t ? t(i18nKey) : item.text, type: item.type }
}

/** 纯文本映射（如工单分类）的 i18n 版本，缺省回退中文映射或原值 */
export function labelOf(map, keys, key, t) {
  const i18nKey = keys ? keys[key] : ''
  if (i18nKey && t) return t(i18nKey)
  return map[key] || key || '-'
}

export function brace(name) {
  return `{${name}}`
}

import { describe, expect, it } from 'vitest'
import {
  brace,
  money,
  percent,
  shortDate,
  statusOf,
  ticketPriority,
  ticketStatus
} from '../format'

describe('format 状态映射', () => {
  it('ticketStatus 各分支文案与类型', () => {
    expect(ticketStatus.open).toEqual({ text: '待处理', type: 'warning' })
    expect(ticketStatus.processing).toEqual({ text: '处理中', type: 'primary' })
    expect(ticketStatus.resolved).toEqual({ text: '已解决', type: 'success' })
    expect(ticketStatus.closed).toEqual({ text: '已关闭', type: 'info' })
  })

  it('ticketPriority 各分支文案与类型', () => {
    expect(ticketPriority.low).toEqual({ text: '低', type: 'info' })
    expect(ticketPriority.normal).toEqual({ text: '普通', type: 'primary' })
    expect(ticketPriority.high).toEqual({ text: '紧急', type: 'danger' })
  })

  it('statusOf 命中映射时返回配置项', () => {
    expect(statusOf(ticketStatus, 'resolved')).toEqual({ text: '已解决', type: 'success' })
    expect(statusOf(ticketPriority, 'high')).toEqual({ text: '紧急', type: 'danger' })
  })

  it('statusOf 未命中时回退原值且类型为 info', () => {
    expect(statusOf(ticketStatus, 'unknown_key')).toEqual({ text: 'unknown_key', type: 'info' })
    expect(statusOf(ticketStatus, '')).toEqual({ text: '-', type: 'info' })
  })
})

describe('format 数值与文本工具', () => {
  it('money 保留两位小数并兼容空值', () => {
    expect(money(12.345)).toBe('12.35')
    expect(money(0)).toBe('0.00')
    expect(money(null)).toBe('0.00')
    expect(money(undefined)).toBe('0.00')
  })

  it('percent 计算百分比并处理零分母', () => {
    expect(percent(1, 4)).toBe('25.0%')
    expect(percent(1, 3)).toBe('33.3%')
    expect(percent(1, 0)).toBe('0%')
  })

  it('shortDate 截取日期片段并处理空值', () => {
    expect(shortDate('2025-01-02 03:04:05')).toBe('01-02 03:04')
    expect(shortDate('')).toBe('-')
    expect(shortDate(null)).toBe('-')
  })

  it('brace 拼接占位符', () => {
    expect(brace('code')).toBe('{code}')
  })
})

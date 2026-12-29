import { describe, expect, it } from 'vitest'
import { maskPhone } from '../mask'

describe('maskPhone 手机号脱敏', () => {
  it('常规 11 位手机号中间四位脱敏', () => {
    expect(maskPhone('13812341234')).toBe('138****1234')
    expect(maskPhone('13800138000')).toBe('138****8000')
  })

  it('首尾空格会先被裁剪后再脱敏', () => {
    expect(maskPhone('  13812341234  ')).toBe('138****1234')
  })

  it('边界：恰好 11 位与不足 11 位', () => {
    expect(maskPhone('13812341234')).toBe('138****1234')
    expect(maskPhone('1381234123')).toBe('1381234123')
    expect(maskPhone('1')).toBe('1')
    expect(maskPhone('')).toBe('')
  })

  it('超过 11 位时按 3 + 固定位置截取', () => {
    expect(maskPhone('138123412345')).toBe('138****12345')
  })

  it('空值返回空字符串', () => {
    expect(maskPhone(null)).toBe('')
    expect(maskPhone(undefined)).toBe('')
  })

  it('数字类型与含非数字字符的值按字符串处理', () => {
    expect(maskPhone(13812341234)).toBe('138****1234')
    expect(maskPhone('abcdefghijkl')).toBe('abc****hijkl')
  })
})

// 展示层脱敏工具：仅影响前端渲染，不改变接口返回的数据

// 手机号脱敏：138****1234；长度不足 11 位时原样返回
export function maskPhone(value) {
  if (value === null || value === undefined) return ''
  const text = String(value).trim()
  if (text.length < 11) return text
  return `${text.slice(0, 3)}****${text.slice(7)}`
}

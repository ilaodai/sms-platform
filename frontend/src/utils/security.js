import { ElMessageBox } from 'element-plus'

// 密码强度：至少 8 位且同时包含字母与数字
export function passwordError(password) {
  if (!password || password.length < 8) return '密码至少 8 位'
  if (!/[a-zA-Z]/.test(password) || !/\d/.test(password)) return '密码需同时包含字母和数字'
  return ''
}

// 敏感操作二次确认：需手动输入确认词，避免误触
export function confirmDanger(message, keyword = '确认', title = '敏感操作确认') {
  return ElMessageBox.prompt(message, title, {
    confirmButtonText: '确定执行',
    cancelButtonText: '取消',
    type: 'warning',
    inputPlaceholder: `请输入「${keyword}」以继续`,
    inputValidator: (value) => (value || '').trim() === keyword || `请输入「${keyword}」以继续`
  }).then(() => true)
}

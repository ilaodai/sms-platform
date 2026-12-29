import axios from 'axios'
import { ElMessage } from 'element-plus'

const http = axios.create({ baseURL: '/api', timeout: 40000 })

http.interceptors.request.use((config) => {
  const token = localStorage.getItem('sms_token')
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

let redirecting = false

http.interceptors.response.use(
  (response) => response.data,
  (error) => {
    const status = error.response?.status
    const detail = error.response?.data?.detail
    const message = typeof detail === 'string' ? detail : detail?.[0]?.msg || error.message
    if (status === 401) {
      localStorage.removeItem('sms_token')
      localStorage.removeItem('sms_user')
      localStorage.removeItem('sms_permissions')
      localStorage.removeItem('sms_enterprise')
      if (!redirecting && !location.pathname.startsWith('/login')) {
        redirecting = true
        location.href = '/login'
      }
    }
    if ((status !== 401 || !redirecting) && !error.config?.silent) {
      ElMessage.error(message || '请求失败，请稍后重试')
    }
    return Promise.reject(error)
  }
)

export function download(url, params = {}, filename = '') {
  return http.get(url, { params, responseType: 'blob' }).then((blob) => {
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = filename || `${Date.now()}.xlsx`
    link.click()
    URL.revokeObjectURL(link.href)
  })
}

export default http

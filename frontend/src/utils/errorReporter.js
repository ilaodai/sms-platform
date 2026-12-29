// 前端错误上报：统一做节流、噪声过滤后上报到 /api/client-errors。
// 上报链路自身的任何异常都会被吞掉，绝不影响页面正常运行。

const REPORT_URL = '/api/client-errors'
// 同一条错误信息 60 秒内只上报一次，避免异常循环把后端打满
const THROTTLE_MS = 60 * 1000
const reported = new Map()

// 构建版本由 vite define 注入（package.json version + 构建时间戳）
const APP_VERSION = typeof __APP_VERSION__ === 'string' ? __APP_VERSION__ : 'dev'

// 噪声错误：网络取消、浏览器布局循环告警等，不代表业务缺陷，直接忽略
const NOISE_PATTERNS = [
  /ResizeObserver loop/i,
  /AbortError|CanceledError|canceled|aborted/i,
  /Network Error|Failed to fetch|ERR_NETWORK|Load failed/i,
  /^Script error\.?$/i,
  /Non-Error promise rejection/i
]

// 当前路由 path 由 main.js 注入，避免上报模块反向依赖路由实例
let routePath = () => (typeof location === 'undefined' ? '' : location.pathname)

export function setRoutePathProvider(provider) {
  if (typeof provider === 'function') routePath = provider
}

function messageOf(error) {
  if (!error) return ''
  if (typeof error === 'string') return error
  if (typeof error.message === 'string' && error.message) return error.message
  const reason = error.reason
  if (typeof reason === 'string') return reason
  if (reason && typeof reason.message === 'string' && reason.message) return reason.message
  try {
    return String(error)
  } catch {
    return ''
  }
}

function stackOf(error) {
  if (error && typeof error.stack === 'string') return error.stack
  const reason = error?.reason
  return reason && typeof reason.stack === 'string' ? reason.stack : ''
}

function isNoise(message) {
  return NOISE_PATTERNS.some((pattern) => pattern.test(message))
}

/** 安全读出当前路由 path，路由尚未就绪时退回 location.pathname */
function currentPath() {
  try {
    return routePath() || (typeof location === 'undefined' ? '' : location.pathname)
  } catch {
    return ''
  }
}

/**
 * 上报一条前端错误。
 * @param {unknown} error 错误对象或错误信息字符串
 * @param {string} source 来源标识，如 vue:render、window.onerror、unhandledrejection
 */
export function reportError(error, source = '') {
  try {
    const message = messageOf(error).trim().slice(0, 300)
    if (!message || isNoise(message)) return

    const current = Date.now()
    if (current - (reported.get(message) || 0) < THROTTLE_MS) return
    reported.set(message, current)
    // 长会话下清理过期记录，避免 Map 无限增长
    if (reported.size > 200) {
      for (const [key, time] of reported) {
        if (current - time >= THROTTLE_MS) reported.delete(key)
      }
    }

    const stack = [source ? `[${source}]` : '', stackOf(error)].filter(Boolean).join('\n')
    fetch(REPORT_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      keepalive: true,
      body: JSON.stringify({
        message,
        stack: stack.slice(0, 8000),
        page: currentPath().slice(0, 200),
        version: APP_VERSION.slice(0, 40),
        browser: String(typeof navigator === 'undefined' ? '' : navigator.userAgent).slice(0, 120)
      })
    }).catch(() => {
      // 上报失败静默：网络异常、后端限流（204）都不影响页面
    })
  } catch {
    // 任何异常（含序列化失败）都不能影响页面
  }
}

import { ref } from 'vue'

const STORAGE_KEY = 'sms_theme'

/** 系统是否偏好暗色（jsdom 等环境可能没有 matchMedia） */
function systemPrefersDark() {
  return Boolean(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches)
}

/** 读取主题：优先本地记录，无记录时跟随系统 */
function readTheme() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY)
    if (saved === 'dark' || saved === 'light') return saved
  } catch {
    /* 隐私模式等场景下忽略存储异常 */
  }
  return systemPrefersDark() ? 'dark' : 'light'
}

// 当前主题（响应式），供顶栏切换按钮显示太阳/月亮图标
export const theme = ref('light')

/** 应用主题：Element Plus 暗色变量与自定义 CSS 变量都挂在 html.dark 上 */
export function applyTheme(value, persist = true) {
  theme.value = value === 'dark' ? 'dark' : 'light'
  const root = document.documentElement
  root.classList.toggle('dark', theme.value === 'dark')
  // 让原生控件（滚动条、表单控件）也跟随主题
  root.style.colorScheme = theme.value
  if (persist) {
    try {
      localStorage.setItem(STORAGE_KEY, theme.value)
    } catch {
      /* 忽略存储异常 */
    }
  }
}

export function toggleTheme() {
  applyTheme(theme.value === 'dark' ? 'light' : 'dark')
}

/** 初始化：读取本地记录，无记录时跟随系统，不写入 localStorage */
export function initTheme() {
  applyTheme(readTheme(), false)
}

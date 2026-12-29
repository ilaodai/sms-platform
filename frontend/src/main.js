import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
// Element Plus 暗色变量：给 html 添加 class="dark" 后生效
import 'element-plus/theme-chalk/dark/css-vars.css'

import App from './App.vue'
import router from './router'
import i18n from './i18n'
// 只注册实际用到的图标（见 src/icons.js）：整包注册会让入口 chunk 多出约 240KB
import icons from './icons'
import { initTheme } from './utils/theme'
import { installPagerA11y } from './utils/a11y'
import { prefetchHighFrequency } from './utils/prefetch'
import { reportError, setRoutePathProvider } from './utils/errorReporter'
import './styles.css'

// 挂载前先应用主题，避免暗色用户看到白底闪烁
initTheme()

const app = createApp(App)
// 前端错误监控：上报时附带当前路由，便于定位出问题的页面
setRoutePathProvider(() => router.currentRoute.value.path)
// Vue 组件渲染 / 生命周期 / watch 中的异常
app.config.errorHandler = (error, _instance, info) => reportError(error, `vue:${info}`)
// 全局未捕获异常与未处理的 Promise 拒绝（含事件回调中的异常）
window.onerror = (message, _source, _line, _column, error) => reportError(error || message, 'window.onerror')
window.addEventListener('unhandledrejection', (event) => reportError(event.reason, 'unhandledrejection'))

for (const [name, component] of Object.entries(icons)) {
  app.component(name, component)
}
app.use(ElementPlus, { locale: zhCn })
app.use(i18n)
app.use(router)
app.mount('#app')

// 分页「每页条数」下拉统一补可访问名称
installPagerA11y()
// 登录后空闲时预取高频页面分包（未登录不做任何预取）
prefetchHighFrequency(router)

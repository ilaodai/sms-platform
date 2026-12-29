import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import VueI18nPlugin from '@intlify/unplugin-vue-i18n/vite'

// 构建版本 = package.json version + 构建时间戳，注入前端后随错误上报一起提交，
// 便于区分线上错误来自哪个发版（__APP_VERSION__ 由下方 define 注入）
const pkg = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8'))
const builtAt = new Date()
const pad = (value) => String(value).padStart(2, '0')
// 本地时区的 yyyyMMddHHmm，便于运维按发版时间对号入座
const buildStamp = `${builtAt.getFullYear()}${pad(builtAt.getMonth() + 1)}${pad(builtAt.getDate())}${pad(builtAt.getHours())}${pad(builtAt.getMinutes())}`

// 第三方依赖分包：把变化频率低的库拆成独立 vendor chunk，
// 便于浏览器长期缓存，同时让业务入口 index chunk 变小。
function manualChunks(id) {
  if (!id.includes('node_modules')) return
  // 图表库（含底层渲染库 zrender）
  if (id.includes('/echarts/') || id.includes('/zrender/')) return 'echarts'
  // 组件库与图标
  if (id.includes('/element-plus/') || id.includes('/@element-plus/')) return 'element-plus'
  // 框架核心与路由/状态管理
  if (
    id.includes('/vue/') ||
    id.includes('/vue-i18n/') ||
    id.includes('/vue-router/') ||
    id.includes('/pinia/') ||
    id.includes('/@vue/')
  ) {
    return 'vue-vendor'
  }
}

export default defineConfig({
  plugins: [
    vue(),
    // 构建期预编译多语言文案并改用 vue-i18n 运行时构建：
    // 后端 CSP 为 script-src 'self'，运行时编译文案会因 new Function 被拦截
    VueI18nPlugin({
      include: fileURLToPath(new URL('./src/i18n/locales/**', import.meta.url))
    })
  ],
  define: {
    // vue-i18n 使用 AST（JIT）方式解析文案，不依赖 new Function，符合后端 CSP
    __INTLIFY_JIT_COMPILATION__: true,
    // 前端错误上报的构建版本标识，如 1.0.0+202612291230
    __APP_VERSION__: JSON.stringify(`${pkg.version}+${buildStamp}`)
  },
  server: {
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true
      }
    }
  },
  build: {
    outDir: 'dist',
    chunkSizeWarningLimit: 1200,
    rollupOptions: {
      output: {
        manualChunks
      }
    }
  }
})

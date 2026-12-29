import { defineConfig } from 'vitest/config'

// 单元测试独立配置：与构建配置解耦，环境使用 jsdom
export default defineConfig({
  test: {
    environment: 'jsdom',
    include: ['src/**/__tests__/**/*.spec.js'],
    globals: false
  }
})

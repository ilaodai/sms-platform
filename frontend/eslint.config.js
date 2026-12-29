// ESLint flat config：Vue3 + Vite 项目最小组合
// 以 eslint 官方推荐集与 eslint-plugin-vue 推荐集为主，
// 关闭纯格式类规则，避免对历史文件做大规模格式改写。
import js from '@eslint/js'
import pluginVue from 'eslint-plugin-vue'
import globals from 'globals'

export default [
  {
    ignores: ['dist/**', 'node_modules/**', 'coverage/**', 'public/**']
  },
  js.configs.recommended,
  ...pluginVue.configs['flat/recommended'],
  {
    languageOptions: {
      ecmaVersion: 'latest',
      sourceType: 'module',
      globals: {
        ...globals.browser,
        ...globals.node,
        // vite define 注入的构建版本（见 vite.config.js），浏览器里没有真实变量声明
        __APP_VERSION__: 'readonly'
      }
    },
    rules: {
      // 格式类规则全部关闭，交给编辑器/格式化工具处理
      indent: 'off',
      quotes: 'off',
      semi: 'off',
      'comma-dangle': 'off',
      'space-before-function-paren': 'off',
      'object-curly-spacing': 'off',
      'vue/html-indent': 'off',
      'vue/max-attributes-per-line': 'off',
      'vue/singleline-html-element-content-newline': 'off',
      'vue/multiline-html-element-content-newline': 'off',
      'vue/html-self-closing': 'off',
      'vue/attributes-order': 'off',
      'vue/attribute-hyphenation': 'off',
      'vue/first-attribute-linebreak': 'off',
      'vue/html-closing-bracket-newline': 'off',
      'vue/html-closing-bracket-spacing': 'off',
      'vue/require-default-prop': 'off',
      'vue/no-v-html': 'off',
      // 模板中以单文件组件名多词命名，历史页面命名已固定，不强求
      'vue/multi-word-component-names': 'off',
      // 允许 _ 前缀标识有意忽略的参数/变量
      'no-unused-vars': ['error', { argsIgnorePattern: '^_', varsIgnorePattern: '^_' }]
    }
  },
  {
    // 测试文件使用 vitest 全局
    files: ['src/**/__tests__/**/*.js', '**/*.spec.js'],
    languageOptions: {
      globals: {
        ...globals.node
      }
    }
  }
]

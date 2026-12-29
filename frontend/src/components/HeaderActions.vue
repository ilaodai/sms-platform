<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { LOCALES, setLocale } from '../i18n'
import { theme, toggleTheme } from '../utils/theme'

// 顶栏通用操作：语言切换 + 主题切换，登录页与两套布局共用
const { t, locale } = useI18n()

// 当前语言短标签：中文显示「中」，英文显示「EN」，小屏也能识别
const shortLabel = computed(() => LOCALES.find((item) => item.value === locale.value)?.short || '中')
const isDark = computed(() => theme.value === 'dark')
</script>

<template>
  <div class="header-actions">
    <el-dropdown trigger="click" @command="setLocale">
      <button class="icon-btn" type="button" :title="t('topbar.language')" :aria-label="t('topbar.language')" aria-haspopup="true">
        <span aria-hidden="true">{{ shortLabel }}</span>
      </button>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item v-for="item in LOCALES" :key="item.value" :command="item.value">
            {{ item.label }}
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
    <button
      class="icon-btn"
      type="button"
      :title="isDark ? t('topbar.themeLight') : t('topbar.themeDark')"
      :aria-label="t('topbar.theme')"
      :aria-pressed="isDark"
      @click="toggleTheme"
    >
      <el-icon aria-hidden="true"><Sunny v-if="isDark" /><Moon v-else /></el-icon>
    </button>
  </div>
</template>

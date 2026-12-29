<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import http from '../api'
import { login, homePath } from '../stores/auth'
import HeaderActions from '../components/HeaderActions.vue'

const router = useRouter()
const route = useRoute()
const { t } = useI18n()
const formRef = ref()
const loading = ref(false)
const meta = reactive({ platform_name: '', service_phone: '' })

const form = reactive({ username: '', password: '', captcha_id: '', captcha: '' })
const captchaImage = ref('')
const captchaVisible = ref(false)
// 演示账号区域展开状态（小屏可点击标题折叠）
const demoOpen = ref(true)

async function loadCaptcha() {
  try {
    const data = await http.get('/auth/captcha')
    captchaImage.value = data.image
    form.captcha_id = data.captcha_id
    form.captcha = ''
    captchaVisible.value = true
  } catch {
    /* 忽略 */
  }
}

// 校验提示随语言切换，因此使用 computed
const rules = computed(() => ({
  username: [{ required: true, message: t('login.usernameRequired'), trigger: 'blur' }],
  password: [{ required: true, message: t('login.passwordRequired'), trigger: 'blur' }]
}))

const demoAccounts = [
  { labelKey: 'login.demoEnterprise', username: 'demo', password: 'demo123' },
  { labelKey: 'login.demoAdmin', username: 'admin', password: 'admin123' }
]

onMounted(async () => {
  try {
    const data = await http.get('/public/meta')
    Object.assign(meta, data)
  } catch {
    /* 忽略 */
  }
})

function fill(account) {
  form.username = account.username
  form.password = account.password
}

async function submit() {
  await formRef.value.validate()
  loading.value = true
  try {
    const data = await login(form.username, form.password, form.captcha_id, form.captcha)
    ElMessage.success(t('login.welcome', { name: data.user.name || data.user.username }))
    const redirect = route.query.redirect
    router.replace(redirect ? decodeURIComponent(redirect) : homePath())
  } catch (error) {
    // 出现验证码相关校验失败时展示图形验证码，其余错误保持原样
    const detail = error?.response?.data?.detail || ''
    if (String(detail).includes('验证码')) {
      await loadCaptcha()
      ElMessage.warning(String(detail))
    }
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="auth-page">
    <!-- 语言 / 主题切换：登录前也可切换 -->
    <div class="auth-tools">
      <HeaderActions />
    </div>
    <aside class="auth-visual" aria-label="平台介绍">
      <div class="auth-brand">
        <div class="brand-mark" aria-hidden="true">云</div>
        <span>{{ meta.platform_name || t('app.name') }}</span>
      </div>
      <div class="auth-hero">
        <h1>{{ t('login.heroLine1') }}<br /><span>{{ t('login.heroLine2') }}</span></h1>
        <p>{{ t('login.heroDesc') }}</p>
        <div class="auth-metrics">
          <div><b>99.2%</b><span>{{ t('login.metricRate') }}</span></div>
          <div><b>5s</b><span>{{ t('login.metricDelay') }}</span></div>
          <div><b>7×24</b><span>{{ t('login.metricSwitch') }}</span></div>
        </div>
        <div class="auth-points">
          <div><el-icon aria-hidden="true"><Select /></el-icon>{{ t('login.point1') }}</div>
          <div><el-icon aria-hidden="true"><Select /></el-icon>{{ t('login.point2') }}</div>
          <div><el-icon aria-hidden="true"><Select /></el-icon>{{ t('login.point3') }}</div>
        </div>
      </div>
    </aside>

    <section class="auth-form-side" role="main">
      <div class="auth-form">
        <h2>{{ t('login.title') }}</h2>
        <div class="sub">{{ t('login.subtitle') }}</div>
        <el-form
          ref="formRef"
          :model="form"
          :rules="rules"
          size="large"
          :validate-on-rule-change="false"
          @submit.prevent="submit"
        >
          <el-form-item prop="username">
            <el-input
              v-model="form.username"
              name="username"
              :placeholder="t('login.username')"
              :aria-label="t('login.username')"
              aria-required="true"
              autocomplete="username"
            >
              <template #prefix><el-icon aria-hidden="true"><User /></el-icon></template>
            </el-input>
          </el-form-item>
          <el-form-item prop="password">
            <el-input
              v-model="form.password"
              name="password"
              type="password"
              :placeholder="t('login.password')"
              :aria-label="t('login.password')"
              aria-required="true"
              show-password
              autocomplete="current-password"
              @keyup.enter="submit"
            >
              <template #prefix><el-icon aria-hidden="true"><Lock /></el-icon></template>
            </el-input>
          </el-form-item>
          <el-form-item v-if="captchaVisible" prop="captcha">
            <div class="captcha-row">
              <el-input
                v-model="form.captcha"
                name="captcha"
                :placeholder="t('login.captcha')"
                :aria-label="t('login.captcha')"
                autocomplete="off"
                maxlength="4"
                @keyup.enter="submit"
              >
                <template #prefix><el-icon aria-hidden="true"><Lock /></el-icon></template>
              </el-input>
              <!-- 验证码图片本身即刷新按钮，补齐 alt 与键盘操作 -->
              <img
                :src="captchaImage"
                class="captcha-img"
                :alt="t('login.captcha')"
                :title="t('login.captchaRefresh')"
                :aria-label="t('login.captchaRefresh')"
                role="button"
                tabindex="0"
                @click="loadCaptcha"
                @keydown.enter.prevent="loadCaptcha"
                @keydown.space.prevent="loadCaptcha"
              />
            </div>
          </el-form-item>
          <el-button type="primary" class="w-full" :loading="loading" style="width: 100%; height: 44px" @click="submit">
            {{ t('login.submit') }}
          </el-button>
        </el-form>
        <div class="auth-links">
          <span>{{ t('login.registerHint') }}<router-link to="/register" class="link">{{ t('login.register') }}</router-link></span>
          <span v-if="meta.service_phone">{{ t('login.servicePhone', { phone: meta.service_phone }) }}</span>
        </div>

        <div class="demo-box">
          <!-- 演示账号列表可折叠：桌面端不可点击，小屏可点击，键盘同样可操作 -->
          <div
            class="demo-title"
            role="button"
            tabindex="0"
            aria-controls="demo-accounts"
            :aria-expanded="demoOpen"
            @click="demoOpen = !demoOpen"
            @keydown.enter.prevent="demoOpen = !demoOpen"
            @keydown.space.prevent="demoOpen = !demoOpen"
          >
            <span>{{ t('login.demoTitle') }}</span>
            <el-icon class="demo-arrow" aria-hidden="true" :class="{ open: demoOpen }"><ArrowDown /></el-icon>
          </div>
          <div id="demo-accounts" v-show="demoOpen" class="demo-body">
            <div v-for="item in demoAccounts" :key="item.username" class="demo-row">
              <span class="tag">{{ t(item.labelKey) }}</span>
              <span class="mono">{{ item.username }} / {{ item.password }}</span>
              <el-button link type="primary" size="small" @click="fill(item)">{{ t('login.fill') }}</el-button>
            </div>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.captcha-row {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
}

.captcha-img {
  height: 40px;
  border: 1px solid var(--border-color);
  border-radius: 8px;
  cursor: pointer;
  flex-shrink: 0;
}
</style>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { auth, fetchMe, homePath, setMustChangePassword } from '../../stores/auth'
import { passwordError } from '../../utils/security'

// 平台管理员「账号设置」：仅提供本账号的改密入口。
// 生产环境下平台超管仍用内置默认口令登录时，路由守卫会把所有页面重定向到这里，
// 改密成功后标记清除，才能继续使用其它页面。
const { t } = useI18n()
const router = useRouter()
const form = reactive({ old_password: '', new_password: '', confirm: '' })
const saving = ref(false)

function promptMustChange() {
  ElMessageBox.alert(
    '当前平台超级管理员仍在使用内置默认口令，为保障生产环境安全，请立即修改为至少 8 位且包含字母与数字的强口令；改密完成前无法访问其它页面。',
    '请立即修改登录密码',
    { type: 'warning', confirmButtonText: '立即修改' }
  ).catch(() => {})
}

onMounted(() => {
  fetchMe().catch(() => {})
  if (auth.mustChangePassword) promptMustChange()
})

async function submit() {
  if (!form.old_password) return ElMessage.warning('请输入原密码')
  const error = passwordError(form.new_password)
  if (error) return ElMessage.warning(error)
  if (form.new_password !== form.confirm) return ElMessage.warning('两次输入的新密码不一致')
  saving.value = true
  try {
    const data = await http.post('/auth/password', {
      old_password: form.old_password,
      new_password: form.new_password
    })
    // 改密后旧令牌立即失效，换用服务端返回的新令牌
    if (data.token) {
      auth.token = data.token
      localStorage.setItem('sms_token', data.token)
    }
    form.old_password = ''
    form.new_password = ''
    form.confirm = ''
    // 与服务端确认改密已生效（不再返回 must_change_password）后再解除锁定
    await fetchMe()
    setMustChangePassword(false)
    ElMessage.success(data.message || '密码修改成功')
    router.replace(homePath())
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.account.title') }}</h1>
        <p>{{ t('admin.account.subtitle') }}</p>
      </div>
    </div>

    <el-alert
      v-if="auth.mustChangePassword"
      type="error"
      :closable="false"
      show-icon
      style="margin-bottom: 16px"
      title="强制改密：当前仍在使用内置默认口令，改密完成前无法访问其它页面"
    />

    <div class="grid-2">
      <div class="card">
        <div class="card-head"><h2>{{ t('admin.account.profileTitle') }}</h2></div>
        <div class="card-pad">
          <div class="info-grid">
            <div>
              <span class="muted small">{{ t('admin.account.username') }}</span>
              <b class="mono">{{ auth.user?.username }}</b>
            </div>
            <div>
              <span class="muted small">{{ t('admin.account.role') }}</span>
              <b>{{ auth.user?.admin_role_label || '-' }}</b>
            </div>
            <div>
              <span class="muted small">{{ t('admin.account.lastLogin') }}</span>
              <b>{{ auth.user?.last_login_at || '-' }}</b>
            </div>
          </div>
          <div class="hint-box" style="margin-top: 16px">{{ t('admin.account.profileHint') }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><h2>{{ t('admin.account.passwordTitle') }}</h2></div>
        <div class="card-pad">
          <el-form label-width="86px">
            <el-form-item :label="t('admin.account.oldPassword')">
              <el-input
                v-model="form.old_password"
                type="password"
                show-password
                autocomplete="current-password"
                :placeholder="t('admin.account.oldPasswordPlaceholder')"
              />
            </el-form-item>
            <el-form-item :label="t('admin.account.newPassword')">
              <el-input
                v-model="form.new_password"
                type="password"
                show-password
                autocomplete="new-password"
                :placeholder="t('admin.account.newPasswordPlaceholder')"
              />
            </el-form-item>
            <el-form-item :label="t('admin.account.confirmPassword')">
              <el-input
                v-model="form.confirm"
                type="password"
                show-password
                autocomplete="new-password"
                :placeholder="t('admin.account.confirmPlaceholder')"
              />
            </el-form-item>
          </el-form>
          <el-button type="primary" :loading="saving" @click="submit">
            {{ t('admin.account.savePassword') }}
          </el-button>
        </div>
      </div>
    </div>
  </div>
</template>

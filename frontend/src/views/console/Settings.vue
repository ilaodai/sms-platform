<script setup>
import { computed, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import http from '../../api'
import { auth, fetchMe } from '../../stores/auth'
import { money } from '../../utils/format'
import { passwordError } from '../../utils/security'

const { t } = useI18n()
const passwordForm = reactive({ old_password: '', new_password: '', confirm: '' })
const saving = ref(false)
const enterprise = computed(() => auth.enterprise)

async function changePassword() {
  if (!passwordForm.old_password) return ElMessage.warning('请输入原密码')
  const error = passwordError(passwordForm.new_password)
  if (error) return ElMessage.warning(error)
  if (passwordForm.new_password !== passwordForm.confirm) return ElMessage.warning('两次输入的新密码不一致')
  saving.value = true
  try {
    const data = await http.post('/auth/password', {
      old_password: passwordForm.old_password,
      new_password: passwordForm.new_password
    })
    // 改密后旧令牌失效，立即换用服务端返回的新令牌
    if (data.token) {
      auth.token = data.token
      localStorage.setItem('sms_token', data.token)
    }
    ElMessage.success(data.message || '密码修改成功')
    passwordForm.old_password = ''
    passwordForm.new_password = ''
    passwordForm.confirm = ''
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.settings.title') }}</h1>
        <p>{{ t('console.settings.subtitle') }}</p>
      </div>
    </div>

    <div class="grid-2">
      <div class="stack">
        <div class="card">
          <div class="card-head"><h2>{{ t('console.settings.enterpriseTitle') }}</h2></div>
          <div class="card-pad">
            <div class="info-grid">
              <div><span class="muted small">{{ t('console.settings.colName') }}</span><b>{{ enterprise?.name }}</b></div>
              <div><span class="muted small">{{ t('console.settings.colCode') }}</span><b class="mono">{{ enterprise?.code }}</b></div>
              <div><span class="muted small">{{ t('console.settings.colContact') }}</span><b>{{ enterprise?.contact_name || '-' }}</b></div>
              <div><span class="muted small">{{ t('console.settings.colPhone') }}</span><b>{{ enterprise?.contact_phone || '-' }}</b></div>
              <div><span class="muted small">{{ t('console.settings.colIndustry') }}</span><b>{{ enterprise?.industry || '-' }}</b></div>
              <div><span class="muted small">{{ t('console.settings.colActivatedAt') }}</span><b>{{ enterprise?.activated_at || '-' }}</b></div>
              <div><span class="muted small">{{ t('console.settings.colBalance') }}</span><b class="money">{{ money(enterprise?.balance) }} {{ t('common.yuanUnit') }}</b></div>
              <div><span class="muted small">{{ t('console.settings.colPrice') }}</span><b>{{ t('console.settings.priceValue', { price: money(enterprise?.price) }) }}</b></div>
              <div><span class="muted small">{{ t('console.settings.colDailyLimit') }}</span><b>{{ t('console.settings.limitValue', { n: enterprise?.daily_limit }) }}</b></div>
            </div>
            <div class="hint-box" style="margin-top: 16px">
              {{ t('console.settings.contactHint') }}
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head"><h2>{{ t('console.settings.noticeTitle') }}</h2></div>
          <div class="card-pad">
            <div style="font-size: 13px; line-height: 1.9; color: var(--text-sub)">
              {{ auth.settings.notice || t('console.settings.noticeEmpty') }}
            </div>
            <div class="soft-divider"></div>
            <div class="small muted">{{ t('console.settings.servicePhone', { phone: auth.settings.service_phone || '-' }) }}</div>
          </div>
        </div>
      </div>

      <div class="stack">
        <div class="card">
          <div class="card-head"><h2>{{ t('console.settings.accountTitle') }}</h2></div>
          <div class="card-pad">
            <div class="row" style="gap: 12px; margin-bottom: 16px">
              <div class="avatar-lg">{{ (auth.user?.name || 'U').slice(0, 1) }}</div>
              <div>
                <div style="font-size: 16px; font-weight: 600">{{ auth.user?.name || auth.user?.username }}</div>
                <div class="small muted">{{ auth.user?.sub_role === 'owner' ? t('console.settings.roleOwner') : t('console.settings.roleSub') }} · {{ auth.user?.username }}</div>
              </div>
            </div>
            <div class="info-grid">
              <div><span class="muted small">{{ t('console.settings.phoneLabel') }}</span><b>{{ auth.user?.phone || '-' }}</b></div>
              <div><span class="muted small">{{ t('console.settings.lastLogin') }}</span><b>{{ auth.user?.last_login_at || '-' }}</b></div>
            </div>
            <el-button plain size="small" style="margin-top: 14px" @click="fetchMe()">{{ t('console.settings.refreshInfo') }}</el-button>
          </div>
        </div>

        <div class="card">
          <div class="card-head"><h2>{{ t('console.settings.passwordTitle') }}</h2></div>
          <div class="card-pad">
            <el-form label-width="86px">
              <el-form-item :label="t('console.settings.oldPassword')">
                <el-input v-model="passwordForm.old_password" type="password" show-password :placeholder="t('console.settings.oldPasswordPlaceholder')" />
              </el-form-item>
              <el-form-item :label="t('console.settings.newPassword')">
                <el-input v-model="passwordForm.new_password" type="password" show-password :placeholder="t('console.settings.newPasswordPlaceholder')" />
              </el-form-item>
              <el-form-item :label="t('console.settings.confirmPassword')">
                <el-input v-model="passwordForm.confirm" type="password" show-password :placeholder="t('console.settings.confirmPlaceholder')" />
              </el-form-item>
            </el-form>
            <el-button type="primary" :loading="saving" @click="changePassword">{{ t('console.settings.savePassword') }}</el-button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.info-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.info-grid > div {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
}

/* 小屏：信息区改为单列 */
@media (max-width: 768px) {
  .info-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.avatar-lg {
  width: 46px;
  height: 46px;
  border-radius: 14px;
  background: linear-gradient(135deg, #2563eb, #4f46e5);
  color: #fff;
  display: grid;
  place-items: center;
  font-size: 18px;
  font-weight: 600;
}
</style>

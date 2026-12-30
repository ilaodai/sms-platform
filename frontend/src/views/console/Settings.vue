<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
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

// 二次验证（TOTP）
const totpEnabled = ref(false)
const totpStatusLoading = ref(false)
const totpSecret = ref('')
const totpCode = ref('')
const setupLoading = ref(false)
const enableLoading = ref(false)
const disableDialog = ref(false)
const disableLoading = ref(false)
const disableForm = reactive({ password: '', code: '' })

// 登录记录
const audits = reactive({ items: [], total: 0, page: 1, size: 20 })
const auditsLoading = ref(false)

async function loadTotpStatus() {
  totpStatusLoading.value = true
  try {
    const data = await http.get('/auth/totp/status')
    totpEnabled.value = !!data.enabled
  } finally {
    totpStatusLoading.value = false
  }
}

async function setupTotp() {
  setupLoading.value = true
  try {
    // 后端只返回密钥与 otpauth 链接，不引入二维码库，直接以文本 + 复制的方式展示
    const data = await http.post('/auth/totp/setup')
    totpSecret.value = data.secret || ''
    totpCode.value = ''
  } finally {
    setupLoading.value = false
  }
}

async function copySecret() {
  try {
    await navigator.clipboard.writeText(totpSecret.value)
    ElMessage.success(t('console.settings.totpCopied'))
  } catch {
    ElMessage.warning(t('console.settings.totpCopyFailed'))
  }
}

async function enableTotp() {
  if (!/^\d{6}$/.test(totpCode.value)) return ElMessage.warning(t('console.settings.totpCodeRequired'))
  enableLoading.value = true
  try {
    await http.post('/auth/totp/enable', { code: totpCode.value })
    ElMessage.success(t('console.settings.totpEnabledSuccess'))
    totpSecret.value = ''
    totpCode.value = ''
    await loadTotpStatus()
  } finally {
    enableLoading.value = false
  }
}

function openDisable() {
  disableForm.password = ''
  disableForm.code = ''
  disableDialog.value = true
}

async function disableTotp() {
  if (!disableForm.password) return ElMessage.warning(t('console.settings.totpPasswordRequired'))
  if (!/^\d{6}$/.test(disableForm.code)) return ElMessage.warning(t('console.settings.totpCodeRequired'))
  disableLoading.value = true
  try {
    await http.post('/auth/totp/disable', { password: disableForm.password, code: disableForm.code })
    ElMessage.success(t('console.settings.totpDisabledSuccess'))
    disableDialog.value = false
    await loadTotpStatus()
  } finally {
    disableLoading.value = false
  }
}

async function loadAudits() {
  auditsLoading.value = true
  try {
    const data = await http.get('/console/security/login-audits', {
      params: { page: audits.page, size: audits.size }
    })
    audits.items = data.items || []
    audits.total = data.total || 0
  } finally {
    auditsLoading.value = false
  }
}

onMounted(() => {
  // 请求失败时 http 拦截器已统一提示，这里只避免未处理的 Promise 拒绝
  loadTotpStatus().catch(() => {})
  loadAudits().catch(() => {})
})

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

        <div class="card">
          <div class="card-head">
            <h2>{{ t('console.settings.totpTitle') }}</h2>
            <div class="actions">
              <el-tag v-if="totpEnabled" type="success" size="small" effect="light">{{ t('console.settings.totpStatusOn') }}</el-tag>
              <el-tag v-else type="info" size="small" effect="light">{{ t('console.settings.totpStatusOff') }}</el-tag>
            </div>
          </div>
          <div v-loading="totpStatusLoading" class="card-pad">
            <div class="small muted totp-desc">{{ t('console.settings.totpDesc') }}</div>

            <!-- 已开启：展示状态与关闭入口 -->
            <template v-if="totpEnabled">
              <div class="totp-state">
                <el-icon aria-hidden="true"><Select /></el-icon>
                <span>{{ t('console.settings.totpStatusOn') }}</span>
              </div>
              <el-button plain type="danger" size="small" @click="openDisable">
                {{ t('console.settings.totpDisable') }}
              </el-button>
            </template>

            <!-- 未开启且已生成密钥：展示密钥与验证码确认 -->
            <template v-else-if="totpSecret">
              <div class="small muted">{{ t('console.settings.totpSecretLabel') }}</div>
              <div class="secret-row">
                <code class="secret-code mono">{{ totpSecret }}</code>
                <el-button size="small" plain @click="copySecret">{{ t('console.settings.totpCopy') }}</el-button>
              </div>
              <div class="hint-box" style="margin-bottom: 14px">{{ t('console.settings.totpSecretHint') }}</div>
              <el-form label-width="96px">
                <el-form-item :label="t('console.settings.totpCodeLabel')">
                  <el-input
                    v-model="totpCode"
                    maxlength="6"
                    inputmode="numeric"
                    :placeholder="t('console.settings.totpCodePlaceholder')"
                  />
                </el-form-item>
              </el-form>
              <el-button type="primary" size="small" :loading="enableLoading" @click="enableTotp">
                {{ t('console.settings.totpConfirmEnable') }}
              </el-button>
            </template>

            <el-button v-else type="primary" size="small" :loading="setupLoading" @click="setupTotp">
              {{ t('console.settings.totpEnable') }}
            </el-button>
          </div>
        </div>
      </div>
    </div>

    <div class="card audit-card">
      <div class="card-head">
        <h2>{{ t('console.settings.auditTitle') }}</h2>
        <div class="actions">
          <span class="small muted">{{ t('console.settings.auditTotal', { n: audits.total }) }}</span>
        </div>
      </div>
      <el-table v-loading="auditsLoading" :data="audits.items" style="width: 100%">
        <el-table-column prop="created_at" :label="t('console.settings.auditColTime')" width="170" />
        <el-table-column :label="t('console.settings.auditColAccount')" min-width="140">
          <template #default="{ row }">{{ row.username || '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('console.settings.auditColIp')" width="140">
          <template #default="{ row }">{{ row.ip || '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('console.settings.auditColResult')" min-width="150">
          <template #default="{ row }">
            <el-tag :type="row.success ? 'success' : 'danger'" size="small" effect="light">
              {{ row.success ? t('console.settings.auditSuccess') : t('console.settings.auditFailed') }}
            </el-tag>
            <span v-if="!row.success && row.reason" class="small muted" style="margin-left: 6px">{{ row.reason }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.settings.auditColDevice')" min-width="200">
          <template #default="{ row }">
            <el-tooltip v-if="row.user_agent" :content="row.user_agent" placement="top">
              <span class="small muted device-cell">{{ row.user_agent }}</span>
            </el-tooltip>
            <span v-else class="small muted">-</span>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.settings.auditEmpty') }}</div></template>
      </el-table>
      <div class="pager">
        <el-pagination
          v-model:current-page="audits.page"
          v-model:page-size="audits.size"
          :total="audits.total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @current-change="loadAudits"
          @size-change="audits.page = 1; loadAudits()"
        />
      </div>
    </div>

    <el-dialog v-model="disableDialog" :title="t('console.settings.totpDisableTitle')" width="440px">
      <div class="small muted totp-desc">{{ t('console.settings.totpDisableHint') }}</div>
      <el-form label-width="96px">
        <el-form-item :label="t('console.settings.totpPassword')">
          <el-input
            v-model="disableForm.password"
            type="password"
            show-password
            :placeholder="t('console.settings.totpPasswordPlaceholder')"
          />
        </el-form-item>
        <el-form-item :label="t('console.settings.totpCodeLabel')">
          <el-input
            v-model="disableForm.code"
            maxlength="6"
            inputmode="numeric"
            :placeholder="t('console.settings.totpCodePlaceholder')"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="disableDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="disableLoading" @click="disableTotp">{{ t('common.confirm') }}</el-button>
      </template>
    </el-dialog>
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

.totp-desc {
  line-height: 1.8;
  margin-bottom: 12px;
}

.totp-state {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 12px;
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--el-color-success-light-9);
  color: var(--el-color-success);
  font-size: 13px;
  font-weight: 600;
}

.secret-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 8px 0 12px;
}

.secret-code {
  flex: 1;
  min-width: 0;
  padding: 8px 12px;
  border: 1px dashed var(--border-color);
  border-radius: 8px;
  background: var(--hint-bg);
  font-size: 14px;
  letter-spacing: 1px;
  word-break: break-all;
}

.audit-card {
  margin-top: 16px;
}

/* 设备信息单行截断，完整内容通过 tooltip 查看 */
.device-cell {
  display: block;
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>

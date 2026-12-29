<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'

const { t } = useI18n()
const loading = ref(false)
const saving = ref(false)
const broadcast = reactive({ title: '', content: '' })
const broadcasting = ref(false)

async function sendBroadcast() {
  if (!broadcast.title.trim()) return ElMessage.warning('请填写公告标题')
  broadcasting.value = true
  try {
    const data = await http.post('/admin/notifications/broadcast', {
      title: broadcast.title,
      content: broadcast.content
    })
    ElMessage.success(data.message)
    broadcast.title = ''
    broadcast.content = ''
  } finally {
    broadcasting.value = false
  }
}

const form = reactive({
  platform_name: '',
  service_phone: '',
  notice: '',
  audit_required: '1',
  audit_levels: '1',
  register_enabled: '1',
  price_yuan: 0.05,
  freq_hours: 24,
  balance_alert_yuan: 100,
  reminder_days: 7,
  reminder_channels: ['station'],
  payment_enabled: '1',
  inbound_token: '',
  auto_retry_enabled: '1',
  auto_retry_max: 3,
  auto_retry_interval: 60,
  send_window_enabled: '0',
  send_window_start: '08:00',
  send_window_end: '21:00',
  workdays_only: '0',
  message_retention_days: 180,
  api_log_retention_days: 90,
  operation_log_retention_days: 180,
  auto_cleanup_enabled: '1',
  login_captcha_enabled: '1',
  login_captcha_after: 3,
  admin_ip_whitelist: '',
  alert_enabled: '1',
  alert_webhook_url: '',
  email_enabled: '0',
  smtp_host: '',
  smtp_port: 465,
  smtp_user: '',
  smtp_password: '',
  smtp_from: '',
  smtp_ssl: '1',
  alert_email: '',
  wecom_webhook_url: '',
  dingtalk_webhook_url: '',
  dingtalk_secret: '',
  // 工单 SLA：各优先级首次响应 / 解决时限（小时）
  sla_first_hours_urgent: 1,
  sla_first_hours_normal: 2,
  sla_first_hours_low: 8,
  sla_resolve_hours_urgent: 4,
  sla_resolve_hours_normal: 24,
  sla_resolve_hours_low: 48
})

const testing = ref(false)

async function sendTestAlert() {
  testing.value = true
  try {
    const data = await http.post('/admin/alerts/test')
    ElMessage.success(data.message)
  } finally {
    testing.value = false
  }
}

const emailTesting = ref(false)
const emailTestTo = ref('')

async function sendTestEmail() {
  const to = (emailTestTo.value || form.alert_email || '').trim()
  if (!to) return ElMessage.warning('请填写测试收件邮箱')
  emailTesting.value = true
  try {
    const data = await http.post('/admin/email/test', { to })
    if (data.success) ElMessage.success(`测试邮件已发送至 ${data.to}`)
    else ElMessage.error(`发送失败：${data.message}`)
  } finally {
    emailTesting.value = false
  }
}

const notifyTesting = ref('')

async function sendTestNotify(channel) {
  notifyTesting.value = channel
  try {
    const data = await http.post('/admin/notify/test', { channel })
    if (data.success) ElMessage.success(`测试通知已发送（${data.message}）`)
    else ElMessage.error(`发送失败：${data.message}`)
  } finally {
    notifyTesting.value = ''
  }
}

const maintenance = ref(null)
async function loadMaintenance() {
  try {
    maintenance.value = await http.get('/admin/maintenance')
  } catch {
    maintenance.value = null
  }
}

async function cleanupHistory() {
  const info = await http.get('/admin/maintenance')
  const expired = info.expired || {}
  await ElMessageBox.confirm(
    `将永久删除：短信明细 ${expired.messages || 0} 条、接口调用日志 ${expired.api_logs || 0} 条、操作日志 ${expired.operation_logs || 0} 条，删除后不可恢复。`,
    '清理历史数据',
    { type: 'warning', confirmButtonText: '确认清理' }
  )
  const res = await http.post('/admin/maintenance/cleanup')
  ElMessage.success(
    `已清理短信 ${res.messages} 条、接口日志 ${res.api_logs} 条、操作日志 ${res.operation_logs} 条`
  )
  loadMaintenance()
}

async function load() {
  loading.value = true
  try {
    const data = await http.get('/admin/settings')
    Object.assign(form, {
      platform_name: data.platform_name,
      service_phone: data.service_phone,
      notice: data.notice,
      audit_required: data.audit_required,
      audit_levels: data.audit_levels || '1',
      register_enabled: data.register_enabled,
      price_yuan: Number(data.default_price_cent || 5) / 100,
      freq_hours: Number(data.freq_limit_hours || 24),
      balance_alert_yuan: Number(data.balance_alert_cent || 10000) / 100,
      reminder_days: Number(data.reminder_days || 7),
      reminder_channels: String(data.reminder_channels || 'station')
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean),
      payment_enabled: data.payment_enabled || '1',
      inbound_token: data.inbound_token || '',
      auto_retry_enabled: data.auto_retry_enabled || '1',
      auto_retry_max: Number(data.auto_retry_max || 3),
      auto_retry_interval: Number(data.auto_retry_interval || 60),
      send_window_enabled: data.send_window_enabled || '0',
      send_window_start: data.send_window_start || '08:00',
      send_window_end: data.send_window_end || '21:00',
      workdays_only: data.workdays_only || '0',
      message_retention_days: Number(data.message_retention_days ?? 180),
      api_log_retention_days: Number(data.api_log_retention_days ?? 90),
      operation_log_retention_days: Number(data.operation_log_retention_days ?? 180),
      auto_cleanup_enabled: data.auto_cleanup_enabled || '1',
      login_captcha_enabled: data.login_captcha_enabled || '1',
      login_captcha_after: Number(data.login_captcha_after ?? 3),
      admin_ip_whitelist: data.admin_ip_whitelist || '',
      alert_enabled: data.alert_enabled || '1',
      alert_webhook_url: data.alert_webhook_url || '',
      email_enabled: data.email_enabled || '0',
      smtp_host: data.smtp_host || '',
      smtp_port: Number(data.smtp_port || 465),
      smtp_user: data.smtp_user || '',
      smtp_password: data.smtp_password || '',
      smtp_from: data.smtp_from || '',
      smtp_ssl: data.smtp_ssl || '1',
      alert_email: data.alert_email || '',
      wecom_webhook_url: data.wecom_webhook_url || '',
      dingtalk_webhook_url: data.dingtalk_webhook_url || '',
      dingtalk_secret: data.dingtalk_secret || '',
      sla_first_hours_urgent: Number(data.sla_first_hours_urgent || 1),
      sla_first_hours_normal: Number(data.sla_first_hours_normal || 2),
      sla_first_hours_low: Number(data.sla_first_hours_low || 8),
      sla_resolve_hours_urgent: Number(data.sla_resolve_hours_urgent || 4),
      sla_resolve_hours_normal: Number(data.sla_resolve_hours_normal || 24),
      sla_resolve_hours_low: Number(data.sla_resolve_hours_low || 48)
    })
    loadMaintenance()
  } finally {
    loading.value = false
  }
}

async function save() {
  saving.value = true
  try {
    await http.put('/admin/settings', {
      platform_name: form.platform_name,
      service_phone: form.service_phone,
      notice: form.notice,
      audit_required: form.audit_required,
      audit_levels: form.audit_levels,
      register_enabled: form.register_enabled,
      default_price_cent: String(Math.round(Number(form.price_yuan) * 100)),
      freq_limit_hours: String(Math.round(Number(form.freq_hours) || 0)),
      balance_alert_cent: String(Math.round(Number(form.balance_alert_yuan) * 100)),
      reminder_days: String(Math.min(Math.max(Math.round(Number(form.reminder_days) || 7), 1), 30)),
      reminder_channels: form.reminder_channels.length ? form.reminder_channels.join(',') : 'station',
      payment_enabled: form.payment_enabled,
      inbound_token: form.inbound_token,
      auto_retry_enabled: form.auto_retry_enabled,
      auto_retry_max: String(Math.max(Math.round(Number(form.auto_retry_max) || 1), 1)),
      auto_retry_interval: String(Math.max(Math.round(Number(form.auto_retry_interval) || 30), 5)),
      send_window_enabled: form.send_window_enabled,
      send_window_start: form.send_window_start,
      send_window_end: form.send_window_end,
      workdays_only: form.workdays_only,
      message_retention_days: String(Math.max(Math.round(Number(form.message_retention_days) || 0), 0)),
      api_log_retention_days: String(Math.max(Math.round(Number(form.api_log_retention_days) || 0), 0)),
      operation_log_retention_days: String(Math.max(Math.round(Number(form.operation_log_retention_days) || 0), 0)),
      auto_cleanup_enabled: form.auto_cleanup_enabled,
      login_captcha_enabled: form.login_captcha_enabled,
      login_captcha_after: String(Math.max(Math.round(Number(form.login_captcha_after) || 0), 0)),
      admin_ip_whitelist: form.admin_ip_whitelist.trim(),
      alert_enabled: form.alert_enabled,
      alert_webhook_url: form.alert_webhook_url.trim(),
      email_enabled: form.email_enabled,
      smtp_host: form.smtp_host.trim(),
      smtp_port: String(Math.max(Math.round(Number(form.smtp_port) || 465), 1)),
      smtp_user: form.smtp_user.trim(),
      smtp_password: form.smtp_password,
      smtp_from: form.smtp_from.trim(),
      smtp_ssl: form.smtp_ssl,
      alert_email: form.alert_email.trim(),
      wecom_webhook_url: form.wecom_webhook_url.trim(),
      dingtalk_webhook_url: form.dingtalk_webhook_url.trim(),
      dingtalk_secret: form.dingtalk_secret.trim(),
      sla_first_hours_urgent: String(Math.max(Math.round(Number(form.sla_first_hours_urgent) || 1), 1)),
      sla_first_hours_normal: String(Math.max(Math.round(Number(form.sla_first_hours_normal) || 1), 1)),
      sla_first_hours_low: String(Math.max(Math.round(Number(form.sla_first_hours_low) || 1), 1)),
      sla_resolve_hours_urgent: String(Math.max(Math.round(Number(form.sla_resolve_hours_urgent) || 1), 1)),
      sla_resolve_hours_normal: String(Math.max(Math.round(Number(form.sla_resolve_hours_normal) || 1), 1)),
      sla_resolve_hours_low: String(Math.max(Math.round(Number(form.sla_resolve_hours_low) || 1), 1))
    })
    ElMessage.success('系统设置已保存')
    loadMaintenance()
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h1>{{ t('admin.settings.title') }}</h1>
        <p>{{ t('admin.settings.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button type="primary" :loading="saving" @click="save">{{ t('admin.settings.saveSettings') }}</el-button>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-head"><h2>{{ t('admin.settings.basicInfo') }}</h2></div>
        <div class="card-pad">
          <el-form label-width="110px">
            <el-form-item :label="t('admin.settings.platformName')">
              <el-input v-model="form.platform_name" :placeholder="t('admin.settings.platformNamePlaceholder')" />
            </el-form-item>
            <el-form-item :label="t('admin.settings.servicePhone')">
              <el-input v-model="form.service_phone" placeholder="400-800-1234" />
            </el-form-item>
            <el-form-item :label="t('admin.settings.defaultPrice')">
              <el-input v-model.number="form.price_yuan" type="number" step="0.01">
                <template #append>{{ t('admin.settings.yuanPerMessage') }}</template>
              </el-input>
              <div class="small muted" style="margin-top: 4px">新开户企业的默认计费单价，可在企业详情单独调整</div>
            </el-form-item>
            <el-form-item :label="t('admin.settings.platformNotice')">
              <el-input v-model="form.notice" type="textarea" :rows="4" :placeholder="t('admin.settings.platformNoticePlaceholder')" />
            </el-form-item>
          </el-form>
        </div>
      </div>

      <div class="stack">
        <div class="card">
          <div class="card-head"><h2>{{ t('admin.settings.auditPolicy') }}</h2></div>
          <div class="card-pad stack">
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.manualAudit') }}</div>
                <div class="small muted">开启后企业提交的群发任务需管理员审核通过才会发送</div>
              </div>
              <el-switch v-model="form.audit_required" :aria-label="t('admin.settings.manualAudit')" active-value="1" inactive-value="0" />
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.auditLevels') }}</div>
                <div class="small muted">1 级：一次审核通过即可发送；2 级：初审通过后需终审</div>
              </div>
              <el-select v-model="form.audit_levels" :aria-label="t('admin.settings.auditLevels')" style="width: 130px" :disabled="form.audit_required === '0'">
                <el-option :label="t('admin.settings.level1')" value="1" />
                <el-option :label="t('admin.settings.level2')" value="2" />
              </el-select>
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.selfRegister') }}</div>
                <div class="small muted">关闭后仅支持管理员后台开通企业账户</div>
              </div>
              <el-switch v-model="form.register_enabled" :aria-label="t('admin.settings.selfRegister')" active-value="1" inactive-value="0" />
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.freqLimit') }}</div>
                <div class="small muted">同一号码在窗口期内只发送一次，0 表示关闭</div>
              </div>
              <el-input v-model.number="form.freq_hours" :aria-label="t('admin.settings.freqLimit')" type="number" style="width: 130px">
                <template #append>{{ t('admin.settings.hourUnit') }}</template>
              </el-input>
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.balanceAlert') }}</div>
                <div class="small muted">企业余额低于该值时控制台展示充值提醒</div>
              </div>
              <el-input v-model.number="form.balance_alert_yuan" :aria-label="t('admin.settings.balanceAlert')" type="number" style="width: 130px">
                <template #append>{{ t('common.yuanUnit') }}</template>
              </el-input>
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.onlinePayment') }}</div>
                <div class="small muted">开启后企业可在线下单充值（当前为模拟支付网关）</div>
              </div>
              <el-switch v-model="form.payment_enabled" :aria-label="t('admin.settings.onlinePayment')" active-value="1" inactive-value="0" />
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.inboundToken') }}</div>
                <div class="small muted">通道回调 /api/public/inbound 时需携带 X-Inbound-Token</div>
              </div>
              <el-input v-model="form.inbound_token" style="width: 210px" :placeholder="t('admin.settings.inboundTokenPlaceholder')" />
            </div>
            <div class="hint-box">
              敏感词拦截在任何情况下都会生效；关闭人工审核后，企业提交任务将直接进入发送队列。
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h2>提醒策略</h2>
            <span class="sub">套餐到期、余量不足与余额偏低的提醒规则</span>
          </div>
          <div class="card-pad stack">
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">提前提醒天数</div>
                <div class="small muted">套餐到期前 N 天开始提醒（1-30 天，含到期当天）</div>
              </div>
              <el-input v-model.number="form.reminder_days" :aria-label="'提前提醒天数'" type="number" style="width: 130px">
                <template #append>{{ t('admin.settings.dayUnit') }}</template>
              </el-input>
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">提醒渠道</div>
                <div class="small muted">站内消息必发；邮件发往企业资料邮箱，企业微信 / 钉钉使用上方机器人地址</div>
              </div>
              <el-select v-model="form.reminder_channels" :aria-label="'提醒渠道'" multiple collapse-tags style="width: 260px">
                <el-option label="站内消息" value="station" />
                <el-option label="邮件" value="email" />
                <el-option label="企业微信" value="wecom" />
                <el-option label="钉钉" value="dingtalk" />
              </el-select>
            </div>
            <div class="hint-box">
              调度器每天自动检查一次：同一套餐当天只提醒一次，余额提醒 24 小时内不重复；套餐余量低于总数 10% 时也会提醒。
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h2>工单 SLA</h2>
            <span class="sub">按优先级配置首次响应与解决时限，超时前剩余不足 20% 记为即将超时</span>
          </div>
          <div class="card-pad stack">
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">紧急工单</div>
                <div class="small muted">{{ t('admin.settings.slaDeadlineHint') }}</div>
              </div>
              <div class="actions">
                <el-input v-model.number="form.sla_first_hours_urgent" :aria-label="'紧急工单响应时限'" type="number" style="width: 120px">
                  <template #append>{{ t('admin.settings.hourUnit') }}</template>
                </el-input>
                <span class="muted small">/</span>
                <el-input v-model.number="form.sla_resolve_hours_urgent" :aria-label="'紧急工单解决时限'" type="number" style="width: 120px">
                  <template #append>{{ t('admin.settings.hourUnit') }}</template>
                </el-input>
              </div>
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">普通工单</div>
                <div class="small muted">{{ t('admin.settings.slaDeadlineHint') }}</div>
              </div>
              <div class="actions">
                <el-input v-model.number="form.sla_first_hours_normal" :aria-label="'普通工单响应时限'" type="number" style="width: 120px">
                  <template #append>{{ t('admin.settings.hourUnit') }}</template>
                </el-input>
                <span class="muted small">/</span>
                <el-input v-model.number="form.sla_resolve_hours_normal" :aria-label="'普通工单解决时限'" type="number" style="width: 120px">
                  <template #append>{{ t('admin.settings.hourUnit') }}</template>
                </el-input>
              </div>
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">低优先级工单</div>
                <div class="small muted">{{ t('admin.settings.slaDeadlineHint') }}</div>
              </div>
              <div class="actions">
                <el-input v-model.number="form.sla_first_hours_low" :aria-label="'低优先级工单响应时限'" type="number" style="width: 120px">
                  <template #append>{{ t('admin.settings.hourUnit') }}</template>
                </el-input>
                <span class="muted small">/</span>
                <el-input v-model.number="form.sla_resolve_hours_low" :aria-label="'低优先级工单解决时限'" type="number" style="width: 120px">
                  <template #append>{{ t('admin.settings.hourUnit') }}</template>
                </el-input>
              </div>
            </div>
            <div class="hint-box">
              公式为「首次响应时限 / 解决时限」；调度器每 5 分钟刷新一次工单 SLA，超时后写站内消息并在告警中心生成 warning 告警，同一工单 24 小时内不重复告警。
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head"><h2>{{ t('admin.settings.reliability') }}</h2></div>
          <div class="card-pad stack">
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.autoRetry') }}</div>
                <div class="small muted">通道临时异常、网络超时等可恢复错误自动回到队列重发</div>
              </div>
              <el-switch v-model="form.auto_retry_enabled" :aria-label="t('admin.settings.autoRetry')" active-value="1" inactive-value="0" />
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.maxRetry') }}</div>
                <div class="small muted">达到次数后计入最终失败，失败不扣费</div>
              </div>
              <el-input v-model.number="form.auto_retry_max" :aria-label="t('admin.settings.maxRetry')" type="number" style="width: 130px">
                <template #append>{{ t('admin.settings.timesUnit') }}</template>
              </el-input>
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.retryInterval') }}</div>
                <div class="small muted">两次重试之间的等待时间</div>
              </div>
              <el-input v-model.number="form.auto_retry_interval" :aria-label="t('admin.settings.retryInterval')" type="number" style="width: 130px">
                <template #append>{{ t('admin.settings.secondUnit') }}</template>
              </el-input>
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.sendWindow') }}</div>
                <div class="small muted">开启后仅允许在指定时段下发，其余时间自动等待</div>
              </div>
              <el-switch v-model="form.send_window_enabled" :aria-label="t('admin.settings.sendWindow')" active-value="1" inactive-value="0" />
            </div>
            <template v-if="form.send_window_enabled === '1'">
              <div class="row-between">
                <div class="small muted">{{ t('admin.settings.allowedWindow') }}</div>
                <div class="actions">
                  <el-time-picker v-model="form.send_window_start" value-format="HH:mm" format="HH:mm" :placeholder="t('admin.settings.windowStart')" style="width: 115px" />
                  <span class="muted small">{{ t('admin.settings.windowTo') }}</span>
                  <el-time-picker v-model="form.send_window_end" value-format="HH:mm" format="HH:mm" :placeholder="t('admin.settings.windowEnd')" style="width: 115px" />
                </div>
              </div>
              <div class="row-between">
                <div>
                  <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.workdaysOnly') }}</div>
                  <div class="small muted">周六、周日自动顺延到工作日</div>
                </div>
                <el-switch v-model="form.workdays_only" :aria-label="t('admin.settings.workdaysOnly')" active-value="1" inactive-value="0" />
              </div>
            </template>
            <div class="hint-box">
              通道整体异常时，引擎会自动切换到下一个可用通道继续发送，无需人工干预。
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head"><h2>{{ t('admin.settings.engine') }}</h2></div>
          <div class="card-pad">
            <div class="stack">
              <div class="row-between small">
                <span class="muted">{{ t('admin.monitor.engineState') }}</span>
                <span><span class="dot ok"></span>运行中（每 1.5 秒轮询）</span>
              </div>
              <div class="row-between small">
                <span class="muted">{{ t('admin.settings.batchConcurrency') }}</span>
                <span>20 条 / 批 · 并发 8</span>
              </div>
              <div class="row-between small">
                <span class="muted">{{ t('admin.settings.billingMode') }}</span>
                <span>按成功条数扣费，失败不计费</span>
              </div>
              <div class="row-between small">
                <span class="muted">{{ t('admin.settings.lowBalanceRule') }}</span>
                <span>自动暂停任务并记录原因</span>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h2>{{ t('admin.settings.loginSecurity') }}</h2>
            <span class="sub">{{ t('admin.settings.loginSecuritySub') }}</span>
          </div>
          <div class="card-pad stack">
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.loginCaptcha') }}</div>
                <div class="small muted">连续密码错误达到阈值后，登录需输入图形验证码</div>
              </div>
              <el-switch v-model="form.login_captcha_enabled" :aria-label="t('admin.settings.loginCaptcha')" active-value="1" inactive-value="0" />
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.captchaThreshold') }}</div>
                <div class="small muted">达到该次数后下一次登录开始要求验证码</div>
              </div>
              <el-input v-model.number="form.login_captcha_after" :aria-label="t('admin.settings.captchaThreshold')" type="number" style="width: 130px">
                <template #append>{{ t('admin.settings.timesUnit') }}</template>
              </el-input>
            </div>
            <div class="soft-divider"></div>
            <el-form-item :label="t('admin.settings.ipWhitelist')" label-width="130px" style="margin-bottom: 0">
              <el-input
                v-model="form.admin_ip_whitelist"
                :placeholder="t('admin.settings.ipWhitelistPlaceholder')"
              />
              <div class="small muted" style="margin-top: 6px">
                配置后，平台管理员仅能通过这些 IP 访问管理端接口（本地调试可填 127.0.0.1）
              </div>
            </el-form-item>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h2>{{ t('admin.settings.alertNotify') }}</h2>
            <span class="sub">{{ t('admin.settings.alertNotifySub') }}</span>
          </div>
          <div class="card-pad stack">
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.alertSwitch') }}</div>
                <div class="small muted">关闭后仍记录告警，但不向 Webhook 推送</div>
              </div>
              <el-switch v-model="form.alert_enabled" :aria-label="t('admin.settings.alertSwitch')" active-value="1" inactive-value="0" />
            </div>
            <div class="soft-divider"></div>
            <el-form-item label="Webhook" label-width="110px" style="margin-bottom: 0">
              <el-input v-model="form.alert_webhook_url" :placeholder="t('admin.settings.webhookPlaceholder')" />
              <div class="small muted" style="margin-top: 6px">
                系统以 POST JSON（title、content、level、source、time）推送，超时 5 秒，推送结果记录在告警中心
              </div>
            </el-form-item>
            <div class="actions">
              <el-button :loading="testing" @click="sendTestAlert">{{ t('admin.alerts.sendTest') }}</el-button>
              <span class="small muted">修改配置后请先保存设置再测试</span>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h2>{{ t('admin.settings.mailService') }}</h2>
            <span class="sub">{{ t('admin.settings.mailServiceSub') }}</span>
          </div>
          <div class="card-pad stack">
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.mailSwitch') }}</div>
                <div class="small muted">关闭后所有业务均不发送邮件，仅记录 skipped 日志</div>
              </div>
              <el-switch v-model="form.email_enabled" :aria-label="t('admin.settings.mailSwitch')" active-value="1" inactive-value="0" />
            </div>
            <div class="soft-divider"></div>
            <el-form label-width="110px" style="margin-bottom: 0">
              <el-form-item :label="t('admin.settings.smtpHost')">
                <el-input v-model="form.smtp_host" placeholder="smtp.example.com" />
              </el-form-item>
              <el-form-item :label="t('admin.settings.smtpPort')">
                <el-input v-model.number="form.smtp_port" type="number" style="width: 160px" />
                <span class="small muted" style="margin-left: 10px">SSL 常用 465，明文（STARTTLS）常用 587 / 25</span>
              </el-form-item>
              <el-form-item :label="t('admin.settings.smtpUser')">
                <el-input v-model="form.smtp_user" :placeholder="t('admin.settings.smtpUserPlaceholder')" />
              </el-form-item>
              <el-form-item :label="t('admin.settings.smtpPassword')">
                <el-input v-model="form.smtp_password" type="password" show-password :placeholder="t('admin.settings.smtpPasswordPlaceholder')" />
              </el-form-item>
              <el-form-item :label="t('admin.settings.smtpFrom')">
                <el-input v-model="form.smtp_from" :placeholder="t('admin.settings.smtpFromPlaceholder')" />
              </el-form-item>
              <el-form-item :label="t('admin.settings.smtpSsl')">
                <el-switch v-model="form.smtp_ssl" :aria-label="t('admin.settings.smtpSsl')" active-value="1" inactive-value="0" />
                <span class="small muted" style="margin-left: 10px">关闭后使用明文 SMTP 连接</span>
              </el-form-item>
              <el-form-item :label="t('admin.settings.alertRecipient')">
                <el-input v-model="form.alert_email" :placeholder="t('admin.settings.alertRecipientPlaceholder')" />
              </el-form-item>
            </el-form>
            <div class="soft-divider"></div>
            <div class="actions">
              <el-input v-model="emailTestTo" :placeholder="t('admin.settings.testMailPlaceholder')" style="width: 280px" />
              <el-button :loading="emailTesting" @click="sendTestEmail">{{ t('admin.settings.sendTestMail') }}</el-button>
              <span class="small muted">修改配置后请先保存设置再测试</span>
            </div>
            <div class="hint-box">
              邮件按当前配置实时发送，失败仅记录日志，不影响短信发送与计费流程。
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h2>{{ t('admin.settings.botNotify') }}</h2>
            <span class="sub">{{ t('admin.settings.botNotifySub') }}</span>
          </div>
          <div class="card-pad stack">
            <el-form label-width="110px" style="margin-bottom: 0">
              <el-form-item :label="t('admin.settings.wecomWebhook')">
                <el-input
                  v-model="form.wecom_webhook_url"
                  placeholder="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=..."
                />
                <div class="small muted" style="margin-top: 6px">
                  企业微信群机器人地址，留空则不推送；消息以 markdown 发送
                </div>
              </el-form-item>
              <el-form-item :label="t('admin.settings.dingtalkWebhook')">
                <el-input
                  v-model="form.dingtalk_webhook_url"
                  placeholder="https://oapi.dingtalk.com/robot/send?access_token=..."
                />
                <div class="small muted" style="margin-top: 6px">
                  钉钉群机器人地址，安全设置选择「加签」时需同时填写下方密钥
                </div>
              </el-form-item>
              <el-form-item :label="t('admin.settings.dingtalkSecret')">
                <el-input v-model="form.dingtalk_secret" :placeholder="t('admin.settings.dingtalkSecretPlaceholder')" />
                <div class="small muted" style="margin-top: 6px">
                  填写后按钉钉规则用 HMAC-SHA256 计算 timestamp + sign 并拼接到请求地址
                </div>
              </el-form-item>
            </el-form>
            <div class="actions">
              <el-button :loading="notifyTesting === 'wecom'" @click="sendTestNotify('wecom')">{{ t('admin.settings.testWecom') }}</el-button>
              <el-button :loading="notifyTesting === 'dingtalk'" @click="sendTestNotify('dingtalk')">{{ t('admin.settings.testDingtalk') }}</el-button>
              <span class="small muted">修改配置后请先保存设置再测试</span>
            </div>
            <div class="hint-box">
              配置后平台告警会并行推送到企业微信 / 钉钉，报表订阅也可选择这两个通道；推送超时 5 秒，失败仅记录日志。
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h2>{{ t('admin.settings.dataMaintenance') }}</h2>
            <span class="sub">{{ t('admin.settings.dataMaintenanceSub') }}</span>
          </div>
          <div class="card-pad stack">
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.retentionMessage') }}</div>
                <div class="small muted">仅清理已成功/失败/送达的明细，待发送记录不受影响</div>
              </div>
              <el-input v-model.number="form.message_retention_days" :aria-label="t('admin.settings.retentionMessage')" type="number" style="width: 130px">
                <template #append>{{ t('admin.settings.dayUnit') }}</template>
              </el-input>
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.retentionApiLog') }}</div>
                <div class="small muted">开放接口调用记录，用于审计与核对</div>
              </div>
              <el-input v-model.number="form.api_log_retention_days" :aria-label="t('admin.settings.retentionApiLog')" type="number" style="width: 130px">
                <template #append>{{ t('admin.settings.dayUnit') }}</template>
              </el-input>
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.retentionOperationLog') }}</div>
                <div class="small muted">企业端与管理端的操作审计记录</div>
              </div>
              <el-input v-model.number="form.operation_log_retention_days" :aria-label="t('admin.settings.retentionOperationLog')" type="number" style="width: 130px">
                <template #append>{{ t('admin.settings.dayUnit') }}</template>
              </el-input>
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('admin.settings.autoCleanup') }}</div>
                <div class="small muted">发送引擎每天按上述策略自动执行一次</div>
              </div>
              <el-switch v-model="form.auto_cleanup_enabled" :aria-label="t('admin.settings.autoCleanup')" active-value="1" inactive-value="0" />
            </div>
            <div class="hint-box">
              当前可清理：短信明细 {{ maintenance?.expired?.messages || 0 }} 条 · 接口日志
              {{ maintenance?.expired?.api_logs || 0 }} 条 · 操作日志 {{ maintenance?.expired?.operation_logs || 0 }} 条；
              现有数据量：{{ maintenance?.totals?.messages || 0 }} / {{ maintenance?.totals?.api_logs || 0 }} /
              {{ maintenance?.totals?.operation_logs || 0 }}
              <div style="margin-top: 8px">
                <el-button size="small" type="danger" plain @click="cleanupHistory">{{ t('admin.settings.cleanupNow') }}</el-button>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head"><h2>{{ t('admin.settings.broadcast') }}</h2></div>
          <div class="card-pad stack">
            <el-input v-model="broadcast.title" :placeholder="t('admin.settings.broadcastTitlePlaceholder')" maxlength="100" />
            <el-input
              v-model="broadcast.content"
              type="textarea"
              :rows="3"
              :placeholder="t('admin.settings.broadcastContentPlaceholder')"
            />
            <el-button type="primary" :loading="broadcasting" @click="sendBroadcast">{{ t('admin.settings.broadcastAll') }}</el-button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

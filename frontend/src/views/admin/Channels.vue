<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'

const { t } = useI18n()
const channels = ref([])
const providers = ref([])
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const testing = ref(false)

const form = reactive({ id: null, name: '', provider: 'mock', status: 'enabled', is_default: false, remark: '', config: {} })

const currentProvider = computed(() => providers.value.find((i) => i.code === form.provider))

async function load() {
  loading.value = true
  try {
    const [list, meta, stats] = await Promise.all([
      http.get('/admin/channels'),
      http.get('/admin/channels/providers'),
      http.get('/admin/channels/stats')
    ])
    const statsMap = Object.fromEntries((stats || []).map((item) => [item.id, item.stats]))
    channels.value = list.map((item) => ({ ...item, stats: statsMap[item.id] }))
    providers.value = meta
  } finally {
    loading.value = false
  }
}

function applyDefaults() {
  const provider = currentProvider.value
  const config = {}
  for (const field of provider?.fields || []) {
    config[field.key] = field.default ?? ''
  }
  form.config = config
}

function onProviderChange() {
  applyDefaults()
}

function openCreate() {
  Object.assign(form, { id: null, name: '', provider: 'mock', status: 'enabled', is_default: !channels.value.length, remark: '' })
  applyDefaults()
  form.name = ''
  dialog.value = true
}

function openEdit(row) {
  Object.assign(form, {
    id: row.id,
    name: row.name,
    provider: row.provider,
    status: row.status,
    is_default: row.is_default,
    remark: row.remark,
    config: { ...row.config }
  })
  dialog.value = true
}

async function save() {
  if (!form.name.trim()) return ElMessage.warning('请填写通道名称')
  saving.value = true
  try {
    if (form.id) await http.put(`/admin/channels/${form.id}`, form)
    else await http.post('/admin/channels', form)
    ElMessage.success('通道已保存')
    dialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

async function remove(row) {
  await ElMessageBox.confirm(`确定删除通道「${row.name}」吗？`, '删除通道', { type: 'warning' })
  await http.delete(`/admin/channels/${row.id}`)
  ElMessage.success('已删除')
  load()
}

async function test(row) {
  const { value } = await ElMessageBox.prompt('请输入接收测试短信的手机号', '通道连通性测试', {
    inputValue: '13800000000',
    inputPattern: /^1[3-9]\d{9}$/,
    inputErrorMessage: '手机号格式不正确'
  })
  testing.value = true
  try {
    const res = await http.post(`/admin/channels/${row.id}/test`, { phone: value })
    if (res.success) ElMessage.success(`测试成功，回执号：${res.provider_msg_id || '—'}`)
    else ElMessage.error(`测试失败：${res.error_msg}`)
  } finally {
    testing.value = false
  }
}

function providerName(code) {
  return providers.value.find((i) => i.code === code)?.name || code
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.channels.title') }}</h1>
        <p>{{ t('admin.channels.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button type="primary" @click="openCreate"><el-icon style="margin-right: 4px"><Plus /></el-icon>{{ t('admin.channels.create') }}</el-button>
      </div>
    </div>

    <div class="hint-box" style="margin-bottom: 16px">
      {{ t('admin.channels.hint') }}
    </div>

    <div v-loading="loading" class="channel-grid">
      <div v-for="row in channels" :key="row.id" class="card channel-card">
        <div class="row-between">
          <div class="row" style="gap: 10px">
            <span class="channel-icon"><el-icon><Connection /></el-icon></span>
            <div>
              <div style="font-weight: 600">{{ row.name }}</div>
              <div class="small muted">{{ providerName(row.provider) }}</div>
            </div>
          </div>
          <el-tag
            :type="row.status === 'enabled' ? 'success' : row.disabled_reason ? 'danger' : 'info'"
            size="small"
            effect="light"
          >
            {{ row.status === 'enabled' ? t('status.channel.enabled') : row.disabled_reason ? t('status.channel.broken') : t('status.channel.disabled') }}
          </el-tag>
        </div>
        <div class="channel-meta">
          <span v-if="row.is_default" class="chip blue">{{ t('admin.channels.defaultChip') }}</span>
          <!-- 通道归属：空为企业列表外的平台级通道，否则显示归属企业名 -->
          <span class="chip">{{ row.enterprise_id ? `${t('admin.channels.enterpriseChip')}·${row.enterprise_name || row.enterprise_id}` : t('admin.channels.platformChip') }}</span>
          <span class="chip">{{ row.config?.sign_name || row.config?.template_code || row.provider }}</span>
          <span class="chip">{{ t('admin.channels.successRateParam', { value: row.config?.success_rate ?? '—' }) }}</span>
        </div>
        <div class="channel-stats">
          <div>
            <span class="small muted">{{ t('admin.channels.statDays', { n: row.stats?.days || 7 }) }}</span>
            <b>{{ row.stats?.total ?? 0 }}</b>
          </div>
          <div>
            <span class="small muted">{{ t('admin.channels.statRate') }}</span>
            <b>{{ row.stats?.rate ?? 0 }}%</b>
          </div>
          <div>
            <span class="small muted">{{ t('admin.channels.statDeliver') }}</span>
            <b>{{ row.stats?.deliver_rate ?? 0 }}%</b>
          </div>
        </div>
        <div v-if="row.disabled_reason" class="breaker-tip">
          <el-icon><WarningFilled /></el-icon>
          <span>{{ row.disabled_reason }}</span>
        </div>
        <div v-else-if="row.stats?.last_error" class="small muted" style="margin-bottom: 6px">
          {{ t('admin.channels.lastError', { msg: row.stats.last_error }) }}
        </div>
        <div class="small muted" style="min-height: 34px">{{ row.remark || t('admin.channels.noRemark') }}</div>
        <div class="soft-divider" style="margin: 10px 0"></div>
        <div class="row" style="gap: 6px">
          <el-button size="small" @click="openEdit(row)">{{ t('admin.channels.configure') }}</el-button>
          <el-button size="small" :loading="testing" @click="test(row)">{{ t('admin.channels.testSend') }}</el-button>
          <el-button size="small" type="danger" plain @click="remove(row)">{{ t('common.delete') }}</el-button>
        </div>
      </div>
      <div v-if="!channels.length && !loading" class="card card-pad empty" style="grid-column: 1 / -1">
        {{ t('admin.channels.empty') }}
      </div>
    </div>

    <el-dialog v-model="dialog" :title="form.id ? t('admin.channels.editTitle') : t('admin.channels.createTitle')" width="620px">
      <el-form label-width="110px">
        <el-form-item :label="t('admin.channels.formName')">
          <el-input v-model="form.name" :placeholder="t('admin.channels.namePlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('admin.channels.formProvider')">
          <el-select v-model="form.provider" style="width: 100%" @change="onProviderChange">
            <el-option v-for="item in providers" :key="item.code" :label="item.name" :value="item.code" />
          </el-select>
          <div class="small muted" style="margin-top: 4px">{{ currentProvider?.description }}</div>
        </el-form-item>
        <div class="small muted" style="margin: -6px 0 12px 110px">{{ t('admin.channels.maskedHint') }}</div>
        <el-form-item v-for="field in currentProvider?.fields || []" :key="field.key" :label="field.label">
          <el-select
            v-if="field.type === 'select'"
            v-model="form.config[field.key]"
            style="width: 100%"
            :placeholder="field.placeholder"
          >
            <el-option v-for="opt in field.options || []" :key="opt" :label="opt" :value="opt" />
          </el-select>
          <el-input
            v-else-if="field.type === 'textarea'"
            v-model="form.config[field.key]"
            type="textarea"
            :rows="4"
            :placeholder="field.default"
          />
          <el-input
            v-else
            v-model="form.config[field.key]"
            :type="field.type === 'password' ? 'password' : field.type === 'number' ? 'number' : 'text'"
            :show-password="field.type === 'password'"
            :placeholder="field.placeholder || (field.default !== undefined ? String(field.default) : '')"
          />
          <div v-if="field.help" class="small muted" style="margin-top: 4px">{{ field.help }}</div>
        </el-form-item>
        <el-form-item :label="t('admin.channels.formStatus')">
          <el-switch v-model="form.status" active-value="enabled" inactive-value="disabled" :active-text="t('common.enable')" :inactive-text="t('common.disable')" />
        </el-form-item>
        <el-form-item :label="t('admin.channels.formDefault')">
          <el-switch v-model="form.is_default" />
        </el-form-item>
        <el-form-item :label="t('admin.channels.formRemark')">
          <el-input v-model="form.remark" :placeholder="t('common.optional')" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('admin.channels.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.channel-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 16px;
}

.channel-card {
  padding: 18px 18px 16px;
}

.channel-icon {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: var(--brand-soft);
  color: var(--brand);
  display: grid;
  place-items: center;
  font-size: 17px;
}

.channel-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 14px 0 10px;
}

.channel-stats {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
  background: var(--panel-bg-soft);
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 10px 12px;
  margin-bottom: 10px;
}

.channel-stats div {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.channel-stats b {
  font-size: 14px;
}

.breaker-tip {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: #e11d48;
  background: #fff1f2;
  border: 1px solid #ffd7dd;
  border-radius: 8px;
  padding: 7px 10px;
  margin-bottom: 8px;
}
</style>

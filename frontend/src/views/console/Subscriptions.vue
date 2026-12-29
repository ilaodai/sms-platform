<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'

const { t } = useI18n()
const rows = ref([])
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const testingId = ref(null)
const editingId = ref(null)
const formRef = ref()

// 周期、星期与推送方式文案走 i18n，value 为后端枚举，保持不变
const frequencies = [
  { value: 'daily', labelKey: 'console.subscriptions.freqDaily' },
  { value: 'weekly', labelKey: 'console.subscriptions.freqWeekly' },
  { value: 'monthly', labelKey: 'console.subscriptions.freqMonthly' }
]

const weekdays = [
  { value: 1, labelKey: 'common.weekdays.mon' },
  { value: 2, labelKey: 'common.weekdays.tue' },
  { value: 3, labelKey: 'common.weekdays.wed' },
  { value: 4, labelKey: 'common.weekdays.thu' },
  { value: 5, labelKey: 'common.weekdays.fri' },
  { value: 6, labelKey: 'common.weekdays.sat' },
  { value: 7, labelKey: 'common.weekdays.sun' }
]

const channelOptions = [
  { value: 'station', labelKey: 'console.subscriptions.channelStation' },
  { value: 'email', labelKey: 'console.subscriptions.channelEmail' },
  { value: 'webhook', labelKey: 'console.subscriptions.channelWebhook' },
  { value: 'wecom', labelKey: 'console.subscriptions.channelWecom' },
  { value: 'dingtalk', labelKey: 'console.subscriptions.channelDingtalk' }
]

/** 星期文案：列表「周期」列按 weekday 序号取对应语言 */
function weekdayText(day) {
  const item = weekdays.find((i) => i.value === day)
  return item ? t(item.labelKey) : ''
}

const form = reactive({
  name: '',
  frequency: 'daily',
  run_time: '09:00',
  weekday: 1,
  month_day: 1,
  webhook_url: '',
  email: '',
  channels: ['station'],
  attach_excel: false,
  enabled: true
})

const rules = {
  name: [{ required: true, message: '请输入订阅名称', trigger: 'blur' }],
  run_time: [{ required: true, message: '请选择执行时间', trigger: 'change' }]
}

async function load() {
  loading.value = true
  try {
    const data = await http.get('/console/subscriptions')
    rows.value = data.items || []
  } finally {
    loading.value = false
  }
}

function resetForm() {
  Object.assign(form, {
    name: '',
    frequency: 'daily',
    run_time: '09:00',
    weekday: 1,
    month_day: 1,
    webhook_url: '',
    email: '',
    channels: ['station'],
    attach_excel: false,
    enabled: true
  })
}

function openCreate() {
  editingId.value = null
  resetForm()
  dialog.value = true
}

function openEdit(row) {
  editingId.value = row.id
  Object.assign(form, {
    name: row.name,
    frequency: row.frequency,
    run_time: row.run_time,
    weekday: row.weekday,
    month_day: row.month_day,
    webhook_url: row.webhook_url,
    email: row.email || '',
    // 兼容旧数据：未记录通道时按邮箱 / Webhook 是否填写回填
    channels:
      Array.isArray(row.channels) && row.channels.length
        ? [...row.channels]
        : ['station', ...(row.webhook_url ? ['webhook'] : []), ...(row.email ? ['email'] : [])],
    attach_excel: !!row.attach_excel,
    enabled: row.enabled
  })
  dialog.value = true
}

async function save() {
  await formRef.value.validate()
  if (!form.channels.length) return ElMessage.warning('请至少选择一种推送方式')
  saving.value = true
  const payload = {
    name: form.name,
    frequency: form.frequency,
    run_time: form.run_time,
    weekday: form.weekday,
    month_day: form.month_day,
    webhook_url: form.webhook_url,
    email: form.email,
    channels: form.channels,
    attach_excel: form.attach_excel,
    enabled: form.enabled
  }
  try {
    if (editingId.value) {
      await http.put(`/console/subscriptions/${editingId.value}`, payload)
      ElMessage.success('订阅已更新')
    } else {
      await http.post('/console/subscriptions', payload)
      ElMessage.success('订阅已创建')
    }
    dialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

async function toggle(row) {
  await http.post(`/console/subscriptions/${row.id}/toggle`)
  ElMessage.success(row.enabled ? '已停用' : '已启用')
  load()
}

async function testPush(row) {
  testingId.value = row.id
  try {
    const data = await http.post(`/console/subscriptions/${row.id}/test`)
    ElMessage.success(`已生成${data.period?.label || ''}摘要：发送 ${data.total} 条，成功 ${data.success} 条`)
  } finally {
    testingId.value = null
  }
}

async function remove(row) {
  await ElMessageBox.confirm(`确定删除报表订阅「${row.name}」？`, '删除确认', { type: 'warning' })
  await http.delete(`/console/subscriptions/${row.id}`)
  ElMessage.success('已删除')
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.subscriptions.title') }}</h1>
        <p>{{ t('console.subscriptions.subtitle') }}</p>
      </div>
      <el-button type="primary" @click="openCreate">{{ t('console.subscriptions.create') }}</el-button>
    </div>

    <div class="table-card">
      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="name" :label="t('console.subscriptions.colName')" min-width="150" show-overflow-tooltip />
        <el-table-column :label="t('console.subscriptions.colCycle')" width="170">
          <template #default="{ row }">
            <span>{{ row.frequency_label }}</span>
            <span class="small muted" style="margin-left: 6px">
              {{ row.frequency === 'weekly' ? weekdayText(row.weekday) : '' }}
              {{ row.frequency === 'monthly' ? t('console.subscriptions.monthDay', { n: row.month_day }) : '' }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="run_time" :label="t('console.subscriptions.colRunTime')" width="100" />
        <el-table-column :label="t('console.subscriptions.colChannels')" width="200">
          <template #default="{ row }">
            <el-tag size="small" :type="row.channels.length > 1 ? 'success' : 'info'" effect="light">{{ row.push_type }}</el-tag>
            <div v-if="row.webhook_url" class="small muted ellipsis">{{ row.webhook_url }}</div>
            <div v-if="row.email" class="small muted ellipsis">{{ row.email }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.subscriptions.colLastRun')" width="150">
          <template #default="{ row }">
            <span v-if="row.last_run_at">{{ row.last_run_at }}</span>
            <span v-else class="small muted">{{ t('console.subscriptions.notPushed') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.subscriptions.colAttachment')" width="90">
          <template #default="{ row }">
            <el-tag v-if="row.attach_excel" size="small" type="warning" effect="light">Excel</el-tag>
            <span v-else class="small muted">{{ t('console.subscriptions.noneText') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.subscriptions.colNextRun')" width="150">
          <template #default="{ row }">
            <span v-if="row.next_run_at">{{ row.next_run_at }}</span>
            <span v-else class="small muted">{{ t('status.toggle.off') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="90">
          <template #default="{ row }">
            <el-tag :type="row.enabled ? 'success' : 'info'" size="small">{{ row.enabled ? t('status.toggle.on') : t('status.toggle.off') }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="230" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" :loading="testingId === row.id" @click="testPush(row)">{{ t('console.subscriptions.runNow') }}</el-button>
            <el-button link type="primary" size="small" @click="toggle(row)">{{ row.enabled ? t('common.disable') : t('common.enable') }}</el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">{{ t('common.edit') }}</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">{{ t('common.delete') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.subscriptions.empty') }}</div></template>
      </el-table>
    </div>

    <el-dialog v-model="dialog" :title="editingId ? t('console.subscriptions.editTitle') : t('console.subscriptions.createTitle')" width="560px">
      <el-form ref="formRef" :model="form" :rules="rules" label-width="96px">
        <el-form-item :label="t('console.subscriptions.colName')" prop="name">
          <el-input v-model="form.name" :placeholder="t('console.subscriptions.namePlaceholder')" maxlength="60" />
        </el-form-item>
        <el-form-item :label="t('console.subscriptions.formFrequency')">
          <el-select v-model="form.frequency" style="width: 160px">
            <el-option v-for="item in frequencies" :key="item.value" :label="t(item.labelKey)" :value="item.value" />
          </el-select>
          <el-select v-if="form.frequency === 'weekly'" v-model="form.weekday" style="width: 110px; margin-left: 8px">
            <el-option v-for="item in weekdays" :key="item.value" :label="t(item.labelKey)" :value="item.value" />
          </el-select>
          <el-input
            v-if="form.frequency === 'monthly'"
            v-model.number="form.month_day"
            type="number"
            :min="1"
            :max="28"
            style="width: 110px; margin-left: 8px"
          >
            <template #append>{{ t('console.schedules.daySuffix') }}</template>
          </el-input>
        </el-form-item>
        <el-form-item :label="t('console.subscriptions.colRunTime')" prop="run_time">
          <el-time-picker
            v-model="form.run_time"
            value-format="HH:mm"
            format="HH:mm"
            :placeholder="t('console.subscriptions.timePlaceholder')"
            style="width: 130px"
          />
          <span class="small muted" style="margin-left: 8px">{{ t('console.subscriptions.calendarHint') }}</span>
        </el-form-item>
        <el-form-item :label="t('console.subscriptions.formChannels')">
          <el-checkbox-group v-model="form.channels">
            <el-checkbox v-for="item in channelOptions" :key="item.value" :value="item.value">
              {{ t(item.labelKey) }}
            </el-checkbox>
          </el-checkbox-group>
          <div class="small muted">{{ t('console.subscriptions.channelHint') }}</div>
        </el-form-item>
        <el-form-item v-if="form.channels.includes('webhook')" label="Webhook">
          <el-input v-model="form.webhook_url" :placeholder="t('console.subscriptions.webhookPlaceholder')" maxlength="300" />
          <div class="small muted">{{ t('console.subscriptions.webhookHint') }}</div>
        </el-form-item>
        <el-form-item v-if="form.channels.includes('email')" :label="t('console.subscriptions.formEmail')">
          <el-input v-model="form.email" :placeholder="t('console.subscriptions.emailPlaceholder')" maxlength="100" />
          <div class="small muted">{{ t('console.subscriptions.emailHint') }}</div>
        </el-form-item>
        <el-form-item :label="t('console.subscriptions.formExcel')">
          <el-switch v-model="form.attach_excel" />
          <span class="small muted" style="margin-left: 8px">
            {{ t('console.subscriptions.excelHint') }}
          </span>
        </el-form-item>
        <el-form-item :label="t('common.enable')">
          <el-switch v-model="form.enabled" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.ellipsis {
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>

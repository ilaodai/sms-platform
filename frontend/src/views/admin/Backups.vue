<script setup>
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'

const { t } = useI18n()
const data = ref({ items: [], retention: 14, backup_dir: '', database: 'sqlite', last_backup_at: '' })
const loading = ref(false)
const running = ref(false)
// 行内操作中的文件名：同一时间只允许一个行内操作，避免并发点击
const busy = ref('')
const drillVisible = ref(false)
const drillResult = ref(null)

const rows = computed(() => data.value.items || [])

function reasonLabel(reason) {
  if (reason === 'manual') return t('admin.backups.reasonManual')
  if (reason === 'daily') return t('admin.backups.reasonDaily')
  return reason || t('admin.backups.unknownReason')
}

function sizeText(bytes) {
  const value = Number(bytes) || 0
  if (value >= 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`
  if (value >= 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${value} B`
}

// 行数来源为备份文件内的实际统计，逐表展示便于人工比对
function rowsFoot(tables) {
  const source = tables || {}
  return t('admin.backups.rowsFoot', {
    users: source.users || 0,
    enterprises: source.enterprises || 0,
    members: source.members || 0,
    campaigns: source.campaigns || 0,
    sms: source.sms_messages || 0,
    tx: source.transactions || 0,
    logs: source.operation_logs || 0
  })
}

async function load() {
  loading.value = true
  try {
    data.value = await http.get('/admin/backups')
  } finally {
    loading.value = false
  }
}

async function runNow() {
  running.value = true
  try {
    const result = await http.post('/admin/backups/run')
    ElMessage.success(t('admin.backups.runSuccess', { name: result.name, rows: result.rows }))
    await load()
  } finally {
    running.value = false
  }
}

async function verify(row) {
  busy.value = row.name
  try {
    const result = await http.post(`/admin/backups/${row.name}/verify`)
    ElMessage.success(t('admin.backups.verifySuccess', { rows: result.rows, ms: result.duration_ms }))
    await load()
  } finally {
    busy.value = ''
  }
}

async function drill(row) {
  busy.value = row.name
  try {
    drillResult.value = await http.post(`/admin/backups/${row.name}/restore-drill`)
    drillVisible.value = true
  } finally {
    busy.value = ''
  }
}

async function remove(row) {
  await ElMessageBox.confirm(
    t('admin.backups.deleteConfirm', { name: row.name }),
    t('admin.backups.deleteTitle'),
    { type: 'warning', confirmButtonText: t('common.confirm'), cancelButtonText: t('common.cancel') }
  )
  busy.value = row.name
  try {
    await http.delete(`/admin/backups/${row.name}`)
    ElMessage.success(t('admin.backups.deleteSuccess'))
    await load()
  } finally {
    busy.value = ''
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h1>{{ t('admin.backups.title') }}</h1>
        <p>{{ t('admin.backups.subtitle') }}</p>
      </div>
      <div class="actions">
        <span class="small muted">
          {{ t('admin.backups.lastBackup') }}{{ data.last_backup_at || t('admin.backups.neverBackup') }}
        </span>
        <el-button type="primary" :loading="running" @click="runNow">
          <el-icon style="margin-right: 4px"><Plus /></el-icon>{{ t('admin.backups.runNow') }}
        </el-button>
      </div>
    </div>

    <el-alert
      type="info"
      :closable="false"
      show-icon
      style="margin-bottom: 16px"
    >
      <template #title>{{ t('admin.backups.retentionNotice', { n: data.retention || 14 }) }}</template>
      <div class="small muted">{{ t('admin.backups.backupDir') }}：{{ data.backup_dir || '—' }}</div>
    </el-alert>

    <div class="table-card">
      <div class="table-toolbar">
        <span class="chip blue">{{ data.database === 'postgresql' ? 'PostgreSQL' : 'SQLite' }}</span>
        <div class="grow"></div>
        <span class="small muted">{{ t('admin.backups.totalCount', { n: rows.length }) }}</span>
        <el-button :loading="loading" @click="load">{{ t('common.refresh') }}</el-button>
      </div>

      <el-table :data="rows" style="width: 100%">
        <el-table-column prop="created_at" :label="t('admin.backups.colTime')" width="180" />
        <el-table-column :label="t('admin.backups.colName')" min-width="250" show-overflow-tooltip>
          <template #default="{ row }"><b>{{ row.name }}</b></template>
        </el-table-column>
        <el-table-column :label="t('admin.backups.colReason')" width="110">
          <template #default="{ row }">
            <el-tag :type="row.reason === 'daily' ? 'success' : 'info'" size="small" effect="plain">
              {{ reasonLabel(row.reason) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.backups.colSize')" width="110">
          <template #default="{ row }">{{ sizeText(row.size) }}</template>
        </el-table-column>
        <el-table-column :label="t('admin.backups.colRows')" min-width="230">
          <template #default="{ row }">
            <template v-if="row.verified">
              <b>{{ row.rows }}</b>
              <div class="small muted">{{ rowsFoot(row.tables) }}</div>
            </template>
            <span v-else class="small muted">—</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.backups.colStatus')" width="120">
          <template #default="{ row }">
            <el-tag :type="row.verified ? 'success' : 'info'" size="small" effect="light">
              {{ row.verified ? t('admin.backups.verified') : t('admin.backups.unverified') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.backups.colAction')" width="230" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" :loading="busy === row.name" @click="verify(row)">
              {{ t('admin.backups.verify') }}
            </el-button>
            <el-button link type="primary" :disabled="!!busy" @click="drill(row)">
              {{ t('admin.backups.drill') }}
            </el-button>
            <el-button link type="danger" :disabled="!!busy" @click="remove(row)">
              {{ t('admin.backups.delete') }}
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty">{{ t('admin.backups.empty') }}</div>
        </template>
      </el-table>
    </div>

    <el-dialog v-model="drillVisible" :title="t('admin.backups.drillTitle')" width="560px">
      <template v-if="drillResult">
        <p class="small muted">{{ t('admin.backups.drillIntro', { name: drillResult.name }) }}</p>
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item :label="t('admin.backups.drillFile')">{{ drillResult.name }}</el-descriptions-item>
          <el-descriptions-item :label="t('admin.backups.drillIntegrity')">
            {{ drillResult.integrity || '—' }}
          </el-descriptions-item>
          <el-descriptions-item :label="t('admin.backups.drillRows')">{{ drillResult.rows }}</el-descriptions-item>
          <el-descriptions-item :label="t('admin.backups.drillMembers')">
            {{ drillResult.samples?.members ?? '—' }}
          </el-descriptions-item>
          <el-descriptions-item :label="t('admin.backups.drillLastSms')">
            <span v-if="drillResult.samples?.last_message">
              #{{ drillResult.samples.last_message.id }} {{ drillResult.samples.last_message.phone }}
              （{{ drillResult.samples.last_message.status }}）
            </span>
            <span v-else class="muted">{{ t('admin.backups.drillNoSms') }}</span>
          </el-descriptions-item>
          <el-descriptions-item :label="t('admin.backups.drillDuration')">{{ drillResult.duration_ms }} ms</el-descriptions-item>
        </el-descriptions>
        <el-alert
          style="margin-top: 12px"
          :type="drillResult.ok ? 'success' : 'error'"
          :closable="false"
          :title="drillResult.ok ? t('admin.backups.drillSuccess') : t('admin.backups.drillFailed', { reason: drillResult.error || '—' })"
        />
      </template>
      <template #footer>
        <el-button @click="drillVisible = false">{{ t('common.close') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http, { download } from '../../api'

const route = useRoute()
const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const creating = ref(false)
const range = ref([])
const query = reactive({ page: 1, size: 20, kind: 'messages', start: '', end: '' })
let timer = null

// 导出类型与状态文案走 i18n，value / 状态码保持与后端一致
const kinds = [
  { value: 'messages', labelKey: 'console.downloads.kindMessages' },
  { value: 'logs', labelKey: 'console.downloads.kindLogs' },
  { value: 'members', labelKey: 'console.downloads.kindMembers' },
  { value: 'transactions', labelKey: 'console.downloads.kindTransactions' }
]

const statusMap = {
  pending: { key: 'status.export.pending', type: 'info' },
  running: { key: 'status.export.running', type: 'warning' },
  done: { key: 'status.export.done', type: 'success' },
  failed: { key: 'status.export.failed', type: 'danger' }
}

function statusLabel(status) {
  return statusMap[status] ? t(statusMap[status].key) : status
}

async function load() {
  loading.value = true
  try {
    const data = await http.get('/console/exports', { params: { page: query.page, size: query.size } })
    rows.value = data.items || []
    total.value = data.total || 0
  } finally {
    loading.value = false
  }
}

async function create() {
  creating.value = true
  try {
    await http.post('/console/exports', {
      kind: query.kind,
      params: { start: range.value?.[0] || '', end: range.value?.[1] || '' }
    })
    ElMessage.success('导出任务已创建，生成完成后会收到站内消息')
    load()
  } finally {
    creating.value = false
  }
}

function save(row) {
  download(`/console/exports/${row.id}/download`, {}, `${row.kind_label}-${row.id}.xlsx`)
}

// 报表订阅的 Excel 附件：从消息中心带 report_file 参数跳转过来时直接下载
function downloadReportFile() {
  const name = String(route.query.report_file || '')
  if (!name) return
  download(`/console/reports/subscription-files/${name}`, {}, name)
}

async function remove(row) {
  await ElMessageBox.confirm(`确定删除这条导出记录？文件将一并清理。`, '删除确认', { type: 'warning' })
  await http.delete(`/console/exports/${row.id}`)
  ElMessage.success('已删除')
  load()
}

onMounted(() => {
  load()
  downloadReportFile()
  timer = setInterval(() => {
    if (rows.value.some((item) => item.status === 'pending' || item.status === 'running')) load()
  }, 4000)
})

// 已在下载中心时再次点击消息中的附件链接，也要触发下载
watch(() => route.query.report_file, downloadReportFile)

onUnmounted(() => timer && clearInterval(timer))
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.downloads.title') }}</h1>
        <p>{{ t('console.downloads.subtitle') }}</p>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-select v-model="query.kind" :aria-label="t('console.downloads.colKind')" style="width: 150px">
          <el-option v-for="item in kinds" :key="item.value" :label="t(item.labelKey)" :value="item.value" />
        </el-select>
        <el-date-picker
          v-model="range"
          type="daterange"
          value-format="YYYY-MM-DD"
          :start-placeholder="t('console.reports.startDate')"
          :end-placeholder="t('console.reports.endDate')"
          style="width: 240px"
        />
        <el-button type="primary" :loading="creating" @click="create">{{ t('console.downloads.createExport') }}</el-button>
        <div class="grow"></div>
        <span class="small muted">{{ t('console.logs.totalCount', { n: total }) }}</span>
        <el-button size="small" plain @click="load">{{ t('common.refresh') }}</el-button>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="kind_label" :label="t('console.downloads.colKind')" width="130" />
        <el-table-column :label="t('common.status')" width="110">
          <template #default="{ row }">
            <el-tag :type="statusMap[row.status]?.type || 'info'" size="small">
              {{ statusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.downloads.colRows')" width="110">
          <template #default="{ row }">{{ row.status === 'done' ? t('console.downloads.rowsCount', { n: row.rows }) : '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('console.downloads.colFailReason')" min-width="160">
          <template #default="{ row }"><span class="small muted">{{ row.error || '-' }}</span></template>
        </el-table-column>
        <el-table-column prop="creator" :label="t('console.downloads.colCreator')" width="100" />
        <el-table-column prop="created_at" :label="t('common.createdAt')" width="150" />
        <el-table-column prop="finished_at" :label="t('console.downloads.colFinishedAt')" width="150" />
        <el-table-column :label="t('common.actions')" width="150" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" :disabled="row.status !== 'done'" @click="save(row)">{{ t('console.downloads.download') }}</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">{{ t('common.delete') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.downloads.empty') }}</div></template>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="query.page"
          :page-size="query.size"
          :total="total"
          layout="total, prev, pager, next"
          @current-change="load"
        />
      </div>
    </div>
  </div>
</template>

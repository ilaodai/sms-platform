<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { auth } from '../../stores/auth'

const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const testing = ref(false)
const query = reactive({ page: 1, size: 20, level: '', source: '' })
// 单条删除仅超级管理员可用（后端同名校验），其余角色不展示删除按钮
const isOwner = computed(() => auth.permissions.includes('*'))

// 级别与来源的展示文案走 i18n，key 为后端枚举值
const LEVELS = {
  info: 'admin.alerts.levelInfo',
  warning: 'admin.alerts.levelWarning',
  critical: 'admin.alerts.levelCritical'
}
const SOURCES = {
  channel: 'admin.alerts.sourceChannel',
  balance: 'admin.alerts.sourceBalance',
  campaign: 'admin.alerts.sourceCampaign',
  ticket: 'admin.alerts.sourceTicket',
  system: 'admin.alerts.sourceSystem'
}

function levelType(level) {
  if (level === 'critical') return 'danger'
  if (level === 'warning') return 'warning'
  return 'info'
}

function statusType(status) {
  if (status === 'sent') return 'success'
  if (status === 'failed') return 'danger'
  return 'info'
}

function statusLabel(status) {
  if (status === 'sent') return t('admin.alerts.pushSent')
  if (status === 'failed') return t('admin.alerts.pushFailed')
  return t('admin.alerts.pushPending')
}

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.level) params.level = query.level
    if (query.source) params.source = query.source
    const data = await http.get('/admin/alerts', { params })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function search() {
  query.page = 1
  load()
}

async function sendTest() {
  testing.value = true
  try {
    const data = await http.post('/admin/alerts/test')
    ElMessage.success(data.message)
    setTimeout(load, 800)
  } finally {
    testing.value = false
  }
}

async function clearAll() {
  await ElMessageBox.confirm('将清空全部告警记录，删除后不可恢复，确定继续吗？', '清空告警记录', {
    type: 'warning',
    confirmButtonText: '确认清空'
  })
  const data = await http.delete('/admin/alerts')
  ElMessage.success(data.message)
  query.page = 1
  load()
}

// 删除单条告警：用于清理演练/测试产生的历史告警，保留真实业务告警
async function removeOne(row) {
  await ElMessageBox.confirm(
    t('admin.alerts.deleteConfirm', { title: row.title }),
    t('admin.alerts.deleteTitle'),
    { type: 'warning', confirmButtonText: t('admin.alerts.delete') }
  )
  const data = await http.delete(`/admin/alerts/${row.id}`)
  ElMessage.success(data.message)
  if (rows.value.length === 1 && query.page > 1) query.page -= 1
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.alerts.title') }}</h1>
        <p>{{ t('admin.alerts.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button :loading="testing" @click="sendTest">{{ t('admin.alerts.sendTest') }}</el-button>
        <el-button type="danger" plain @click="clearAll">{{ t('admin.alerts.clear') }}</el-button>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-select v-model="query.level" :aria-label="t('admin.alerts.colLevel')" :placeholder="t('admin.alerts.allLevels')" clearable style="width: 140px" @change="search">
          <el-option v-for="(key, value) in LEVELS" :key="value" :label="t(key)" :value="value" />
        </el-select>
        <el-select v-model="query.source" :aria-label="t('admin.alerts.colSource')" :placeholder="t('admin.alerts.allSources')" clearable style="width: 150px" @change="search">
          <el-option v-for="(key, value) in SOURCES" :key="value" :label="t(key)" :value="value" />
        </el-select>
        <div class="grow"></div>
        <span class="small muted">{{ t('admin.alerts.totalCount', { n: total }) }}</span>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('admin.alerts.colLevel')" width="95">
          <template #default="{ row }">
            <el-tag :type="levelType(row.level)" size="small" effect="light">
              {{ LEVELS[row.level] ? t(LEVELS[row.level]) : row.level }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.alerts.colSource')" width="110">
          <template #default="{ row }">{{ SOURCES[row.source] ? t(SOURCES[row.source]) : row.source }}</template>
        </el-table-column>
        <el-table-column prop="title" :label="t('admin.alerts.colTitle')" min-width="220" show-overflow-tooltip />
        <el-table-column prop="content" :label="t('admin.alerts.colContent')" min-width="320" show-overflow-tooltip />
        <el-table-column :label="t('admin.alerts.colPushStatus')" width="180">
          <template #default="{ row }">
            <el-tag :type="statusType(row.status)" size="small" effect="plain">
              {{ statusLabel(row.status) }}
            </el-tag>
            <div v-if="row.response" class="small muted" style="margin-top: 2px">{{ row.response }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" :label="t('console.logs.colTime')" width="170" />
        <el-table-column v-if="isOwner" :label="t('admin.alerts.colAction')" width="80" fixed="right">
          <template #default="{ row }">
            <el-button link type="danger" @click="removeOne(row)">{{ t('admin.alerts.delete') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('admin.alerts.empty') }}</div></template>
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

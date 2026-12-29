<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import http, { download } from '../../api'

const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const query = reactive({ page: 1, size: 20, keyword: '', start: '', end: '' })
const range = ref([])

// 完整性校验：只校验本企业日志（平台全局哈希链中属于本企业的部分）
const verifying = ref(false)
const verifyDialog = ref(false)
const verifyResult = ref(null)

function onRange(value) {
  query.start = value?.[0] || ''
  query.end = value?.[1] || ''
  query.page = 1
  load()
}

function exportLogs() {
  download(
    '/console/logs/export',
    { keyword: query.keyword, start: query.start, end: query.end },
    '操作日志.xlsx'
  )
}

async function verifyChain() {
  verifying.value = true
  try {
    const data = await http.get('/console/logs/verify')
    verifyResult.value = data
    verifyDialog.value = true
    if (data.ok) ElMessage.success(data.message || '本企业日志均校验通过')
    else ElMessage.error(data.message || '本企业日志存在异常')
    load()
  } finally {
    verifying.value = false
  }
}

const roleMap = {
  owner: 'console.logs.roleOwner',
  operator: 'console.logs.roleOperator',
  finance: 'console.logs.roleFinance',
  viewer: 'console.logs.roleViewer',
  admin: 'console.logs.roleAdmin',
  system: 'console.logs.roleSystem'
}

/** 操作人角色文案按当前语言展示，未知角色回退原值 */
function roleLabel(role) {
  return role && roleMap[role] ? t(roleMap[role]) : role || '-'
}

async function load() {
  loading.value = true
  try {
    const data = await http.get('/console/logs', { params: query })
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

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.logs.title') }}</h1>
        <p>{{ t('console.logs.subtitle') }}</p>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-input
          v-model="query.keyword"
          :placeholder="t('console.logs.searchPlaceholder')"
          clearable
          style="width: 240px"
          @keyup.enter="search"
          @clear="search"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-date-picker
          v-model="range"
          type="daterange"
          value-format="YYYY-MM-DD"
          :start-placeholder="t('console.reports.startDate')"
          :end-placeholder="t('console.reports.endDate')"
          style="width: 240px"
          @change="onRange"
        />
        <div class="grow"></div>
        <span class="small muted">{{ t('console.logs.totalCount', { n: total }) }}</span>
        <el-button size="small" :loading="verifying" @click="verifyChain">
          <el-icon style="margin-right: 4px"><Lock /></el-icon>{{ t('console.logs.verify') }}
        </el-button>
        <el-button size="small" plain @click="exportLogs">{{ t('console.logs.exportExcel') }}</el-button>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('console.logs.colActor')" width="150">
          <template #default="{ row }">
            <div style="font-weight: 600">{{ row.actor }}</div>
            <div class="small muted">{{ roleLabel(row.role) }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="action" :label="t('console.logs.colAction')" width="170" show-overflow-tooltip />
        <el-table-column prop="target" :label="t('console.logs.colTarget')" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">{{ row.target || '-' }}</template>
        </el-table-column>
        <el-table-column prop="detail" :label="t('console.logs.colDetail')" min-width="240" show-overflow-tooltip>
          <template #default="{ row }">{{ row.detail || '-' }}</template>
        </el-table-column>
        <el-table-column prop="ip" label="IP" width="130">
          <template #default="{ row }">{{ row.ip || '-' }}</template>
        </el-table-column>
        <el-table-column prop="created_at" :label="t('console.logs.colActedAt')" width="170" />
        <template #empty><div class="empty">{{ t('console.logs.empty') }}</div></template>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="query.page"
          v-model:page-size="query.size"
          :total="total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @current-change="load"
          @size-change="query.page = 1; load()"
        />
      </div>
    </div>

    <el-dialog v-model="verifyDialog" :title="t('console.logs.verifyTitle')" width="780px">
      <div v-if="verifyResult">
        <el-alert
          :type="verifyResult.ok ? 'success' : 'error'"
          :closable="false"
          show-icon
          :title="verifyResult.ok ? t('console.logs.verifyOk') : t('console.logs.verifyBad')"
        >
          <template #default>
            <div>{{ t('console.logs.verifyCount', { n: verifyResult.checked }) }}</div>
            <div v-if="verifyResult.chain_note" class="small muted">{{ verifyResult.chain_note }}</div>
          </template>
        </el-alert>

        <div v-if="!verifyResult.ok && verifyResult.broken?.length" style="margin-top: 16px">
          <el-descriptions :column="1" border size="small">
            <el-descriptions-item :label="t('console.logs.brokenId')">{{ verifyResult.broken[0].id }}</el-descriptions-item>
            <el-descriptions-item :label="t('console.logs.brokenReason')">{{ verifyResult.broken[0].reason }}</el-descriptions-item>
            <el-descriptions-item :label="t('console.logs.expectedHash')">
              <code class="small">{{ verifyResult.broken[0].expected }}</code>
            </el-descriptions-item>
            <el-descriptions-item :label="t('console.logs.actualHash')">
              <code class="small">{{ verifyResult.broken[0].actual || t('console.logs.emptyHash') }}</code>
            </el-descriptions-item>
          </el-descriptions>

          <div class="small muted" style="margin: 12px 0 6px">{{ t('console.logs.brokenContext') }}</div>
          <el-table :data="verifyResult.broken[0].context || []" size="small" style="width: 100%">
            <el-table-column prop="id" label="ID" width="70" />
            <el-table-column prop="actor" :label="t('console.logs.colActor')" width="110" />
            <el-table-column prop="action" :label="t('console.logs.colAction')" width="150" show-overflow-tooltip />
            <el-table-column prop="detail" :label="t('console.logs.colDetail')" min-width="200" show-overflow-tooltip />
            <el-table-column prop="created_at" :label="t('console.logs.colTime')" width="165" />
            <el-table-column label="" width="70">
              <template #default="{ row }">
                <el-tag v-if="row.broken" type="danger" size="small" effect="light">{{ t('console.logs.brokenTag') }}</el-tag>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </div>
      <template #footer>
        <el-button @click="verifyDialog = false">{{ t('common.close') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

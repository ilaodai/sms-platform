<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import http, { download } from '../../api'

const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const query = reactive({ page: 1, size: 20, keyword: '', role: '', start: '', end: '' })
const range = ref([])

// 完整性校验：哈希链校验结果
const verifying = ref(false)
const verifyDialog = ref(false)
const verifyResult = ref(null)

function buildParams(withPage = true) {
  const params = withPage ? { page: query.page, size: query.size } : {}
  if (query.keyword) params.keyword = query.keyword
  if (query.role) params.role = query.role
  if (query.start) params.start = query.start
  if (query.end) params.end = query.end
  return params
}

function onRange(value) {
  query.start = value?.[0] || ''
  query.end = value?.[1] || ''
  query.page = 1
  load()
}

function exportLogs() {
  download('/admin/logs/export', buildParams(false), '操作日志.xlsx')
}

async function verifyChain() {
  verifying.value = true
  try {
    const data = await http.get('/admin/logs/verify')
    verifyResult.value = data
    verifyDialog.value = true
    if (data.ok) ElMessage.success(`校验通过，共校验 ${data.checked} 条日志`)
    else ElMessage.error(`发现断链：id=${data.broken?.[0]?.id}`)
    load()
  } finally {
    verifying.value = false
  }
}

async function load() {
  loading.value = true
  try {
    const data = await http.get('/admin/logs', { params: buildParams() })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.logs.title') }}</h1>
        <p>{{ t('admin.logs.subtitle') }}</p>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-input
          v-model="query.keyword"
          :placeholder="t('admin.logs.searchPlaceholder')"
          clearable
          style="width: 250px"
          @keyup.enter="query.page = 1; load()"
          @clear="load"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-select v-model="query.role" :aria-label="t('admin.logs.allRoles')" :placeholder="t('admin.logs.allRoles')" clearable style="width: 140px" @change="query.page = 1; load()">
          <el-option :label="t('console.logs.roleAdmin')" value="admin" />
          <el-option :label="t('admin.logs.roleEnterprise')" value="enterprise" />
        </el-select>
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
        <span class="small muted">{{ t('admin.logs.totalCount', { n: total }) }}</span>
        <el-button size="small" :loading="verifying" @click="verifyChain">
          <el-icon style="margin-right: 4px"><Lock /></el-icon>{{ t('console.logs.verify') }}
        </el-button>
        <el-button size="small" plain @click="exportLogs">{{ t('console.logs.exportExcel') }}</el-button>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('console.logs.colActor')" width="150">
          <template #default="{ row }">
            <div>{{ row.actor }}</div>
            <div class="small muted">{{ row.role === 'admin' ? t('console.logs.roleAdmin') : t('admin.logs.roleEnterprise') }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="action" :label="t('console.logs.colAction')" width="170" />
        <el-table-column prop="target" :label="t('console.logs.colTarget')" min-width="160" show-overflow-tooltip />
        <el-table-column prop="detail" :label="t('console.logs.colDetail')" min-width="220" show-overflow-tooltip />
        <el-table-column prop="ip" label="IP" width="130" />
        <el-table-column prop="created_at" :label="t('console.logs.colTime')" width="170" />
        <template #empty><div class="empty">{{ t('admin.logs.empty') }}</div></template>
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

    <el-dialog v-model="verifyDialog" :title="t('admin.logs.verifyTitle')" width="820px">
      <div v-if="verifyResult">
        <el-alert
          :type="verifyResult.ok ? 'success' : 'error'"
          :closable="false"
          show-icon
          :title="verifyResult.ok ? t('admin.logs.verifyOk') : t('admin.logs.verifyBad')"
        >
          <template #default>
            <div>{{ t('console.logs.verifyCount', { n: verifyResult.checked }) }}</div>
            <div v-if="verifyResult.message" class="small muted">{{ verifyResult.message }}</div>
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

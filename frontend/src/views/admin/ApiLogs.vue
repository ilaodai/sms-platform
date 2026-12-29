<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import http from '../../api'

const { t } = useI18n()
const tab = ref('logs')
const enterprises = ref([])
const logs = ref([])
const logTotal = ref(0)
const logLoading = ref(false)
const keys = ref([])
const keyTotal = ref(0)
const keyLoading = ref(false)
const query = reactive({ page: 1, size: 20, keyword: '', enterprise_id: null })
const keyQuery = reactive({ page: 1, size: 20, enterprise_id: null })

async function loadLogs() {
  logLoading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.keyword) params.keyword = query.keyword
    if (query.enterprise_id) params.enterprise_id = query.enterprise_id
    const data = await http.get('/admin/api-logs', { params })
    logs.value = data.items
    logTotal.value = data.total
  } finally {
    logLoading.value = false
  }
}

async function loadKeys() {
  keyLoading.value = true
  try {
    const params = { page: keyQuery.page, size: keyQuery.size }
    if (keyQuery.enterprise_id) params.enterprise_id = keyQuery.enterprise_id
    const data = await http.get('/admin/api-keys', { params })
    keys.value = data.items
    keyTotal.value = data.total
  } finally {
    keyLoading.value = false
  }
}

function statusType(code) {
  if (code < 300) return 'success'
  if (code < 500) return 'warning'
  return 'danger'
}

onMounted(async () => {
  loadLogs()
  loadKeys()
  const data = await http.get('/admin/enterprises', { params: { size: 200 } })
  enterprises.value = data.items
})
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.apiLogs.title') }}</h1>
        <p>{{ t('admin.apiLogs.subtitle') }}</p>
      </div>
    </div>

    <el-tabs v-model="tab">
      <el-tab-pane :label="t('admin.apiLogs.tabLogs')" name="logs">
        <div class="table-card">
          <div class="table-toolbar">
            <el-select
              v-model="query.enterprise_id"
              :aria-label="t('admin.apiLogs.colEnterprise')"
              :placeholder="t('admin.apiLogs.allEnterprises')"
              clearable
              filterable
              style="width: 220px"
              @change="query.page = 1; loadLogs()"
            >
              <el-option v-for="item in enterprises" :key="item.id" :label="item.name" :value="item.id" />
            </el-select>
            <el-input
              v-model="query.keyword"
              :placeholder="t('admin.apiLogs.searchPlaceholder')"
              clearable
              style="width: 220px"
              @keyup.enter="query.page = 1; loadLogs()"
              @clear="loadLogs"
            />
            <div class="grow"></div>
            <span class="small muted">{{ t('admin.apiLogs.callsTotal', { n: logTotal }) }}</span>
          </div>
          <el-table v-loading="logLoading" :data="logs" style="width: 100%">
            <el-table-column prop="enterprise_name" :label="t('admin.apiLogs.colEnterprise')" min-width="190" show-overflow-tooltip>
              <template #default="{ row }">{{ row.enterprise_name || t('admin.apiLogs.unknownKey') }}</template>
            </el-table-column>
            <el-table-column :label="t('admin.apiLogs.colApi')" min-width="200">
              <template #default="{ row }">
                <span class="mono">{{ row.method }} {{ row.path }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="ip" :label="t('admin.apiLogs.colSourceIp')" width="150" />
            <el-table-column :label="t('admin.apiLogs.colRespStatus')" width="110">
              <template #default="{ row }">
                <el-tag :type="statusType(row.status_code)" size="small" effect="light">{{ row.status_code }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="created_at" :label="t('admin.apiLogs.colCalledAt')" width="170" />
            <template #empty><div class="empty">{{ t('admin.apiLogs.emptyLogs') }}</div></template>
          </el-table>
          <div class="pager">
            <el-pagination
              v-model:current-page="query.page"
              :page-size="query.size"
              :total="logTotal"
              layout="total, prev, pager, next"
              @current-change="loadLogs"
            />
          </div>
        </div>
      </el-tab-pane>

      <el-tab-pane :label="t('admin.apiLogs.tabKeys')" name="keys">
        <div class="table-card">
          <div class="table-toolbar">
            <el-select
              v-model="keyQuery.enterprise_id"
              :aria-label="t('admin.apiLogs.colEnterprise')"
              :placeholder="t('admin.apiLogs.allEnterprises')"
              clearable
              filterable
              style="width: 220px"
              @change="keyQuery.page = 1; loadKeys()"
            >
              <el-option v-for="item in enterprises" :key="item.id" :label="item.name" :value="item.id" />
            </el-select>
            <div class="grow"></div>
            <span class="small muted">{{ t('admin.apiLogs.keysTotal', { n: keyTotal }) }}</span>
          </div>
          <el-table v-loading="keyLoading" :data="keys" style="width: 100%">
            <el-table-column prop="enterprise_name" :label="t('admin.apiLogs.colEnterprise')" min-width="190" show-overflow-tooltip />
            <el-table-column prop="name" :label="t('admin.apiLogs.colKeyName')" min-width="140" />
            <el-table-column label="Access Key" min-width="220">
              <template #default="{ row }"><span class="mono">{{ row.access_key }}</span></template>
            </el-table-column>
            <el-table-column prop="ip_whitelist" :label="t('admin.apiLogs.colIp')" min-width="150" show-overflow-tooltip>
              <template #default="{ row }">{{ row.ip_whitelist || t('admin.apiLogs.noLimit') }}</template>
            </el-table-column>
            <el-table-column :label="t('common.status')" width="95">
              <template #default="{ row }">
                <el-tag :type="row.status === 'enabled' ? 'success' : 'info'" size="small" effect="light">
                  {{ row.status === 'enabled' ? t('status.toggle.on') : t('status.toggle.off') }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="last_used_at" :label="t('admin.apiLogs.colLastUsed')" width="165">
              <template #default="{ row }">{{ row.last_used_at || t('admin.apiLogs.neverUsed') }}</template>
            </el-table-column>
            <template #empty><div class="empty">{{ t('admin.apiLogs.emptyKeys') }}</div></template>
          </el-table>
          <div class="pager">
            <el-pagination
              v-model:current-page="keyQuery.page"
              :page-size="keyQuery.size"
              :total="keyTotal"
              layout="total, prev, pager, next"
              @current-change="loadKeys"
            />
          </div>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

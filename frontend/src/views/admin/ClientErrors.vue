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
const query = reactive({ page: 1, size: 20, status: 'open', keyword: '' })

const drawer = ref(false)
const detail = ref(null)
const detailLoading = ref(false)
const switching = ref(false)
// 删除仅超级管理员可用（后端同名校验），其余角色不展示删除按钮
const isOwner = computed(() => auth.permissions.includes('*'))

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.status) params.status = query.status
    if (query.keyword.trim()) params.keyword = query.keyword.trim()
    const data = await http.get('/admin/client-errors', { params })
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

async function openDetail(row) {
  drawer.value = true
  detailLoading.value = true
  try {
    detail.value = await http.get(`/admin/client-errors/${row.id}`)
  } finally {
    detailLoading.value = false
  }
}

// 忽略 / 恢复：列表与详情共用，操作后同步刷新两边数据
async function toggleStatus(row, status) {
  switching.value = true
  try {
    const data = await http.post(`/admin/client-errors/${row.id}/${status === 'ignored' ? 'ignore' : 'reopen'}`)
    ElMessage.success(
      status === 'ignored' ? t('admin.clientErrors.ignored') : t('admin.clientErrors.reopened')
    )
    if (detail.value?.id === data.id) detail.value = { ...detail.value, ...data, stack: detail.value.stack }
    load()
  } finally {
    switching.value = false
  }
}

async function removeOne(row) {
  await ElMessageBox.confirm(
    t('admin.clientErrors.deleteConfirm', { message: row.message }),
    t('admin.clientErrors.deleteTitle'),
    { type: 'warning', confirmButtonText: t('admin.clientErrors.delete') }
  )
  await http.delete(`/admin/client-errors/${row.id}`)
  ElMessage.success(t('admin.clientErrors.deleted'))
  if (drawer.value && detail.value?.id === row.id) drawer.value = false
  if (rows.value.length === 1 && query.page > 1) query.page -= 1
  load()
}

async function copyStack() {
  try {
    await navigator.clipboard.writeText(detail.value?.stack || '')
    ElMessage.success(t('admin.clientErrors.copied'))
  } catch {
    ElMessage.warning(t('admin.clientErrors.copyFailed'))
  }
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.clientErrors.title') }}</h1>
        <p>{{ t('admin.clientErrors.subtitle') }}</p>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-select
          v-model="query.status"
          :aria-label="t('common.status')"
          :placeholder="t('admin.clientErrors.allStatus')"
          clearable
          style="width: 140px"
          @change="search"
        >
          <el-option :label="t('admin.clientErrors.statusOpen')" value="open" />
          <el-option :label="t('admin.clientErrors.statusIgnored')" value="ignored" />
        </el-select>
        <el-input
          v-model="query.keyword"
          :placeholder="t('admin.clientErrors.searchPlaceholder')"
          clearable
          style="width: 260px"
          @keyup.enter="search"
          @clear="search"
        />
        <el-button @click="search">{{ t('common.search') }}</el-button>
        <div class="grow"></div>
        <span class="small muted">{{ t('admin.clientErrors.totalCount', { n: total }) }}</span>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('admin.clientErrors.colMessage')" min-width="260" show-overflow-tooltip>
          <template #default="{ row }">
            <el-button link type="primary" class="msg-link" @click="openDetail(row)">{{ row.message }}</el-button>
          </template>
        </el-table-column>
        <el-table-column prop="page" :label="t('admin.clientErrors.colPage')" min-width="180" show-overflow-tooltip />
        <el-table-column prop="version" :label="t('admin.clientErrors.colVersion')" width="150" show-overflow-tooltip />
        <el-table-column prop="count" :label="t('admin.clientErrors.colCount')" width="80" align="right" />
        <el-table-column prop="first_at" :label="t('admin.clientErrors.colFirstAt')" width="170" />
        <el-table-column prop="last_at" :label="t('admin.clientErrors.colLastAt')" width="170" />
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status === 'ignored' ? 'info' : 'warning'" size="small" effect="light">
              {{ row.status === 'ignored' ? t('admin.clientErrors.statusIgnored') : t('admin.clientErrors.statusOpen') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="190" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDetail(row)">{{ t('admin.clientErrors.detail') }}</el-button>
            <el-button
              link
              :disabled="switching"
              @click="toggleStatus(row, row.status === 'ignored' ? 'open' : 'ignored')"
            >
              {{ row.status === 'ignored' ? t('admin.clientErrors.reopen') : t('admin.clientErrors.ignore') }}
            </el-button>
            <el-button v-if="isOwner" link type="danger" @click="removeOne(row)">
              {{ t('admin.clientErrors.delete') }}
            </el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('admin.clientErrors.empty') }}</div></template>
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

    <el-drawer v-model="drawer" :title="t('admin.clientErrors.detailTitle')" size="680px">
      <div v-if="detail" v-loading="detailLoading" class="error-detail">
        <div class="row" style="gap: 8px; flex-wrap: wrap">
          <el-tag :type="detail.status === 'ignored' ? 'info' : 'warning'" size="small" effect="light">
            {{ detail.status === 'ignored' ? t('admin.clientErrors.statusIgnored') : t('admin.clientErrors.statusOpen') }}
          </el-tag>
          <el-tag type="info" size="small" effect="plain">{{ t('admin.clientErrors.countTimes', { n: detail.count }) }}</el-tag>
        </div>

        <h3 class="error-message">{{ detail.message }}</h3>

        <dl class="error-meta">
          <dt>{{ t('admin.clientErrors.colPage') }}</dt>
          <dd>{{ detail.page || '-' }}</dd>
          <dt>{{ t('admin.clientErrors.colVersion') }}</dt>
          <dd>{{ detail.version || '-' }}</dd>
          <dt>{{ t('admin.clientErrors.browser') }}</dt>
          <dd>{{ detail.browser || '-' }}</dd>
          <dt>{{ t('admin.clientErrors.colFirstAt') }}</dt>
          <dd>{{ detail.first_at || '-' }}</dd>
          <dt>{{ t('admin.clientErrors.colLastAt') }}</dt>
          <dd>{{ detail.last_at || '-' }}</dd>
          <dt>{{ t('admin.clientErrors.fingerprint') }}</dt>
          <dd class="mono">{{ detail.fingerprint }}</dd>
        </dl>

        <div class="stack-head">
          <span>{{ t('admin.clientErrors.stack') }}</span>
          <el-button size="small" @click="copyStack">{{ t('common.copy') }}</el-button>
        </div>
        <pre class="stack-block">{{ detail.stack || t('admin.clientErrors.noStack') }}</pre>

        <div class="detail-actions">
          <el-button
            :disabled="switching"
            @click="toggleStatus(detail, detail.status === 'ignored' ? 'open' : 'ignored')"
          >
            {{ detail.status === 'ignored' ? t('admin.clientErrors.reopen') : t('admin.clientErrors.ignore') }}
          </el-button>
          <el-button v-if="isOwner" type="danger" plain @click="removeOne(detail)">
            {{ t('admin.clientErrors.delete') }}
          </el-button>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.msg-link {
  text-align: left;
  white-space: normal;
  word-break: break-word;
}

.row {
  display: flex;
  align-items: center;
}

.error-message {
  margin: 12px 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--ink-2);
  word-break: break-word;
}

.error-meta {
  display: grid;
  grid-template-columns: 88px 1fr;
  gap: 6px 12px;
  margin: 0 0 16px;
  font-size: 13px;
}

.error-meta dt {
  color: var(--muted);
}

.error-meta dd {
  margin: 0;
  color: var(--ink-2);
  word-break: break-all;
}

.stack-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
  font-size: 13px;
  color: var(--muted);
}

.stack-block {
  margin: 0;
  padding: 12px;
  max-height: 360px;
  overflow: auto;
  background: #f6f8fb;
  border: 1px solid var(--line);
  border-radius: 8px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--ink-2);
  white-space: pre-wrap;
  word-break: break-all;
}

.detail-actions {
  margin-top: 16px;
  display: flex;
  gap: 8px;
}
</style>

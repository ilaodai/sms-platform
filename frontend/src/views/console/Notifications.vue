<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import http from '../../api'

const router = useRouter()
const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const unread = ref(0)
const loading = ref(false)
const query = reactive({ page: 1, size: 20, status: 'all' })

// 分类文案走 i18n，type 决定标签颜色
const categoryMap = {
  system: { key: 'console.notifications.categorySystem', type: 'primary' },
  audit: { key: 'console.notifications.categoryAudit', type: 'success' },
  billing: { key: 'console.notifications.categoryBilling', type: 'warning' },
  balance: { key: 'console.notifications.categoryBalance', type: 'danger' },
  invoice: { key: 'console.notifications.categoryInvoice', type: 'info' },
  report: { key: 'console.notifications.categoryReport', type: 'primary' },
  inbound: { key: 'console.notifications.categoryInbound', type: 'info' }
}

function categoryText(category) {
  const item = categoryMap[category]
  return item ? t(item.key) : t('console.notifications.categoryUnknown')
}

async function load() {
  loading.value = true
  try {
    const data = await http.get('/console/notifications', { params: query })
    rows.value = data.items
    total.value = data.total
    unread.value = data.unread
  } finally {
    loading.value = false
  }
}

function switchTab(value) {
  query.status = value
  query.page = 1
  load()
}

async function open(row) {
  if (!row.is_read) {
    await http.post(`/console/notifications/${row.id}/read`)
    row.is_read = true
    unread.value = Math.max(0, unread.value - 1)
  }
  if (row.link) router.push(row.link)
}

async function readAll() {
  if (!unread.value) return
  const data = await http.post('/console/notifications/read-all')
  ElMessage.success(data.message || '已全部标记为已读')
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.notifications.title') }}</h1>
        <p>{{ t('console.notifications.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button :disabled="!unread" @click="readAll">{{ t('console.notifications.readAll') }}</el-button>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-radio-group :model-value="query.status" size="small" @update:model-value="switchTab">
          <el-radio-button value="all">{{ t('console.notifications.allMessages') }}</el-radio-button>
          <el-radio-button value="unread">{{ t('console.notifications.unreadTab', { n: unread }) }}</el-radio-button>
        </el-radio-group>
        <div class="grow"></div>
        <span class="small muted">{{ t('console.notifications.totalCount', { n: total }) }}</span>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('console.notifications.colType')" width="110">
          <template #default="{ row }">
            <el-tag :type="categoryMap[row.category]?.type || 'info'" size="small" effect="light">
              {{ categoryText(row.category) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.notifications.colContent')" min-width="360">
          <template #default="{ row }">
            <div class="row" style="gap: 8px; margin-bottom: 4px">
              <span v-if="!row.is_read" class="dot warn"></span>
              <b>{{ row.title }}</b>
            </div>
            <div class="small muted">{{ row.content }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="90">
          <template #default="{ row }">
            <span class="small" :class="row.is_read ? 'muted' : ''">{{ row.is_read ? t('console.notifications.read') : t('console.notifications.unread') }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" :label="t('console.notifications.colTime')" width="170" />
        <el-table-column :label="t('common.actions')" width="90" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="open(row)">{{ row.link ? t('console.tickets.view') : (row.is_read ? t('console.notifications.read') : t('console.notifications.markRead')) }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.notifications.empty') }}</div></template>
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
  </div>
</template>

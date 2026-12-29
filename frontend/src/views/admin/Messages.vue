<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import http from '../../api'
import { messageStatus, messageStatusKeys, money, statusOf } from '../../utils/format'

const { t } = useI18n()
const route = useRoute()
const rows = ref([])
const total = ref(0)
const enterprises = ref([])
const loading = ref(false)
const query = reactive({
  page: 1,
  size: 20,
  status: '',
  keyword: '',
  enterprise_id: route.query.enterprise_id ? Number(route.query.enterprise_id) : null
})

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.status) params.status = query.status
    if (query.keyword) params.keyword = query.keyword
    if (query.enterprise_id) params.enterprise_id = query.enterprise_id
    const data = await http.get('/admin/messages', { params })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

/** 状态标签：类型沿用中文映射，文案按当前语言输出 */
function statusTag(status) {
  return statusOf(messageStatus, status, messageStatusKeys, t)
}

onMounted(async () => {
  load()
  try {
    const data = await http.get('/admin/enterprises', { params: { size: 200 } })
    enterprises.value = data.items
  } catch {
    /* 当前管理员角色无企业模块权限时忽略，仅影响企业名称显示 */
  }
})
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.messages.title') }}</h1>
        <p>{{ t('admin.messages.subtitle') }}</p>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-select
          v-model="query.enterprise_id"
          :aria-label="t('admin.messages.colEnterprise')"
          :placeholder="t('admin.messages.allEnterprises')"
          clearable
          filterable
          style="width: 210px"
          @change="query.page = 1; load()"
        >
          <el-option v-for="item in enterprises" :key="item.id" :label="item.name" :value="item.id" />
        </el-select>
        <el-select v-model="query.status" :aria-label="t('common.status')" :placeholder="t('console.campaignDetail.allStatus')" clearable style="width: 130px" @change="query.page = 1; load()">
          <el-option :label="t('status.message.delivered')" value="delivered" />
          <el-option :label="t('status.message.success')" value="success" />
          <el-option :label="t('status.message.failed')" value="failed" />
          <el-option :label="t('status.message.pending')" value="pending" />
        </el-select>
        <el-input
          v-model="query.keyword"
          :placeholder="t('admin.messages.searchPlaceholder')"
          clearable
          style="width: 210px"
          @keyup.enter="query.page = 1; load()"
          @clear="load"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <div class="grow"></div>
        <span class="small muted">{{ t('admin.messages.totalCount', { n: total }) }}</span>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="phone" :label="t('admin.messages.colPhone')" width="120" />
        <el-table-column prop="enterprise_name" :label="t('admin.messages.colEnterprise')" width="180" show-overflow-tooltip />
        <el-table-column prop="content" :label="t('admin.messages.colContent')" min-width="260" show-overflow-tooltip />
        <el-table-column :label="t('common.status')" width="96">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status).type" size="small" effect="light">
              {{ statusTag(row.status).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.messages.colCost')" width="80">
          <template #default="{ row }">{{ money(row.cost) }} {{ t('common.yuanUnit') }}</template>
        </el-table-column>
        <el-table-column :label="t('admin.messages.colFailReason')" min-width="130" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="small" :style="{ color: row.error_msg ? 'var(--danger)' : 'var(--muted)' }">{{ row.error_msg || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="sent_at" :label="t('admin.messages.colSentAt')" width="160" />
        <template #empty><div class="empty">{{ t('admin.messages.empty') }}</div></template>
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

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import http, { download } from '../../api'
import { messageStatus, messageStatusKeys, money, statusOf } from '../../utils/format'
import { maskPhone } from '../../utils/mask'

const { t } = useI18n()

const rows = ref([])
const total = ref(0)
const loading = ref(false)
const dateRange = ref([])
// 列表默认脱敏展示手机号，勾选后仅在前端切换为完整号码
const showFullPhone = ref(false)
const query = reactive({ page: 1, size: 20, status: '', keyword: '' })

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.status) params.status = query.status
    if (query.keyword) params.keyword = query.keyword
    if (dateRange.value?.length === 2) {
      params.start = dateRange.value[0]
      params.end = dateRange.value[1]
    }
    const data = await http.get('/console/messages', { params })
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

function exportRecords() {
  const params = { days: 30 }
  if (query.status) params.status = query.status
  if (query.keyword) params.keyword = query.keyword
  if (dateRange.value?.length === 2) {
    params.start = dateRange.value[0]
    params.end = dateRange.value[1]
  }
  download('/console/reports/export', params, `发送记录_${Date.now()}.xlsx`).then(() =>
    ElMessage.success('导出已开始')
  )
}

/** 状态标签：类型沿用中文映射，文案按当前语言输出 */
function statusTag(status) {
  return statusOf(messageStatus, status, messageStatusKeys, t)
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.records.title') }}</h1>
        <p>{{ t('console.records.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button @click="exportRecords">
          <el-icon style="margin-right: 4px"><Download /></el-icon>{{ t('console.records.export') }}
        </el-button>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-select v-model="query.status" :aria-label="t('common.status')" :placeholder="t('console.campaignDetail.allStatus')" clearable style="width: 140px" @change="search">
          <el-option :label="t('status.message.pending')" value="pending" />
          <el-option :label="t('status.message.success')" value="success" />
          <el-option :label="t('status.message.delivered')" value="delivered" />
          <el-option :label="t('status.message.failed')" value="failed" />
        </el-select>
        <el-date-picker
          v-model="dateRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          :start-placeholder="t('console.reports.startDate')"
          :end-placeholder="t('console.reports.endDate')"
          style="width: 260px"
          @change="search"
        />
        <el-input
          v-model="query.keyword"
          :placeholder="t('console.campaignDetail.searchPhone')"
          clearable
          style="width: 200px"
          @keyup.enter="search"
          @clear="search"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <div class="grow"></div>
        <div class="row" style="gap: 6px">
          <el-switch v-model="showFullPhone" size="small" :aria-label="t('console.members.showFullPhone')" />
          <span class="small muted">{{ t('console.members.showFullPhone') }}</span>
        </div>
        <span class="small muted">{{ t('console.records.totalCount', { n: total }) }}</span>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('console.campaignDetail.colPhone')" width="130">
          <template #default="{ row }">{{ showFullPhone ? row.phone : maskPhone(row.phone) }}</template>
        </el-table-column>
        <el-table-column :label="t('console.campaignDetail.colContent')" min-width="250" show-overflow-tooltip>
          <template #default="{ row }">{{ row.content }}</template>
        </el-table-column>
        <el-table-column :label="t('console.records.colCampaign')" min-width="170" show-overflow-tooltip>
          <template #default="{ row }">
            <router-link v-if="row.campaign_id" :to="`/console/campaigns/${row.campaign_id}`" class="link">
              {{ row.campaign_title || t('console.records.campaignRef', { id: row.campaign_id }) }}
            </router-link>
            <span v-else class="muted">-</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status).type" size="small" effect="light">
              {{ statusTag(row.status).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.campaignDetail.colCost')" width="85">
          <template #default="{ row }">{{ money(row.cost) }} {{ t('common.yuanUnit') }}</template>
        </el-table-column>
        <el-table-column :label="t('console.campaignDetail.colFailReason')" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">
            <span :class="row.error_msg ? 'error-text' : 'muted'">{{ row.error_msg || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="sent_at" :label="t('console.campaignDetail.colSentAt')" width="170">
          <template #default="{ row }">{{ row.sent_at || t('status.message.pending') }}</template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.records.empty') }}</div></template>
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

<style scoped>
.error-text {
  color: var(--danger);
  font-size: 12.5px;
}
</style>

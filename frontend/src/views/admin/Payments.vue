<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import http from '../../api'
import { money, paymentStatus, paymentStatusKeys, statusOf } from '../../utils/format'

const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const summary = ref({})
const enterprises = ref([])
const loading = ref(false)
const query = reactive({ page: 1, size: 20, status: '', enterprise_id: null })

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.status) params.status = query.status
    if (query.enterprise_id) params.enterprise_id = query.enterprise_id
    const data = await http.get('/admin/payment-orders', { params })
    rows.value = data.items
    total.value = data.total
    summary.value = data.summary || {}
  } finally {
    loading.value = false
  }
}

/** 状态标签：类型沿用中文映射，文案按当前语言输出 */
function statusTag(status) {
  return statusOf(paymentStatus, status, paymentStatusKeys, t)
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
        <h1>{{ t('admin.payments.title') }}</h1>
        <p>{{ t('admin.payments.subtitle') }}</p>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat">
        <div class="stat-label">{{ t('admin.payments.statPaid') }}</div>
        <div class="stat-value">{{ money(summary.paid_total) }}<small>{{ t('common.yuanUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.payments.statPaidFoot') }}</div>
        <div class="stat-icon green"><el-icon><Money /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.payments.statPending') }}</div>
        <div class="stat-value">{{ summary.pending_count || 0 }}<small>{{ t('admin.payments.ordersUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.payments.statPendingFoot') }}</div>
        <div class="stat-icon orange"><el-icon><Tickets /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.payments.statTotal') }}</div>
        <div class="stat-value">{{ total }}<small>{{ t('admin.payments.ordersUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.payments.statTotalFoot') }}</div>
        <div class="stat-icon indigo"><el-icon><Document /></el-icon></div>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-select v-model="query.enterprise_id" :aria-label="t('admin.payments.colEnterprise')" :placeholder="t('admin.payments.allEnterprises')" clearable filterable style="width: 220px" @change="query.page = 1; load()">
          <el-option v-for="item in enterprises" :key="item.id" :label="item.name" :value="item.id" />
        </el-select>
        <el-select v-model="query.status" :aria-label="t('common.status')" :placeholder="t('console.campaignDetail.allStatus')" clearable style="width: 140px" @change="query.page = 1; load()">
          <el-option :label="t('status.payment.pending')" value="pending" />
          <el-option :label="t('status.payment.paid')" value="paid" />
          <el-option :label="t('status.payment.canceled')" value="canceled" />
        </el-select>
        <div class="grow"></div>
        <span class="small muted">{{ t('admin.payments.totalCount', { n: total }) }}</span>
      </div>
      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="order_no" :label="t('admin.payments.colOrderNo')" min-width="190" />
        <el-table-column prop="enterprise_name" :label="t('admin.payments.colEnterprise')" min-width="190" show-overflow-tooltip />
        <el-table-column :label="t('admin.payments.colAmount')" width="120">
          <template #default="{ row }"><span class="money">{{ money(row.amount) }}</span></template>
        </el-table-column>
        <el-table-column prop="method" :label="t('admin.payments.colMethod')" width="120" />
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status).type" size="small" effect="light">
              {{ statusTag(row.status).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="paid_at" :label="t('admin.payments.colPaidAt')" width="170">
          <template #default="{ row }">{{ row.paid_at || '-' }}</template>
        </el-table-column>
        <el-table-column prop="created_at" :label="t('common.createdAt')" width="170" />
        <template #empty><div class="empty">{{ t('admin.payments.empty') }}</div></template>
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

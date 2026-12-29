<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import http, { download } from '../../api'
import { invoiceStatus, invoiceStatusKeys, money, statusOf } from '../../utils/format'

const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const summary = ref({})
const enterprises = ref([])
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const current = ref(null)
const review = reactive({ approve: true, invoice_no: '', reason: '' })
const query = reactive({ page: 1, size: 20, status: '', keyword: '', enterprise_id: null })

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.status) params.status = query.status
    if (query.keyword) params.keyword = query.keyword
    if (query.enterprise_id) params.enterprise_id = query.enterprise_id
    const data = await http.get('/admin/invoices', { params })
    rows.value = data.items
    total.value = data.total
    summary.value = data.summary || {}
  } finally {
    loading.value = false
  }
}

function search() {
  query.page = 1
  load()
}

/** 状态标签：类型沿用中文映射，文案按当前语言输出 */
function statusTag(status) {
  return statusOf(invoiceStatus, status, invoiceStatusKeys, t)
}

function openReview(row) {
  current.value = row
  review.approve = true
  review.invoice_no = ''
  review.reason = ''
  dialog.value = true
}

async function submitReview() {
  if (!review.approve && !review.reason.trim()) return ElMessage.warning('请填写驳回原因')
  saving.value = true
  try {
    await http.post(`/admin/invoices/${current.value.id}/review`, { ...review })
    ElMessage.success(review.approve ? '已登记开票' : '申请已驳回')
    dialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

function exportInvoices() {
  const params = {}
  if (query.status) params.status = query.status
  if (query.enterprise_id) params.enterprise_id = query.enterprise_id
  download('/admin/invoices/export', params, `开票记录_${Date.now()}.xlsx`).then(() =>
    ElMessage.success('导出已开始')
  )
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
        <h1>{{ t('admin.invoicesAdmin.title') }}</h1>
        <p>{{ t('admin.invoicesAdmin.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button @click="exportInvoices">
          <el-icon style="margin-right: 4px"><Download /></el-icon>{{ t('admin.invoicesAdmin.export') }}
        </el-button>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat">
        <div class="stat-label">{{ t('admin.invoicesAdmin.statPendingCount') }}</div>
        <div class="stat-value">{{ summary.pending_count || 0 }}<small>{{ t('admin.payments.ordersUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.invoicesAdmin.statPendingCountFoot') }}</div>
        <div class="stat-icon orange"><el-icon><Clock /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.invoicesAdmin.statPendingAmount') }}</div>
        <div class="stat-value">{{ money(summary.pending_amount) }}<small>{{ t('common.yuanUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.invoicesAdmin.statPendingAmountFoot') }}</div>
        <div class="stat-icon"><el-icon><Tickets /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.invoicesAdmin.statApproved') }}</div>
        <div class="stat-value">{{ money(summary.approved_amount) }}<small>{{ t('common.yuanUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.invoicesAdmin.statApprovedFoot') }}</div>
        <div class="stat-icon green"><el-icon><CircleCheck /></el-icon></div>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-select v-model="query.enterprise_id" :aria-label="t('admin.invoicesAdmin.colEnterprise')" :placeholder="t('admin.invoicesAdmin.allEnterprises')" clearable filterable style="width: 220px" @change="search">
          <el-option v-for="item in enterprises" :key="item.id" :label="item.name" :value="item.id" />
        </el-select>
        <el-select v-model="query.status" :aria-label="t('common.status')" :placeholder="t('console.campaignDetail.allStatus')" clearable style="width: 140px" @change="search">
          <el-option :label="t('status.invoice.pending')" value="pending" />
          <el-option :label="t('status.invoice.approved')" value="approved" />
          <el-option :label="t('status.invoice.rejected')" value="rejected" />
          <el-option :label="t('status.invoice.canceled')" value="canceled" />
        </el-select>
        <el-input
          v-model="query.keyword"
          :placeholder="t('admin.invoicesAdmin.searchPlaceholder')"
          clearable
          style="width: 240px"
          @keyup.enter="search"
          @clear="search"
        />
        <div class="grow"></div>
        <span class="small muted">{{ t('admin.invoicesAdmin.totalCount', { n: total }) }}</span>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="enterprise_name" :label="t('admin.invoicesAdmin.colEnterprise')" min-width="180" show-overflow-tooltip />
        <el-table-column :label="t('admin.invoicesAdmin.colAmount')" width="110">
          <template #default="{ row }"><span class="money">{{ money(row.amount) }}</span></template>
        </el-table-column>
        <el-table-column prop="title" :label="t('admin.invoicesAdmin.colTitle')" min-width="190" show-overflow-tooltip />
        <el-table-column prop="tax_no" :label="t('admin.invoicesAdmin.colTaxNo')" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ row.tax_no || '-' }}</template>
        </el-table-column>
        <el-table-column prop="invoice_type" :label="t('admin.invoicesAdmin.colInvoiceType')" width="140" />
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status).type" size="small" effect="light">
              {{ statusTag(row.status).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.invoicesAdmin.colInvoiceNo')" width="170" show-overflow-tooltip>
          <template #default="{ row }">{{ row.invoice_no || '-' }}</template>
        </el-table-column>
        <el-table-column prop="created_at" :label="t('admin.invoicesAdmin.colAppliedAt')" width="170" />
        <el-table-column :label="t('common.actions')" width="100" fixed="right">
          <template #default="{ row }">
            <el-button v-if="row.status === 'pending'" link type="primary" @click="openReview(row)">{{ t('admin.invoicesAdmin.review') }}</el-button>
            <span v-else class="muted small">-</span>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('admin.invoicesAdmin.empty') }}</div></template>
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

    <el-dialog v-model="dialog" :title="t('admin.invoicesAdmin.reviewTitle')" width="520px">
      <div v-if="current" class="stack">
        <div class="hint-box">
          {{ t('admin.invoicesAdmin.reviewSummary', { name: current.enterprise_name, amount: money(current.amount), type: current.invoice_type, title: current.title }) }}
        </div>
        <el-form label-width="100px">
          <el-form-item :label="t('admin.invoicesAdmin.formResult')">
            <el-radio-group v-model="review.approve">
              <el-radio :value="true">{{ t('admin.invoicesAdmin.resultApprove') }}</el-radio>
              <el-radio :value="false">{{ t('admin.invoicesAdmin.resultReject') }}</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item v-if="review.approve" :label="t('admin.invoicesAdmin.formInvoiceNo')">
            <el-input v-model="review.invoice_no" :placeholder="t('admin.invoicesAdmin.invoiceNoPlaceholder')" />
          </el-form-item>
          <el-form-item v-else :label="t('admin.invoicesAdmin.formReason')">
            <el-input v-model="review.reason" type="textarea" :rows="2" :placeholder="t('admin.invoicesAdmin.reasonPlaceholder')" />
          </el-form-item>
        </el-form>
      </div>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="submitReview">{{ t('admin.invoicesAdmin.confirmSubmit') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

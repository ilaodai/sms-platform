<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { auth, can } from '../../stores/auth'
import { invoiceStatus, invoiceStatusKeys, money, statusOf } from '../../utils/format'

const { t } = useI18n()
const summary = ref({})
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const query = reactive({ page: 1, size: 20, status: '' })
const form = reactive({
  amount: '',
  title_type: 'company',
  title: '',
  tax_no: '',
  invoice_type: '增值税普通发票',
  email: '',
  remark: ''
})

const invoiceTypes = ['增值税普通发票', '增值税专用发票']
// 发票类型下拉的展示文案走 i18n，提交给后端仍是中文值
const INVOICE_TYPE_KEYS = {
  增值税普通发票: 'console.invoices.typeNormal',
  增值税专用发票: 'console.invoices.typeSpecial'
}

function typeLabel(value) {
  return INVOICE_TYPE_KEYS[value] ? t(INVOICE_TYPE_KEYS[value]) : value
}

/** 状态标签：类型沿用中文映射，文案按当前语言输出 */
function statusTag(status) {
  return statusOf(invoiceStatus, status, invoiceStatusKeys, t)
}

async function loadSummary() {
  summary.value = await http.get('/console/invoices/summary')
}

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.status) params.status = query.status
    const data = await http.get('/console/invoices', { params })
    rows.value = data.items
    total.value = data.total
    if (data.summary) summary.value = data.summary
  } finally {
    loading.value = false
  }
}

function refresh() {
  load()
  loadSummary()
}

function openApply() {
  form.amount = summary.value.invoiceable || ''
  form.title_type = 'company'
  form.title = auth.enterprise?.name || ''
  form.tax_no = ''
  form.invoice_type = '增值税普通发票'
  form.email = auth.enterprise?.email || ''
  form.remark = ''
  dialog.value = true
}

function switchTitleType() {
  if (form.title_type === 'personal') {
    form.tax_no = ''
    if (form.invoice_type === '增值税专用发票') form.invoice_type = '增值税普通发票'
  }
}

async function submit() {
  if (!form.title.trim()) return ElMessage.warning('请填写发票抬头')
  if (form.title_type === 'company' && !form.tax_no.trim()) return ElMessage.warning('请填写纳税人识别号')
  if (!form.amount || Number(form.amount) <= 0) return ElMessage.warning('请输入正确的开票金额')
  saving.value = true
  try {
    await http.post('/console/invoices', { ...form, amount: Number(form.amount) })
    ElMessage.success('开票申请已提交，平台开票后可下载或查收邮箱')
    dialog.value = false
    query.page = 1
    refresh()
  } finally {
    saving.value = false
  }
}

async function cancel(row) {
  await ElMessageBox.confirm(`确定取消 ${money(row.amount)} 元的开票申请吗？`, '取消申请', { type: 'warning' })
  await http.post(`/console/invoices/${row.id}/cancel`)
  ElMessage.success('申请已取消')
  refresh()
}

onMounted(refresh)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.invoices.title') }}</h1>
        <p>{{ t('console.invoices.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button v-if="can('invoice:write')" type="primary" @click="openApply">
          <el-icon style="margin-right: 4px"><Tickets /></el-icon>{{ t('console.invoices.apply') }}
        </el-button>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat">
        <div class="stat-label">{{ t('console.invoices.statInvoiceable') }}</div>
        <div class="stat-value">{{ money(summary.invoiceable) }}<small>{{ t('common.yuanUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.invoices.statInvoiceableFoot') }}</div>
        <div class="stat-icon"><el-icon><Tickets /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.invoices.statInvoiced') }}</div>
        <div class="stat-value">{{ money(summary.invoiced) }}<small>{{ t('common.yuanUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.invoices.statInvoicedFoot') }}</div>
        <div class="stat-icon green"><el-icon><CircleCheck /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.invoices.statPending') }}</div>
        <div class="stat-value">{{ money(summary.pending) }}<small>{{ t('common.yuanUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.invoices.statPendingFoot', { n: summary.pending_count || 0 }) }}</div>
        <div class="stat-icon orange"><el-icon><Clock /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.invoices.statRecharge') }}</div>
        <div class="stat-value">{{ money(summary.total_recharge) }}<small>{{ t('common.yuanUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.invoices.statRechargeFoot') }}</div>
        <div class="stat-icon indigo"><el-icon><Wallet /></el-icon></div>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-select v-model="query.status" :aria-label="t('common.status')" :placeholder="t('console.campaignDetail.allStatus')" clearable style="width: 140px" @change="query.page = 1; load()">
          <el-option :label="t('status.invoice.pending')" value="pending" />
          <el-option :label="t('status.invoice.approved')" value="approved" />
          <el-option :label="t('status.invoice.rejected')" value="rejected" />
          <el-option :label="t('status.invoice.canceled')" value="canceled" />
        </el-select>
        <div class="grow"></div>
        <span class="small muted">{{ t('console.invoices.totalCount', { n: total }) }}</span>
      </div>
      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('console.invoices.colAmount')" width="110">
          <template #default="{ row }"><span class="money">{{ money(row.amount) }}</span></template>
        </el-table-column>
        <el-table-column :label="t('console.invoices.colTitleType')" width="95">
          <template #default="{ row }">{{ row.title_type === 'company' ? t('console.invoices.company') : t('console.invoices.personal') }}</template>
        </el-table-column>
        <el-table-column prop="title" :label="t('console.invoices.colTitle')" min-width="200" show-overflow-tooltip />
        <el-table-column prop="tax_no" :label="t('console.invoices.colTaxNo')" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ row.tax_no || '-' }}</template>
        </el-table-column>
        <el-table-column prop="invoice_type" :label="t('console.invoices.colInvoiceType')" width="140">
          <template #default="{ row }">{{ typeLabel(row.invoice_type) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status).type" size="small" effect="light">
              {{ statusTag(row.status).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.invoices.colInvoiceNo')" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.status === 'approved'" class="mono">{{ row.invoice_no }}</span>
            <span v-else-if="row.status === 'rejected'" class="error-text">{{ row.reject_reason }}</span>
            <span v-else class="muted">-</span>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" :label="t('console.invoices.colAppliedAt')" width="170" />
        <el-table-column :label="t('common.actions')" width="90" fixed="right">
          <template #default="{ row }">
            <el-button v-if="row.status === 'pending' && can('invoice:write')" link type="danger" @click="cancel(row)">{{ t('common.cancel') }}</el-button>
            <span v-else class="muted small">-</span>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.invoices.empty') }}</div></template>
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

    <el-dialog v-model="dialog" :title="t('console.invoices.dialogTitle')" width="560px">
      <el-form label-width="110px">
        <el-form-item :label="t('console.invoices.formAmount')">
          <el-input v-model.number="form.amount" type="number">
            <template #append>{{ t('common.yuanUnit') }}</template>
          </el-input>
          <div class="small muted" style="margin-top: 4px">{{ t('console.invoices.invoiceableHint', { amount: money(summary.invoiceable) }) }}</div>
        </el-form-item>
        <el-form-item :label="t('console.invoices.formTitleType')">
          <el-radio-group v-model="form.title_type" @change="switchTitleType">
            <el-radio value="company">{{ t('console.invoices.company') }}</el-radio>
            <el-radio value="personal">{{ t('console.invoices.personal') }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="t('console.invoices.formTitle')">
          <el-input v-model="form.title" :placeholder="t('console.invoices.titlePlaceholder')" />
        </el-form-item>
        <el-form-item v-if="form.title_type === 'company'" :label="t('console.invoices.formTaxNo')">
          <el-input v-model="form.tax_no" :placeholder="t('console.invoices.taxNoPlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('console.invoices.formInvoiceType')">
          <el-select v-model="form.invoice_type" style="width: 100%">
            <el-option v-for="item in invoiceTypes" :key="item" :label="typeLabel(item)" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('console.invoices.formEmail')">
          <el-input v-model="form.email" :placeholder="t('console.invoices.emailPlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('console.invoices.formRemark')">
          <el-input v-model="form.remark" type="textarea" :rows="2" :placeholder="t('console.invoices.remarkPlaceholder')" />
        </el-form-item>
      </el-form>
      <div class="hint-box">开票金额不能超过累计充值未开票部分；提交后平台审核，开票完成会记录发票号。</div>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="submit">{{ t('console.invoices.submit') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.error-text {
  color: var(--danger);
  font-size: 12.5px;
}
</style>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import {
  auditStatus,
  auditStatusKeys,
  brace,
  campaignStatus,
  campaignStatusKeys,
  money,
  recordStatus,
  recordStatusKeys,
  shortDate,
  statusOf
} from '../../utils/format'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

// 审核类型标签走 i18n，key 同时用于接口路径与路由参数
const tabs = [
  { key: 'enterprise', labelKey: 'admin.audits.tabEnterprise', icon: 'OfficeBuilding' },
  { key: 'signature', labelKey: 'admin.audits.tabSignature', icon: 'Postcard' },
  { key: 'template', labelKey: 'admin.audits.tabTemplate', icon: 'Document' },
  { key: 'campaign', labelKey: 'admin.audits.tabCampaign', icon: 'Promotion' },
  { key: 'recharge', labelKey: 'admin.audits.tabRecharge', icon: 'Wallet' }
]

const tab = ref(tabs.some((i) => i.key === route.query.type) ? route.query.type : 'enterprise')
const status = ref('pending')
const summary = ref({})
const rows = ref([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)

const rejectDialog = ref(false)
const rejectForm = reactive({ item: null, reason: '' })
const detailDialog = ref(false)
const detailItem = ref(null)

const currentTab = computed(() => tabs.find((i) => i.key === tab.value))

// 群发任务支持多级审核，状态筛选项单独定义
const campaignStatusOptions = [
  { labelKey: 'status.campaign.pendingReview', value: 'pending_review' },
  { labelKey: 'status.campaign.pendingFinal', value: 'pending_final' },
  { labelKey: 'admin.audits.statusApproved', value: 'approved' },
  { labelKey: 'status.audit.rejected', value: 'rejected' },
  { labelKey: 'admin.audits.statusAll', value: 'all' }
]

// 批量审核：仅群发任务支持
const tableRef = ref(null)
const selected = ref([])
const batchDialog = ref(false)
const batchSubmitting = ref(false)
const batchForm = reactive({ action: 'approve', reason: '' })

function onSelectionChange(rows) {
  selected.value = rows
}

function openBatch(action) {
  batchForm.action = action
  batchForm.reason = ''
  batchDialog.value = true
}

async function submitBatch() {
  if (!selected.value.length) return ElMessage.warning('请先勾选需要审核的任务')
  if (batchForm.action === 'reject' && !batchForm.reason.trim()) return ElMessage.warning('请填写驳回原因')
  batchSubmitting.value = true
  try {
    const data = await http.post('/admin/audits/batch', {
      ids: selected.value.map((i) => i.id),
      action: batchForm.action,
      reason: batchForm.reason
    })
    if (data.failed) {
      ElMessage.warning(`成功 ${data.success} 条，失败 ${data.failed} 条：${data.details.filter((i) => !i.success).map((i) => `#${i.id} ${i.message}`).join('；')}`)
    } else {
      ElMessage.success(`已处理 ${data.success} 条任务`)
    }
    batchDialog.value = false
    batchForm.reason = ''
    refresh()
  } finally {
    batchSubmitting.value = false
  }
}

async function loadSummary() {
  summary.value = await http.get('/admin/audits/summary')
}

async function loadList() {
  loading.value = true
  try {
    const data = await http.get(`/admin/audits/${tab.value}`, { params: { status: status.value, page: page.value, size: 20 } })
    rows.value = data.items
    total.value = data.total
    // 列表刷新后清空勾选，避免对已处理任务重复批量操作
    selected.value = []
    tableRef.value?.clearSelection()
  } finally {
    loading.value = false
  }
}

function refresh() {
  loadSummary()
  loadList()
}

function switchTab(key) {
  tab.value = key
  page.value = 1
  // 切换类型时把群发任务专用状态回落到待审核，避免列表为空
  if (key !== 'campaign' && !['pending', 'approved', 'rejected', 'all'].includes(status.value)) {
    status.value = 'pending'
  }
  router.replace({ query: { type: key } })
  loadList()
}

async function approve(item) {
  const label = t(tabs.find((i) => i.key === tab.value)?.labelKey || 'admin.audits.tabCampaign')
  await ElMessageBox.confirm(`确定通过该${label}吗？`, '审核通过', { type: 'success' })
  await http.post(`/admin/audits/${tab.value}/${item.id}`, { approve: true, reason: '' })
  ElMessage.success('已通过')
  refresh()
}

function openReject(item) {
  Object.assign(rejectForm, { item, reason: '' })
  rejectDialog.value = true
}

async function submitReject() {
  if (!rejectForm.reason.trim()) return ElMessage.warning('请填写驳回原因')
  await http.post(`/admin/audits/${tab.value}/${rejectForm.item.id}`, { approve: false, reason: rejectForm.reason })
  ElMessage.success('已驳回')
  rejectDialog.value = false
  refresh()
}

function showDetail(item) {
  detailItem.value = item
  detailDialog.value = true
}

// 群发任务在审核中心的状态展示：待初审 / 待终审 / 已通过 / 已驳回
function campaignTag(row) {
  if (row.status === 'pending_review') return { text: t('status.campaign.pendingReview'), type: 'warning' }
  if (row.status === 'pending_final') return { text: t('status.campaign.pendingFinal'), type: 'warning' }
  if (row.status === 'rejected') return { text: t('status.audit.rejected'), type: 'danger' }
  if (['queued', 'sending', 'finished'].includes(row.status)) return { text: t('admin.audits.statusApproved'), type: 'success' }
  return statusOf(campaignStatus, row.status, campaignStatusKeys, t)
}

watch(status, () => {
  page.value = 1
  loadList()
})

onMounted(refresh)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.audits.title') }}</h1>
        <p>{{ t('admin.audits.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-select v-if="tab === 'campaign'" v-model="status" size="small" style="width: 130px">
          <el-option v-for="opt in campaignStatusOptions" :key="opt.value" :label="t(opt.labelKey)" :value="opt.value" />
        </el-select>
        <el-radio-group v-else v-model="status" size="small">
          <el-radio-button value="pending">{{ t('admin.audits.statusPending') }}</el-radio-button>
          <el-radio-button value="approved">{{ t('admin.audits.statusApproved') }}</el-radio-button>
          <el-radio-button value="rejected">{{ t('admin.audits.statusRejected') }}</el-radio-button>
          <el-radio-button value="all">{{ t('admin.audits.statusAll') }}</el-radio-button>
        </el-radio-group>
      </div>
    </div>

    <div class="audit-tabs">
      <div
        v-for="item in tabs"
        :key="item.key"
        class="audit-tab"
        :class="{ active: tab === item.key }"
        @click="switchTab(item.key)"
      >
        <span class="audit-icon"><el-icon><component :is="item.icon" /></el-icon></span>
        <div>
          <div class="audit-label">{{ t(item.labelKey) }}</div>
          <div class="audit-count">
            <b>{{ summary[item.key] || 0 }}</b> {{ t('admin.audits.pendingSuffix') }}
          </div>
        </div>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <h2 style="margin: 0; font-size: 15px">{{ t('admin.audits.tableTitle', { name: t(currentTab?.labelKey || 'admin.audits.tabCampaign') }) }}</h2>
        <span class="small muted">{{ t('console.logs.totalCount', { n: total }) }}</span>
        <div class="grow"></div>
        <template v-if="tab === 'campaign'">
          <span class="small muted">{{ t('admin.audits.selectedCount', { n: selected.length }) }}</span>
          <el-button size="small" type="success" plain :disabled="!selected.length" @click="openBatch('approve')">
            {{ t('admin.audits.batchApprove') }}
          </el-button>
          <el-button size="small" type="danger" plain :disabled="!selected.length" @click="openBatch('reject')">
            {{ t('admin.audits.batchReject') }}
          </el-button>
        </template>
        <el-button size="small" :aria-label="t('common.refresh')" @click="refresh"><el-icon aria-hidden="true"><Refresh /></el-icon></el-button>
      </div>

      <!-- 企业入驻 -->
      <el-table v-if="tab === 'enterprise'" v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('admin.enterprises.colEnterprise')" min-width="200">
          <template #default="{ row }">
            <div style="font-weight: 600">{{ row.name }}</div>
            <div class="small muted">{{ row.code }} · {{ row.industry || t('admin.enterprises.industryEmpty') }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.enterprises.colContact')" width="150">
          <template #default="{ row }">
            <div>{{ row.contact_name || '-' }}</div>
            <div class="small muted">{{ row.contact_phone }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="email" :label="t('admin.audits.colEmail')" width="180" show-overflow-tooltip />
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tag :type="statusOf(auditStatus, row.status, auditStatusKeys, t).type" size="small" effect="light">
              {{ statusOf(auditStatus, row.status, auditStatusKeys, t).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.audits.colAppliedAt')" width="160">
          <template #default="{ row }">{{ shortDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="150" fixed="right">
          <template #default="{ row }">
            <template v-if="row.status === 'pending'">
              <el-button link type="success" @click="approve(row)">{{ t('admin.audits.approve') }}</el-button>
              <el-button link type="danger" @click="openReject(row)">{{ t('admin.audits.reject') }}</el-button>
            </template>
            <span v-else class="small muted">{{ row.audit_note || t('admin.audits.processed') }}</span>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('admin.audits.emptyEnterprise') }}</div></template>
      </el-table>

      <!-- 短信签名 -->
      <el-table v-else-if="tab === 'signature'" v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="enterprise_name" :label="t('admin.audits.colEnterprise')" min-width="190" show-overflow-tooltip />
        <el-table-column :label="t('console.signatures.colContent')" width="200">
          <template #default="{ row }"><span class="signature-text">【{{ row.content }}】</span></template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tag :type="statusOf(auditStatus, row.status, auditStatusKeys, t).type" size="small" effect="light">
              {{ statusOf(auditStatus, row.status, auditStatusKeys, t).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.signatures.colRejectReason')" min-width="140">
          <template #default="{ row }">{{ row.reject_reason || '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('admin.audits.colSubmittedAt')" width="160">
          <template #default="{ row }">{{ shortDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="150" fixed="right">
          <template #default="{ row }">
            <template v-if="row.status === 'pending'">
              <el-button link type="success" @click="approve(row)">{{ t('admin.audits.approve') }}</el-button>
              <el-button link type="danger" @click="openReject(row)">{{ t('admin.audits.reject') }}</el-button>
            </template>
            <span v-else class="small muted">{{ t('admin.audits.processed') }}</span>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('admin.audits.emptySignature') }}</div></template>
      </el-table>

      <!-- 短信模板 -->
      <el-table v-else-if="tab === 'template'" v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="enterprise_name" :label="t('admin.audits.colEnterprise')" width="180" show-overflow-tooltip />
        <el-table-column :label="t('console.templates.colName')" min-width="150">
          <template #default="{ row }">
            <div style="font-weight: 600">{{ row.title }}</div>
            <div class="small muted">{{ row.category }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.audits.colContent')" min-width="280">
          <template #default="{ row }">
            <div class="template-content">{{ row.content }}</div>
            <div class="row wrap" style="margin-top: 4px">
              <span v-for="v in row.variables" :key="v" class="chip blue mono">{{ brace(v) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tag :type="statusOf(auditStatus, row.status, auditStatusKeys, t).type" size="small" effect="light">
              {{ statusOf(auditStatus, row.status, auditStatusKeys, t).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="150" fixed="right">
          <template #default="{ row }">
            <template v-if="row.status === 'pending'">
              <el-button link type="success" @click="approve(row)">{{ t('admin.audits.approve') }}</el-button>
              <el-button link type="danger" @click="openReject(row)">{{ t('admin.audits.reject') }}</el-button>
            </template>
            <span v-else class="small muted">{{ row.reject_reason || t('admin.audits.processed') }}</span>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('admin.audits.emptyTemplate') }}</div></template>
      </el-table>

      <!-- 群发任务 -->
      <el-table
        v-else-if="tab === 'campaign'"
        ref="tableRef"
        v-loading="loading"
        :data="rows"
        row-key="id"
        style="width: 100%"
        @selection-change="onSelectionChange"
      >
        <el-table-column type="selection" width="44" :selectable="(row) => ['pending_review', 'pending_final'].includes(row.status)" />
        <el-table-column prop="enterprise_name" :label="t('admin.audits.colEnterprise')" width="170" show-overflow-tooltip />
        <el-table-column :label="t('admin.audits.colTask')" min-width="180">
          <template #default="{ row }">
            <div style="font-weight: 600">{{ row.title }}</div>
            <div class="small muted">【{{ row.signature_text }}】{{ row.content }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.campaigns.colReceivers')" width="80">
          <template #default="{ row }">{{ row.total_count }} {{ t('common.peopleUnit') }}</template>
        </el-table-column>
        <el-table-column :label="t('console.campaignDetail.estimatedCost')" width="100">
          <template #default="{ row }">{{ t('console.campaignCreate.moneyYuan', { amount: money(row.total_cost) }) }}</template>
        </el-table-column>
        <el-table-column :label="t('admin.audits.colRiskWords')" width="120">
          <template #default="{ row }">
            <el-tag v-for="hit in row.sensitive_hits" :key="hit" size="small" type="warning" effect="plain" style="margin-right: 3px">
              {{ hit }}
            </el-tag>
            <span v-if="!row.sensitive_hits?.length" class="small muted">{{ t('admin.audits.none') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.audits.colAuditProgress')" width="100">
          <template #default="{ row }">
            <span class="small muted">{{ t('admin.audits.auditLevel', { n: row.audit_level || 0 }) }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tag :type="campaignTag(row).type" size="small" effect="light">{{ campaignTag(row).text }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.audits.colSubmittedAt')" width="160">
          <template #default="{ row }">{{ shortDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="190" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="showDetail(row)">{{ t('console.tickets.view') }}</el-button>
            <template v-if="['pending_review', 'pending_final'].includes(row.status)">
              <el-button link type="success" @click="approve(row)">{{ t('admin.audits.approve') }}</el-button>
              <el-button link type="danger" @click="openReject(row)">{{ t('admin.audits.reject') }}</el-button>
            </template>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('admin.audits.emptyCampaign') }}</div></template>
      </el-table>

      <!-- 充值申请 -->
      <el-table v-else v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="enterprise_name" :label="t('admin.audits.colEnterprise')" min-width="180" show-overflow-tooltip />
        <el-table-column :label="t('console.billing.rechargeAmount')" width="120">
          <template #default="{ row }"><span class="money">{{ t('console.campaignCreate.moneyYuan', { amount: money(row.amount) }) }}</span></template>
        </el-table-column>
        <el-table-column prop="method" :label="t('console.billing.payMethod')" width="120" />
        <el-table-column prop="remark" :label="t('console.billing.colRemark')" min-width="180" show-overflow-tooltip />
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tag :type="statusOf(recordStatus, row.status, recordStatusKeys, t).type" size="small" effect="light">
              {{ statusOf(recordStatus, row.status, recordStatusKeys, t).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.audits.colAppliedAt')" width="160">
          <template #default="{ row }">{{ shortDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="150" fixed="right">
          <template #default="{ row }">
            <template v-if="row.status === 'pending'">
              <el-button link type="success" @click="approve(row)">{{ t('admin.audits.confirmArrival') }}</el-button>
              <el-button link type="danger" @click="openReject(row)">{{ t('admin.audits.reject') }}</el-button>
            </template>
            <span v-else class="small muted">{{ row.reject_reason || row.operator || t('admin.audits.processed') }}</span>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('admin.audits.emptyRecharge') }}</div></template>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="page"
          :page-size="20"
          :total="total"
          layout="total, prev, pager, next"
          @current-change="loadList"
        />
      </div>
    </div>

    <el-dialog v-model="rejectDialog" :title="t('admin.audits.rejectTitle')" width="440px">
      <el-input v-model="rejectForm.reason" type="textarea" :rows="3" :placeholder="t('admin.audits.rejectPlaceholder')" />
      <template #footer>
        <el-button @click="rejectDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="danger" @click="submitReject">{{ t('admin.audits.confirmReject') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="batchDialog" :title="batchForm.action === 'approve' ? t('admin.audits.batchApprove') : t('admin.audits.batchReject')" width="460px">
      <div class="stack">
        <div class="small muted">
          已选择 {{ selected.length }} 个任务，将逐个处理，已通过初审的任务会进入终审流程。
        </div>
        <el-input
          v-model="batchForm.reason"
          type="textarea"
          :rows="3"
          :placeholder="batchForm.action === 'approve' ? '审核意见（选填）' : '请填写驳回原因（必填），将展示给企业用户'"
        />
      </div>
      <template #footer>
        <el-button @click="batchDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button
          :type="batchForm.action === 'approve' ? 'success' : 'danger'"
          :loading="batchSubmitting"
          @click="submitBatch"
        >
          确认{{ batchForm.action === 'approve' ? '通过' : '驳回' }}
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="detailDialog" :title="t('admin.audits.detailTitle')" width="560px">
      <div v-if="detailItem" class="stack">
        <div class="row-between"><span class="muted small">{{ t('console.campaignCreate.taskName') }}</span><b>{{ detailItem.title }}</b></div>
        <div class="row-between"><span class="muted small">{{ t('admin.audits.colEnterprise') }}</span><span>{{ detailItem.enterprise_name }}</span></div>
        <div class="row-between"><span class="muted small">{{ t('admin.audits.receiversCost') }}</span><span>{{ t('admin.audits.receiversCostValue', { n: detailItem.total_count, amount: money(detailItem.total_cost) }) }}</span></div>
        <div class="row-between"><span class="muted small">{{ t('console.campaignDetail.sendMethod') }}</span><span>{{ detailItem.send_type === 'schedule' ? t('admin.audits.scheduledValue', { time: detailItem.scheduled_at }) : t('console.campaignCreate.sendNow') }}</span></div>
        <div class="soft-divider"></div>
        <div>
          <div class="small muted" style="margin-bottom: 6px">{{ t('console.campaignDetail.contentTitle') }}</div>
          <div class="content-box">【{{ detailItem.signature_text }}】{{ detailItem.content }}</div>
        </div>
        <div v-if="detailItem.variable_values && Object.keys(detailItem.variable_values).length">
          <div class="small muted" style="margin-bottom: 6px">{{ t('console.campaignDetail.variableDefaults') }}</div>
          <div class="row wrap">
            <span v-for="(value, key) in detailItem.variable_values" :key="key" class="chip">
              <span class="mono">{{ brace(key) }}</span> = {{ value || t('console.campaignDetail.notSet') }}
            </span>
          </div>
        </div>
      </div>
      <template #footer>
        <el-button @click="detailDialog = false">{{ t('common.close') }}</el-button>
        <el-button v-if="['pending_review', 'pending_final'].includes(detailItem?.status)" type="success" @click="approve(detailItem); detailDialog = false">
          {{ t('admin.audits.approveReview') }}
        </el-button>
        <el-button v-if="['pending_review', 'pending_final'].includes(detailItem?.status)" type="danger" @click="openReject(detailItem); detailDialog = false">
          {{ t('admin.audits.reject') }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.audit-tabs {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}

.audit-tab {
  background: var(--panel-bg);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 14px 16px;
  display: flex;
  align-items: center;
  gap: 12px;
  cursor: pointer;
  transition: all 0.16s;
  box-shadow: var(--shadow-sm);
}

.audit-tab:hover {
  border-color: #c6d8f7;
  transform: translateY(-1px);
}

.audit-tab.active {
  border-color: #6366f1;
  box-shadow: 0 0 0 3px rgba(99, 102, 241, 0.12);
}

.audit-icon {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: var(--stat-indigo-bg);
  color: var(--chip-blue-text);
  display: grid;
  place-items: center;
  font-size: 17px;
}

.audit-label {
  font-size: 13.5px;
  font-weight: 600;
}

.audit-count {
  font-size: 12px;
  color: var(--muted);
  margin-top: 2px;
}

.audit-count b {
  color: #ef4444;
  font-size: 14px;
}

.signature-text {
  font-weight: 600;
  color: #1e3a8a;
}

.template-content {
  font-size: 12.5px;
  color: #3a4a61;
  line-height: 1.6;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.content-box {
  background: #f6f9ff;
  border: 1px solid #e3ecfb;
  border-radius: 10px;
  padding: 12px 14px;
  font-size: 13px;
  line-height: 1.8;
  color: #21395f;
}

@media (max-width: 1100px) {
  .audit-tabs {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>

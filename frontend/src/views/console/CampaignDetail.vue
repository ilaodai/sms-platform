<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http, { download } from '../../api'
import { can } from '../../stores/auth'
import {
  campaignStatus,
  campaignStatusKeys,
  messageStatus,
  messageStatusKeys,
  money,
  statusOf
} from '../../utils/format'
import { confirmDanger } from '../../utils/security'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()
const id = route.params.id
const campaign = ref(null)
const messages = ref([])
const total = ref(0)
const loading = ref(true)
const msgLoading = ref(false)
const query = reactive({ page: 1, size: 20, status: '', keyword: '' })

const progress = computed(() => {
  const item = campaign.value
  if (!item?.total_count) return 0
  return Math.min(100, Math.round(((item.success_count + item.fail_count) / item.total_count) * 100))
})

const running = computed(() => ['queued', 'sending'].includes(campaign.value?.status))

// 审核进度文案：待初审 1/2、待终审 2/2、已驳回（第 2/2 级）
const auditProgress = computed(() => {
  const item = campaign.value
  if (!item) return ''
  const levels = item.audit_levels || 1
  const passed = item.audit_level || 0
  const step = Math.min(passed + 1, levels)
  if (item.status === 'pending_review') return t('console.campaignDetail.auditFirst', { step, levels })
  if (item.status === 'pending_final') return t('console.campaignDetail.auditFinal', { step, levels })
  if (item.status === 'rejected') return t('console.campaignDetail.auditRejected', { step, levels })
  return ''
})

// 审核记录时间线：级别、审核人、动作、意见、时间
const auditTimeline = computed(() =>
  [...(campaign.value?.audit_history || [])].sort((a, b) => (a.at > b.at ? -1 : 1))
)

// A/B 两组对比数据，未开启或接口未返回时使用空统计
const abGroups = computed(() => {
  const stats = campaign.value?.ab_stats || {}
  const empty = { total: 0, success: 0, fail: 0, rate: 0 }
  return [
    { key: 'a', label: t('console.campaignDetail.versionA'), content: campaign.value?.content || '', data: stats.a || empty },
    { key: 'b', label: t('console.campaignDetail.versionB'), content: campaign.value?.content_b || '', data: stats.b || empty }
  ]
})

/** 状态标签：类型沿用中文映射，文案按当前语言输出 */
function statusTag(status) {
  return statusOf(campaignStatus, status, campaignStatusKeys, t)
}

function messageTag(status) {
  return statusOf(messageStatus, status, messageStatusKeys, t)
}

async function load() {
  loading.value = true
  try {
    campaign.value = await http.get(`/console/campaigns/${id}`)
  } finally {
    loading.value = false
  }
}

async function loadMessages() {
  msgLoading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.status) params.status = query.status
    if (query.keyword) params.keyword = query.keyword
    const data = await http.get(`/console/campaigns/${id}/messages`, { params })
    messages.value = data.items
    total.value = data.total
  } finally {
    msgLoading.value = false
  }
}

function refreshAll() {
  load()
  loadMessages()
}

async function cancelTask() {
  await ElMessageBox.confirm('取消后未发送的号码将不再发送，已发送部分不可撤回', '取消任务', { type: 'warning' })
  await http.post(`/console/campaigns/${id}/cancel`)
  ElMessage.success('任务已取消')
  refreshAll()
}

async function submitTask() {
  await http.post(`/console/campaigns/${id}/submit`)
  ElMessage.success('任务已提交')
  refreshAll()
}

async function resumeTask() {
  await http.post(`/console/campaigns/${id}/resume`)
  ElMessage.success('任务已恢复')
  refreshAll()
}

async function retryTask() {
  await ElMessageBox.confirm(
    '将把发送失败的号码重新加入队列，已成功部分不会重复发送和计费，确定重发吗？',
    '失败重发',
    { type: 'warning' }
  )
  const data = await http.post(`/console/campaigns/${id}/retry`)
  ElMessage.success(`已重新入队，状态：${data.status === 'queued' ? '排队中' : data.status}`)
  refreshAll()
}

function editTask() {
  router.push(`/console/campaigns/create?edit=${id}`)
}

async function copyTask() {
  const data = await http.post(`/console/campaigns/${id}/copy`)
  ElMessage.success('已复制为新草稿')
  router.push(`/console/campaigns/${data.id}`)
}

async function removeTask() {
  await confirmDanger('删除后任务将移入回收站，可在回收站恢复，请确认。', '删除', '删除任务')
  await http.delete(`/console/campaigns/${id}`)
  ElMessage.success('已删除')
  router.replace('/console/campaigns')
}

function exportDetail() {
  download('/console/reports/export', { campaign_id: id }, `短信明细_${id}.xlsx`).then(() => ElMessage.success('导出已开始'))
}

let timer = null

onMounted(() => {
  refreshAll()
  timer = setInterval(() => {
    if (running.value) refreshAll()
  }, 4000)
})

onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div v-loading="loading">
    <template v-if="campaign">
      <div class="page-head">
        <div>
          <div class="row" style="gap: 10px">
            <h1 style="margin: 0">{{ campaign.title }}</h1>
            <el-tag :type="statusTag(campaign.status).type" effect="light">
              {{ statusTag(campaign.status).text }}
            </el-tag>
            <span v-if="auditProgress" class="chip blue">{{ auditProgress }}</span>
          </div>
          <p>{{ t('console.campaignDetail.meta', { id: campaign.id, time: campaign.created_at }) }}</p>
        </div>
        <div class="actions">
          <el-button @click="router.push('/console/campaigns')">{{ t('console.campaignDetail.backToList') }}</el-button>
          <template v-if="can('campaign:write')">
            <el-button v-if="['draft', 'rejected'].includes(campaign.status)" @click="editTask">{{ t('console.campaigns.editTask') }}</el-button>
            <el-button @click="copyTask">{{ t('console.campaigns.copyTask') }}</el-button>
            <el-button v-if="['draft', 'rejected'].includes(campaign.status)" type="primary" @click="submitTask">
              {{ t('console.campaignCreate.submitReview') }}
            </el-button>
            <el-button v-if="campaign.status === 'paused'" type="warning" @click="resumeTask">{{ t('console.campaignDetail.resumeSending') }}</el-button>
            <el-button
              v-if="campaign.fail_count > 0 && ['finished', 'canceled', 'paused', 'rejected'].includes(campaign.status)"
              type="warning"
              plain
              @click="retryTask"
            >
              {{ t('console.campaignDetail.retryFailed') }}
            </el-button>
            <el-button v-if="['pending_review', 'pending_final', 'queued', 'sending', 'paused', 'draft'].includes(campaign.status)" @click="cancelTask">
              {{ t('console.campaigns.cancelTask') }}
            </el-button>
            <el-button v-if="['finished', 'canceled', 'rejected', 'queued', 'pending_final'].includes(campaign.status)" type="danger" plain @click="removeTask">
              {{ t('common.delete') }}
            </el-button>
          </template>
        </div>
      </div>

      <el-alert
        v-if="campaign.status === 'rejected'"
        type="error"
        show-icon
        :closable="false"
        :title="t('console.campaignDetail.rejectedTitle')"
        :description="campaign.audit_reason"
        style="margin-bottom: 16px"
      />
      <el-alert
        v-else-if="['pending_review', 'pending_final'].includes(campaign.status)"
        type="warning"
        show-icon
        :closable="false"
        :title="t('console.campaignDetail.reviewingTitle')"
        :description="t('console.campaignDetail.reviewingDesc', { progress: auditProgress })"
        style="margin-bottom: 16px"
      />
      <el-alert
        v-if="campaign.pause_reason"
        type="warning"
        show-icon
        :closable="false"
        :title="t('console.campaignDetail.pausedTitle')"
        :description="campaign.pause_reason"
        style="margin-bottom: 16px"
      />

      <div class="stat-grid">
        <div class="stat">
          <div class="stat-label">{{ t('console.campaignDetail.receivers') }}</div>
          <div class="stat-value">{{ campaign.total_count }}<small>{{ t('common.peopleUnit') }}</small></div>
          <div class="stat-foot">{{ t('console.campaignDetail.estimatedCost', { amount: money(campaign.total_cost) }) }}</div>
          <div class="stat-icon"><el-icon><User /></el-icon></div>
        </div>
        <div class="stat">
          <div class="stat-label">{{ t('console.campaignDetail.sentOk') }}</div>
          <div class="stat-value">{{ campaign.success_count }}<small>{{ t('common.messagesUnit') }}</small></div>
          <div class="stat-foot">{{ t('console.campaignDetail.deliveredCount', { n: campaign.deliver_count }) }}</div>
          <div class="stat-icon green"><el-icon><CircleCheck /></el-icon></div>
        </div>
        <div class="stat">
          <div class="stat-label">{{ t('console.campaignDetail.sentFail') }}</div>
          <div class="stat-value">{{ campaign.fail_count }}<small>{{ t('common.messagesUnit') }}</small></div>
          <div class="stat-foot">{{ t('console.campaignDetail.failNoCharge') }}</div>
          <div class="stat-icon orange"><el-icon><WarningFilled /></el-icon></div>
        </div>
        <div class="stat">
          <div class="stat-label">{{ t('console.campaignDetail.actualCost') }}</div>
          <div class="stat-value">{{ money(campaign.total_cost) }}<small>{{ t('common.yuanUnit') }}</small></div>
          <div class="stat-foot">{{ t('console.campaignDetail.unitPrice', { price: money(campaign.unit_price) }) }}</div>
          <div class="stat-icon indigo"><el-icon><Wallet /></el-icon></div>
        </div>
      </div>

      <div v-if="campaign.blacklist_count || campaign.freq_count" class="hint-box" style="margin-bottom: 16px">
        合规拦截：创建任务时已排除黑名单/退订号码 {{ campaign.blacklist_count }} 个、频控窗口内重复号码
        {{ campaign.freq_count }} 个，均不计费。
      </div>

      <div v-if="campaign.ab_enabled" class="card" style="margin-bottom: 16px">
        <div class="card-head">
          <h2>{{ t('console.campaignDetail.abCompare') }}</h2>
          <span class="sub">{{ t('console.campaignDetail.abRatio', { ratio: campaign.ab_split }) }}</span>
        </div>
        <div class="card-pad ab-grid">
          <div v-for="group in abGroups" :key="group.key" class="ab-item">
            <div class="row-between">
              <span class="ab-tag" :class="group.key">{{ group.label }}</span>
              <span class="small muted">{{ t('console.campaignDetail.abCount', { success: group.data.success, total: group.data.total }) }}</span>
            </div>
            <div class="ab-content">{{ group.content || t('console.campaignDetail.notFilled') }}</div>
            <div class="ab-metrics">
              <div>
                <div class="muted small">{{ t('console.campaignDetail.volume') }}</div>
                <b>{{ group.data.total }}</b>
              </div>
              <div>
                <div class="muted small">{{ t('console.campaignDetail.success') }}</div>
                <b>{{ group.data.success }}</b>
              </div>
              <div>
                <div class="muted small">{{ t('console.campaignDetail.fail') }}</div>
                <b>{{ group.data.fail }}</b>
              </div>
              <div>
                <div class="muted small">{{ t('console.campaignDetail.successRate') }}</div>
                <b :style="{ color: group.data.rate >= 90 ? 'var(--ok)' : 'var(--brand)' }">{{ group.data.rate }}%</b>
              </div>
            </div>
            <el-progress
              :percentage="group.data.rate"
              :stroke-width="8"
              :show-text="false"
              :color="group.key === 'a' ? '#2563eb' : '#16a34a'"
            />
          </div>
        </div>
      </div>

      <div class="grid-2" style="margin-bottom: 16px">
        <div class="card">
          <div class="card-head"><h2>{{ t('console.campaignDetail.contentTitle') }}</h2></div>
          <div class="card-pad">
            <div class="content-preview">【{{ campaign.signature_text }}】{{ campaign.content }}</div>
            <div class="soft-divider"></div>
            <div class="meta-grid">
              <div><span class="muted small">{{ t('console.campaignDetail.sendMethod') }}</span><b>{{ campaign.send_type === 'schedule' ? t('console.campaignCreate.sendScheduled') : t('console.campaignCreate.sendNow') }}</b></div>
              <div><span class="muted small">{{ t('console.campaignDetail.scheduledTime') }}</span><b>{{ campaign.scheduled_at || t('console.campaignDetail.sendImmediately') }}</b></div>
              <div><span class="muted small">{{ t('console.campaignDetail.creator') }}</span><b>{{ t('console.campaignDetail.creatorValue') }}</b></div>
              <div><span class="muted small">{{ t('console.campaignDetail.reviewedAt') }}</span><b>{{ campaign.reviewed_at || '-' }}</b></div>
            </div>
            <div v-if="Object.keys(campaign.variable_values || {}).length" style="margin-top: 12px">
              <div class="small muted" style="margin-bottom: 6px">{{ t('console.campaignDetail.variableDefaults') }}</div>
              <div class="row wrap">
                <span v-for="(value, key) in campaign.variable_values" :key="key" class="chip">
                  <span class="mono">&#123;{{ key }}&#125;</span> = {{ value || t('console.campaignDetail.notSet') }}
                </span>
              </div>
            </div>
            <div v-if="campaign.sensitive_hits?.length" class="hint-box" style="margin-top: 12px">
              该内容命中风险词：{{ campaign.sensitive_hits.join('、') }}
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h2>{{ t('console.campaignDetail.progressTitle') }}</h2>
            <div class="actions"><span v-if="running" class="chip blue">{{ t('console.campaignDetail.sendingAutoRefresh') }}</span></div>
          </div>
          <div class="card-pad stack">
            <el-progress :percentage="progress" :stroke-width="12" :show-text="false" color="#2563eb" />
            <div class="row-between small">
              <span class="muted">{{ t('console.campaignDetail.processed', { done: campaign.success_count + campaign.fail_count, total: campaign.total_count }) }}</span>
              <b>{{ progress }}%</b>
            </div>
            <div class="soft-divider"></div>
            <div class="row-between small"><span class="muted">{{ t('console.campaignDetail.startedAt') }}</span><span>{{ campaign.started_at || t('console.campaignDetail.pendingSend') }}</span></div>
            <div class="row-between small"><span class="muted">{{ t('console.campaignDetail.finishedAt') }}</span><span>{{ campaign.finished_at || '—' }}</span></div>
            <div class="row-between small"><span class="muted">{{ t('console.campaignDetail.auditState') }}</span><span>{{ auditProgress || (campaign.reviewed_at ? t('console.campaignDetail.audited') : t('console.campaignDetail.auditPending')) }}</span></div>
            <el-button plain @click="exportDetail"><el-icon style="margin-right: 4px"><Download /></el-icon>{{ t('console.campaignDetail.exportDetail') }}</el-button>
          </div>
        </div>
      </div>

      <div v-if="auditTimeline.length" class="card" style="margin-bottom: 16px">
        <div class="card-head">
          <h2>{{ t('console.campaignDetail.auditRecords') }}</h2>
          <span class="sub">{{ t('console.campaignDetail.auditRecordsSub', { n: auditTimeline.length }) }}</span>
        </div>
        <div class="card-pad">
          <el-timeline>
            <el-timeline-item
              v-for="(item, index) in auditTimeline"
              :key="index"
              :timestamp="item.at"
              placement="top"
              :type="item.action === 'approve' ? 'success' : 'danger'"
            >
              <div class="row" style="gap: 10px; align-items: center">
                <b>{{ item.action === 'approve' ? t('console.campaignDetail.levelApproved', { level: item.level }) : t('console.campaignDetail.levelRejected', { level: item.level }) }}</b>
                <span class="small muted">{{ t('console.campaignDetail.reviewer', { name: item.reviewer || '-' }) }}</span>
              </div>
              <div class="small" style="margin-top: 4px; color: var(--ink-2)">
                {{ t('console.campaignDetail.reviewComment', { reason: item.reason || t('console.campaignDetail.none') }) }}
              </div>
            </el-timeline-item>
          </el-timeline>
        </div>
      </div>

      <div class="table-card">
        <div class="table-toolbar">
          <h2 style="margin: 0; font-size: 15px">{{ t('console.campaignDetail.messagesTitle') }}</h2>
          <div class="grow"></div>
          <el-select v-model="query.status" :placeholder="t('console.campaignDetail.allStatus')" clearable style="width: 140px" @change="query.page = 1; loadMessages()">
            <el-option :label="t('status.message.delivered')" value="delivered" />
            <el-option :label="t('status.message.success')" value="success" />
            <el-option :label="t('status.message.failed')" value="failed" />
            <el-option :label="t('status.message.pending')" value="pending" />
          </el-select>
          <el-input
            v-model="query.keyword"
            :placeholder="t('console.campaignDetail.searchPhone')"
            clearable
            style="width: 180px"
            @keyup.enter="query.page = 1; loadMessages()"
            @clear="loadMessages"
          />
        </div>
        <el-table v-loading="msgLoading" :data="messages" style="width: 100%">
          <el-table-column prop="phone" :label="t('console.campaignDetail.colPhone')" width="130" />
          <el-table-column prop="content" :label="t('console.campaignDetail.colContent')" min-width="260" show-overflow-tooltip />
          <el-table-column :label="t('common.status')" width="100">
            <template #default="{ row }">
              <el-tag :type="messageTag(row.status).type" size="small" effect="light">
                {{ messageTag(row.status).text }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="t('console.campaignDetail.colCost')" width="80">
            <template #default="{ row }">{{ t('console.campaignCreate.moneyYuan', { amount: money(row.cost) }) }}</template>
          </el-table-column>
          <el-table-column prop="provider_msg_id" :label="t('console.campaignDetail.colReceipt')" width="190" show-overflow-tooltip />
          <el-table-column :label="t('console.campaignDetail.colFailReason')" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">
              <span :class="row.error_msg ? 'error-text' : 'muted'">{{ row.error_msg || '-' }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="sent_at" :label="t('console.campaignDetail.colSentAt')" width="165" />
          <template #empty><div class="empty">{{ t('console.campaignDetail.messagesEmpty') }}</div></template>
        </el-table>
        <div class="pager">
          <el-pagination
            v-model:current-page="query.page"
            v-model:page-size="query.size"
            :total="total"
            :page-sizes="[20, 50, 100]"
            layout="total, sizes, prev, pager, next"
            @current-change="loadMessages"
            @size-change="query.page = 1; loadMessages()"
          />
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.content-preview {
  background: #f6f9ff;
  border: 1px solid #e3ecfb;
  border-radius: 10px;
  padding: 14px 16px;
  font-size: 13.5px;
  line-height: 1.8;
  color: #21395f;
  word-break: break-all;
}

.meta-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.meta-grid > div {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 13px;
}

.ab-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.ab-item {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.ab-tag {
  display: inline-block;
  padding: 1px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
}

.ab-tag.a {
  background: #e8f0ff;
  color: #2563eb;
}

.ab-tag.b {
  background: #e7f7ee;
  color: #16a34a;
}

.ab-content {
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--ink-2);
  background: #f8fafd;
  border-radius: 8px;
  padding: 8px 10px;
  word-break: break-all;
}

.ab-metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
  font-size: 13px;
}

@media (max-width: 900px) {
  .ab-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.error-text {
  color: var(--danger);
  font-size: 12.5px;
}
</style>

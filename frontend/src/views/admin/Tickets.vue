<script setup>
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import http from '../../api'
import {
  labelOf,
  statusOf,
  ticketCategory,
  ticketCategoryKeys,
  ticketPriority,
  ticketPriorityKeys,
  ticketSla,
  ticketSlaKeys,
  ticketStatus,
  ticketStatusKeys
} from '../../utils/format'

const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const query = reactive({ page: 1, size: 20, status: '', priority: '', sla: '', keyword: '' })

const drawer = ref(false)
const detail = ref(null)
const detailLoading = ref(false)
const replyText = ref('')
const replying = ref(false)
const switching = ref(false)
const scrollRef = ref()

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.status) params.status = query.status
    if (query.priority) params.priority = query.priority
    if (query.sla) params.sla = query.sla
    if (query.keyword.trim()) params.keyword = query.keyword.trim()
    const data = await http.get('/admin/tickets', { params })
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

// 剩余时间文案：分钟 / 小时两种粒度，超时显示为负数时长
function remainText(row) {
  if (row.remaining_minutes === null || row.remaining_minutes === undefined) return '-'
  const minutes = Math.abs(Number(row.remaining_minutes))
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  const text = hours ? `${hours} 小时 ${rest} 分钟` : `${rest} 分钟`
  return row.remaining_minutes < 0
    ? t('admin.tickets.slaOverdueBy', { time: text })
    : t('admin.tickets.slaRemain', { time: text })
}

// 详情抽屉的 SLA 摘要：时限来自接口返回的 sla 字段
const slaInfo = computed(() => (detail.value?.sla ? detail.value.sla : null))

async function openDetail(row) {
  drawer.value = true
  await fetchDetail(row.id)
}

async function scrollBottom() {
  await nextTick()
  if (scrollRef.value) scrollRef.value.scrollTop = scrollRef.value.scrollHeight
}

async function fetchDetail(id) {
  detailLoading.value = true
  try {
    detail.value = await http.get(`/admin/tickets/${id}`)
    replyText.value = ''
    await scrollBottom()
  } finally {
    detailLoading.value = false
  }
}

async function sendReply() {
  const content = replyText.value.trim()
  if (!content) return ElMessage.warning('请输入回复内容')
  replying.value = true
  try {
    detail.value = await http.post(`/admin/tickets/${detail.value.id}/reply`, { content })
    ElMessage.success('已回复，企业已收到站内消息')
    replyText.value = ''
    load()
    await scrollBottom()
  } finally {
    replying.value = false
  }
}

async function changeStatus(status) {
  switching.value = true
  try {
    detail.value = await http.post(`/admin/tickets/${detail.value.id}/status`, { status })
    ElMessage.success(`工单已更新为「${statusOf(ticketStatus, status).text}」`)
    load()
  } finally {
    switching.value = false
  }
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.tickets.title') }}</h1>
        <p>{{ t('admin.tickets.subtitle') }}</p>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-select v-model="query.status" :aria-label="t('common.status')" :placeholder="t('console.campaignDetail.allStatus')" clearable style="width: 140px" @change="search">
          <el-option :label="t('status.ticket.open')" value="open" />
          <el-option :label="t('status.ticket.processing')" value="processing" />
          <el-option :label="t('status.ticket.resolved')" value="resolved" />
          <el-option :label="t('status.ticket.closed')" value="closed" />
        </el-select>
        <el-select v-model="query.priority" :aria-label="t('admin.tickets.allPriority')" :placeholder="t('admin.tickets.allPriority')" clearable style="width: 140px" @change="search">
          <el-option :label="t('status.ticketPriority.low')" value="low" />
          <el-option :label="t('status.ticketPriority.normal')" value="normal" />
          <el-option :label="t('status.ticketPriority.high')" value="high" />
        </el-select>
        <el-select v-model="query.sla" :aria-label="t('admin.tickets.allSla')" :placeholder="t('admin.tickets.allSla')" clearable style="width: 150px" @change="search">
          <el-option :label="t('status.ticketSla.overdue')" value="overdue" />
          <el-option :label="t('status.ticketSla.warning')" value="warning" />
          <el-option :label="t('status.ticketSla.ok')" value="ok" />
        </el-select>
        <el-input
          v-model="query.keyword"
          :placeholder="t('admin.tickets.searchPlaceholder')"
          clearable
          style="width: 220px"
          @keyup.enter="search"
          @clear="search"
        />
        <div class="grow"></div>
        <span class="small muted">{{ t('console.tickets.totalCount', { n: total }) }}</span>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('console.tickets.colNo')" width="150">
          <template #default="{ row }"><span class="mono">{{ row.no }}</span></template>
        </el-table-column>
        <el-table-column prop="enterprise_name" :label="t('admin.audits.colEnterprise')" min-width="170" show-overflow-tooltip />
        <el-table-column prop="title" :label="t('console.tickets.colTitle')" min-width="220" show-overflow-tooltip />
        <el-table-column :label="t('console.tickets.colCategory')" width="110">
          <template #default="{ row }">
            <span class="small">{{ labelOf(ticketCategory, ticketCategoryKeys, row.category, t) }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.tickets.colPriority')" width="90">
          <template #default="{ row }">
            <el-tag :type="statusOf(ticketPriority, row.priority, ticketPriorityKeys, t).type" size="small" effect="light">
              {{ statusOf(ticketPriority, row.priority, ticketPriorityKeys, t).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tag :type="statusOf(ticketStatus, row.status, ticketStatusKeys, t).type" size="small" effect="light">
              {{ statusOf(ticketStatus, row.status, ticketStatusKeys, t).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.tickets.colAssignee')" width="110">
          <template #default="{ row }">{{ row.assignee || '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('admin.tickets.colSla')" width="150">
          <template #default="{ row }">
            <template v-if="row.status === 'closed'">
              <span class="small muted">-</span>
            </template>
            <template v-else>
              <el-tag :type="statusOf(ticketSla, row.sla_state, ticketSlaKeys, t).type" size="small" effect="light">
                {{ statusOf(ticketSla, row.sla_state, ticketSlaKeys, t).text }}
              </el-tag>
              <div class="small muted" style="margin-top: 4px">{{ remainText(row) }}</div>
            </template>
          </template>
        </el-table-column>
        <el-table-column prop="updated_at" :label="t('console.tickets.colUpdatedAt')" width="170" />
        <el-table-column :label="t('common.actions')" width="90" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDetail(row)">{{ t('admin.tickets.handle') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('admin.tickets.empty') }}</div></template>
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

    <el-drawer v-model="drawer" :title="detail ? `${detail.no} ${detail.title}` : t('console.tickets.detailTitle')" size="620px">
      <div v-if="detail" v-loading="detailLoading" class="ticket-detail">
        <div class="ticket-head">
          <div class="row" style="gap: 8px; flex-wrap: wrap">
            <el-tag :type="statusOf(ticketStatus, detail.status, ticketStatusKeys, t).type" size="small" effect="light">
              {{ statusOf(ticketStatus, detail.status, ticketStatusKeys, t).text }}
            </el-tag>
            <el-tag :type="statusOf(ticketPriority, detail.priority, ticketPriorityKeys, t).type" size="small" effect="plain">
              {{ statusOf(ticketPriority, detail.priority, ticketPriorityKeys, t).text }}
            </el-tag>
            <el-tag type="info" size="small" effect="plain">{{ labelOf(ticketCategory, ticketCategoryKeys, detail.category, t) }}</el-tag>
          </div>
          <div class="small muted" style="margin-top: 8px">
            {{ detail.enterprise_name }} · {{ t('console.tickets.creatorMeta', { name: detail.creator, time: detail.created_at }) }}
            <span v-if="detail.assignee"> · {{ t('console.tickets.assignee', { name: detail.assignee }) }}</span>
          </div>
        </div>

        <div v-if="slaInfo" class="sla-box">
          <div class="row" style="gap: 8px; flex-wrap: wrap; align-items: center">
            <span class="sla-title">{{ t('admin.tickets.slaTitle') }}</span>
            <el-tag :type="statusOf(ticketSla, slaInfo.state, ticketSlaKeys, t).type" size="small" effect="light">
              {{ statusOf(ticketSla, slaInfo.state, ticketSlaKeys, t).text }}
            </el-tag>
            <el-tag :type="slaInfo.met ? 'success' : 'danger'" size="small" effect="plain">
              {{ slaInfo.met ? t('admin.tickets.slaMet') : t('admin.tickets.slaMissed') }}
            </el-tag>
          </div>
          <div class="sla-grid">
            <div class="sla-item">
              <span class="sla-label">{{ t('admin.tickets.slaResponseDue') }}</span>
              <span class="sla-value">{{ slaInfo.response_due || '-' }}</span>
              <span class="small" :class="slaInfo.response_ok ? 'muted' : 'sla-bad'">
                {{ slaInfo.response_ok ? t('admin.tickets.slaOk') : t('admin.tickets.slaLate') }}
              </span>
            </div>
            <div class="sla-item">
              <span class="sla-label">{{ t('admin.tickets.slaResolveDue') }}</span>
              <span class="sla-value">{{ slaInfo.resolve_due || '-' }}</span>
              <span class="small" :class="slaInfo.resolve_ok ? 'muted' : 'sla-bad'">
                {{ slaInfo.resolve_ok ? t('admin.tickets.slaMet') : t('admin.tickets.slaMissed') }}
              </span>
            </div>
            <div class="sla-item">
              <span class="sla-label">{{ t('admin.tickets.slaFirstResponseAt') }}</span>
              <span class="sla-value">
                {{ slaInfo.first_response_at || t('admin.tickets.slaFirstResponseNone') }}
              </span>
            </div>
          </div>
        </div>

        <div ref="scrollRef" class="chat-body">
          <div v-for="item in detail.replies" :key="item.id" class="bubble-row" :class="{ right: item.sender_type === 'admin' }">
            <div class="bubble" :class="{ mine: item.sender_type === 'admin' }">
              <div class="bubble-text">{{ item.content }}</div>
              <div class="bubble-meta">
                {{ item.sender_type === 'admin' ? t('console.tickets.support') : t('admin.tickets.enterprise') }} · {{ item.sender }} · {{ item.created_at }}
              </div>
            </div>
          </div>
          <div v-if="!detail.replies?.length" class="empty">{{ t('console.tickets.noReplies') }}</div>
        </div>

        <div class="chat-foot">
          <template v-if="detail.status === 'closed'">
            <div class="small muted">工单已关闭，如需继续沟通请企业新建工单。</div>
          </template>
          <template v-else>
            <el-input
              v-model="replyText"
              type="textarea"
              :rows="3"
              maxlength="1000"
              show-word-limit
              :placeholder="t('admin.tickets.replyPlaceholder')"
            />
            <div class="chat-actions">
              <el-button-group>
                <el-button
                  size="small"
                  :disabled="detail.status === 'processing' || switching"
                  @click="changeStatus('processing')"
                >{{ t('admin.tickets.accept') }}</el-button>
                <el-button
                  size="small"
                  type="success"
                  :disabled="detail.status === 'resolved' || switching"
                  @click="changeStatus('resolved')"
                >{{ t('admin.tickets.markResolved') }}</el-button>
                <el-button
                  size="small"
                  type="danger"
                  :disabled="switching"
                  @click="changeStatus('closed')"
                >{{ t('admin.tickets.close') }}</el-button>
              </el-button-group>
              <el-button type="primary" :loading="replying" @click="sendReply">{{ t('admin.tickets.sendReply') }}</el-button>
            </div>
          </template>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
:deep(.el-drawer__body) {
  padding: 0;
  display: flex;
  flex-direction: column;
}

.ticket-detail {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.ticket-head {
  padding: 12px 16px;
  border-bottom: 1px solid var(--line);
}

.sla-box {
  padding: 10px 16px 12px;
  border-bottom: 1px solid var(--line);
  background: #fbfcfe;
}

.sla-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink-2);
}

.sla-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 24px;
  margin-top: 8px;
}

.sla-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 150px;
}

.sla-label {
  font-size: 11px;
  color: var(--muted);
}

.sla-value {
  font-size: 12px;
  color: var(--ink-2);
}

.sla-bad {
  color: var(--danger, #f56c6c);
}

.chat-body {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
  background: #fafbfe;
}

.bubble-row {
  display: flex;
  margin-bottom: 10px;
}

.bubble-row.right {
  justify-content: flex-end;
}

.bubble {
  max-width: 76%;
  padding: 9px 12px;
  border-radius: 12px;
  background: #fff;
  border: 1px solid var(--line);
  box-shadow: var(--shadow-sm);
}

.bubble.mine {
  background: var(--brand-soft);
  border-color: #d9e5fd;
}

.bubble-text {
  font-size: 13px;
  color: var(--ink-2);
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

.bubble-meta {
  margin-top: 6px;
  font-size: 11px;
  color: var(--muted);
}

.chat-foot {
  padding: 12px 16px 14px;
  border-top: 1px solid var(--line);
}

.chat-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 10px;
}
</style>

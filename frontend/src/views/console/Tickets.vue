<script setup>
import { nextTick, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { can } from '../../stores/auth'
import {
  labelOf,
  statusOf,
  ticketCategory,
  ticketCategoryKeys,
  ticketPriority,
  ticketPriorityKeys,
  ticketStatus,
  ticketStatusKeys
} from '../../utils/format'

const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const query = reactive({ page: 1, size: 20, status: '' })

const createDialog = ref(false)
const saving = ref(false)
const form = reactive({ title: '', category: 'send', priority: 'normal', content: '' })

const drawer = ref(false)
const detail = ref(null)
const detailLoading = ref(false)
const replyText = ref('')
const replying = ref(false)
const scrollRef = ref()

const categories = [
  { value: 'send', labelKey: 'status.ticketCategory.send' },
  { value: 'billing', labelKey: 'status.ticketCategory.billing' },
  { value: 'technical', labelKey: 'status.ticketCategory.technical' },
  { value: 'other', labelKey: 'status.ticketCategory.other' }
]

const priorities = [
  { value: 'low', labelKey: 'status.ticketPriority.low' },
  { value: 'normal', labelKey: 'status.ticketPriority.normal' },
  { value: 'high', labelKey: 'status.ticketPriority.high' }
]

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.status) params.status = query.status
    const data = await http.get('/console/tickets', { params })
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

function openCreate() {
  form.title = ''
  form.category = 'send'
  form.priority = 'normal'
  form.content = ''
  createDialog.value = true
}

// 首次响应是否超时：已响应视为未超时；未响应时按剩余分钟数判断（负数即超时）
function responseOverdue(row) {
  if (row.first_response_at) return false
  return typeof row.remaining_minutes === 'number' && row.remaining_minutes < 0
}

async function submit() {
  if (!form.title.trim()) return ElMessage.warning('请填写工单标题')
  if (!form.content.trim()) return ElMessage.warning('请描述遇到的问题')
  saving.value = true
  try {
    const data = await http.post('/console/tickets', {
      title: form.title.trim(),
      category: form.category,
      priority: form.priority,
      content: form.content.trim()
    })
    ElMessage.success(`工单 ${data.no} 已提交，平台客服会尽快处理`)
    createDialog.value = false
    query.page = 1
    load()
    drawer.value = true
    detail.value = data
    await scrollBottom()
  } finally {
    saving.value = false
  }
}

async function openDetail(row) {
  drawer.value = true
  await fetchDetail(row.id)
}

async function fetchDetail(id) {
  detailLoading.value = true
  try {
    detail.value = await http.get(`/console/tickets/${id}`)
    replyText.value = ''
    await scrollBottom()
  } finally {
    detailLoading.value = false
  }
}

async function scrollBottom() {
  await nextTick()
  if (scrollRef.value) scrollRef.value.scrollTop = scrollRef.value.scrollHeight
}

async function sendReply() {
  const content = replyText.value.trim()
  if (!content) return ElMessage.warning('请输入补充说明')
  replying.value = true
  try {
    detail.value = await http.post(`/console/tickets/${detail.value.id}/reply`, { content })
    ElMessage.success('补充说明已提交')
    replyText.value = ''
    load()
    await scrollBottom()
  } finally {
    replying.value = false
  }
}

async function closeTicket() {
  await ElMessageBox.confirm('关闭后将无法继续在工单中补充说明，确定关闭吗？', '关闭工单', {
    type: 'warning',
    confirmButtonText: '关闭工单',
    cancelButtonText: '取消'
  })
  await http.post(`/console/tickets/${detail.value.id}/close`)
  ElMessage.success('工单已关闭')
  load()
  await fetchDetail(detail.value.id)
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.tickets.title') }}</h1>
        <p>{{ t('console.tickets.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button v-if="can('ticket:write')" type="primary" @click="openCreate">
          <el-icon style="margin-right: 4px"><EditPen /></el-icon>{{ t('console.tickets.newTicket') }}
        </el-button>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-select v-model="query.status" :aria-label="t('common.status')" :placeholder="t('console.campaignDetail.allStatus')" clearable style="width: 150px" @change="search">
          <el-option :label="t('status.ticket.open')" value="open" />
          <el-option :label="t('status.ticket.processing')" value="processing" />
          <el-option :label="t('status.ticket.resolved')" value="resolved" />
          <el-option :label="t('status.ticket.closed')" value="closed" />
        </el-select>
        <div class="grow"></div>
        <span class="small muted">{{ t('console.tickets.totalCount', { n: total }) }}</span>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('console.tickets.colNo')" width="150">
          <template #default="{ row }">
            <span class="mono">{{ row.no }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="title" :label="t('console.tickets.colTitle')" min-width="220" show-overflow-tooltip />
        <el-table-column :label="t('console.tickets.colCategory')" width="110">
          <template #default="{ row }">
            <el-tag size="small" effect="plain" type="info">{{ labelOf(ticketCategory, ticketCategoryKeys, row.category, t) }}</el-tag>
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
        <el-table-column :label="t('console.tickets.colReplies')" width="90">
          <template #default="{ row }">{{ row.reply_count || 0 }}</template>
        </el-table-column>
        <el-table-column :label="t('console.tickets.slaResponseDue')" width="170">
          <template #default="{ row }">
            <template v-if="row.status === 'closed'">
              <span class="small muted">-</span>
            </template>
            <template v-else>
              <div class="small">{{ row.sla_response_due || '-' }}</div>
              <el-tag :type="responseOverdue(row) ? 'danger' : 'success'" size="small" effect="light" style="margin-top: 4px">
                {{ responseOverdue(row) ? t('console.tickets.slaOverdueText') : t('console.tickets.slaOkText') }}
              </el-tag>
            </template>
          </template>
        </el-table-column>
        <el-table-column prop="updated_at" :label="t('console.tickets.colUpdatedAt')" width="170" />
        <el-table-column :label="t('common.actions')" width="90" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDetail(row)">{{ t('console.tickets.view') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.tickets.empty') }}</div></template>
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

    <el-dialog v-model="createDialog" :title="t('console.tickets.newTicket')" width="560px">
      <el-form label-width="90px">
        <el-form-item :label="t('console.tickets.ticketTitle')">
          <el-input v-model="form.title" maxlength="100" show-word-limit :placeholder="t('console.tickets.titlePlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('console.tickets.category')">
          <el-select v-model="form.category" style="width: 100%">
            <el-option v-for="item in categories" :key="item.value" :label="t(item.labelKey)" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('console.tickets.colPriority')">
          <el-radio-group v-model="form.priority">
            <el-radio v-for="item in priorities" :key="item.value" :value="item.value">{{ t(item.labelKey) }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="t('console.tickets.content')">
          <el-input
            v-model="form.content"
            type="textarea"
            :rows="6"
            maxlength="1000"
            show-word-limit
            :placeholder="t('console.tickets.contentPlaceholder')"
          />
        </el-form-item>
      </el-form>
      <div class="hint-box">提交后平台客服会尽快回复，回复内容会同步到消息中心；紧急问题请选择「紧急」优先级。</div>
      <template #footer>
        <el-button @click="createDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="submit">{{ t('console.tickets.submit') }}</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="drawer" :title="detail ? `${detail.no} ${detail.title}` : t('console.tickets.detailTitle')" size="560px">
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
            {{ t('console.tickets.creatorMeta', { name: detail.creator, time: detail.created_at }) }}
            <span v-if="detail.assignee"> · {{ t('console.tickets.assignee', { name: detail.assignee }) }}</span>
          </div>
          <div class="small muted" style="margin-top: 6px">
            {{ t('console.tickets.slaResponseDue') }}：{{ detail.sla_response_due || '-' }}
            <el-tag
              v-if="detail.status !== 'closed'"
              :type="responseOverdue(detail) ? 'danger' : 'success'"
              size="small"
              effect="light"
              style="margin-left: 6px"
            >
              {{ responseOverdue(detail) ? t('console.tickets.slaOverdueText') : t('console.tickets.slaOkText') }}
            </el-tag>
          </div>
        </div>

        <div ref="scrollRef" class="chat-body">
          <div v-for="item in detail.replies" :key="item.id" class="bubble-row" :class="{ right: item.sender_type === 'enterprise' }">
            <div class="bubble" :class="{ mine: item.sender_type === 'enterprise' }">
              <div class="bubble-text">{{ item.content }}</div>
              <div class="bubble-meta">{{ item.sender_type === 'admin' ? t('console.tickets.support') : t('console.tickets.me') }} · {{ item.created_at }}</div>
            </div>
          </div>
          <div v-if="!detail.replies?.length" class="empty">{{ t('console.tickets.noReplies') }}</div>
        </div>

        <div class="chat-foot">
          <template v-if="detail.status === 'closed'">
            <div class="small muted">工单已关闭，如需继续咨询请新建工单。</div>
          </template>
          <template v-else-if="can('ticket:write')">
            <el-input
              v-model="replyText"
              type="textarea"
              :rows="3"
              maxlength="1000"
              show-word-limit
              :placeholder="t('console.tickets.replyPlaceholder')"
            />
            <div class="chat-actions">
              <el-button type="danger" plain @click="closeTicket">{{ t('console.tickets.close') }}</el-button>
              <el-button type="primary" :loading="replying" @click="sendReply">{{ t('console.tickets.sendReply') }}</el-button>
            </div>
          </template>
          <template v-else>
            <div class="small muted">当前角色为只读权限，如需补充说明请联系企业主账号。</div>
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

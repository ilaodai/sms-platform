<script setup>
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { can } from '../../stores/auth'
import { maskPhone } from '../../utils/mask'

const { t } = useI18n()
const conversations = ref([])
const convTotal = ref(0)
const convLoading = ref(false)
const convQuery = reactive({ page: 1, size: 15, keyword: '' })
// 会话列表默认脱敏展示手机号，勾选后仅在前端切换为完整号码
const showFullPhone = ref(false)

const activePhone = ref('')
const messages = ref([])
const unreadCount = ref(0)
const chatLoading = ref(false)
const sending = ref(false)
const replyText = ref('')
const scrollRef = ref()

// 消息按时间倒序返回，气泡区按时间正序展示
const thread = computed(() => [...messages.value].reverse())

const rulesDialog = ref(false)
const rules = ref([])
const rulesLoading = ref(false)
const ruleDialog = ref(false)
const ruleSaving = ref(false)
const ruleForm = reactive({ id: null, keyword: '', content: '', enabled: true })

const simulateDialog = ref(false)
const simulateSaving = ref(false)
const simulateForm = reactive({ phone: '', content: 'TD' })

function shortTime(text) {
  return text ? text.slice(5, 16) : ''
}

async function loadConversations() {
  convLoading.value = true
  try {
    const params = { page: convQuery.page, size: convQuery.size }
    if (convQuery.keyword.trim()) params.keyword = convQuery.keyword.trim()
    const data = await http.get('/console/inbound/conversations', { params })
    conversations.value = data.items || []
    convTotal.value = data.total || 0
  } finally {
    convLoading.value = false
  }
}

function searchConversations() {
  convQuery.page = 1
  loadConversations()
}

async function openConversation(phone) {
  activePhone.value = phone
  replyText.value = ''
  const row = conversations.value.find((item) => item.phone === phone)
  unreadCount.value = row?.unread || 0
  chatLoading.value = true
  try {
    const data = await http.get(`/console/inbound/conversations/${phone}`)
    messages.value = data.items || []
    if (row) row.unread = 0
    await nextTick()
    if (scrollRef.value) scrollRef.value.scrollTop = scrollRef.value.scrollHeight
  } finally {
    chatLoading.value = false
  }
}

async function markAllRead() {
  if (!activePhone.value) return
  const data = await http.post('/console/inbound/read', { phone: activePhone.value })
  ElMessage.success(`已标记 ${data.count} 条为已读`)
  unreadCount.value = 0
  messages.value = messages.value.map((item) => ({ ...item, handled: true }))
  loadConversations()
}

async function sendReply() {
  if (!activePhone.value) return ElMessage.warning('请先选择会话')
  const content = replyText.value.trim()
  if (!content) return ElMessage.warning('请输入回复内容')
  sending.value = true
  try {
    const data = await http.post('/console/inbound/reply', { phone: activePhone.value, content })
    ElMessage.success(data.audited ? '回复已提交，等待平台审核后发送' : '回复已提交，正在发送')
    replyText.value = ''
    await openConversation(activePhone.value)
    loadConversations()
  } finally {
    sending.value = false
  }
}

async function openRules() {
  rulesDialog.value = true
  loadRules()
}

async function loadRules() {
  rulesLoading.value = true
  try {
    const data = await http.get('/console/auto-replies')
    rules.value = data.items || []
  } finally {
    rulesLoading.value = false
  }
}

function openRuleForm(row) {
  ruleForm.id = row?.id || null
  ruleForm.keyword = row?.keyword || ''
  ruleForm.content = row?.content || ''
  ruleForm.enabled = row?.enabled ?? true
  ruleDialog.value = true
}

async function saveRule() {
  if (!ruleForm.keyword.trim()) return ElMessage.warning('请填写触发关键词')
  if (!ruleForm.content.trim()) return ElMessage.warning('请填写自动回复内容')
  ruleSaving.value = true
  try {
    const payload = {
      keyword: ruleForm.keyword.trim(),
      content: ruleForm.content.trim(),
      enabled: ruleForm.enabled
    }
    if (ruleForm.id) {
      await http.put(`/console/auto-replies/${ruleForm.id}`, payload)
      ElMessage.success('规则已更新')
    } else {
      await http.post('/console/auto-replies', payload)
      ElMessage.success('规则已新增')
    }
    ruleDialog.value = false
    loadRules()
  } finally {
    ruleSaving.value = false
  }
}

async function toggleRule(row) {
  try {
    await http.put(`/console/auto-replies/${row.id}`, { enabled: row.enabled })
    ElMessage.success(row.enabled ? '规则已启用' : '规则已停用')
  } catch {
    row.enabled = !row.enabled
  }
}

async function removeRule(row) {
  await ElMessageBox.confirm(`确认删除关键词「${row.keyword}」的自动回复规则？`, '删除确认', {
    type: 'warning',
    confirmButtonText: '删除',
    cancelButtonText: '取消'
  })
  await http.delete(`/console/auto-replies/${row.id}`)
  ElMessage.success('规则已删除')
  loadRules()
}

async function simulate() {
  if (!simulateForm.phone.trim()) return ElMessage.warning('请输入手机号')
  if (!simulateForm.content.trim()) return ElMessage.warning('请输入回复内容')
  simulateSaving.value = true
  try {
    const data = await http.post('/console/inbound/simulate', { ...simulateForm })
    ElMessage.success(data.action === 'opt_out' ? '已接收并自动加入黑名单' : '已接收普通回复')
    simulateDialog.value = false
    simulateForm.phone = ''
    simulateForm.content = 'TD'
    searchConversations()
    if (activePhone.value) openConversation(activePhone.value)
  } finally {
    simulateSaving.value = false
  }
}

onMounted(loadConversations)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.inbound.title') }}</h1>
        <p>{{ t('console.inbound.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button v-if="can('inbound:write')" @click="openRules">
          <el-icon style="margin-right: 4px"><MagicStick /></el-icon>{{ t('console.inbound.autoReplyRules') }}
        </el-button>
        <el-button v-if="can('inbound:write')" type="primary" @click="simulateDialog = true">
          <el-icon style="margin-right: 4px"><ChatDotSquare /></el-icon>{{ t('console.inbound.simulate') }}
        </el-button>
      </div>
    </div>

    <div class="inbox">
      <aside class="card conv-panel" :aria-label="t('console.inbound.title')">
        <div class="conv-search">
          <el-input
            v-model="convQuery.keyword"
            :placeholder="t('console.campaignDetail.searchPhone')"
            clearable
            @keyup.enter="searchConversations"
            @clear="searchConversations"
          >
            <template #prefix><el-icon><Search /></el-icon></template>
          </el-input>
          <div class="row" style="gap: 6px; margin-top: 8px">
            <el-switch v-model="showFullPhone" size="small" :aria-label="t('console.members.showFullPhone')" />
            <span class="small muted">{{ t('console.members.showFullPhone') }}</span>
          </div>
        </div>
        <div v-loading="convLoading" class="conv-list">
          <div
            v-for="item in conversations"
            :key="item.phone"
            class="conv"
            :class="{ active: item.phone === activePhone }"
            @click="openConversation(item.phone)"
          >
            <div class="conv-head">
              <b>{{ showFullPhone ? item.phone : maskPhone(item.phone) }}</b>
              <span class="time">{{ shortTime(item.created_at) }}</span>
            </div>
            <div class="conv-body">
              <span class="preview">{{ item.content || t('console.inbound.emptyMessage') }}</span>
              <span v-if="item.unread" class="unread">{{ item.unread > 99 ? '99+' : item.unread }}</span>
            </div>
          </div>
          <div v-if="!conversations.length && !convLoading" class="empty">{{ t('console.inbound.emptyConversations') }}</div>
        </div>
        <div class="pager">
          <el-pagination
            v-model:current-page="convQuery.page"
            :page-size="convQuery.size"
            :total="convTotal"
            layout="prev, pager, next"
            small
            @current-change="loadConversations"
          />
        </div>
      </aside>

      <section class="card chat-panel">
        <template v-if="activePhone">
          <div class="chat-head">
            <div class="row" style="gap: 10px">
              <b>{{ activePhone }}</b>
              <span class="small muted">{{ t('console.inbound.inboundCount', { n: messages.length }) }}</span>
              <el-tag v-if="unreadCount" type="danger" size="small" effect="light">
                {{ t('console.inbound.unreadCount', { n: unreadCount }) }}
              </el-tag>
            </div>
            <el-button size="small" :disabled="!unreadCount" @click="markAllRead">{{ t('console.inbound.markAllRead') }}</el-button>
          </div>

          <div ref="scrollRef" v-loading="chatLoading" class="chat-body">
            <div v-for="item in thread" :key="item.id" class="msg">
              <div class="bubble-row">
                <div class="bubble">
                  <div class="bubble-text">{{ item.content || t('console.inbound.emptyMessage') }}</div>
                  <div class="bubble-meta">
                    <span>{{ item.created_at }}</span>
                    <el-tag v-if="item.action === 'opt_out'" type="danger" size="small" effect="plain">{{ t('console.inbound.autoOptOut') }}</el-tag>
                    <el-tag v-if="item.auto_reply" type="success" size="small" effect="plain">{{ t('console.inbound.autoReplied') }}</el-tag>
                  </div>
                </div>
              </div>
              <div v-if="item.reply_content" class="bubble-row right">
                <div class="bubble mine">
                  <div class="bubble-text">{{ item.reply_content }}</div>
                  <div class="bubble-meta">{{ item.reply_by || t('console.inbound.support') }} · {{ item.reply_at }}</div>
                </div>
              </div>
            </div>
            <div v-if="!thread.length && !chatLoading" class="empty">{{ t('console.inbound.noMessage') }}</div>
          </div>

          <div class="chat-foot">
            <el-input
              v-model="replyText"
              type="textarea"
              :rows="3"
              maxlength="500"
              show-word-limit
              :placeholder="t('console.inbound.replyPlaceholder')"
            />
            <div class="chat-actions">
              <span class="small muted">{{ t('console.inbound.replyHint') }}</span>
              <el-button v-if="can('inbound:write')" type="primary" :loading="sending" @click="sendReply">
                {{ t('console.inbound.sendReply') }}
              </el-button>
            </div>
          </div>
        </template>
        <div v-else class="empty chat-empty">
          <el-icon><ChatLineSquare /></el-icon>
          <p>{{ t('console.inbound.chatEmpty') }}</p>
        </div>
      </section>
    </div>

    <el-dialog v-model="rulesDialog" :title="t('console.inbound.rulesTitle')" width="720px">
      <div class="row-between" style="margin-bottom: 12px">
        <span class="small muted">{{ t('console.inbound.rulesHint') }}</span>
        <el-button v-if="can('inbound:write')" type="primary" @click="openRuleForm(null)">{{ t('console.inbound.newRule') }}</el-button>
      </div>
      <el-table v-loading="rulesLoading" :data="rules" style="width: 100%">
        <el-table-column prop="keyword" :label="t('console.inbound.colKeyword')" width="140" />
        <el-table-column prop="content" :label="t('console.inbound.colReplyContent')" min-width="220" show-overflow-tooltip>
          <template #default="{ row }">{{ row.content || '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="90">
          <template #default="{ row }">
            <el-switch
              v-model="row.enabled"
              :disabled="!can('inbound:write')"
              size="small"
              @change="toggleRule(row)"
            />
          </template>
        </el-table-column>
        <el-table-column prop="hit_count" :label="t('console.inbound.colHitCount')" width="90" />
        <el-table-column prop="created_at" :label="t('common.createdAt')" width="170" />
        <el-table-column :label="t('common.actions')" width="120" fixed="right">
          <template #default="{ row }">
            <el-button v-if="can('inbound:write')" link type="primary" @click="openRuleForm(row)">{{ t('common.edit') }}</el-button>
            <el-button v-if="can('inbound:write')" link type="danger" @click="removeRule(row)">{{ t('common.delete') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.inbound.emptyRules') }}</div></template>
      </el-table>
    </el-dialog>

    <el-dialog
      v-model="ruleDialog"
      :title="ruleForm.id ? t('console.inbound.ruleEditTitle') : t('console.inbound.ruleCreateTitle')"
      width="480px"
      append-to-body
    >
      <el-form label-width="90px">
        <el-form-item :label="t('console.inbound.keywordLabel')">
          <el-input v-model="ruleForm.keyword" maxlength="50" :placeholder="t('console.inbound.keywordPlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('console.inbound.replyContentLabel')">
          <el-input
            v-model="ruleForm.content"
            type="textarea"
            :rows="4"
            maxlength="500"
            show-word-limit
            :placeholder="t('console.inbound.replyContentPlaceholder')"
          />
        </el-form-item>
        <el-form-item :label="t('common.enable')">
          <el-switch v-model="ruleForm.enabled" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="ruleDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="ruleSaving" @click="saveRule">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="simulateDialog" :title="t('console.inbound.simulateTitle')" width="480px">
      <el-form label-width="86px">
        <el-form-item :label="t('console.inbound.simulatePhoneLabel')">
          <el-input v-model="simulateForm.phone" :placeholder="t('console.inbound.simulatePhonePlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('console.inbound.replyContentLabel')">
          <el-input v-model="simulateForm.content" :placeholder="t('console.inbound.simulateContentPlaceholder')" />
        </el-form-item>
      </el-form>
      <div class="hint-box">
        {{ t('console.inbound.simulateHint') }}
      </div>
      <template #footer>
        <el-button @click="simulateDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="simulateSaving" @click="simulate">{{ t('console.inbound.submitSimulate') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.inbox {
  display: grid;
  grid-template-columns: 290px minmax(0, 1fr);
  gap: 16px;
  align-items: stretch;
}

/* 小屏：会话列表与聊天区上下堆叠 */
@media (max-width: 992px) {
  .inbox {
    grid-template-columns: minmax(0, 1fr);
  }
}

.conv-panel {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  height: calc(100vh - 250px);
  min-height: 520px;
}

.conv-search {
  padding: 12px;
  border-bottom: 1px solid var(--line);
}

.conv-list {
  flex: 1;
  overflow-y: auto;
  padding: 6px;
}

.conv {
  padding: 10px;
  border-radius: 10px;
  cursor: pointer;
  transition: background 0.15s;
}

.conv:hover {
  background: #f5f8ff;
}

.conv.active {
  background: var(--brand-soft);
}

.conv-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 13px;
}

.conv-head b {
  color: var(--ink);
  font-weight: 600;
}

.conv-head .time {
  color: var(--muted);
  font-size: 12px;
}

.conv-body {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 4px;
}

.preview {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 12px;
  color: var(--muted);
}

.unread {
  flex: none;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 9px;
  background: var(--danger);
  color: #fff;
  font-size: 11px;
  line-height: 18px;
  text-align: center;
}

.conv-panel .pager {
  border-top: 1px solid var(--line);
  padding: 8px 0;
}

.chat-panel {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  height: calc(100vh - 250px);
  min-height: 520px;
}

.chat-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 16px;
  border-bottom: 1px solid var(--line);
}

.chat-body {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
  background: #fafbfe;
}

.msg {
  margin-bottom: 14px;
}

.bubble-row {
  display: flex;
  margin-bottom: 6px;
}

.bubble-row.right {
  justify-content: flex-end;
}

.bubble {
  max-width: 70%;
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
  display: flex;
  align-items: center;
  gap: 6px;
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

.chat-empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: var(--muted);
}

.chat-empty .el-icon {
  font-size: 34px;
}
</style>

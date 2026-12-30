<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import http from '../../api'
import { auth } from '../../stores/auth'
import { brace, money } from '../../utils/format'

const router = useRouter()
const { t } = useI18n()

const loading = ref(true)
const submitting = ref(false)
// 当前步骤：0 选收件人 / 1 写内容 / 2 确认发送
const step = ref(0)

// 分组、标签、签名、模板均复用新建群发页的同一批接口
const groups = ref([])
const tagList = ref([])
const signatures = ref([])
const templates = ref([])
const estimateData = ref(null)
const contentPreview = ref(null)

const form = reactive({
  mode: 'group',
  group_ids: [],
  tags: [],
  phonesText: '',
  signature_id: null,
  template_id: null,
  content: ''
})

// 手机号：支持换行、逗号、分号与空格分隔，按中国大陆手机号格式校验并去重
const PHONE_PATTERN = /^1[3-9]\d{9}$/
const phoneTokens = computed(() =>
  form.phonesText
    .split(/[\n,，;；\s]+/)
    .map((item) => item.trim())
    .filter(Boolean)
)
const phones = computed(() => [...new Set(phoneTokens.value.filter((item) => PHONE_PATTERN.test(item)))])
const invalidPhoneCount = computed(() => phoneTokens.value.filter((item) => !PHONE_PATTERN.test(item)).length)
const duplicatePhoneCount = computed(() => {
  const valid = phoneTokens.value.filter((item) => PHONE_PATTERN.test(item))
  return valid.length - new Set(valid).size
})

const approvedSignatures = computed(() => signatures.value.filter((item) => item.status === 'approved'))
const approvedTemplates = computed(() => templates.value.filter((item) => item.status === 'approved'))
const activeSignature = computed(() => approvedSignatures.value.find((item) => item.id === form.signature_id))

// 收件人结构与新建群发页保持一致，向导不提供等级 / 活跃度筛选
const recipient = computed(() => {
  if (form.mode === 'group')
    return { group_ids: form.group_ids, tags: [], levels: [], activity: [], phones: [], member_ids: [] }
  if (form.mode === 'tag')
    return { group_ids: [], tags: form.tags, levels: [], activity: [], phones: [], member_ids: [] }
  return { group_ids: [], tags: [], levels: [], activity: [], phones: phones.value, member_ids: [] }
})

const cost = computed(() => Number(estimateData.value?.cost || 0))
const unitPrice = computed(() => Number(estimateData.value?.unit_price || auth.enterprise?.price || 0))
const balance = computed(() => Number(auth.enterprise?.balance || 0))
const enough = computed(() => cost.value <= balance.value)
// 平台是否开启人工审核：与新建群发页一致，决定提交后的提示文案
const auditRequired = computed(() => auth.settings.audit_required === '1')
const receiverCount = computed(() => Number(estimateData.value?.count || 0))
const contentLength = computed(() => contentPreview.value?.length ?? form.content.length)
const contentParts = computed(() => contentPreview.value?.parts ?? estimateData.value?.parts ?? 0)

// 第一步必填校验：三种圈选方式各自要求至少一个有效收件人
const recipientsReady = computed(() => {
  if (form.mode === 'group') return form.group_ids.length > 0
  if (form.mode === 'tag') return form.tags.length > 0
  return phones.value.length > 0
})

let estimateTimer = null
function scheduleEstimate() {
  clearTimeout(estimateTimer)
  estimateTimer = setTimeout(runEstimate, 320)
}

let previewTimer = null
function scheduleContentPreview() {
  clearTimeout(previewTimer)
  previewTimer = setTimeout(runContentPreview, 500)
}

// 费用与人数预估：接口、请求体与新建群发页一致
async function runEstimate() {
  if (!form.content.trim()) {
    estimateData.value = null
    return
  }
  try {
    estimateData.value = await http.post('/console/estimate', {
      signature_id: form.signature_id,
      content: form.content,
      variable_values: {},
      recipient: recipient.value
    })
  } catch {
    estimateData.value = null
  }
}

// 字数与分段预览（失败静默，不影响填写）
async function runContentPreview() {
  if (!form.content.trim()) {
    contentPreview.value = null
    return
  }
  try {
    contentPreview.value = await http.post(
      '/console/templates/preview',
      { content: form.content, variables: {} },
      { silent: true }
    )
  } catch {
    contentPreview.value = null
  }
}

function applyTemplate(id) {
  const template = templates.value.find((item) => item.id === id)
  if (!template) return
  // 变量留空，发送时由会员资料自动填充，预览里保留 {name} 形式
  form.content = template.content
}

function next() {
  if (step.value === 0) {
    if (!recipientsReady.value) return ElMessage.warning(t('wizard.needRecipients'))
    step.value = 1
    return
  }
  if (step.value === 1) {
    if (!form.signature_id) return ElMessage.warning(t('wizard.needSignature'))
    if (!form.content.trim()) return ElMessage.warning(t('wizard.needContent'))
    if (estimateData.value?.blocked_words?.length)
      return ElMessage.warning(t('wizard.blockedWords', { words: estimateData.value.blocked_words.join('、') }))
    step.value = 2
    // 进入确认页前再刷一次预估，保证人数与费用是最新值
    runEstimate()
  }
}

async function submit() {
  if (!receiverCount.value) return ElMessage.warning(t('wizard.needRecipients'))
  if (estimateData.value?.blocked_words?.length)
    return ElMessage.warning(t('wizard.blockedWords', { words: estimateData.value.blocked_words.join('、') }))
  if (!enough.value) return ElMessage.warning(t('wizard.insufficientBalance'))

  submitting.value = true
  try {
    // 创建接口与请求体字段同 CampaignCreate.vue，submit: true 表示直接提交发送
    const data = await http.post('/console/campaigns', {
      title: t('wizard.defaultTitle'),
      signature_id: form.signature_id,
      template_id: form.template_id,
      content: form.content,
      ab_enabled: false,
      content_b: '',
      ab_split: 50,
      variable_values: {},
      recipient: recipient.value,
      send_type: 'now',
      scheduled_at: null,
      submit: true
    })
    ElMessage.success(t('wizard.success'))
    router.push(`/console/campaigns/${data.id}`)
  } finally {
    submitting.value = false
  }
}

watch(
  () => [form.content, form.signature_id, form.mode, form.group_ids, form.tags, form.phonesText],
  scheduleEstimate,
  { deep: true }
)

watch(() => form.content, scheduleContentPreview)

onMounted(async () => {
  loading.value = true
  try {
    const [sig, tpl, grp, tags] = await Promise.all([
      http.get('/console/signatures'),
      http.get('/console/templates', { params: { size: 100 } }),
      http.get('/console/member-groups'),
      http.get('/console/members/tags')
    ])
    signatures.value = sig
    templates.value = tpl.items
    groups.value = grp.items
    tagList.value = tags
    // 默认带上第一个已审核签名，减少一步操作
    const approved = sig.find((item) => item.status === 'approved')
    if (approved) form.signature_id = approved.id
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h1>{{ t('wizard.title') }}</h1>
        <p>{{ t('wizard.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button @click="router.push('/console/campaigns')">{{ t('wizard.backToList') }}</el-button>
      </div>
    </div>

    <section class="card wizard-steps">
      <div class="card-pad">
        <el-steps :active="step" align-center finish-status="success">
          <el-step :title="t('wizard.stepRecipients')" />
          <el-step :title="t('wizard.stepContent')" />
          <el-step :title="t('wizard.stepConfirm')" />
        </el-steps>
      </div>
    </section>

    <!-- 第一步：选收件人 -->
    <section v-show="step === 0" class="card">
      <div class="card-head">
        <h2><span class="step">1</span>{{ t('wizard.stepRecipients') }}</h2>
        <div class="actions">
          <el-radio-group v-model="form.mode" size="small">
            <el-radio-button value="group">{{ t('wizard.byGroup') }}</el-radio-button>
            <el-radio-button value="tag">{{ t('wizard.byTag') }}</el-radio-button>
            <el-radio-button value="phones">{{ t('wizard.byPhones') }}</el-radio-button>
          </el-radio-group>
        </div>
      </div>
      <div class="card-pad">
        <p class="small muted wizard-hint">{{ t('wizard.recipientsHint') }}</p>

        <template v-if="form.mode === 'group'">
          <el-checkbox-group v-model="form.group_ids" class="wizard-picker">
            <el-checkbox v-for="item in groups" :key="item.id" :value="item.id" border>
              {{ item.name }} · {{ t('wizard.groupMembers', { n: item.member_count }) }}
            </el-checkbox>
          </el-checkbox-group>
          <div v-if="!groups.length" class="empty">{{ t('wizard.emptyGroups') }}</div>
        </template>

        <template v-else-if="form.mode === 'tag'">
          <el-select
            v-model="form.tags"
            multiple
            filterable
            clearable
            :aria-label="t('wizard.tagPlaceholder')"
            :placeholder="t('wizard.tagPlaceholder')"
            style="width: 100%"
          >
            <el-option v-for="item in tagList" :key="item.tag" :label="`${item.tag} (${item.count})`" :value="item.tag" />
          </el-select>
          <div v-if="!tagList.length" class="empty">{{ t('wizard.emptyTags') }}</div>
        </template>

        <template v-else>
          <el-input v-model="form.phonesText" type="textarea" :rows="6" :placeholder="t('wizard.phonesPlaceholder')" />
          <div class="row wrap wizard-phones">
            <span class="small wizard-ok">{{ t('wizard.phonesValid', { n: phones.length }) }}</span>
            <span v-if="invalidPhoneCount" class="small muted">{{ t('wizard.phonesInvalid', { n: invalidPhoneCount }) }}</span>
            <span v-if="duplicatePhoneCount" class="small muted">{{ t('wizard.phonesDuplicate', { n: duplicatePhoneCount }) }}</span>
          </div>
        </template>
      </div>
    </section>

    <!-- 第二步：写内容 -->
    <section v-show="step === 1" class="card">
      <div class="card-head"><h2><span class="step">2</span>{{ t('wizard.stepContent') }}</h2></div>
      <div class="card-pad">
        <el-form label-width="96px">
          <el-form-item :label="t('wizard.signature')" required>
            <el-select v-model="form.signature_id" :placeholder="t('wizard.signaturePlaceholder')" style="width: 100%">
              <el-option v-for="item in approvedSignatures" :key="item.id" :label="`【${item.content}】`" :value="item.id" />
            </el-select>
            <div v-if="!approvedSignatures.length" class="hint-box wizard-hint">
              {{ t('wizard.noSignature') }}
              <router-link class="link" to="/console/signatures">{{ t('wizard.applySignature') }}</router-link>
            </div>
          </el-form-item>

          <el-form-item :label="t('wizard.template')">
            <el-select
              v-model="form.template_id"
              clearable
              :placeholder="t('wizard.templatePlaceholder')"
              style="width: 100%"
              @change="applyTemplate"
            >
              <el-option v-for="item in approvedTemplates" :key="item.id" :label="item.title" :value="item.id" />
            </el-select>
          </el-form-item>

          <el-form-item :label="t('wizard.content')" required>
            <el-input
              v-model="form.content"
              type="textarea"
              :rows="6"
              maxlength="500"
              show-word-limit
              :placeholder="t('wizard.contentPlaceholder')"
              @input="form.template_id = null"
            />
            <div class="row wrap wizard-meta">
              <span class="small muted">{{ t('wizard.insertVariable') }}</span>
              <el-button v-for="v in ['name', 'phone']" :key="v" size="small" plain @click="form.content += brace(v)">
                {{ brace(v) }}
              </el-button>
              <span class="small muted wizard-meta-right">{{ t('wizard.contentStats', { length: contentLength, parts: contentParts }) }}</span>
            </div>
            <div class="small muted wizard-hint">{{ t('wizard.variableHint', { name: brace('name'), phone: brace('phone') }) }}</div>
          </el-form-item>
        </el-form>

        <el-alert
          v-if="contentPreview?.missing?.length"
          type="info"
          :closable="false"
          show-icon
          :title="t('wizard.missingVariables', { names: contentPreview.missing.join('、') })"
        />
        <el-alert
          v-if="estimateData?.warned_words?.length"
          type="warning"
          :closable="false"
          show-icon
          :title="t('wizard.warnedWords', { words: estimateData.warned_words.join('、') })"
        />
        <el-alert
          v-if="estimateData?.blocked_words?.length"
          type="error"
          :closable="false"
          show-icon
          :title="t('wizard.blockedWords', { words: estimateData.blocked_words.join('、') })"
        />

        <div class="wizard-cost">
          <div class="row-between">
            <span class="muted small">{{ t('wizard.unitPriceLabel') }}</span>
            <span>{{ t('wizard.unitPrice', { price: money(unitPrice) }) }}</span>
          </div>
          <div class="row-between">
            <span class="muted small">{{ t('wizard.estimatedCostLabel') }}</span>
            <b class="wizard-amount">{{ t('wizard.amountYuan', { amount: money(cost) }) }}</b>
          </div>
          <div class="row-between">
            <span class="muted small">{{ t('wizard.balanceLabel') }}</span>
            <span :style="{ color: enough ? 'var(--ok-text)' : 'var(--danger)' }">{{ t('wizard.amountYuan', { amount: money(balance) }) }}</span>
          </div>
        </div>
      </div>
    </section>

    <!-- 第三步：确认发送 -->
    <section v-show="step === 2" class="card">
      <div class="card-head"><h2><span class="step">3</span>{{ t('wizard.stepConfirm') }}</h2></div>
      <div class="card-pad stack">
        <div class="row-between">
          <span class="muted small">{{ t('wizard.receiverCount') }}</span>
          <b>{{ t('wizard.peopleCount', { n: receiverCount }) }}</b>
        </div>
        <div v-if="estimateData && (estimateData.excluded_blacklist || estimateData.excluded_freq)" class="row-between">
          <span class="muted small">{{ t('wizard.complianceExcluded') }}</span>
          <span class="small">
            {{ t('wizard.excludedDetail', { blacklist: estimateData.excluded_blacklist || 0, freq: estimateData.excluded_freq || 0 }) }}
          </span>
        </div>
        <div class="row-between">
          <span class="muted small">{{ t('wizard.signature') }}</span>
          <b>{{ activeSignature ? `【${activeSignature.content}】` : '-' }}</b>
        </div>
        <div class="row-between">
          <span class="muted small">{{ t('wizard.estimatedCostLabel') }}</span>
          <b class="wizard-amount">{{ t('wizard.amountYuan', { amount: money(cost) }) }}</b>
        </div>
        <div class="soft-divider"></div>
        <div>
          <div class="small muted wizard-preview-label">{{ t('wizard.previewTitle') }}</div>
          <div class="preview-bubble">{{ estimateData?.sample || form.content || t('wizard.previewEmpty') }}</div>
        </div>
        <el-alert type="warning" :closable="false" show-icon :title="auditRequired ? t('wizard.auditNotice') : t('wizard.sendNotice')" />
      </div>
    </section>

    <div class="row wizard-actions">
      <el-button v-if="step > 0" @click="step -= 1">{{ t('wizard.prev') }}</el-button>
      <el-button v-if="step < 2" type="primary" @click="next">{{ t('wizard.next') }}</el-button>
      <el-button v-else type="primary" :loading="submitting" @click="submit">{{ t('wizard.confirmSend') }}</el-button>
    </div>
  </div>
</template>

<style scoped>
.wizard-steps {
  margin-bottom: 16px;
}

.step {
  display: inline-grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--brand-soft);
  color: var(--brand);
  font-size: 12px;
  margin-right: 8px;
  font-weight: 600;
}

.wizard-hint {
  margin: 0 0 12px;
}

.wizard-picker {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.wizard-phones,
.wizard-meta {
  margin-top: 10px;
  gap: 10px;
}

.wizard-meta-right {
  margin-left: auto;
}

.wizard-ok {
  color: var(--ok-text);
}

.wizard-cost {
  margin-top: 14px;
  padding: 12px 14px;
  background: var(--panel-bg-soft);
  border: 1px solid var(--line);
  border-radius: 10px;
}

.wizard-amount {
  font-size: 17px;
  color: var(--brand);
}

.wizard-preview-label {
  margin-bottom: 6px;
}

.preview-bubble {
  background: #eef4ff;
  border: 1px solid #d6e4ff;
  border-radius: 4px 14px 14px 14px;
  padding: 12px 14px;
  font-size: 13px;
  line-height: 1.7;
  color: #1e3a8a;
  max-width: 520px;
  word-break: break-all;
}

.wizard-actions {
  margin-top: 16px;
  justify-content: flex-end;
  gap: 10px;
}
</style>

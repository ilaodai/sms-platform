<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { auth } from '../../stores/auth'
import { brace, money } from '../../utils/format'

const router = useRouter()
const route = useRoute()
const { t } = useI18n()
const loading = ref(true)
const submitting = ref(false)
const editId = computed(() => (route.query.edit ? Number(route.query.edit) : null))
const isEdit = computed(() => !!editId.value)

const signatures = ref([])
const templates = ref([])
const groups = ref([])
const tagList = ref([])
const estimateData = ref(null)
// 内容字数/分段提示（调用预览接口，失败静默不影响填写）
const contentPreview = ref(null)
// 提交后后端返回的提醒级敏感词（[{word, category}]）：仅提示，不阻断提交
const warnings = ref([])
const savedId = ref(null)

// 素材库插入：打开弹窗时记住内容文本框的光标位置，选中素材后插入到该位置
const contentRef = ref()
const materialDialog = ref(false)
const materialLoading = ref(false)
const materialType = ref('text')
const materialList = ref([])
const cursorPos = ref(null)
const filteredMaterials = computed(() => materialList.value.filter((item) => item.type === materialType.value))

const form = reactive({
  title: '',
  signature_id: null,
  template_id: null,
  content: '',
  ab_enabled: false,
  content_b: '',
  ab_split: 50,
  variable_values: {},
  mode: 'group',
  group_ids: [],
  tags: [],
  levels: [],
  activity: [],
  phonesText: '',
  send_type: 'now',
  scheduled_at: ''
})

const auditRequired = computed(() => auth.settings.audit_required === '1')
const levelOptions = ['普通会员', '银卡会员', '金卡会员', '铂金会员']
const activityOptions = [
  { value: 'active', label: '活跃（近 30 天有互动）' },
  { value: 'silent', label: '沉睡（31-90 天未互动）' },
  { value: 'lost', label: '流失（超 90 天或从未互动）' }
]
const approvedSignatures = computed(() => signatures.value.filter((i) => i.status === 'approved'))
const approvedTemplates = computed(() => templates.value.filter((i) => i.status === 'approved'))
const pendingSignature = computed(() => signatures.value.some((i) => i.status === 'pending'))

const variables = computed(() => {
  const matched = form.content.match(/\{(\w+)\}/g) || []
  return [...new Set(matched.map((i) => i.replace(/[{}]/g, '')))]
})

const phones = computed(() =>
  form.phonesText
    .split(/[\n,，;；\s]+/)
    .map((i) => i.trim())
    .filter(Boolean)
)

const recipient = computed(() => {
  if (form.mode === 'group')
    return { group_ids: form.group_ids, tags: form.tags, levels: form.levels, activity: form.activity, phones: [], member_ids: [] }
  if (form.mode === 'tag')
    return { group_ids: [], tags: form.tags, levels: form.levels, activity: form.activity, phones: [], member_ids: [] }
  return { group_ids: [], tags: [], levels: [], activity: [], phones: phones.value, member_ids: [] }
})

const cost = computed(() => Number(estimateData.value?.cost || 0))
const balance = computed(() => Number(auth.enterprise?.balance || 0))
const enough = computed(() => cost.value <= balance.value)

let timer = null
function scheduleEstimate() {
  clearTimeout(timer)
  timer = setTimeout(runEstimate, 320)
}

let previewTimer = null
function scheduleContentPreview() {
  clearTimeout(previewTimer)
  previewTimer = setTimeout(runContentPreview, 500)
}

async function runContentPreview() {
  if (!form.content.trim()) {
    contentPreview.value = null
    return
  }
  try {
    contentPreview.value = await http.post(
      '/console/templates/preview',
      { content: form.content, variables: form.variable_values },
      { silent: true }
    )
  } catch {
    contentPreview.value = null
  }
}

async function runEstimate() {
  if (!form.content.trim()) {
    estimateData.value = null
    return
  }
  try {
    estimateData.value = await http.post('/console/estimate', {
      signature_id: form.signature_id,
      content: form.content,
      variable_values: form.variable_values,
      recipient: recipient.value
    })
  } catch {
    estimateData.value = null
  }
}

function applyTemplate(id) {
  const template = templates.value.find((i) => i.id === id)
  if (!template) return
  form.content = template.content
  form.variable_values = {}
  for (const name of template.variables || []) form.variable_values[name] = ''
}

function switchMode(mode) {
  form.mode = mode
}

async function openMaterialPicker() {
  const textarea = contentRef.value?.textarea
  cursorPos.value = textarea ? textarea.selectionStart : null
  materialType.value = 'text'
  materialDialog.value = true
  materialLoading.value = true
  try {
    const data = await http.get('/console/materials', { params: { size: 100 } })
    materialList.value = data.items || []
  } finally {
    materialLoading.value = false
  }
}

function insertMaterial(item) {
  const current = form.content || ''
  const pos = cursorPos.value
  const next =
    pos === null || pos < 0 || pos > current.length
      ? current + item.content
      : current.slice(0, pos) + item.content + current.slice(pos)
  if (next.length > 500) return ElMessage.warning('插入后内容将超过 500 字，请精简后再插入')
  // 直接赋值即可，原有的字数预览、费用预估与变量提示 watch 会自动跟进
  form.content = next
  form.template_id = null
  materialDialog.value = false
  ElMessage.success('已插入到内容中')
}

function copyMaterialLink(item) {
  const url = `${window.location.origin}/api/console/materials/${item.id}/file`
  navigator.clipboard
    .writeText(url)
    .then(() => ElMessage.success('图片链接已复制'))
    .catch(() => ElMessage.warning(`请手动复制：${url}`))
}

function payload(submit) {
  return {
    title: form.title || '未命名群发任务',
    signature_id: form.signature_id,
    template_id: form.template_id,
    content: form.content,
    ab_enabled: form.ab_enabled,
    content_b: form.ab_enabled ? form.content_b : '',
    ab_split: form.ab_split,
    variable_values: form.variable_values,
    recipient: recipient.value,
    send_type: form.send_type,
    scheduled_at: form.send_type === 'schedule' ? form.scheduled_at : null,
    submit
  }
}

function validate() {
  if (!form.signature_id) return '请选择短信签名'
  if (!form.content.trim()) return '请填写短信内容或选择模板'
  if (form.ab_enabled) {
    if (!form.content_b.trim()) return '开启 A/B 测试后请填写 B 版短信内容'
    if (form.ab_split < 1 || form.ab_split > 99) return 'A 版占比需在 1-99 之间'
  }
  if (!estimateData.value?.count) return '请选择至少一个有效收件人'
  if (form.send_type === 'schedule' && !form.scheduled_at) return '请选择定时发送时间'
  if (estimateData.value?.blocked_words?.length) return `内容包含违规词：${estimateData.value.blocked_words.join('、')}`
  return ''
}

async function save(submit) {
  const error = validate()
  if (error) return ElMessage.warning(error)
  if (submit && !enough.value) return ElMessage.warning('账户余额不足，请先充值')

  if (submit) {
    const text = auditRequired.value
      ? `本次将向 ${estimateData.value.count} 位会员发送短信，预计消费 ${money(cost.value)} 元，提交后需平台审核。确定提交吗？`
      : `本次将立即向 ${estimateData.value.count} 位会员发送短信，预计消费 ${money(cost.value)} 元，确定发送吗？`
    await ElMessageBox.confirm(text, auditRequired.value ? '提交审核' : '立即发送', { type: 'warning' })
  }

  submitting.value = true
  try {
    const data = isEdit.value
      ? await http.put(`/console/campaigns/${editId.value}`, payload(submit))
      : await http.post('/console/campaigns', payload(submit))
    warnings.value = data?.warnings || []
    savedId.value = data?.id || null
    ElMessage.success(submit ? '任务已提交' : isEdit.value ? '修改已保存' : '草稿已保存')
    // 命中提醒级敏感词时留在当前页展示 el-alert，用户可继续核对文案后再去任务详情
    if (!warnings.value.length) router.replace(`/console/campaigns/${data.id}`)
  } finally {
    submitting.value = false
  }
}

function fillForm(data) {
  form.title = data.title || ''
  form.signature_id = data.signature_id || null
  form.template_id = data.template_id || null
  form.content = data.content || ''
  form.ab_enabled = !!data.ab_enabled
  form.content_b = data.content_b || ''
  form.ab_split = data.ab_split || 50
  form.variable_values = { ...(data.variable_values || {}) }
  const recipient = data.recipient || {}
  form.group_ids = recipient.group_ids || []
  form.tags = recipient.tags || []
  form.levels = recipient.levels || []
  form.activity = recipient.activity || []
  form.phonesText = (recipient.phones || []).join('\n')
  form.mode = form.phonesText ? 'phones' : form.group_ids.length ? 'group' : 'tag'
  form.send_type = data.send_type || 'now'
  form.scheduled_at = data.scheduled_at || ''
}

watch(
  () => [form.content, form.signature_id, form.mode, form.group_ids, form.tags, form.levels, form.activity, form.phonesText, form.variable_values],
  scheduleEstimate,
  { deep: true }
)

watch(() => [form.content, form.variable_values], scheduleContentPreview, { deep: true })

onMounted(async () => {
  loading.value = true
  try {
    const requests = [
      http.get('/console/signatures'),
      http.get('/console/templates', { params: { size: 100 } }),
      http.get('/console/member-groups'),
      http.get('/console/members/tags')
    ]
    if (editId.value) requests.push(http.get(`/console/campaigns/${editId.value}`))
    const [sig, tpl, grp, tags, campaign] = await Promise.all(requests)
    signatures.value = sig
    templates.value = tpl.items
    groups.value = grp.items
    tagList.value = tags
    if (campaign) {
      fillForm(campaign)
      runEstimate()
    } else {
      const approved = sig.find((i) => i.status === 'approved')
      if (approved) form.signature_id = approved.id
      const approvedTpl = tpl.items.find((i) => i.status === 'approved')
      if (approvedTpl) {
        form.template_id = approvedTpl.id
        applyTemplate(approvedTpl.id)
      }
    }
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h1>{{ isEdit ? t('console.campaignCreate.titleEdit') : t('console.campaignCreate.title') }}</h1>
        <p>
          {{ isEdit ? t('console.campaignCreate.subtitleEdit') : (auditRequired ? t('console.campaignCreate.subtitleAudit') : t('console.campaignCreate.subtitleSend')) }}
        </p>
      </div>
      <div class="actions">
        <el-button @click="router.back()">{{ t('common.back') }}</el-button>
        <el-button :loading="submitting" @click="save(false)">{{ isEdit ? t('console.campaignCreate.saveEdit') : t('console.campaignCreate.saveDraft') }}</el-button>
        <el-button type="primary" :loading="submitting" @click="save(true)">
          {{ auditRequired ? t('console.campaignCreate.submitReview') : t('console.campaignCreate.sendNow') }}
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="warnings.length"
      type="warning"
      show-icon
      closable
      style="margin-bottom: 14px"
      :title="`提醒级敏感词：${warnings.map((i) => i.word).join('、')}`"
      description="提醒级敏感词不会阻断提交，但可能影响审核通过率，建议调整文案后重新保存。"
      @close="warnings = []"
    />
    <div v-if="warnings.length && savedId" class="row" style="margin: -6px 0 14px">
      <el-button size="small" @click="router.replace(`/console/campaigns/${savedId}`)">查看任务详情</el-button>
    </div>

    <div class="create-layout">
      <div class="stack">
        <section class="card">
          <div class="card-head"><h2><span class="step">1</span>{{ t('console.campaignCreate.basicInfo') }}</h2></div>
          <div class="card-pad">
            <el-form label-width="86px">
              <el-form-item :label="t('console.campaignCreate.taskName')">
                <el-input v-model="form.title" :placeholder="t('console.campaignCreate.taskNamePlaceholder')" maxlength="40" show-word-limit />
              </el-form-item>
              <el-form-item :label="t('console.campaignCreate.signature')">
                <div class="signature-grid">
                  <div
                    v-for="item in approvedSignatures"
                    :key="item.id"
                    class="signature-card"
                    :class="{ active: form.signature_id === item.id }"
                    @click="form.signature_id = item.id"
                  >
                    【{{ item.content }}】
                  </div>
                  <div v-if="!approvedSignatures.length" class="hint-box" style="width: 100%">
                    暂无可用签名，请先
                    <router-link to="/console/signatures" class="link">{{ t('console.campaignCreate.applySignature') }}</router-link>
                    {{ pendingSignature ? '（已有签名在审核中）' : '' }}
                  </div>
                </div>
              </el-form-item>
            </el-form>
          </div>
        </section>

        <section class="card">
          <div class="card-head">
            <h2><span class="step">2</span>{{ t('console.campaignCreate.content') }}</h2>
            <div class="actions">
              <el-button size="default" @click="openMaterialPicker">
                <el-icon style="margin-right: 4px"><FolderOpened /></el-icon>从素材库插入
              </el-button>
              <el-select
                v-model="form.template_id"
                :aria-label="t('console.campaignCreate.templatePlaceholder')"
                :placeholder="t('console.campaignCreate.templatePlaceholder')"
                clearable
                style="width: 230px"
                @change="applyTemplate"
              >
                <el-option v-for="item in approvedTemplates" :key="item.id" :label="item.title" :value="item.id" />
              </el-select>
            </div>
          </div>
          <div class="card-pad">
            <el-input
              ref="contentRef"
              v-model="form.content"
              type="textarea"
              :rows="5"
              maxlength="500"
              show-word-limit
              placeholder="请输入短信内容，可使用 {name}、{phone} 等变量，系统会按会员资料自动替换"
              @input="form.template_id = null"
            />
            <div class="row wrap" style="margin-top: 10px; gap: 6px">
              <span class="small muted">{{ t('console.campaignCreate.insertVariable') }}</span>
              <el-button v-for="v in ['name', 'phone']" :key="v" size="small" plain @click="form.content += `{${v}}`">
                {{ brace(v) }}
              </el-button>
              <span class="small muted" style="margin-left: auto">
                <template v-if="contentPreview">{{ t('console.campaignCreate.contentStats', { length: contentPreview.length, parts: contentPreview.parts }) }} </template>
                {{ t('console.campaignCreate.billingHint', { parts: estimateData?.parts || 0 }) }}
              </span>
            </div>

            <div v-if="variables.length" class="variable-box">
              <div class="small" style="margin-bottom: 8px">{{ t('console.campaignCreate.variableDefault') }}</div>
              <div class="variable-grid">
                <div v-for="name in variables" :key="name" class="row">
                  <span class="chip blue mono">{{ brace(name) }}</span>
                  <el-input v-model="form.variable_values[name]" size="small" :placeholder="t('console.campaignCreate.defaultValue')" />
                </div>
              </div>
            </div>

            <div class="row" style="margin-top: 14px; gap: 10px">
              <el-switch v-model="form.ab_enabled" :aria-label="t('console.campaignCreate.abTest')" :active-text="t('console.campaignCreate.abTest')" />
              <span class="small muted">开启后按占比把收件人分成 A/B 两版内容，对比发送效果</span>
            </div>

            <div v-if="form.ab_enabled" class="ab-box">
              <div class="small muted" style="margin-bottom: 6px">{{ t('console.campaignCreate.contentB') }}</div>
              <el-input
                v-model="form.content_b"
                type="textarea"
                :rows="4"
                maxlength="500"
                show-word-limit
                placeholder="请输入 B 版短信内容，同样支持 {name} 等变量，签名自动添加"
              />
              <div class="row" style="margin-top: 12px; gap: 14px">
                <span class="small muted" style="white-space: nowrap">{{ t('console.campaignCreate.versionARatio') }}</span>
                <el-slider v-model="form.ab_split" :min="1" :max="99" :step="1" style="flex: 1" />
                <el-input-number v-model="form.ab_split" :min="1" :max="99" size="small" style="width: 100px" />
                <span class="small muted">%</span>
              </div>
              <div v-if="estimateData?.count" class="small muted" style="margin-top: 4px">
                {{ t('console.campaignCreate.abSplitHint', { a: Math.round((estimateData.count * form.ab_split) / 100), b: estimateData.count - Math.round((estimateData.count * form.ab_split) / 100) }) }}
              </div>
            </div>

            <div v-if="estimateData?.sample" class="preview-box">
              <div class="small muted" style="margin-bottom: 6px">{{ t('console.campaignCreate.previewTitle') }}</div>
              <div class="preview-bubble">{{ estimateData.sample }}</div>
            </div>

            <el-alert
              v-if="contentPreview?.missing?.length"
              type="warning"
              :closable="false"
              show-icon
              style="margin-top: 12px"
              :title="`以下变量未填写默认值：${contentPreview.missing.join('、')}`"
              description="发送时会用会员资料自动填充，仍为空的变量在短信中留空，建议补全默认值。"
            />

            <el-alert
              v-if="estimateData?.warned_words?.length"
              type="warning"
              :closable="false"
              show-icon
              style="margin-top: 12px"
              :title="`内容包含风险词：${estimateData.warned_words.join('、')}`"
              description="风险词不会阻止发送，但可能影响审核通过率，建议调整文案。"
            />
            <el-alert
              v-if="estimateData?.blocked_words?.length"
              type="error"
              :closable="false"
              show-icon
              style="margin-top: 12px"
              :title="`内容包含违规词：${estimateData.blocked_words.join('、')}`"
              description="违规内容无法提交，请修改后再试。"
            />
          </div>
        </section>

        <section class="card">
          <div class="card-head">
            <h2><span class="step">3</span>{{ t('console.campaignCreate.chooseReceivers') }}</h2>
            <div class="actions">
              <el-radio-group :model-value="form.mode" size="small" @update:model-value="switchMode">
                <el-radio-button value="group">{{ t('console.campaignCreate.byGroup') }}</el-radio-button>
                <el-radio-button value="tag">{{ t('console.campaignCreate.byTag') }}</el-radio-button>
                <el-radio-button value="phones">{{ t('console.campaignCreate.manualInput') }}</el-radio-button>
              </el-radio-group>
            </div>
          </div>
          <div class="card-pad">
            <template v-if="form.mode === 'group'">
              <div class="group-picker">
                <label
                  v-for="item in groups"
                  :key="item.id"
                  class="group-option"
                  :class="{ active: form.group_ids.includes(item.id) }"
                >
                  <el-checkbox v-model="form.group_ids" :value="item.id" :aria-label="item.name" />
                  <div>
                    <b>{{ item.name }}</b>
                    <div class="small muted">{{ t('console.campaignCreate.groupMembers', { n: item.member_count }) }}</div>
                  </div>
                </label>
              </div>
              <div class="row wrap" style="margin-top: 14px">
                <span class="small muted">{{ t('console.campaignCreate.filterByTag') }}</span>
                <el-select v-model="form.tags" multiple collapse-tags clearable :aria-label="t('console.campaignCreate.allTags')" :placeholder="t('console.campaignCreate.allTags')" style="min-width: 240px">
                  <el-option v-for="item in tagList" :key="item.tag" :label="`${item.tag} (${item.count})`" :value="item.tag" />
                </el-select>
              </div>
            </template>

            <template v-else-if="form.mode === 'tag'">
              <div class="small muted" style="margin-bottom: 10px">按会员标签圈选，跨分组生效</div>
              <el-select v-model="form.tags" multiple filterable :placeholder="t('console.campaignCreate.chooseTags')" style="width: 100%">
                <el-option v-for="item in tagList" :key="item.tag" :label="`${item.tag} (${item.count})`" :value="item.tag" />
              </el-select>
            </template>

            <template v-else>
              <el-input
                v-model="form.phonesText"
                type="textarea"
                :rows="5"
                :placeholder="t('console.campaignCreate.phonesPlaceholder')"
              />
              <div class="small muted" style="margin-top: 6px">{{ t('console.campaignCreate.phonesRecognized', { n: phones.length }) }}</div>
            </template>

            <div v-if="form.mode !== 'phones'" class="layer-filter">
              <div class="row wrap" style="gap: 10px">
                <span class="small muted" style="white-space: nowrap">{{ t('console.campaignCreate.memberLevel') }}</span>
                <el-select
                  v-model="form.levels"
                  multiple
                  collapse-tags
                  collapse-tags-tooltip
                  clearable
                  :aria-label="t('console.campaignCreate.memberLevel')"
                  :placeholder="t('console.campaignCreate.allLevels')"
                  style="min-width: 240px"
                >
                  <el-option v-for="item in levelOptions" :key="item" :label="item" :value="item" />
                </el-select>
                <span class="small muted" style="white-space: nowrap; margin-left: 6px">{{ t('console.campaignCreate.activity') }}</span>
                <el-select
                  v-model="form.activity"
                  multiple
                  collapse-tags
                  collapse-tags-tooltip
                  clearable
                  :aria-label="t('console.campaignCreate.activity')"
                  :placeholder="t('console.campaignCreate.allActivity')"
                  style="min-width: 260px"
                >
                  <el-option v-for="item in activityOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
              </div>
              <div class="small muted" style="margin-top: 8px">
                等级与活跃度可与上面的分组、标签叠加（同时满足才命中）；不选分组时按等级 / 活跃度全量圈选会员。
              </div>
            </div>
          </div>
        </section>

        <section class="card">
          <div class="card-head"><h2><span class="step">4</span>{{ t('console.campaignCreate.sendSettings') }}</h2></div>
          <div class="card-pad">
            <el-radio-group v-model="form.send_type">
              <el-radio value="now">{{ t('console.campaignCreate.sendNow') }}</el-radio>
              <el-radio value="schedule">{{ t('console.campaignCreate.sendScheduled') }}</el-radio>
            </el-radio-group>
            <el-date-picker
              v-if="form.send_type === 'schedule'"
              v-model="form.scheduled_at"
              type="datetime"
              value-format="YYYY-MM-DD HH:mm:ss"
              :placeholder="t('console.campaignCreate.sendTimePlaceholder')"
              style="margin-left: 16px"
              :disabled-date="(date) => date.getTime() < Date.now() - 86400000"
            />
            <div class="hint-box" style="margin-top: 14px">
              发送时间为北京时间；定时任务到点自动进入通道队列，若账户余额不足将自动暂停并提示充值。
            </div>
          </div>
        </section>
      </div>

      <aside class="summary" :aria-label="t('console.campaignCreate.estimate')">
        <div class="card">
          <div class="card-head"><h2>{{ t('console.campaignCreate.estimate') }}</h2></div>
          <div class="card-pad stack">
            <div class="row-between">
              <span class="muted small">{{ t('console.campaignCreate.validReceivers') }}</span>
              <b>{{ t('console.campaignCreate.peopleCount', { n: estimateData?.count || 0 }) }}</b>
            </div>
            <div
              v-if="estimateData && (estimateData.excluded_blacklist || estimateData.excluded_freq)"
              class="row-between"
            >
              <span class="muted small">{{ t('console.campaignCreate.complianceExcluded') }}</span>
              <span class="small">
                {{ t('console.campaignCreate.excludedDetail', { blacklist: estimateData.excluded_blacklist || 0, freq: estimateData.excluded_freq || 0 }) }}
              </span>
            </div>
            <div class="row-between">
              <span class="muted small">{{ t('console.campaignCreate.billingParts') }}</span>
              <b>{{ t('console.campaignCreate.partsCount', { n: estimateData?.parts || 0 }) }}</b>
            </div>
            <div class="row-between">
              <span class="muted small">{{ t('console.campaignCreate.unitPrice') }}</span>
              <span>{{ t('console.campaignCreate.pricePerMessage', { price: money(estimateData?.unit_price || auth.enterprise?.price) }) }}</span>
            </div>
            <div class="soft-divider"></div>
            <div class="row-between">
              <span class="muted small">{{ t('console.campaignCreate.estimatedCost') }}</span>
              <b style="font-size: 21px; color: var(--brand)">{{ t('console.campaignCreate.moneyYuan', { amount: money(cost) }) }}</b>
            </div>
            <div class="row-between">
              <span class="muted small">{{ t('console.campaignCreate.accountBalance') }}</span>
              <span :style="{ color: enough ? 'var(--ok-text)' : 'var(--danger)' }">{{ t('console.campaignCreate.moneyYuan', { amount: money(balance) }) }}</span>
            </div>
            <el-alert
              v-if="!enough"
              type="error"
              :closable="false"
              show-icon
              :title="t('console.campaignCreate.lowBalance')"
              description="请先充值，或减少收件人后重新提交"
            />
            <div class="hint-box">
              {{ auditRequired ? '任务提交后进入人工审核队列，审核通过后自动发送。' : '当前平台已关闭人工审核，提交后立即发送。' }}
              发送失败不计费。
            </div>
            <el-button type="primary" size="large" :loading="submitting" @click="save(true)">
              {{ auditRequired ? t('console.campaignCreate.submitReview') : t('console.campaignCreate.sendNow') }}
            </el-button>
          </div>
        </div>
      </aside>
    </div>

    <el-dialog v-model="materialDialog" title="从素材库插入" width="620px">
      <div class="row wrap" style="margin-bottom: 12px; gap: 10px">
        <el-radio-group v-model="materialType" size="small">
          <el-radio-button value="text">文案</el-radio-button>
          <el-radio-button value="link">链接</el-radio-button>
          <el-radio-button value="image">图片</el-radio-button>
        </el-radio-group>
        <span class="small muted" style="margin-left: auto">选择文案或链接后插入到内容光标位置</span>
      </div>
      <div v-loading="materialLoading" class="material-picker">
        <div v-for="item in filteredMaterials" :key="item.id" class="picker-item">
          <div style="flex: 1; min-width: 0">
            <div class="picker-name">{{ item.name }}</div>
            <div class="small muted picker-content">{{ item.content }}</div>
          </div>
          <el-button v-if="item.type === 'image'" size="small" @click="copyMaterialLink(item)">复制链接</el-button>
          <el-button v-else size="small" type="primary" plain @click="insertMaterial(item)">插入</el-button>
        </div>
        <div v-if="!materialLoading && !filteredMaterials.length" class="empty">
          该分类下暂无素材，请先到素材库添加
        </div>
      </div>
      <template #footer>
        <el-button @click="materialDialog = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.create-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 320px;
  gap: 16px;
  align-items: start;
}

.summary {
  position: sticky;
  top: 84px;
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

.signature-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  width: 100%;
}

.signature-card {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 9px 16px;
  cursor: pointer;
  font-size: 13px;
  color: var(--ink-2);
  transition: all 0.15s;
}

.signature-card:hover {
  border-color: #b9cdf5;
}

.signature-card.active {
  border-color: var(--brand);
  background: var(--brand-soft);
  color: var(--brand-link);
  font-weight: 600;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.1);
}

.variable-box {
  margin-top: 14px;
  padding: 12px 14px;
  background: var(--panel-bg-soft);
  border: 1px solid var(--line);
  border-radius: 10px;
}

.variable-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 8px;
}

.variable-grid .el-input {
  flex: 1;
}

.preview-box {
  margin-top: 14px;
}

.ab-box {
  margin-top: 12px;
  padding: 12px 14px;
  background: var(--panel-bg-soft);
  border: 1px solid var(--line);
  border-radius: 10px;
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

.group-picker {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 10px;
}

.layer-filter {
  margin-top: 14px;
  padding: 12px 14px;
  background: var(--panel-bg-soft);
  border: 1px solid var(--line);
  border-radius: 10px;
}

.group-option {
  display: flex;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px;
  cursor: pointer;
}

.group-option.active {
  border-color: var(--brand);
  background: var(--brand-soft);
}

.group-option b {
  font-size: 13px;
  font-weight: 600;
}

/* 素材库插入弹窗：按类型列出的素材行 */
.material-picker {
  max-height: 380px;
  overflow-y: auto;
}

.picker-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  margin-bottom: 8px;
}

.picker-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
}

.picker-content {
  margin-top: 2px;
  word-break: break-all;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

@media (max-width: 1100px) {
  .create-layout {
    grid-template-columns: minmax(0, 1fr);
  }
  .summary {
    position: static;
  }
}
</style>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { can } from '../../stores/auth'
import { auditStatus, auditStatusKeys, brace, shortDate, statusOf } from '../../utils/format'

const { t } = useI18n()
const rows = ref([])
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const form = reactive({ id: null, title: '', content: '', category: '会员通知', submit: true })

const categories = ['会员通知', '营销活动', '服务提醒', '节日关怀', '物流通知']
// 模板分类的中文值需原样提交给后端，展示时按当前语言映射
const categoryKeys = {
  会员通知: 'console.templates.categoryMember',
  营销活动: 'console.templates.categoryMarketing',
  服务提醒: 'console.templates.categoryService',
  节日关怀: 'console.templates.categoryHoliday',
  物流通知: 'console.templates.categoryLogistics'
}
function categoryLabel(value) {
  const key = categoryKeys[value]
  return key ? t(key) : value
}

const variables = ref([])

const testDialog = ref(false)
const testing = ref(false)
const previewing = ref(false)
const testTemplate = ref(null)
const testForm = reactive({ phone: '', values: {} })
const preview = ref(null)
// 保存成功后后端返回的提醒级敏感词（[{word, category}]）：仅提示，不阻断保存
const warnings = ref([])

// 模板预览弹窗：按变量填写示例值，展示渲染结果、字数、分段与预估费用
const previewDialog = ref(false)
const previewLoading = ref(false)
const previewValues = reactive({})
const previewData = ref(null)
let previewTimer = null

async function openTest(row) {
  testTemplate.value = row
  testForm.phone = ''
  testForm.values = Object.fromEntries((row.variables || []).map((v) => [v, '']))
  preview.value = null
  testDialog.value = true
  await refreshPreview()
}

async function refreshPreview() {
  if (!testTemplate.value) return
  previewing.value = true
  try {
    preview.value = await http.post('/console/templates/preview', {
      content: testTemplate.value.content,
      variable_values: testForm.values
    })
  } finally {
    previewing.value = false
  }
}

function openPreview() {
  Object.keys(previewValues).forEach((key) => delete previewValues[key])
  for (const name of variables.value) previewValues[name] = ''
  previewData.value = null
  previewDialog.value = true
  runPreview()
}

function onPreviewInput() {
  clearTimeout(previewTimer)
  previewTimer = setTimeout(runPreview, 300)
}

async function runPreview() {
  if (!form.content.trim()) {
    previewData.value = null
    return
  }
  previewLoading.value = true
  try {
    previewData.value = await http.post('/console/templates/preview', {
      content: form.content,
      variables: { ...previewValues }
    })
  } catch {
    previewData.value = null
  } finally {
    previewLoading.value = false
  }
}

async function sendTest() {
  if (!testForm.phone.trim()) return ElMessage.warning('请输入接收测试短信的手机号')
  testing.value = true
  try {
    const data = await http.post(`/console/templates/${testTemplate.value.id}/test-send`, {
      phone: testForm.phone,
      variable_values: testForm.values
    })
    if (data.success) {
      ElMessage.success('测试短信已发送（测试不计费）')
      testDialog.value = false
    } else {
      ElMessage.error(data.message?.error_msg || '测试发送失败')
    }
  } finally {
    testing.value = false
  }
}

function detectVariables() {
  const matched = form.content.match(/\{(\w+)\}/g) || []
  variables.value = [...new Set(matched.map((i) => i.replace(/[{}]/g, '')))]
}

async function load() {
  loading.value = true
  try {
    const data = await http.get('/console/templates', { params: { size: 100 } })
    rows.value = data.items
  } finally {
    loading.value = false
  }
}

function openCreate() {
  Object.assign(form, { id: null, title: '', content: '', category: '会员通知', submit: true })
  variables.value = []
  dialog.value = true
}

function openEdit(row) {
  Object.assign(form, { id: row.id, title: row.title, content: row.content, category: row.category, submit: true })
  detectVariables()
  dialog.value = true
}

async function save() {
  if (!form.title.trim()) return ElMessage.warning('请填写模板名称')
  if (!form.content.trim()) return ElMessage.warning('请填写短信内容')
  saving.value = true
  try {
    const payload = {
      title: form.title,
      content: form.content,
      category: form.category,
      submit: form.submit,
      variables: variables.value
    }
    const data = form.id
      ? await http.put(`/console/templates/${form.id}`, payload)
      : await http.post('/console/templates', payload)
    warnings.value = data?.warnings || []
    ElMessage.success(form.submit ? '模板已提交审核' : '模板已保存为草稿')
    dialog.value = false
    load()
  } catch {
    // 校验失败的具体原因由请求拦截器统一展示后端提示
  } finally {
    saving.value = false
  }
}

async function submitAudit(row) {
  const data = await http.post(`/console/templates/${row.id}/submit`)
  warnings.value = data?.warnings || []
  ElMessage.success('已提交审核')
  load()
}

async function remove(row) {
  await ElMessageBox.confirm(`确定删除模板「${row.title}」吗？`, '删除模板', { type: 'warning' })
  await http.delete(`/console/templates/${row.id}`)
  ElMessage.success('已删除')
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.templates.title') }}</h1>
        <p>{{ t('console.templates.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button v-if="can('template:write')" type="primary" @click="openCreate"><el-icon style="margin-right: 4px"><Plus /></el-icon>{{ t('console.templates.newTemplate') }}</el-button>
      </div>
    </div>

    <el-alert
      v-if="warnings.length"
      type="warning"
      show-icon
      closable
      style="margin-bottom: 12px"
      :title="`提醒级敏感词：${warnings.map((i) => i.word).join('、')}`"
      description="提醒级敏感词不会阻断提交，但可能影响审核通过率，建议调整文案后重新保存。"
      @close="warnings = []"
    />

    <div class="table-card">
      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('console.templates.colName')" min-width="150">
          <template #default="{ row }">
            <div style="font-weight: 600">{{ row.title }}</div>
            <div class="small muted">{{ categoryLabel(row.category) }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.templates.colContent')" min-width="320">
          <template #default="{ row }">
            <div class="template-content">{{ row.content }}</div>
            <div class="row wrap" style="margin-top: 5px">
              <span v-for="v in row.variables" :key="v" class="chip blue mono">{{ brace(v) }}</span>
              <span v-if="!row.variables?.length" class="small muted">{{ t('console.templates.noVariables') }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tooltip :disabled="!row.reject_reason" :content="row.reject_reason" placement="top">
              <el-tag :type="statusOf(auditStatus, row.status, auditStatusKeys, t).type" size="small" effect="light">
                {{ statusOf(auditStatus, row.status, auditStatusKeys, t).text }}
              </el-tag>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.templates.colUsage')" width="90">
          <template #default="{ row }">{{ t('console.templates.usageCount', { n: row.use_count }) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.createdAt')" width="150">
          <template #default="{ row }">{{ shortDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="200" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'approved' || can('template:write')"
              link
              type="primary"
              @click="openEdit(row)"
            >
              {{ row.status === 'approved' ? t('console.templates.view') : t('common.edit') }}
            </el-button>
            <el-button v-if="row.status === 'draft' && can('template:write')" link type="primary" @click="submitAudit(row)">{{ t('console.campaignCreate.submitReview') }}</el-button>
            <el-button v-if="row.status === 'approved' && can('template:write')" link type="success" @click="openTest(row)">{{ t('console.templates.test') }}</el-button>
            <el-button v-if="can('template:write')" link type="danger" @click="remove(row)">{{ t('common.delete') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.templates.empty') }}</div></template>
      </el-table>
    </div>

    <el-dialog v-model="dialog" :title="form.id ? t('console.templates.editTitle') : t('console.templates.newTitle')" width="560px">
      <el-form label-width="80px">
        <el-form-item :label="t('console.templates.colName')">
          <el-input v-model="form.title" :placeholder="t('console.templates.namePlaceholder')" maxlength="30" show-word-limit />
        </el-form-item>
        <el-form-item :label="t('console.templates.category')">
          <el-select v-model="form.category" style="width: 100%">
            <el-option v-for="item in categories" :key="item" :label="categoryLabel(item)" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('console.templates.colContent')">
          <el-input
            v-model="form.content"
            type="textarea"
            :rows="5"
            maxlength="500"
            show-word-limit
            placeholder="例：尊敬的{name}，您的会员积分已到账，可在小程序兑换好礼，回T退订。"
            @input="detectVariables"
          />
          <div class="row wrap" style="margin-top: 8px">
            <span class="small muted">{{ t('console.templates.availableVariables') }}</span>
            <el-button size="small" plain @click="form.content += '{name}'">{name}</el-button>
            <el-button size="small" plain @click="form.content += '{phone}'">{phone}</el-button>
          </div>
          <div class="row wrap" style="margin-top: 6px">
            <span class="small muted">{{ t('console.templates.detectedVariables') }}</span>
            <span v-for="v in variables" :key="v" class="chip blue mono">{{ brace(v) }}</span>
            <span v-if="!variables.length" class="small muted">{{ t('console.templates.noDetected') }}</span>
          </div>
        </el-form-item>
        <el-form-item :label="t('console.campaignCreate.submitReview')">
          <el-switch v-model="form.submit" :active-text="t('console.templates.saveAndSubmit')" :inactive-text="t('console.templates.saveDraftOnly')" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="!form.content.trim()" @click="openPreview">{{ t('console.templates.preview') }}</el-button>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="previewDialog" :title="t('console.templates.previewTitle')" width="520px">
      <el-form v-if="variables.length" label-width="96px">
        <el-form-item v-for="name in variables" :key="name" :label="t('console.templates.variableLabel', { name })">
          <el-input
            v-model="previewValues[name]"
            :placeholder="t('console.templates.variableExamplePlaceholder', { name })"
            @input="onPreviewInput"
          />
        </el-form-item>
      </el-form>
      <div v-else class="small muted">{{ t('console.templates.noVariablesHint') }}</div>
      <div v-loading="previewLoading" class="hint-box" style="margin-top: 10px">
        <div class="small muted">{{ t('console.templates.renderHint') }}</div>
        <div style="margin-top: 6px; font-size: 13.5px; line-height: 1.8; word-break: break-all">
          {{ previewData?.rendered || '-' }}
        </div>
        <div class="small muted" style="margin-top: 8px">
          {{ t('console.templates.previewStats', { length: previewData?.length || 0, parts: previewData?.parts || 0, price: previewData?.unit_price || 0, cost: previewData?.cost || 0 }) }}
        </div>
        <div v-if="previewData?.missing?.length" class="small" style="margin-top: 6px; color: var(--warn-text)">
          未提供示例值的变量：{{ previewData.missing.join('、') }}
        </div>
      </div>
      <template #footer>
        <el-button @click="previewDialog = false">{{ t('common.close') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="testDialog" :title="t('console.templates.testTitle')" width="520px">
      <el-form label-width="88px">
        <el-form-item :label="t('console.templates.testPhone')">
          <el-input v-model="testForm.phone" :placeholder="t('console.members.phonePlaceholder')" maxlength="11" />
        </el-form-item>
        <el-form-item v-for="name in testTemplate?.variables || []" :key="name" :label="t('console.templates.variableLabel', { name })">
          <el-input v-model="testForm.values[name]" :placeholder="t('console.templates.variableTestPlaceholder', { name })" @input="refreshPreview" />
        </el-form-item>
      </el-form>
      <div v-if="preview" class="hint-box">
        <div class="small muted">{{ t('console.templates.testRenderHint') }}</div>
        <div style="margin-top: 6px; font-size: 13.5px; line-height: 1.8">{{ preview.rendered }}</div>
        <div class="small muted" style="margin-top: 8px">
          {{ t('console.templates.testStats', { length: preview.length, parts: preview.parts, cost: preview.cost }) }}
        </div>
      </div>
      <template #footer>
        <el-button :loading="previewing" @click="refreshPreview">{{ t('console.templates.refreshPreview') }}</el-button>
        <el-button @click="testDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="testing" @click="sendTest">{{ t('console.templates.sendTest') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.template-content {
  font-size: 12.8px;
  line-height: 1.7;
  color: var(--text-sub);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
</style>

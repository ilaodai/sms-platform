<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { can } from '../../stores/auth'

const { t } = useI18n()
const rows = ref([])
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const editingId = ref(null)
const formRef = ref()

// 活跃度、等级与上行回复选项走 i18n，value 为后端枚举
const activityOptions = [
  { value: 'active', labelKey: 'console.tagRules.activityActive' },
  { value: 'silent', labelKey: 'console.tagRules.activitySilent' },
  { value: 'lost', labelKey: 'console.tagRules.activityLost' }
]
const levelOptions = [
  { value: '普通会员', labelKey: 'status.memberLevel.normal' },
  { value: '银卡会员', labelKey: 'status.memberLevel.silver' },
  { value: '金卡会员', labelKey: 'status.memberLevel.gold' },
  { value: '铂金会员', labelKey: 'status.memberLevel.platinum' }
]
const inboundOptions = [
  { value: 'any', labelKey: 'console.tagRules.inboundAny' },
  { value: 'yes', labelKey: 'console.tagRules.inboundYes' },
  { value: 'no', labelKey: 'console.tagRules.inboundNo' }
]

const form = reactive({
  name: '',
  tag: '',
  activity: [],
  levels: [],
  min_sent: 0,
  min_cost_yuan: 0,
  inbound: 'any',
  enabled: true
})

const rules = {
  name: [{ required: true, message: '请输入规则名称', trigger: 'blur' }],
  tag: [{ required: true, message: '请输入要追加的标签', trigger: 'blur' }]
}

async function load() {
  loading.value = true
  try {
    const data = await http.get('/console/tag-rules')
    rows.value = data.items || []
  } finally {
    loading.value = false
  }
}

function resetForm() {
  Object.assign(form, {
    name: '',
    tag: '',
    activity: [],
    levels: [],
    min_sent: 0,
    min_cost_yuan: 0,
    inbound: 'any',
    enabled: true
  })
}

function openCreate() {
  editingId.value = null
  resetForm()
  dialog.value = true
}

function openEdit(row) {
  const cond = row.conditions || {}
  editingId.value = row.id
  Object.assign(form, {
    name: row.name,
    tag: row.tag,
    activity: [...(cond.activity || [])],
    levels: [...(cond.levels || [])],
    min_sent: cond.min_sent || 0,
    min_cost_yuan: (cond.min_cost || 0) / 100,
    inbound: cond.has_inbound === true ? 'yes' : cond.has_inbound === false ? 'no' : 'any',
    enabled: row.enabled
  })
  dialog.value = true
}

async function save() {
  await formRef.value.validate()
  const payload = {
    name: form.name,
    tag: form.tag,
    conditions: {
      activity: form.activity,
      levels: form.levels,
      min_sent: Number(form.min_sent) || 0,
      min_cost: Math.round((Number(form.min_cost_yuan) || 0) * 100),
      has_inbound: form.inbound === 'any' ? null : form.inbound === 'yes'
    },
    enabled: form.enabled
  }
  saving.value = true
  try {
    if (editingId.value) {
      await http.put(`/console/tag-rules/${editingId.value}`, payload)
      ElMessage.success('规则已更新')
    } else {
      await http.post('/console/tag-rules', payload)
      ElMessage.success('规则已创建')
    }
    dialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

async function toggle(row) {
  await http.put(`/console/tag-rules/${row.id}`, {
    name: row.name,
    tag: row.tag,
    conditions: row.conditions,
    enabled: !row.enabled
  })
  ElMessage.success(row.enabled ? '规则已停用' : '规则已启用')
  load()
}

async function applyNow(row) {
  await ElMessageBox.confirm(
    `立即执行「${row.name}」，将给命中会员追加标签「${row.tag}」？已存在该标签的会员不会重复添加。`,
    '立即执行',
    { type: 'warning' }
  )
  const data = await http.post(`/console/tag-rules/${row.id}/apply`)
  ElMessage.success(`命中 ${data.matched} 位会员，新增标签 ${data.tagged} 位`)
  load()
}

async function applyAll() {
  await ElMessageBox.confirm('执行全部启用中的规则？已存在同标签的会员不会重复添加。', '执行全部', { type: 'warning' })
  const data = await http.post('/console/tag-rules/apply-all')
  ElMessage.success(`执行 ${data.rules} 条规则，命中 ${data.matched} 位会员，新增标签 ${data.tagged} 位`)
  load()
}

async function remove(row) {
  await ElMessageBox.confirm(
    `删除规则「${row.name}」后不再自动打标签，已添加的标签会保留。是否继续？`,
    '删除确认',
    { type: 'warning' }
  )
  await http.delete(`/console/tag-rules/${row.id}`)
  ElMessage.success('已删除')
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.tagRules.title') }}</h1>
        <p>{{ t('console.tagRules.subtitle') }}</p>
      </div>
      <div class="row" style="gap: 8px">
        <el-button v-if="can('member:write')" @click="applyAll">{{ t('console.tagRules.applyAll') }}</el-button>
        <el-button v-if="can('member:write')" type="primary" @click="openCreate">{{ t('console.tagRules.create') }}</el-button>
      </div>
    </div>

    <div class="table-card">
      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="name" :label="t('console.tagRules.colName')" min-width="150" show-overflow-tooltip />
        <el-table-column :label="t('console.tagRules.colTag')" width="130">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ row.tag }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="condition_summary" :label="t('console.tagRules.colCondition')" min-width="240" show-overflow-tooltip />
        <el-table-column :label="t('console.tagRules.colMatched')" width="100">
          <template #default="{ row }">{{ t('console.tagRules.matchedCount', { n: row.matched_count }) }}</template>
        </el-table-column>
        <el-table-column :label="t('console.tagRules.colLastRun')" width="150">
          <template #default="{ row }">
            <span v-if="row.last_run_at">{{ row.last_run_at }}</span>
            <span v-else class="small muted">{{ t('console.tagRules.notRun') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="90">
          <template #default="{ row }">
            <el-tag :type="row.enabled ? 'success' : 'info'" size="small">{{ row.enabled ? t('status.toggle.on') : t('status.toggle.off') }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="220" fixed="right">
          <template #default="{ row }">
            <template v-if="can('member:write')">
              <el-button link type="primary" size="small" @click="applyNow(row)">{{ t('console.tagRules.runNow') }}</el-button>
              <el-button link type="primary" size="small" @click="toggle(row)">{{ row.enabled ? t('common.disable') : t('common.enable') }}</el-button>
              <el-button link type="primary" size="small" @click="openEdit(row)">{{ t('common.edit') }}</el-button>
              <el-button link type="danger" size="small" @click="remove(row)">{{ t('common.delete') }}</el-button>
            </template>
            <span v-else class="small muted">—</span>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.tagRules.empty') }}</div></template>
      </el-table>
    </div>

    <el-dialog v-model="dialog" :title="editingId ? t('console.tagRules.editTitle') : t('console.tagRules.createTitle')" width="560px">
      <el-form ref="formRef" :model="form" :rules="rules" label-width="112px">
        <el-form-item :label="t('console.tagRules.colName')" prop="name">
          <el-input v-model="form.name" :placeholder="t('console.tagRules.namePlaceholder')" maxlength="60" />
        </el-form-item>
        <el-form-item :label="t('console.tagRules.formTag')" prop="tag">
          <el-input v-model="form.tag" :placeholder="t('console.tagRules.tagPlaceholder')" maxlength="30" />
          <div class="small muted">{{ t('console.tagRules.tagHint') }}</div>
        </el-form-item>
        <el-form-item :label="t('console.tagRules.formActivity')">
          <el-select v-model="form.activity" multiple collapse-tags :placeholder="t('console.tagRules.anyPlaceholder')" style="width: 100%">
            <el-option v-for="item in activityOptions" :key="item.value" :label="t(item.labelKey)" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('console.tagRules.formLevels')">
          <el-select v-model="form.levels" multiple collapse-tags :placeholder="t('console.tagRules.anyPlaceholder')" style="width: 100%">
            <el-option v-for="item in levelOptions" :key="item.value" :label="t(item.labelKey)" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('console.tagRules.formMinSent')">
          <el-input-number v-model="form.min_sent" :min="0" :step="1" style="width: 160px" />
          <span class="small muted" style="margin-left: 8px">{{ t('console.tagRules.minSentSuffix') }}</span>
        </el-form-item>
        <el-form-item :label="t('console.tagRules.formMinCost')">
          <el-input-number v-model="form.min_cost_yuan" :min="0" :precision="2" :step="1" style="width: 160px" />
          <span class="small muted" style="margin-left: 8px">{{ t('console.tagRules.minCostSuffix') }}</span>
        </el-form-item>
        <el-form-item :label="t('console.tagRules.formInbound')">
          <el-radio-group v-model="form.inbound">
            <el-radio v-for="item in inboundOptions" :key="item.value" :value="item.value">{{ t(item.labelKey) }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="t('common.enable')">
          <el-switch v-model="form.enabled" />
          <span class="small muted" style="margin-left: 8px">{{ t('console.tagRules.enableHint') }}</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

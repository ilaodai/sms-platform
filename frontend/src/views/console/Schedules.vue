<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'

const { t } = useI18n()
const rows = ref([])
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const editingId = ref(null)
const groups = ref([])
const tags = ref([])
const signatures = ref([])
const formRef = ref()

// 周期与星期文案走 i18n，value 为后端枚举，保持不变
const cycles = [
  { value: 'daily', labelKey: 'console.schedules.cycleDaily' },
  { value: 'weekly', labelKey: 'console.schedules.cycleWeekly' },
  { value: 'monthly', labelKey: 'console.schedules.cycleMonthly' },
  { value: 'birthday', labelKey: 'console.schedules.cycleBirthday' }
]

const weekdays = [
  { value: 1, labelKey: 'common.weekdays.mon' },
  { value: 2, labelKey: 'common.weekdays.tue' },
  { value: 3, labelKey: 'common.weekdays.wed' },
  { value: 4, labelKey: 'common.weekdays.thu' },
  { value: 5, labelKey: 'common.weekdays.fri' },
  { value: 6, labelKey: 'common.weekdays.sat' },
  { value: 7, labelKey: 'common.weekdays.sun' }
]

/** 星期文案：列表「周期」列按 weekday 序号取对应语言 */
function weekdayText(day) {
  const item = weekdays.find((i) => i.value === day)
  return item ? t(item.labelKey) : ''
}

const form = reactive({
  name: '',
  title: '',
  cycle: 'daily',
  run_time: '09:00',
  weekday: 1,
  month_day: 1,
  signature_id: null,
  content: '',
  group_ids: [],
  tags: [],
  enabled: true
})

// 校验提示在本地语言下保持中文（长提示语不在本轮抽取范围内）
const rules = {
  name: [{ required: true, message: '请输入计划名称', trigger: 'blur' }],
  content: [{ required: true, message: '请输入短信内容', trigger: 'blur' }]
}

async function load() {
  loading.value = true
  try {
    const data = await http.get('/console/schedules')
    rows.value = data.items || []
  } finally {
    loading.value = false
  }
}

async function loadOptions() {
  const [groupData, tagData, sigData] = await Promise.all([
    http.get('/console/member-groups'),
    http.get('/console/members/tags'),
    http.get('/console/signatures')
  ])
  groups.value = groupData || []
  tags.value = tagData || []
  signatures.value = (sigData || []).filter((item) => item.status === 'approved')
}

function resetForm() {
  Object.assign(form, {
    name: '',
    title: '',
    cycle: 'daily',
    run_time: '09:00',
    weekday: 1,
    month_day: 1,
    signature_id: null,
    content: '',
    group_ids: [],
    tags: [],
    enabled: true
  })
}

function openCreate() {
  editingId.value = null
  resetForm()
  dialog.value = true
}

function openEdit(row) {
  editingId.value = row.id
  Object.assign(form, {
    name: row.name,
    title: row.title,
    cycle: row.cycle,
    run_time: row.run_time,
    weekday: row.weekday,
    month_day: row.month_day,
    signature_id: row.signature_id,
    content: row.content,
    group_ids: row.recipient?.group_ids || [],
    tags: row.recipient?.tags || [],
    enabled: row.enabled
  })
  dialog.value = true
}

async function save() {
  await formRef.value.validate()
  saving.value = true
  const payload = {
    name: form.name,
    title: form.title || form.name,
    cycle: form.cycle,
    run_time: form.run_time,
    weekday: form.weekday,
    month_day: form.month_day,
    signature_id: form.signature_id,
    content: form.content,
    recipient: { group_ids: form.group_ids, tags: form.tags },
    enabled: form.enabled
  }
  try {
    if (editingId.value) {
      await http.put(`/console/schedules/${editingId.value}`, payload)
      ElMessage.success('计划已更新')
    } else {
      await http.post('/console/schedules', payload)
      ElMessage.success('计划已创建')
    }
    dialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

async function toggle(row) {
  await http.post(`/console/schedules/${row.id}/toggle`)
  ElMessage.success(row.enabled ? '已停用' : '已启用')
  load()
}

async function runNow(row) {
  await ElMessageBox.confirm(`立即执行「${row.name}」，将按周期规则创建一条群发任务？`, '立即执行', { type: 'warning' })
  const data = await http.post(`/console/schedules/${row.id}/run`)
  ElMessage.success(`已创建任务 #${data.campaign_id}`)
  load()
}

async function remove(row) {
  await ElMessageBox.confirm(`确定删除周期计划「${row.name}」？`, '删除确认', { type: 'warning' })
  await http.delete(`/console/schedules/${row.id}`)
  ElMessage.success('已删除')
  load()
}

onMounted(async () => {
  await Promise.all([load(), loadOptions()])
})
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.schedules.title') }}</h1>
        <p>{{ t('console.schedules.subtitle') }}</p>
      </div>
      <el-button type="primary" @click="openCreate">{{ t('console.schedules.create') }}</el-button>
    </div>

    <div class="table-card">
      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="name" :label="t('console.schedules.colName')" min-width="150" show-overflow-tooltip />
        <el-table-column :label="t('console.schedules.colCycle')" width="170">
          <template #default="{ row }">
            <span>{{ row.cycle_label }}</span>
            <span class="small muted" style="margin-left: 6px">
              {{ row.cycle === 'weekly' ? weekdayText(row.weekday) : '' }}
              {{ row.cycle === 'monthly' ? t('console.schedules.monthDay', { n: row.month_day }) : '' }}
              {{ row.run_time }}
            </span>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.schedules.colNextRun')" width="150">
          <template #default="{ row }">
            <span v-if="row.next_run_at">{{ row.next_run_at }}</span>
            <span v-else class="small muted">{{ t('status.toggle.off') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.schedules.colRuns')" width="90">
          <template #default="{ row }">{{ row.run_count }} {{ t('common.timesUnit') }}</template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="90">
          <template #default="{ row }">
            <el-tag :type="row.enabled ? 'success' : 'info'" size="small">{{ row.enabled ? t('status.toggle.on') : t('status.toggle.off') }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="creator" :label="t('console.schedules.colCreator')" width="100" />
        <el-table-column :label="t('common.actions')" width="220" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="runNow(row)">{{ t('console.schedules.runNow') }}</el-button>
            <el-button link type="primary" size="small" @click="toggle(row)">{{ row.enabled ? t('common.disable') : t('common.enable') }}</el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">{{ t('common.edit') }}</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">{{ t('common.delete') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.schedules.empty') }}</div></template>
      </el-table>
    </div>

    <el-dialog v-model="dialog" :title="editingId ? t('console.schedules.editTitle') : t('console.schedules.createTitle')" width="600px">
      <el-form ref="formRef" :model="form" :rules="rules" label-width="96px">
        <el-form-item :label="t('console.schedules.colName')" prop="name">
          <el-input v-model="form.name" :placeholder="t('console.schedules.namePlaceholder')" maxlength="60" />
        </el-form-item>
        <el-form-item :label="t('console.schedules.formTaskTitle')">
          <el-input v-model="form.title" :placeholder="t('console.schedules.titlePlaceholder')" maxlength="80" />
        </el-form-item>
        <el-form-item :label="t('console.schedules.formCycle')">
          <el-select v-model="form.cycle" style="width: 160px">
            <el-option v-for="item in cycles" :key="item.value" :label="t(item.labelKey)" :value="item.value" />
          </el-select>
          <el-select v-if="form.cycle === 'weekly'" v-model="form.weekday" style="width: 110px; margin-left: 8px">
            <el-option v-for="item in weekdays" :key="item.value" :label="t(item.labelKey)" :value="item.value" />
          </el-select>
          <el-input
            v-if="form.cycle === 'monthly'"
            v-model.number="form.month_day"
            type="number"
            style="width: 110px; margin-left: 8px"
          >
            <template #append>{{ t('console.schedules.daySuffix') }}</template>
          </el-input>
          <el-time-picker
            v-model="form.run_time"
            value-format="HH:mm"
            format="HH:mm"
            :placeholder="t('console.schedules.timePlaceholder')"
            style="width: 130px; margin-left: 8px"
          />
        </el-form-item>
        <el-form-item :label="t('console.schedules.formSignature')">
          <el-select v-model="form.signature_id" clearable :placeholder="t('console.schedules.signaturePlaceholder')" style="width: 100%">
            <el-option v-for="item in signatures" :key="item.id" :label="item.content" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('console.schedules.formContent')" prop="content">
          <el-input v-model="form.content" type="textarea" :rows="4" maxlength="500" show-word-limit :placeholder="t('console.schedules.contentPlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('console.schedules.formGroups')">
          <el-select v-model="form.group_ids" multiple collapse-tags :placeholder="t('console.schedules.groupPlaceholder')" style="width: 100%">
            <el-option v-for="item in groups" :key="item.id" :label="`${item.name}（${item.count ?? 0}）`" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('console.schedules.formTags')">
          <el-select v-model="form.tags" multiple collapse-tags :placeholder="t('console.schedules.tagPlaceholder')" style="width: 100%">
            <el-option v-for="item in tags" :key="item.tag" :label="`${item.tag}（${item.count}）`" :value="item.tag" />
          </el-select>
          <div v-if="form.cycle === 'birthday'" class="small muted">{{ t('console.schedules.birthdayHint') }}</div>
        </el-form-item>
        <el-form-item :label="t('common.enable')">
          <el-switch v-model="form.enabled" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

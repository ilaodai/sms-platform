<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http, { download } from '../../api'
import { can } from '../../stores/auth'
import { maskPhone } from '../../utils/mask'
import { confirmDanger } from '../../utils/security'

// 顶部提供「标签规则」快捷入口，便于从会员列表跳到自动打标页面
const router = useRouter()
const { t } = useI18n()

const loading = ref(false)
const groups = ref({ items: [], total_members: 0, ungrouped: 0 })
const rows = ref([])
const total = ref(0)
const tags = ref([])
const selection = ref([])
const segments = ref({ total: 0, levels: [], activities: [], new_30d: 0, lost_total: 0 })
// 列表默认脱敏展示手机号，勾选后仅在前端切换为完整号码
const showFullPhone = ref(false)

const levelOptions = ['普通会员', '银卡会员', '金卡会员', '铂金会员']
const activityOptions = [
  { value: 'active', label: '活跃' },
  { value: 'silent', label: '沉睡' },
  { value: 'lost', label: '流失' }
]
const activityTagType = { active: 'success', silent: 'warning', lost: 'danger' }
const levelTagType = { 普通会员: 'info', 银卡会员: 'primary', 金卡会员: 'warning', 铂金会员: 'danger' }

const query = reactive({ page: 1, size: 20, keyword: '', group_id: null, tag: '', level: '', activity: '' })

const groupDialog = ref(false)
const groupForm = reactive({ id: null, name: '', remark: '' })
const editing = ref(false)
const formDialog = ref(false)
const memberForm = reactive({ id: null, name: '', phone: '', gender: '', birthday: '', tags: [], group_id: null, level: '普通会员', remark: '' })
const memberFormRef = ref()

const importDialog = ref(false)
const importState = reactive({ file: null, group_id: null, duplicate_strategy: 'skip', result: null, loading: false })

const tagDialog = ref(false)
const batchTagDialog = ref(false)
const batchTagForm = reactive({ add: [], remove: [] })
const moveDialog = ref(false)
const moveTarget = ref(0)
const levelDialog = ref(false)
const batchLevel = ref('普通会员')

const activeCount = computed(() => segments.value.activities?.find((i) => i.value === 'active')?.count || 0)

const rules = {
  phone: [
    { required: true, message: '请输入手机号', trigger: 'blur' },
    { pattern: /^1[3-9]\d{9}$/, message: '手机号格式不正确', trigger: 'blur' }
  ]
}

const activeGroupName = computed(() => {
  if (query.group_id === null || query.group_id === '') return '全部会员'
  if (query.group_id === 0) return '未分组会员'
  return groups.value.items.find((i) => i.id === query.group_id)?.name || '分组会员'
})

async function loadGroups() {
  groups.value = await http.get('/console/member-groups')
}

async function loadTags() {
  tags.value = await http.get('/console/members/tags')
}

async function loadSegments() {
  segments.value = await http.get('/console/members/segments')
}

async function loadMembers() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.keyword) params.keyword = query.keyword
    if (query.group_id !== null && query.group_id !== '') params.group_id = query.group_id
    if (query.tag) params.tag = query.tag
    if (query.level) params.level = query.level
    if (query.activity) params.activity = query.activity
    const data = await http.get('/console/members', { params })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function refresh() {
  loadMembers()
  loadGroups()
  loadTags()
  loadSegments()
}

function pickGroup(id) {
  query.group_id = id
  query.page = 1
  loadMembers()
}

function openCreate() {
  editing.value = false
  Object.assign(memberForm, { id: null, name: '', phone: '', gender: '', birthday: '', tags: [], group_id: query.group_id || null, level: '普通会员', remark: '' })
  formDialog.value = true
}

function openEdit(row) {
  editing.value = true
  Object.assign(memberForm, {
    id: row.id,
    name: row.name,
    phone: row.phone,
    gender: row.gender,
    birthday: row.birthday,
    tags: [...(row.tags || [])],
    group_id: row.group_id,
    level: row.level || '普通会员',
    remark: row.remark
  })
  formDialog.value = true
}

async function saveMember() {
  await memberFormRef.value.validate()
  const payload = { ...memberForm }
  if (editing.value) {
    await http.put(`/console/members/${memberForm.id}`, payload)
    ElMessage.success('会员资料已更新')
  } else {
    await http.post('/console/members', payload)
    ElMessage.success('会员已添加')
  }
  formDialog.value = false
  refresh()
}

async function removeMember(row) {
  await ElMessageBox.confirm(`确定删除会员「${row.name || row.phone}」吗？`, '删除会员', { type: 'warning' })
  await http.delete(`/console/members/${row.id}`)
  ElMessage.success('已删除')
  refresh()
}

async function batchRemove() {
  if (!selection.value.length) return
  await ElMessageBox.confirm(`确定删除选中的 ${selection.value.length} 位会员吗？`, '批量删除', { type: 'warning' })
  await http.post('/console/members/batch-delete', { ids: selection.value.map((i) => i.id) })
  ElMessage.success('批量删除完成')
  refresh()
}

function openGroupDialog(item = null) {
  Object.assign(groupForm, item ? { id: item.id, name: item.name, remark: item.remark } : { id: null, name: '', remark: '' })
  groupDialog.value = true
}

async function saveGroup() {
  if (!groupForm.name.trim()) return ElMessage.warning('请输入分组名称')
  if (groupForm.id) await http.put(`/console/member-groups/${groupForm.id}`, groupForm)
  else await http.post('/console/member-groups', groupForm)
  ElMessage.success('分组已保存')
  groupDialog.value = false
  refresh()
}

async function removeGroup(item) {
  await ElMessageBox.confirm(`删除分组「${item.name}」后，组内会员将变为未分组，是否继续？`, '删除分组', { type: 'warning' })
  await http.delete(`/console/member-groups/${item.id}`)
  if (query.group_id === item.id) query.group_id = null
  ElMessage.success('分组已删除')
  refresh()
}

function openImport() {
  importState.file = null
  importState.group_id = query.group_id
  importState.duplicate_strategy = 'skip'
  importState.result = null
  importDialog.value = true
}

function onFileChange(file) {
  importState.file = file.raw
  importState.result = null
}

async function submitImport() {
  if (!importState.file) return ElMessage.warning('请选择要导入的文件')
  const formData = new FormData()
  formData.append('file', importState.file)
  if (importState.group_id) formData.append('group_id', importState.group_id)
  formData.append('duplicate_strategy', importState.duplicate_strategy)
  importState.loading = true
  try {
    importState.result = await http.post('/console/members/import', formData)
    ElMessage.success(`成功导入 ${importState.result.imported} 条会员`)
    refresh()
  } finally {
    importState.loading = false
  }
}

async function renameTag(item) {
  const { value } = await ElMessageBox.prompt(`将标签「${item.tag}」重命名为`, '重命名标签', {
    inputValue: item.tag,
    inputPattern: /^.{1,20}$/,
    inputErrorMessage: '标签名称需为 1-20 个字符'
  })
  const next = (value || '').trim()
  if (!next || next === item.tag) return
  await http.put('/console/member-tags/rename', { old: item.tag, new: next })
  ElMessage.success('标签已重命名')
  refresh()
}

async function removeTag(item) {
  await ElMessageBox.confirm(`删除标签「${item.tag}」后，${item.count} 位会员将移除该标签，是否继续？`, '删除标签', {
    type: 'warning'
  })
  await http.delete('/console/member-tags', { params: { tag: item.tag } })
  ElMessage.success('标签已删除')
  refresh()
}

function openBatchTags() {
  batchTagForm.add = []
  batchTagForm.remove = []
  batchTagDialog.value = true
}

async function submitBatchTags() {  if (!batchTagForm.add.length && !batchTagForm.remove.length) {
    return ElMessage.warning('请选择要新增或移除的标签')
  }
  const data = await http.post('/console/member-tags/batch', {
    ids: selection.value.map((i) => i.id),
    add: batchTagForm.add,
    remove: batchTagForm.remove
  })
  ElMessage.success(`已更新 ${data.updated} 位会员的标签`)
  batchTagDialog.value = false
  refresh()
}

function openMove() {
  moveTarget.value = 0
  moveDialog.value = true
}

async function submitMove() {
  const data = await http.post('/console/members/batch-group', {
    ids: selection.value.map((i) => i.id),
    group_id: moveTarget.value === 0 ? null : moveTarget.value
  })
  ElMessage.success(`已移动 ${data.updated} 位会员`)
  moveDialog.value = false
  refresh()
}

function openLevelDialog() {
  batchLevel.value = '普通会员'
  levelDialog.value = true
}

async function submitBatchLevel() {
  const data = await http.post('/console/members/batch-level', {
    ids: selection.value.map((i) => i.id),
    level: batchLevel.value
  })
  ElMessage.success(`已将 ${data.updated} 位会员设为${batchLevel.value}`)
  levelDialog.value = false
  refresh()
}

async function exportMembers() {
  await confirmDanger('导出将包含当前筛选条件下的全部会员手机号等资料，请确认操作。', '导出')
  await download('/console/members/export', { keyword: query.keyword, group_id: query.group_id }, '会员资料.xlsx')
  ElMessage.success('导出任务已开始')
}

function downloadTemplate() {
  download('/console/members/template', {}, '会员导入模板.xlsx').then(() => ElMessage.success('模板已下载'))
}

onMounted(() => {
  refresh()
})
</script>

<template>
  <div>
    <!-- 页面主标题：列表页无独立标题区，用读屏专用 h1 维持正确的标题层级 -->
    <h1 class="sr-only">{{ t('console.members.title') }}</h1>
    <div class="stat-grid member-stats">
      <div class="stat">
        <div class="stat-label">{{ t('console.members.total') }}</div>
        <div class="stat-value">{{ segments.total || 0 }}<small>{{ t('common.peopleUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.members.newIn30d', { n: segments.new_30d || 0 }) }}</div>
        <div class="stat-icon" aria-hidden="true"><el-icon><User /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.members.active') }}</div>
        <div class="stat-value">{{ activeCount }}<small>{{ t('common.peopleUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.members.activeHint') }}</div>
        <div class="stat-icon green" aria-hidden="true"><el-icon><CircleCheck /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.members.lost') }}</div>
        <div class="stat-value">{{ segments.lost_total || 0 }}<small>{{ t('common.peopleUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.members.lostHint') }}</div>
        <div class="stat-icon orange" aria-hidden="true"><el-icon><Warning /></el-icon></div>
      </div>
    </div>

    <div class="member-layout">
    <aside class="card group-panel" :aria-label="t('console.members.groupPanel')">
      <div class="card-head">
        <h2>{{ t('console.members.groupPanel') }}</h2>
        <div v-if="can('member:write')" class="actions">
          <el-button link type="primary" :aria-label="t('console.members.newGroup')" @click="openGroupDialog()"><el-icon aria-hidden="true"><Plus /></el-icon></el-button>
        </div>
      </div>
      <div class="group-list">
        <div class="group-item" :class="{ active: query.group_id === null || query.group_id === '' }" @click="pickGroup(null)">
          <span>{{ t('console.members.allMembers') }}</span>
          <b>{{ groups.total_members }}</b>
        </div>
        <div
          v-for="item in groups.items"
          :key="item.id"
          class="group-item"
          :class="{ active: query.group_id === item.id }"
          @click="pickGroup(item.id)"
        >
          <span class="ellipsis">{{ item.name }}</span>
          <b>{{ item.member_count }}</b>
          <span v-if="can('member:write')" class="group-ops" @click.stop>
            <el-button link size="small" :aria-label="t('console.members.editGroup')" @click="openGroupDialog(item)"><el-icon aria-hidden="true"><Edit /></el-icon></el-button>
            <el-button link size="small" :aria-label="t('console.members.deleteGroup')" @click="removeGroup(item)"><el-icon aria-hidden="true"><Delete /></el-icon></el-button>
          </span>
        </div>
        <div class="group-item" :class="{ active: query.group_id === 0 }" @click="pickGroup(0)">
          <span>{{ t('console.members.ungrouped') }}</span>
          <b>{{ groups.ungrouped }}</b>
        </div>
      </div>
      <div class="group-foot small muted">
        {{ t('console.members.groupTip') }}
      </div>
    </aside>

    <section class="table-card">
      <div class="table-toolbar">
        <div>
          <div style="font-size: 15px; font-weight: 600">{{ activeGroupName }}</div>
          <div class="small muted">{{ t('console.members.memberCount', { n: total }) }}</div>
        </div>
        <div class="grow"></div>
        <el-input
          v-model="query.keyword"
          :placeholder="t('console.members.searchPlaceholder')"
          :aria-label="t('console.members.searchPlaceholder')"
          clearable
          style="width: 210px"
          @keyup.enter="query.page = 1; loadMembers()"
          @clear="loadMembers"
        >
          <template #prefix><el-icon aria-hidden="true"><Search /></el-icon></template>
        </el-input>
        <el-select v-model="query.tag" :placeholder="t('console.members.filterByTag')" :aria-label="t('console.members.filterByTag')" clearable style="width: 140px" @change="query.page = 1; loadMembers()">
          <el-option v-for="item in tags" :key="item.tag" :label="`${item.tag} (${item.count})`" :value="item.tag" />
        </el-select>
        <el-select v-model="query.level" :placeholder="t('console.members.levelLabel')" :aria-label="t('console.members.levelLabel')" clearable style="width: 130px" @change="query.page = 1; loadMembers()">
          <el-option v-for="item in levelOptions" :key="item" :label="item" :value="item" />
        </el-select>
        <el-select v-model="query.activity" :placeholder="t('console.members.activity')" :aria-label="t('console.members.activity')" clearable style="width: 112px" @change="query.page = 1; loadMembers()">
          <el-option v-for="item in activityOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
        <el-button v-if="can('member:write')" @click="openImport"><el-icon style="margin-right: 3px" aria-hidden="true"><Upload /></el-icon>{{ t('console.members.import') }}</el-button>
        <el-button @click="router.push('/console/tag-rules')"><el-icon style="margin-right: 3px" aria-hidden="true"><SetUp /></el-icon>{{ t('console.members.tagRules') }}</el-button>
        <el-button v-if="can('member:write')" @click="tagDialog = true"><el-icon style="margin-right: 3px" aria-hidden="true"><PriceTag /></el-icon>{{ t('console.members.tagManage') }}</el-button>
        <div class="row" style="gap: 6px">
          <el-switch v-model="showFullPhone" size="small" :aria-label="t('console.members.showFullPhone')" />
          <span class="small muted">{{ t('console.members.showFullPhone') }}</span>
        </div>
        <el-button @click="exportMembers"><el-icon style="margin-right: 3px" aria-hidden="true"><Download /></el-icon>{{ t('common.export') }}</el-button>
        <el-button v-if="can('member:write')" type="primary" @click="openCreate"><el-icon style="margin-right: 3px" aria-hidden="true"><Plus /></el-icon>{{ t('console.members.newMember') }}</el-button>
      </div>

      <div v-if="selection.length && can('member:write')" class="table-toolbar" style="background: #f7faff">
        <span class="small">{{ t('console.members.selected', { n: selection.length }) }}</span>
        <div class="grow"></div>
        <el-button size="small" type="primary" plain @click="openBatchTags">{{ t('console.members.batchTag') }}</el-button>
        <el-button size="small" type="primary" plain @click="openLevelDialog">{{ t('console.members.setLevel') }}</el-button>
        <el-button size="small" type="primary" plain @click="openMove">{{ t('console.members.moveGroup') }}</el-button>
        <el-button size="small" type="danger" plain @click="batchRemove">{{ t('console.members.batchDelete') }}</el-button>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%" @selection-change="(val) => (selection = val)">
        <el-table-column type="selection" width="44" />
        <el-table-column :label="t('console.members.colMember')" min-width="150">
          <template #default="{ row }">
            <div class="member-cell">
              <span class="avatar-sm">{{ (row.name || '?').slice(0, 1) }}</span>
              <div>
                <div>{{ row.name || t('console.members.noName') }}</div>
                <div class="small muted">{{ row.gender || t('console.members.genderUnknown') }}</div>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.members.colPhone')" width="130">
          <template #default="{ row }">{{ showFullPhone ? row.phone : maskPhone(row.phone) }}</template>
        </el-table-column>
        <el-table-column prop="group_name" :label="t('console.members.colGroup')" width="110">
          <template #default="{ row }">
            <span class="muted small">{{ row.group_name || t('console.members.ungrouped') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.members.colLevel')" width="104">
          <template #default="{ row }">
            <el-tag :type="levelTagType[row.level] || 'info'" size="small" effect="plain">
              {{ row.level || t('console.members.levelNormal') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.members.colActivity')" width="112">
          <template #default="{ row }">
            <el-tag :type="activityTagType[row.activity] || 'info'" size="small" effect="light">
              {{ row.activity_label || t('console.members.activityLost') }}
            </el-tag>
            <div class="small muted">{{ row.last_active_at ? row.last_active_at.slice(0, 10) : t('console.members.neverActive') }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.members.colTags')" min-width="150">
          <template #default="{ row }">
            <el-tag v-for="tag in row.tags" :key="tag" size="small" effect="plain" style="margin-right: 4px">{{ tag }}</el-tag>
            <span v-if="!row.tags?.length" class="muted small">-</span>
          </template>
        </el-table-column>
        <el-table-column prop="remark" :label="t('console.members.colRemark')" min-width="130" show-overflow-tooltip />
        <el-table-column :label="t('console.members.colSource')" width="90">
          <template #default="{ row }">
            <span class="chip">{{ row.source === 'import' ? t('console.members.sourceImport') : t('console.members.sourceManual') }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" :label="t('common.createdAt')" width="165" />
        <el-table-column :label="t('common.actions')" width="110" fixed="right">
          <template #default="{ row }">
            <template v-if="can('member:write')">
              <el-button link type="primary" @click="openEdit(row)">{{ t('common.edit') }}</el-button>
              <el-button link type="danger" @click="removeMember(row)">{{ t('common.delete') }}</el-button>
            </template>
            <span v-else class="small muted">—</span>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.members.empty') }}</div></template>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="query.page"
          v-model:page-size="query.size"
          :total="total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @current-change="loadMembers"
          @size-change="query.page = 1; loadMembers()"
        />
      </div>
    </section>

    <el-dialog v-model="formDialog" :title="editing ? t('console.members.editMember') : t('console.members.newMember')" width="480px">
      <el-form ref="memberFormRef" :model="memberForm" :rules="rules" label-width="76px">
        <el-form-item :label="t('console.members.formName')">
          <el-input v-model="memberForm.name" :placeholder="t('console.members.namePlaceholder')" autocomplete="name" />
        </el-form-item>
        <el-form-item :label="t('console.members.colPhone')" prop="phone">
          <el-input v-model="memberForm.phone" :placeholder="t('console.members.phonePlaceholder')" maxlength="11" autocomplete="tel" aria-required="true" />
        </el-form-item>
        <el-form-item :label="t('console.members.formGender')">
          <el-radio-group v-model="memberForm.gender">
            <el-radio value="男">男</el-radio>
            <el-radio value="女">女</el-radio>
            <el-radio value="">未知</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="t('console.members.formBirthday')">
          <el-date-picker v-model="memberForm.birthday" type="date" value-format="YYYY-MM-DD" :placeholder="t('console.members.birthdayPlaceholder')" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t('console.members.colGroup')">
          <el-select v-model="memberForm.group_id" :placeholder="t('console.members.groupPlaceholder')" clearable style="width: 100%">
            <el-option v-for="item in groups.items" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('console.members.levelLabel')">
          <el-select v-model="memberForm.level" :placeholder="t('console.members.levelPlaceholder')" style="width: 100%">
            <el-option v-for="item in levelOptions" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('console.members.colTags')">
          <el-select
            v-model="memberForm.tags"
            multiple
            filterable
            allow-create
            default-first-option
            :placeholder="t('console.members.tagPlaceholder')"
            style="width: 100%"
          >
            <el-option v-for="item in tags" :key="item.tag" :label="item.tag" :value="item.tag" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('console.members.colRemark')">
          <el-input v-model="memberForm.remark" type="textarea" :rows="2" :placeholder="t('common.optional')" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="formDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" @click="saveMember">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="groupDialog" :title="groupForm.id ? t('console.members.editGroup') : t('console.members.newGroup')" width="400px">
      <el-form label-width="70px">
        <el-form-item :label="t('console.members.groupName')">
          <el-input v-model="groupForm.name" :placeholder="t('console.members.groupNamePlaceholder')" maxlength="20" />
        </el-form-item>
        <el-form-item :label="t('console.members.colRemark')">
          <el-input v-model="groupForm.remark" :placeholder="t('common.optional')" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="groupDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" @click="saveGroup">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="importDialog" :title="t('console.members.importTitle')" width="520px">
      <div class="stack">
        <div class="hint-box">
          支持 <b>.xlsx</b> / <b>.csv</b> 文件，表头需包含「手机号」，可选「姓名、性别、生日、标签、备注」，其余列将作为扩展字段保存。
          <el-button link type="primary" @click="downloadTemplate">{{ t('console.members.downloadTemplate') }}</el-button>
        </div>
        <el-upload drag :auto-upload="false" :limit="1" accept=".xlsx,.csv" :on-change="onFileChange" :on-remove="() => (importState.file = null)">
          <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
          <div class="el-upload__text">将文件拖到此处，或<em>点击选择文件</em></div>
          <template #tip><div class="el-upload__tip">单个文件不超过 10MB</div></template>
        </el-upload>
        <el-form label-width="88px">
          <el-form-item :label="t('console.members.importGroup')">
            <el-select v-model="importState.group_id" :placeholder="t('console.members.noGroup')" clearable style="width: 100%">
              <el-option v-for="item in groups.items" :key="item.id" :label="item.name" :value="item.id" />
            </el-select>
          </el-form-item>
          <el-form-item :label="t('console.members.duplicatePhone')">
            <el-radio-group v-model="importState.duplicate_strategy">
              <el-radio value="skip">跳过</el-radio>
              <el-radio value="update">覆盖更新</el-radio>
              <el-radio value="import">仍然新增</el-radio>
            </el-radio-group>
          </el-form-item>
        </el-form>
        <el-alert
          v-if="importState.result"
          type="success"
          :closable="false"
          show-icon
          :title="`解析 ${importState.result.total} 行，新增 ${importState.result.imported} 条，更新 ${importState.result.updated} 条`"
          :description="`重复号码 ${importState.result.duplicated} 条，无效号码 ${importState.result.invalid} 条`"
        />
        <div v-if="importState.result?.errors?.length" class="import-errors">
          <div class="small" style="font-weight: 600; margin-bottom: 6px">无效行明细（最多展示 50 行）</div>
          <el-table :data="importState.result.errors" size="small" max-height="200" style="width: 100%">
            <el-table-column prop="row" :label="t('console.members.rowNo')" width="70" />
            <el-table-column prop="phone" :label="t('console.members.colPhone')" width="130">
              <template #default="{ row }">{{ row.phone || '-' }}</template>
            </el-table-column>
            <el-table-column prop="reason" :label="t('console.members.reason')" min-width="140" />
          </el-table>
        </div>
      </div>
      <template #footer>
        <el-button @click="importDialog = false">{{ t('common.close') }}</el-button>
        <el-button type="primary" :loading="importState.loading" @click="submitImport">{{ t('console.members.startImport') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="tagDialog" :title="t('console.members.tagManage')" width="480px">
      <div class="small muted" style="margin-bottom: 8px">标签跟随会员资料保存，重命名与删除会同步影响已使用该标签的会员。</div>
      <el-table :data="tags" size="small" max-height="360" style="width: 100%">
        <el-table-column prop="tag" :label="t('console.members.colTags')" min-width="150" />
        <el-table-column prop="count" :label="t('console.members.memberCountShort')" width="90" />
        <el-table-column :label="t('common.actions')" width="130">
          <template #default="{ row }">
            <el-button link type="primary" @click="renameTag(row)">{{ t('console.members.rename') }}</el-button>
            <el-button link type="danger" @click="removeTag(row)">{{ t('common.delete') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.members.emptyTags') }}</div></template>
      </el-table>
      <template #footer>
        <el-button @click="tagDialog = false">{{ t('common.close') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="moveDialog" :title="t('console.members.moveTitle')" width="420px">
      <div class="small muted" style="margin-bottom: 10px">将对已选择的 {{ selection.length }} 位会员生效。</div>
      <el-form label-width="80px">
        <el-form-item :label="t('console.members.targetGroup')">
          <el-select v-model="moveTarget" :placeholder="t('console.members.groupPlaceholder')" style="width: 100%">
            <el-option :label="t('console.members.ungrouped')" :value="0" />
            <el-option v-for="item in groups.items" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="moveDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" @click="submitMove">{{ t('common.confirm') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="batchTagDialog" :title="t('console.members.batchTagTitle')" width="460px">
      <div class="small muted" style="margin-bottom: 10px">将对已选择的 {{ selection.length }} 位会员批量新增或移除标签。</div>
      <el-form label-width="76px">
        <el-form-item :label="t('console.members.addTag')">
          <el-select v-model="batchTagForm.add" multiple filterable allow-create default-first-option :placeholder="t('console.members.tagSelectPlaceholder')" style="width: 100%">
            <el-option v-for="item in tags" :key="item.tag" :label="item.tag" :value="item.tag" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('console.members.removeTag')">
          <el-select v-model="batchTagForm.remove" multiple filterable :placeholder="t('console.members.removeTagPlaceholder')" style="width: 100%">
            <el-option v-for="item in tags" :key="item.tag" :label="item.tag" :value="item.tag" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="batchTagDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" @click="submitBatchTags">{{ t('common.confirm') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="levelDialog" :title="t('console.members.batchLevelTitle')" width="420px">
      <div class="small muted" style="margin-bottom: 10px">将对已选择的 {{ selection.length }} 位会员生效。</div>
      <el-form label-width="80px">
        <el-form-item :label="t('console.members.levelLabel')">
          <el-select v-model="batchLevel" :placeholder="t('console.members.levelPlaceholder')" style="width: 100%">
            <el-option v-for="item in levelOptions" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="levelDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" @click="submitBatchLevel">{{ t('common.confirm') }}</el-button>
      </template>
    </el-dialog>
    </div>
  </div>
</template>

<style scoped>
.member-stats {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

.member-layout {
  display: grid;
  grid-template-columns: 224px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

.group-panel {
  overflow: hidden;
  position: sticky;
  top: 84px;
}

.group-list {
  padding: 8px;
}

.group-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 9px 10px;
  border-radius: 9px;
  font-size: 13px;
  cursor: pointer;
  color: var(--ink-2);
  position: relative;
}

.group-item:hover {
  background: #f5f8ff;
}

.group-item.active {
  background: var(--brand-soft);
  /* 跟随主题的中性蓝文字，保证亮色 / 暗色两套底都能达到对比度要求 */
  color: var(--chip-blue-text);
  font-weight: 600;
}

.group-item b {
  margin-left: auto;
  font-size: 12px;
  color: var(--muted);
  font-weight: 500;
}

.group-ops {
  display: none;
  align-items: center;
  gap: 2px;
  margin-left: auto;
}

.group-item:hover .group-ops {
  display: flex;
}

.group-item:hover b {
  display: none;
}

.ellipsis {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.group-foot {
  padding: 12px 16px;
  border-top: 1px solid var(--line);
  line-height: 1.7;
}

.member-cell {
  display: flex;
  align-items: center;
  gap: 9px;
}

.import-errors {
  border-top: 1px solid var(--line);
  padding-top: 10px;
}

.avatar-sm {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: var(--brand-soft);
  color: var(--brand);
  display: grid;
  place-items: center;
  font-size: 12px;
  font-weight: 600;
  flex: 0 0 30px;
}

@media (max-width: 1100px) {
  .member-layout {
    grid-template-columns: minmax(0, 1fr);
  }
  .group-panel {
    position: static;
  }
}

/* 小屏：统计卡片两列 */
@media (max-width: 768px) {
  .member-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>

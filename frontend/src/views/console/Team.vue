<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { can, auth } from '../../stores/auth'
import { shortDate } from '../../utils/format'
import { passwordError } from '../../utils/security'

const { t } = useI18n()
const rows = ref([])
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const form = reactive({
  id: null,
  username: '',
  name: '',
  phone: '',
  password: '',
  status: 'active',
  role: 'operator',
  scope_group_ids: [],
  scope_tags: []
})
const scopeOptions = reactive({ groups: [], tags: [] })
// 角色文案走 i18n，value 为后端角色枚举
const roleOptions = [
  { value: 'operator', labelKey: 'console.team.roleOperator' },
  { value: 'finance', labelKey: 'console.team.roleFinance' },
  { value: 'viewer', labelKey: 'console.team.roleViewer' }
]

const isOwner = computed(() => can('team:write'))

async function load() {
  loading.value = true
  try {
    rows.value = await http.get('/console/team')
    const options = await http.get('/console/team/scope-options')
    scopeOptions.groups = options.groups || []
    scopeOptions.tags = options.tags || []
  } finally {
    loading.value = false
  }
}

function scopeText(row) {
  const groups = (row.scope_group_ids || []).length
  const tags = (row.scope_tags || []).length
  if (!groups && !tags) return t('console.team.scopeAll')
  const parts = []
  if (groups) parts.push(t('console.team.scopeGroups', { n: groups }))
  if (tags) parts.push(t('console.team.scopeTags', { n: tags }))
  return parts.join(' / ')
}

function openCreate() {
  Object.assign(form, {
    id: null,
    username: '',
    name: '',
    phone: '',
    password: '',
    status: 'active',
    role: 'operator',
    scope_group_ids: [],
    scope_tags: []
  })
  dialog.value = true
}

function openEdit(row) {
  Object.assign(form, {
    id: row.id,
    username: row.username,
    name: row.name,
    phone: row.phone,
    password: '',
    status: row.status,
    role: row.team_role === 'owner' ? 'operator' : row.team_role,
    scope_group_ids: [...(row.scope_group_ids || [])],
    scope_tags: [...(row.scope_tags || [])]
  })
  dialog.value = true
}

async function save() {
  if (!form.id && !form.username.trim()) return ElMessage.warning('请输入登录账号')
  if (!form.id && !form.password) return ElMessage.warning('请输入初始密码')
  if (form.password) {
    const error = passwordError(form.password)
    if (error) return ElMessage.warning(error)
  }
  saving.value = true
  try {
    if (form.id) await http.put(`/console/team/${form.id}`, form)
    else await http.post('/console/team', form)
    ElMessage.success('保存成功')
    dialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

async function remove(row) {
  await ElMessageBox.confirm(`确定删除子账号「${row.username}」吗？`, '删除子账号', { type: 'warning' })
  await http.delete(`/console/team/${row.id}`)
  ElMessage.success('已删除')
  load()
}

async function toggle(row) {
  await http.put(`/console/team/${row.id}`, {
    ...row,
    role: row.team_role === 'owner' ? 'operator' : row.team_role,
    status: row.status === 'active' ? 'disabled' : 'active',
    password: ''
  })
  ElMessage.success('状态已更新')
  load()
}

async function forceLogout(row) {
  await ElMessageBox.confirm(
    t('console.team.forceLogoutConfirm', { name: row.username }),
    t('console.team.forceLogoutTitle'),
    { type: 'warning' }
  )
  // 统一走登录安全接口：目标账号 token_version 自增，旧令牌立即失效
  await http.post(`/console/security/kick/${row.id}`)
  ElMessage.success(t('console.team.forceLogoutSuccess'))
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.team.title') }}</h1>
        <p>{{ t('console.team.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button v-if="isOwner" type="primary" @click="openCreate">
          <el-icon style="margin-right: 4px"><Plus /></el-icon>{{ t('console.team.create') }}
        </el-button>
      </div>
    </div>

    <div class="table-card">
      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('console.team.colAccount')" min-width="160">
          <template #default="{ row }">
            <div style="font-weight: 600">{{ row.username }}</div>
            <div class="small muted">{{ row.name }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.team.colRole')" width="120">
          <template #default="{ row }">
            <el-tag :type="row.team_role === 'owner' ? 'primary' : 'info'" size="small" effect="light">
              {{ row.role_label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="phone" :label="t('console.campaignDetail.colPhone')" width="130">
          <template #default="{ row }">{{ row.phone || '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <span class="small"><span class="dot" :class="row.status === 'active' ? 'ok' : 'muted'"></span>{{ row.status === 'active' ? t('status.account.active') : t('status.account.disabled') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.team.colScope')" min-width="140">
          <template #default="{ row }">
            <span class="small">{{ scopeText(row) }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.team.colLastLogin')" width="160">
          <template #default="{ row }">{{ shortDate(row.last_login_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.createdAt')" width="160">
          <template #default="{ row }">{{ shortDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="220" fixed="right">
          <template #default="{ row }">
            <template v-if="isOwner && row.sub_role !== 'owner'">
              <el-button link type="primary" @click="openEdit(row)">{{ t('common.edit') }}</el-button>
              <el-button link :type="row.status === 'active' ? 'warning' : 'success'" @click="toggle(row)">
                {{ row.status === 'active' ? t('common.disable') : t('common.enable') }}
              </el-button>
              <el-button
                v-if="row.id !== auth.user?.id"
                link
                type="warning"
                @click="forceLogout(row)"
              >
                {{ t('console.team.forceLogout') }}
              </el-button>
              <el-button link type="danger" @click="remove(row)">{{ t('common.delete') }}</el-button>
            </template>
            <span v-else class="small muted">—</span>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="dialog" :title="form.id ? t('console.team.editTitle') : t('console.team.createTitle')" width="520px">
      <el-form label-width="80px">
        <el-form-item :label="t('console.team.formUsername')">
          <el-input v-model="form.username" :disabled="!!form.id" :placeholder="t('console.team.usernamePlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('console.team.formName')">
          <el-input v-model="form.name" :placeholder="t('console.team.namePlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('console.campaignDetail.colPhone')">
          <el-input v-model="form.phone" :placeholder="t('console.team.phonePlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('console.team.colRole')">
          <el-select v-model="form.role" style="width: 100%">
            <el-option v-for="item in roleOptions" :key="item.value" :label="t(item.labelKey)" :value="item.value" />
          </el-select>
          <div class="small muted" style="margin-top: 4px">
            {{ t('console.team.roleHint') }}
          </div>
        </el-form-item>
        <el-form-item :label="t('console.team.formScope')">
          <el-select
            v-model="form.scope_group_ids"
            multiple
            collapse-tags
            collapse-tags-tooltip
            clearable
            :placeholder="t('console.team.scopePlaceholder')"
            style="width: 100%"
          >
            <el-option v-for="item in scopeOptions.groups" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('console.team.formTags')">
          <el-select
            v-model="form.scope_tags"
            multiple
            collapse-tags
            collapse-tags-tooltip
            clearable
            filterable
            :placeholder="t('console.team.tagsPlaceholder')"
            style="width: 100%"
          >
            <el-option
              v-for="item in scopeOptions.tags"
              :key="item.tag"
              :label="`${item.tag} (${item.count})`"
              :value="item.tag"
            />
          </el-select>
          <div class="small muted" style="margin-top: 4px">
            {{ t('console.team.tagsHint') }}
          </div>
        </el-form-item>
        <el-form-item :label="form.id ? t('console.team.resetPassword') : t('console.team.formPassword')">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            :placeholder="form.id ? t('console.team.keepPasswordPlaceholder') : t('console.team.passwordPlaceholder')"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

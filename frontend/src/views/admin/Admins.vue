<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { ADMIN_ROLES, auth } from '../../stores/auth'
import { shortDate } from '../../utils/format'
import { passwordError } from '../../utils/security'

const { t } = useI18n()
const rows = ref([])
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const form = reactive({ username: '', name: '', password: '', admin_role: 'owner' })

async function load() {
  loading.value = true
  try {
    rows.value = await http.get('/admin/users')
  } finally {
    loading.value = false
  }
}

function openCreate() {
  Object.assign(form, { username: '', name: '', password: '', admin_role: 'owner' })
  dialog.value = true
}

async function save() {
  if (!form.username.trim()) return ElMessage.warning('请输入登录账号')
  const error = passwordError(form.password)
  if (error) return ElMessage.warning(error)
  saving.value = true
  try {
    await http.post('/admin/users', form)
    ElMessage.success('管理员已创建')
    dialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

async function changeRole(row, value) {
  try {
    await http.put(`/admin/users/${row.id}`, { admin_role: value })
    ElMessage.success('角色已更新')
  } finally {
    load()
  }
}

async function toggle(row) {
  const next = row.status === 'active' ? 'disabled' : 'active'
  await http.put(`/admin/users/${row.id}`, { status: next })
  ElMessage.success('状态已更新')
  load()
}

async function resetPassword(row) {
  const { value } = await ElMessageBox.prompt(`为「${row.username}」设置新密码`, '重置密码', {
    inputType: 'password',
    inputPattern: /^(?=.*[A-Za-z])(?=.*\d).{8,}$/,
    inputErrorMessage: '至少 8 位且同时包含字母和数字'
  })
  await http.put(`/admin/users/${row.id}`, { password: value })
  ElMessage.success('密码已重置，该账号需重新登录')
}

async function forceLogout(row) {
  await ElMessageBox.confirm(`强制下线后「${row.username}」需要重新登录，是否继续？`, '强制下线', { type: 'warning' })
  await http.post(`/admin/users/${row.id}/force-logout`)
  ElMessage.success('该账号已强制下线')
}

async function remove(row) {
  await ElMessageBox.confirm(`确定删除管理员「${row.username}」吗？`, '删除管理员', { type: 'warning' })
  await http.delete(`/admin/users/${row.id}`)
  ElMessage.success('已删除')
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.admins.title') }}</h1>
        <p>{{ t('admin.admins.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button type="primary" @click="openCreate"><el-icon style="margin-right: 4px"><Plus /></el-icon>{{ t('admin.admins.create') }}</el-button>
      </div>
    </div>

    <div class="table-card">
      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('admin.admins.colAccount')" min-width="170">
          <template #default="{ row }">
            <div style="font-weight: 600">{{ row.username }}</div>
            <div class="small muted">{{ row.name }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.admins.colRole')" width="160">
          <template #default="{ row }">
            <el-select
              :model-value="row.admin_role || 'owner'"
              :aria-label="t('admin.admins.colRole')"
              size="small"
              :disabled="row.id === auth.user?.id"
              @change="(value) => changeRole(row, value)"
            >
              <el-option v-for="item in ADMIN_ROLES" :key="item.value" :label="item.labelKey ? t(item.labelKey) : item.label" :value="item.value" />
            </el-select>
            <div class="small muted">{{ row.admin_role_label }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="110">
          <template #default="{ row }">
            <span class="small"><span class="dot" :class="row.status === 'active' ? 'ok' : 'muted'"></span>{{ row.status === 'active' ? t('status.account.active') : t('status.account.disabled') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.admins.colLastLogin')" width="170">
          <template #default="{ row }">{{ shortDate(row.last_login_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('admin.admins.colCreatedAt')" width="170">
          <template #default="{ row }">{{ shortDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="290">
          <template #default="{ row }">
            <el-button link type="primary" @click="resetPassword(row)">{{ t('admin.admins.resetPassword') }}</el-button>
            <el-button v-if="row.id !== auth.user?.id" link type="warning" @click="forceLogout(row)">{{ t('admin.admins.forceLogout') }}</el-button>
            <el-button v-if="row.id !== auth.user?.id" link :type="row.status === 'active' ? 'warning' : 'success'" @click="toggle(row)">
              {{ row.status === 'active' ? t('common.disable') : t('common.enable') }}
            </el-button>
            <el-button v-if="row.id !== auth.user?.id" link type="danger" @click="remove(row)">{{ t('common.delete') }}</el-button>
            <span v-if="row.id === auth.user?.id" class="small muted">{{ t('admin.admins.currentAccount') }}</span>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="dialog" :title="t('admin.admins.createTitle')" width="420px">
      <el-form label-width="80px">
        <el-form-item :label="t('admin.admins.formUsername')">
          <el-input v-model="form.username" :placeholder="t('admin.admins.usernamePlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('admin.admins.formName')">
          <el-input v-model="form.name" :placeholder="t('admin.admins.namePlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('admin.admins.formRole')">
          <el-select v-model="form.admin_role" style="width: 100%">
            <el-option v-for="item in ADMIN_ROLES" :key="item.value" :label="item.labelKey ? t(item.labelKey) : item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('admin.admins.formPassword')">
          <el-input v-model="form.password" type="password" show-password :placeholder="t('admin.admins.passwordPlaceholder')" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('admin.admins.submit') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

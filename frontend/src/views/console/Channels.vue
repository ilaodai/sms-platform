<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { can } from '../../stores/auth'

const { t } = useI18n()
const rows = ref([])
const providers = ref([])
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const testDialog = ref(false)
const testing = ref(false)
const testTarget = ref(null)
const testResult = ref(null)

const form = reactive({ id: null, name: '', provider: '', remark: '', config: {} })
const testForm = reactive({ phone: '', content: '' })

const currentProvider = computed(() => providers.value.find((item) => item.code === form.provider))
const writable = computed(() => can('billing:write'))

async function load() {
  loading.value = true
  try {
    const [list, meta] = await Promise.all([
      http.get('/console/channels'),
      http.get('/console/channels/providers')
    ])
    rows.value = list || []
    providers.value = meta || []
  } finally {
    loading.value = false
  }
}

// 按通道商 fields 元数据填充默认值：切换通道商时重建表单
function applyDefaults() {
  const config = {}
  for (const item of currentProvider.value?.fields || []) {
    config[item.key] = item.default ?? ''
  }
  form.config = config
}

function onProviderChange() {
  applyDefaults()
}

function openBind() {
  if (!providers.value.length) return ElMessage.warning(t('console.channels.noProvider'))
  Object.assign(form, {
    id: null,
    name: '',
    provider: providers.value[0].code,
    remark: '',
    config: {}
  })
  applyDefaults()
  dialog.value = true
}

function openEdit(row) {
  Object.assign(form, {
    id: row.id,
    name: row.name,
    provider: row.provider,
    remark: row.remark || '',
    // 密钥类字段为 ****** 掩码，原样回传后由后端保留原值
    config: { ...(row.config || {}) }
  })
  dialog.value = true
}

async function save() {
  if (!form.name.trim()) return ElMessage.warning(t('console.channels.nameRequired'))
  saving.value = true
  try {
    if (form.id) {
      await http.put(`/console/channels/${form.id}`, {
        name: form.name,
        config: form.config,
        remark: form.remark
      })
    } else {
      await http.post('/console/channels', {
        provider: form.provider,
        name: form.name,
        config: form.config,
        remark: form.remark
      })
    }
    ElMessage.success(t('console.channels.saved'))
    dialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

async function setDefault(row) {
  await http.put(`/console/channels/${row.id}`, { is_default: true })
  ElMessage.success(t('console.channels.defaultUpdated'))
  load()
}

async function toggleStatus(row) {
  const next = row.status === 'enabled' ? 'disabled' : 'enabled'
  await http.put(`/console/channels/${row.id}`, { status: next })
  ElMessage.success(next === 'enabled' ? t('console.channels.enabledTip') : t('console.channels.disabledTip'))
  load()
}

async function remove(row) {
  await ElMessageBox.confirm(
    t('console.channels.deleteConfirm', { name: row.name }),
    t('console.channels.deleteTitle'),
    { type: 'warning' }
  )
  await http.delete(`/console/channels/${row.id}`)
  ElMessage.success(t('console.channels.deleted'))
  load()
}

function openTest(row) {
  testTarget.value = row
  testForm.phone = ''
  testForm.content = ''
  testResult.value = null
  testDialog.value = true
}

async function sendTest() {
  if (!/^1[3-9]\d{9}$/.test(testForm.phone.trim())) {
    return ElMessage.warning(t('console.channels.phoneInvalid'))
  }
  testing.value = true
  testResult.value = null
  try {
    testResult.value = await http.post(`/console/channels/${testTarget.value.id}/test`, {
      phone: testForm.phone.trim(),
      content: testForm.content
    })
  } finally {
    testing.value = false
  }
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.channels.title') }}</h1>
        <p>{{ t('console.channels.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button v-if="writable" type="primary" @click="openBind">
          <el-icon style="margin-right: 4px"><Plus /></el-icon>{{ t('console.channels.bind') }}
        </el-button>
      </div>
    </div>

    <div class="hint-box" style="margin-bottom: 16px">{{ t('console.channels.hint') }}</div>

    <div class="table-card">
      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('console.channels.colName')" min-width="180">
          <template #default="{ row }">
            <div class="row" style="gap: 8px">
              <span style="font-weight: 600">{{ row.name }}</span>
              <span v-if="row.is_default" class="chip blue">{{ t('console.channels.defaultTag') }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.channels.colProvider')" min-width="140">
          <template #default="{ row }">{{ row.provider_name || row.provider }}</template>
        </el-table-column>
        <el-table-column :label="t('console.channels.colStatus')" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status === 'enabled' ? 'success' : 'info'" size="small" effect="light">
              {{ row.status === 'enabled' ? t('console.channels.enabled') : t('console.channels.disabled') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.channels.colRemark')" min-width="160">
          <template #default="{ row }">
            <span :class="row.remark ? '' : 'muted'">{{ row.remark || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.channels.colCreatedAt')" width="160">
          <template #default="{ row }">{{ row.created_at || '—' }}</template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="280">
          <template #default="{ row }">
            <el-button size="small" @click="openTest(row)">{{ t('console.channels.test') }}</el-button>
            <el-button v-if="writable" size="small" @click="openEdit(row)">{{ t('console.channels.edit') }}</el-button>
            <el-button v-if="writable && !row.is_default" size="small" @click="setDefault(row)">
              {{ t('console.channels.setDefault') }}
            </el-button>
            <el-button v-if="writable" size="small" @click="toggleStatus(row)">
              {{ row.status === 'enabled' ? t('console.channels.disable') : t('console.channels.enable') }}
            </el-button>
            <el-button v-if="writable" size="small" type="danger" plain @click="remove(row)">
              {{ t('common.delete') }}
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty">{{ t('console.channels.empty') }}</div>
        </template>
      </el-table>
    </div>

    <el-dialog
      v-model="dialog"
      :title="form.id ? t('console.channels.editTitle') : t('console.channels.bindTitle')"
      width="620px"
    >
      <el-form label-width="120px">
        <el-form-item :label="t('console.channels.formProvider')">
          <el-select v-model="form.provider" style="width: 100%" :disabled="Boolean(form.id)" @change="onProviderChange">
            <el-option v-for="item in providers" :key="item.code" :label="item.name" :value="item.code" />
          </el-select>
          <div class="small muted" style="margin-top: 4px">{{ currentProvider?.description }}</div>
        </el-form-item>
        <el-form-item :label="t('console.channels.formName')">
          <el-input v-model="form.name" :placeholder="t('console.channels.namePlaceholder')" />
        </el-form-item>
        <div class="small muted" style="margin: 4px 0 12px 120px">{{ t('console.channels.maskedHint') }}</div>
        <el-form-item v-for="item in currentProvider?.fields || []" :key="item.key" :label="item.label">
          <el-select
            v-if="item.type === 'select'"
            v-model="form.config[item.key]"
            style="width: 100%"
            :placeholder="item.placeholder"
          >
            <el-option v-for="opt in item.options || []" :key="opt" :label="opt" :value="opt" />
          </el-select>
          <el-input
            v-else-if="item.type === 'textarea'"
            v-model="form.config[item.key]"
            type="textarea"
            :rows="3"
            :placeholder="item.placeholder || (item.default !== undefined ? String(item.default) : '')"
          />
          <el-input
            v-else
            v-model="form.config[item.key]"
            :type="item.type === 'password' ? 'password' : item.type === 'number' ? 'number' : 'text'"
            :show-password="item.type === 'password'"
            :placeholder="item.placeholder || (item.default !== undefined ? String(item.default) : '')"
          />
          <div v-if="item.help" class="small muted" style="margin-top: 4px">{{ item.help }}</div>
        </el-form-item>
        <el-form-item :label="t('console.channels.formRemark')">
          <el-input v-model="form.remark" :placeholder="t('console.channels.remarkPlaceholder')" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="testDialog" :title="t('console.channels.testTitle')" width="520px">
      <el-form label-width="100px">
        <el-form-item :label="t('console.channels.testChannel')">
          <span>{{ testTarget?.name }}</span>
        </el-form-item>
        <el-form-item :label="t('console.channels.testPhone')">
          <el-input v-model="testForm.phone" maxlength="11" :placeholder="t('console.channels.testPhonePlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('console.channels.testContent')">
          <el-input
            v-model="testForm.content"
            type="textarea"
            :rows="3"
            :placeholder="t('console.channels.testContentPlaceholder')"
          />
          <div class="small muted" style="margin-top: 4px">{{ t('console.channels.testSignatureHint') }}</div>
        </el-form-item>
      </el-form>
      <el-alert
        v-if="testResult"
        :type="testResult.success ? 'success' : 'error'"
        :closable="false"
        show-icon
        :title="
          testResult.success
            ? t('console.channels.testSuccess', { id: testResult.provider_msg_id || '—' })
            : t('console.channels.testFailed', { msg: testResult.error_msg || testResult.error_code })
        "
      />
      <template #footer>
        <el-button @click="testDialog = false">{{ t('common.close') }}</el-button>
        <el-button type="primary" :loading="testing" @click="sendTest">{{ t('console.channels.testSend') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

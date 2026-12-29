<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { can } from '../../stores/auth'
import { auditStatus, auditStatusKeys, shortDate, statusOf } from '../../utils/format'

const { t } = useI18n()
const rows = ref([])
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const form = reactive({ content: '' })

async function load() {
  loading.value = true
  try {
    rows.value = await http.get('/console/signatures')
  } finally {
    loading.value = false
  }
}

function openCreate() {
  form.content = ''
  dialog.value = true
}

async function save() {
  if (!form.content.trim()) return ElMessage.warning('请输入签名内容')
  saving.value = true
  try {
    await http.post('/console/signatures', { content: form.content })
    ElMessage.success('签名已提交，等待平台审核')
    dialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

async function remove(row) {
  await ElMessageBox.confirm(`确定删除签名「${row.content}」吗？`, '删除签名', { type: 'warning' })
  await http.delete(`/console/signatures/${row.id}`)
  ElMessage.success('已删除')
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.signatures.title') }}</h1>
        <p>{{ t('console.signatures.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button v-if="can('signature:write')" type="primary" @click="openCreate"><el-icon style="margin-right: 4px"><Plus /></el-icon>{{ t('console.signatures.apply') }}</el-button>
      </div>
    </div>

    <div class="grid-3" style="margin-bottom: 16px">
      <div class="card card-pad">
        <div class="small muted">{{ t('console.signatures.ruleTitle') }}</div>
        <div style="margin-top: 8px; font-size: 13px; line-height: 1.9">
          长度为 2-16 个字，仅支持中文、字母、数字；建议使用企业简称或已注册商标名称。
        </div>
      </div>
      <div class="card card-pad">
        <div class="small muted">{{ t('console.signatures.slaTitle') }}</div>
        <div style="margin-top: 8px; font-size: 13px; line-height: 1.9">
          平台一般在 1 个工作日内完成审核，审核通过后可在新建任务时直接选择。
        </div>
      </div>
      <div class="card card-pad">
        <div class="small muted">{{ t('console.signatures.availableTitle') }}</div>
        <div style="margin-top: 8px; font-size: 22px; font-weight: 650">
          {{ rows.filter((i) => i.status === 'approved').length }}
          <span class="small muted" style="font-weight: 400">/ {{ t('console.signatures.availableTotal', { n: rows.length }) }}</span>
        </div>
      </div>
    </div>

    <div class="table-card">
      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('console.signatures.colContent')" min-width="220">
          <template #default="{ row }">
            <span class="signature-preview">【{{ row.content }}】</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="110">
          <template #default="{ row }">
            <el-tag :type="statusOf(auditStatus, row.status, auditStatusKeys, t).type" size="small" effect="light">
              {{ statusOf(auditStatus, row.status, auditStatusKeys, t).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.signatures.colRejectReason')" min-width="200">
          <template #default="{ row }">
            <span :class="row.reject_reason ? 'error-text' : 'muted'">{{ row.reject_reason || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.signatures.colSubmittedAt')" width="160">
          <template #default="{ row }">{{ shortDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('console.signatures.colReviewedAt')" width="160">
          <template #default="{ row }">{{ shortDate(row.reviewed_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="90">
          <template #default="{ row }">
            <el-button v-if="can('signature:write') && row.status !== 'approved'" link type="danger" @click="remove(row)">{{ t('common.delete') }}</el-button>
            <span v-else class="small muted">{{ row.status === 'approved' ? t('console.signatures.inUse') : '—' }}</span>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.signatures.empty') }}</div></template>
      </el-table>
    </div>

    <el-dialog v-model="dialog" :title="t('console.signatures.dialogTitle')" width="440px">
      <el-form label-width="80px">
        <el-form-item :label="t('console.signatures.colContent')">
          <el-input v-model="form.content" :placeholder="t('console.signatures.contentPlaceholder')" maxlength="16" show-word-limit />
        </el-form-item>
      </el-form>
      <div class="hint-box">
        提交后平台将核验签名与企业的归属关系，请确保签名与营业执照主体、品牌或 App 名称一致。审核通过前无法用于群发。
      </div>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('console.campaignCreate.submitReview') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.signature-preview {
  font-size: 14px;
  font-weight: 600;
  color: #1e3a8a;
}

.error-text {
  color: var(--danger);
  font-size: 12.5px;
}
</style>

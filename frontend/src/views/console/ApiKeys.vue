<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { can } from '../../stores/auth'
import { confirmDanger } from '../../utils/security'

const { t } = useI18n()
const rows = ref([])
const loading = ref(false)
const dialog = ref(false)
const credentials = ref(null)
const saving = ref(false)
const form = reactive({ name: '', ip_whitelist: '', webhook_url: '', daily_quota: 0, remark: '' })
const logs = ref([])
const logTotal = ref(0)

const endpoint = computed(() => `${location.origin}/api/open/v1`)
const enabledCount = computed(() => rows.value.filter((i) => i.status === 'enabled').length)

const sample = computed(() => {
  // 明文密钥不再落库，示例只能用前缀提示用户替换成创建时保存的完整密钥
  const prefix = rows.value[0]?.key_prefix
  const sampleKey = prefix ? `${prefix}********` : 'ak_xxxxxxxx'
  return `curl -X POST ${endpoint.value}/send \\
  -H "Content-Type: application/json" \\
  -H "X-Api-Key: ${sampleKey}" \\
  -d '{"content":"尊敬的会员，您的积分即将到账。","phones":["13800001111"]}'`
})

async function load() {
  loading.value = true
  try {
    rows.value = await http.get('/console/api-keys')
  } finally {
    loading.value = false
  }
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制到剪贴板')
  } catch {
    ElMessage.warning('当前浏览器不支持自动复制，请手动选择复制')
  }
}

async function create() {
  if (!form.name.trim()) return ElMessage.warning('请填写密钥名称')
  saving.value = true
  try {
    const data = await http.post('/console/api-keys', { ...form })
    credentials.value = data
    dialog.value = false
    form.name = ''
    form.ip_whitelist = ''
    form.webhook_url = ''
    form.daily_quota = 0
    form.remark = ''
    load()
  } finally {
    saving.value = false
  }
}

async function configWebhook(row) {
  const { value } = await ElMessageBox.prompt('事件回调地址，留空表示关闭推送', '配置 Webhook 回调', {
    inputValue: row.webhook_url || '',
    inputPlaceholder: 'https://your-domain.com/sms/callback',
    confirmButtonText: '保存',
    cancelButtonText: '取消'
  })
  await http.put(`/console/api-keys/${row.id}`, { webhook_url: value || '' })
  ElMessage.success(value ? '回调地址已保存' : '已关闭回调')
  load()
}

async function testWebhook(row) {
  if (!row.webhook_url) return ElMessage.warning('请先配置回调地址')
  const data = await http.post(`/console/api-keys/${row.id}/test-webhook`)
  if (data.success) ElMessage.success(data.message)
  else ElMessage.warning(data.message)
}

async function loadLogs() {
  const data = await http.get('/console/api-logs', { params: { page: 1, size: 10 } })
  logs.value = data.items
  logTotal.value = data.total
}

async function toggle(row) {
  const status = row.status === 'enabled' ? 'disabled' : 'enabled'
  await http.put(`/console/api-keys/${row.id}`, { status })
  ElMessage.success(status === 'enabled' ? '密钥已启用' : '密钥已停用')
  load()
}

async function reset(row) {
  await confirmDanger(
    '重置后旧密钥立即失效，正在使用该密钥的业务需要同步更新。',
    '重置',
    '重置密钥'
  )
  credentials.value = await http.post(`/console/api-keys/${row.id}/reset`)
  load()
}

async function setQuota(row) {
  const { value } = await ElMessageBox.prompt('每日接口调用上限，0 表示不限制', '设置调用配额', {
    inputValue: String(row.daily_quota || 0),
    inputPattern: /^\d+$/,
    inputErrorMessage: '请输入不小于 0 的整数'
  })
  await http.put(`/console/api-keys/${row.id}`, { daily_quota: Number(value) })
  ElMessage.success('调用配额已更新')
  load()
}

async function remove(row) {
  await ElMessageBox.confirm(`确定删除密钥「${row.name}」吗？删除后不可恢复。`, '删除密钥', { type: 'warning' })
  await http.delete(`/console/api-keys/${row.id}`)
  ElMessage.success('已删除')
  load()
}

onMounted(() => {
  load()
  loadLogs()
})
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.apiKeys.title') }}</h1>
        <p>{{ t('console.apiKeys.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button @click="$router.push('/console/api-docs')">
          <el-icon style="margin-right: 4px"><Document /></el-icon>{{ t('console.apiKeys.viewDocs') }}
        </el-button>
        <el-button v-if="can('apikey:write')" type="primary" @click="dialog = true">
          <el-icon style="margin-right: 4px"><Key /></el-icon>{{ t('console.apiKeys.create') }}
        </el-button>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat">
        <div class="stat-label">{{ t('console.apiKeys.statEndpoint') }}</div>
        <div class="stat-value" style="font-size: 16px">{{ endpoint }}</div>
        <div class="stat-foot">HTTPS POST JSON</div>
        <div class="stat-icon"><el-icon><Link /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.apiKeys.statCreated') }}</div>
        <div class="stat-value">{{ rows.length }}<small>{{ t('console.apiKeys.countUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.apiKeys.statCreatedFoot', { n: enabledCount }) }}</div>
        <div class="stat-icon green"><el-icon><Key /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.apiKeys.statSend') }}</div>
        <div class="stat-value" style="font-size: 18px">/send</div>
        <div class="stat-foot">{{ t('console.apiKeys.statSendFoot') }}</div>
        <div class="stat-icon indigo"><el-icon><Promotion /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.apiKeys.statStatus') }}</div>
        <div class="stat-value" style="font-size: 18px">/status/&#123;id&#125;</div>
        <div class="stat-foot">{{ t('console.apiKeys.statStatusFoot') }}</div>
        <div class="stat-icon violet"><el-icon><DataLine /></el-icon></div>
      </div>
    </div>

    <div class="table-card" style="margin-bottom: 16px">
      <div class="table-toolbar">
        <h2 style="margin: 0; font-size: 15px">{{ t('console.apiKeys.keysTitle') }}</h2>
        <div class="grow"></div>
        <span class="small muted">{{ t('console.apiKeys.keysHint') }}</span>
      </div>
      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="name" :label="t('console.apiKeys.colName')" min-width="140" />
        <el-table-column label="Access Key" min-width="220">
          <template #default="{ row }">
            <!-- 明文密钥只在创建 / 重置时展示一次，列表里只显示前缀 + 已隐藏 -->
            <span class="mono">{{ row.key_prefix }}********</span>
            <el-tag size="small" type="info" effect="plain" style="margin-left: 6px">已隐藏</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="Secret Key" min-width="200">
          <template #default="{ row }">
            <span class="mono">{{ row.secret_masked || '****' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="ip_whitelist" :label="t('console.apiKeys.colIp')" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">{{ row.ip_whitelist || t('console.apiKeys.noLimit') }}</template>
        </el-table-column>
        <el-table-column label="Webhook" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ row.webhook_url || t('console.apiKeys.notConfigured') }}</template>
        </el-table-column>
        <el-table-column :label="t('console.apiKeys.colQuota')" width="110">
          <template #default="{ row }">{{ row.daily_quota ? t('console.apiKeys.quotaTimes', { n: row.daily_quota }) : t('console.apiKeys.quotaUnlimited') }}</template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="95">
          <template #default="{ row }">
            <el-tag :type="row.status === 'enabled' ? 'success' : 'info'" size="small" effect="light">
              {{ row.status === 'enabled' ? t('status.toggle.on') : t('status.toggle.off') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="last_used_at" :label="t('console.apiKeys.colLastUsed')" width="165">
          <template #default="{ row }">{{ row.last_used_at || t('console.apiKeys.neverUsed') }}</template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="350" fixed="right">
          <template #default="{ row }">
            <template v-if="can('apikey:write')">
              <el-button link type="primary" @click="configWebhook(row)">{{ t('console.apiKeys.callback') }}</el-button>
              <el-button v-if="row.webhook_url" link type="primary" @click="testWebhook(row)">{{ t('console.apiKeys.test') }}</el-button>
              <el-button link type="primary" @click="setQuota(row)">{{ t('console.apiKeys.quota') }}</el-button>
              <el-button link type="primary" @click="toggle(row)">
                {{ row.status === 'enabled' ? t('common.disable') : t('common.enable') }}
              </el-button>
              <el-button link type="primary" @click="reset(row)">{{ t('console.apiKeys.reset') }}</el-button>
              <el-button link type="danger" @click="remove(row)">{{ t('common.delete') }}</el-button>
            </template>
            <span v-else class="small muted">—</span>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.apiKeys.empty') }}</div></template>
      </el-table>
    </div>

    <div class="table-card" style="margin-bottom: 16px">
      <div class="table-toolbar">
        <h2 style="margin: 0; font-size: 15px">{{ t('console.apiKeys.logsTitle') }}</h2>
        <div class="grow"></div>
        <span class="small muted">{{ t('console.apiKeys.logsTotal', { n: logTotal }) }}</span>
      </div>
      <el-table :data="logs" style="width: 100%">
        <el-table-column prop="created_at" :label="t('console.apiKeys.colCalledAt')" width="170" />
        <el-table-column prop="method" :label="t('console.apiKeys.colMethod')" width="80" />
        <el-table-column prop="path" :label="t('console.apiKeys.colPath')" min-width="200" show-overflow-tooltip />
        <el-table-column prop="ip" :label="t('console.apiKeys.colSourceIp')" width="140">
          <template #default="{ row }">{{ row.ip || '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('console.apiKeys.colStatusCode')" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status_code < 400 ? 'success' : 'danger'" size="small" effect="light">
              {{ row.status_code }}
            </el-tag>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.apiKeys.emptyLogs') }}</div></template>
      </el-table>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>{{ t('console.apiKeys.sampleTitle') }}</h2>
        <div class="actions"><span class="chip blue">{{ t('console.apiKeys.sampleAuth') }}</span></div>
      </div>
      <div class="card-pad">
        <pre class="code-block">{{ sample }}</pre>
        <div class="grid-3" style="margin-top: 14px">
          <div>
            <div class="small" style="font-weight: 600; margin-bottom: 4px">{{ t('console.apiKeys.sampleSend') }}</div>
            <div class="small muted">{{ t('console.apiKeys.sampleSendDesc') }}</div>
          </div>
          <div>
            <div class="small" style="font-weight: 600; margin-bottom: 4px">{{ t('console.apiKeys.sampleStatus') }}</div>
            <div class="small muted">{{ t('console.apiKeys.sampleStatusDesc') }}</div>
          </div>
          <div>
            <div class="small" style="font-weight: 600; margin-bottom: 4px">{{ t('console.apiKeys.sampleBalance') }}</div>
            <div class="small muted">{{ t('console.apiKeys.sampleBalanceDesc') }}</div>
          </div>
        </div>
        <div class="hint-box" style="margin-top: 12px">
          {{ t('console.apiKeys.hint') }}
        </div>
      </div>
    </div>

    <el-dialog v-model="dialog" :title="t('console.apiKeys.dialogTitle')" width="480px">
      <el-form label-width="92px">
        <el-form-item :label="t('console.apiKeys.formName')">
          <el-input v-model="form.name" :placeholder="t('console.apiKeys.namePlaceholder')" maxlength="50" />
        </el-form-item>
        <el-form-item :label="t('console.apiKeys.formIp')">
          <el-input v-model="form.ip_whitelist" :placeholder="t('console.apiKeys.ipPlaceholder')" />
        </el-form-item>
        <el-form-item label="Webhook">
          <el-input v-model="form.webhook_url" :placeholder="t('console.apiKeys.webhookPlaceholder')" />
          <div class="small muted" style="margin-top: 4px">{{ t('console.apiKeys.webhookHint') }}</div>
        </el-form-item>
        <el-form-item :label="t('console.apiKeys.colQuota')">
          <el-input v-model.number="form.daily_quota" type="number" min="0">
            <template #append>{{ t('common.timesUnit') }}</template>
          </el-input>
          <div class="small muted" style="margin-top: 4px">{{ t('console.apiKeys.quotaHint') }}</div>
        </el-form-item>
        <el-form-item :label="t('console.apiKeys.formRemark')">
          <el-input v-model="form.remark" :placeholder="t('console.apiKeys.remarkPlaceholder')" />
        </el-form-item>
      </el-form>
      <div class="hint-box">{{ t('console.apiKeys.dialogHint') }}</div>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="create">{{ t('console.apiKeys.submit') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog :model-value="!!credentials" :title="t('console.apiKeys.createdTitle')" width="540px" @close="credentials = null">
      <div class="stack" v-if="credentials">
        <el-alert type="warning" :closable="false" show-icon :title="t('console.apiKeys.createdAlert')" />
        <div>
          <div class="small muted" style="margin-bottom: 6px">Access Key</div>
          <div class="credential-box">
            <span class="mono">{{ credentials.access_key }}</span>
            <el-button link type="primary" @click="copy(credentials.access_key)">{{ t('common.copy') }}</el-button>
          </div>
        </div>
        <div>
          <div class="small muted" style="margin-bottom: 6px">Secret Key</div>
          <div class="credential-box">
            <span class="mono">{{ credentials.secret_key }}</span>
            <el-button link type="primary" @click="copy(credentials.secret_key)">{{ t('common.copy') }}</el-button>
          </div>
        </div>
      </div>
      <template #footer>
        <el-button type="primary" @click="credentials = null">{{ t('console.apiKeys.saved') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.code-block {
  margin: 0;
  background: #0d1526;
  color: #c7d7f2;
  border-radius: 10px;
  padding: 16px 18px;
  font-size: 12.5px;
  line-height: 1.7;
  overflow-x: auto;
  font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', monospace;
}

.credential-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  background: #f6f9ff;
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 10px 12px;
  font-size: 13px;
  word-break: break-all;
}
</style>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'

const { t } = useI18n()
const latest = ref(null)
const history = ref([])
const loading = ref(false)
const running = ref(false)
// 期初基线：列表来自 GET，预览结果来自 POST(dry_run=true)，用于展示「即将写入」的数值
const baselines = ref([])
const baselineLoading = ref(false)
const baselineWriting = ref(false)
const previewItems = ref(null)

// 问题类型文案：key 与后端 reconcile.py 中的 type 一一对应
const TYPE_LABEL_KEYS = {
  campaign_cost: 'status.reconcile.campaignCost',
  consume_flow: 'status.reconcile.consumeFlow',
  balance: 'status.reconcile.balance',
  order: 'status.reconcile.order',
  package_used: 'status.reconcile.packageUsed',
  package_expired: 'status.reconcile.packageExpired',
  skipped: 'status.reconcile.skipped'
}

const details = computed(() => latest.value?.details || [])
const issues = computed(() => details.value.filter((row) => row.type !== 'skipped'))
const skippedRows = computed(() => details.value.filter((row) => row.type === 'skipped'))

function typeLabel(type) {
  return TYPE_LABEL_KEYS[type] ? t(TYPE_LABEL_KEYS[type]) : type
}

function typeOf(type) {
  if (type === 'skipped') return 'info'
  if (type === 'balance' || type === 'consume_flow' || type === 'order') return 'danger'
  return 'warning'
}

// 金额类问题按「分」展示，同时给出元，便于人工核对
function yuanOf(cent) {
  return ((Number(cent) || 0) / 100).toFixed(2)
}

async function load() {
  loading.value = true
  try {
    latest.value = await http.get('/admin/reconcile/latest')
    const rows = await http.get('/admin/reconcile/history', { params: { limit: 20 } })
    history.value = Array.isArray(rows) ? rows : []
  } finally {
    loading.value = false
  }
}

async function runNow(silent = false) {
  running.value = true
  try {
    const report = await http.post('/admin/reconcile/run')
    if (!silent) {
      ElMessage.success(
        report.issues > 0
          ? `对账完成：校验 ${report.checked} 项，发现 ${report.issues} 个问题`
          : `对账完成：校验 ${report.checked} 项，数据一致`
      )
    }
    await load()
    return report
  } finally {
    running.value = false
  }
}

async function loadBaselines() {
  baselineLoading.value = true
  try {
    const data = await http.get('/admin/reconcile/baseline')
    baselines.value = data.items || []
  } finally {
    baselineLoading.value = false
  }
}

// 预览：只调用 dry_run=true，不写设置，返回各企业「当前余额 − 流水合计」的结果
async function previewBaseline() {
  baselineLoading.value = true
  try {
    const data = await http.post('/admin/reconcile/baseline', { dry_run: true })
    previewItems.value = data.items || []
    await loadBaselines()
    ElMessage.success(`已计算 ${data.items.length} 家企业基线，确认无误后可写入`)
  } finally {
    baselineLoading.value = false
  }
}

async function writeBaseline() {
  await ElMessageBox.confirm(
    '将按「当前余额 − 流水合计」重算并写入全部企业的期初基线，写入后对账将据此校验余额，确定继续吗？',
    '写入对账基线',
    { type: 'warning', confirmButtonText: '确认写入' }
  )
  baselineWriting.value = true
  try {
    const data = await http.post('/admin/reconcile/baseline', { dry_run: false })
    previewItems.value = null
    await loadBaselines()
    // 写入后立即重跑一次对账，验证 balance 类问题消失或暴露真实差异
    const report = await runNow(true)
    ElMessage.success(
      `已写入 ${data.items.length} 家企业基线，重新对账完成：校验 ${report.checked} 项，问题 ${report.issues} 个，跳过 ${report.skipped} 家`
    )
  } finally {
    baselineWriting.value = false
  }
}

onMounted(() => {
  load()
  loadBaselines()
})
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h1>{{ t('admin.reconcile.title') }}</h1>
        <p>{{ t('admin.reconcile.subtitle') }}</p>
      </div>
      <div class="actions">
        <span class="small muted">{{ t('admin.reconcile.lastRun') }}{{ latest?.created_at || t('admin.reconcile.neverRun') }}</span>
        <el-button type="primary" :loading="running" @click="runNow()">
          <el-icon style="margin-right: 4px"><CircleCheck /></el-icon>{{ t('admin.reconcile.runNow') }}
        </el-button>
      </div>
    </div>

    <div class="table-card baseline-card" v-loading="baselineLoading">
      <div class="card-head">
        <h2>{{ t('admin.reconcile.baselineTitle') }}</h2>
        <span class="sub">{{ t('admin.reconcile.baselineSub') }}</span>
        <div class="actions">
          <el-button :loading="baselineLoading" @click="previewBaseline">{{ t('admin.reconcile.previewBaseline') }}</el-button>
          <el-button type="primary" :loading="baselineWriting" @click="writeBaseline">{{ t('admin.reconcile.writeBaseline') }}</el-button>
        </div>
      </div>
      <el-table :data="previewItems || baselines" style="width: 100%">
        <el-table-column :label="t('admin.reconcile.colEnterprise')" min-width="220">
          <template #default="{ row }">
            {{ row.name }}<small class="muted"> #{{ row.enterprise_id }}</small>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.reconcile.colBaselineState')" width="150">
          <template #default="{ row }">
            <el-tag v-if="row.configured" type="success" size="small" effect="light">{{ t('admin.reconcile.configured') }}</el-tag>
            <el-tag v-else type="warning" size="small" effect="light">{{ t('admin.reconcile.notConfigured') }}</el-tag>
            <div v-if="row.configured" class="small muted">{{ t('admin.reconcile.storedValue', { n: row.stored }) }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.reconcile.colBalance')" width="170">
          <template #default="{ row }">
            <span class="money-cell">{{ row.balance }}<small class="muted">（{{ yuanOf(row.balance) }} {{ t('common.yuanUnit') }}）</small></span>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.reconcile.colTxSum')" width="170">
          <template #default="{ row }">
            <span class="money-cell">{{ row.tx_sum }}<small class="muted">（{{ yuanOf(row.tx_sum) }} {{ t('common.yuanUnit') }}）</small></span>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.reconcile.colBaseline')" width="170">
          <template #default="{ row }">
            <span class="money-cell">{{ row.baseline }}<small class="muted">（{{ yuanOf(row.baseline) }} {{ t('common.yuanUnit') }}）</small></span>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.reconcile.colDesc')" min-width="240">
          <template #default="{ row }">
            <span v-if="previewItems" class="small muted">{{ t('admin.reconcile.descPreview') }}</span>
            <span v-else-if="!row.configured" class="small muted">{{ t('admin.reconcile.descMissing') }}</span>
            <span v-else-if="row.stored === row.baseline" class="small muted">{{ t('admin.reconcile.descConsistent') }}</span>
            <span v-else class="small warn-tip">
              {{ t('admin.reconcile.descDiff', { amount: yuanOf(row.baseline - row.stored) }) }}
            </span>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty">{{ t('admin.reconcile.noEnterprise') }}</div>
        </template>
      </el-table>
    </div>

    <div class="stat-grid">
      <div class="stat">
        <div class="stat-label">{{ t('admin.reconcile.statChecked') }}</div>
        <div class="stat-value">{{ latest?.checked || 0 }}<small>{{ t('admin.dashboard.itemUnit') }}</small></div>
        <div class="stat-foot">
          {{ t('admin.reconcile.statCheckedFoot', { n: latest?.skipped || 0 }) }}
        </div>
        <div class="stat-icon indigo"><el-icon><List /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.reconcile.statIssues') }}</div>
        <div class="stat-value" :class="{ danger: (latest?.issues || 0) > 0 }">
          {{ latest?.issues || 0 }}<small>{{ t('admin.reconcile.issueUnit') }}</small>
        </div>
        <div class="stat-foot">{{ (latest?.issues || 0) > 0 ? t('admin.reconcile.statIssuesFoot') : t('admin.reconcile.statIssuesOk') }}</div>
        <div class="stat-icon orange"><el-icon><WarningFilled /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.reconcile.statDuration') }}</div>
        <div class="stat-value">{{ latest?.duration_ms || 0 }}<small>ms</small></div>
        <div class="stat-foot">{{ t('admin.reconcile.statDurationFoot') }}</div>
        <div class="stat-icon green"><el-icon><Timer /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.reconcile.statLastRun') }}</div>
        <div class="stat-value report-time">{{ latest?.created_at || '—' }}</div>
        <div class="stat-foot">{{ t('admin.reconcile.statLastRunFoot') }}</div>
        <div class="stat-icon violet"><el-icon><Clock /></el-icon></div>
      </div>
    </div>

    <div class="table-card">
      <div class="card-head">
        <h2>{{ t('admin.reconcile.issuesTitle') }}</h2>
        <span class="sub">{{ t('admin.reconcile.issuesSub') }}</span>
        <div class="actions">
          <span class="chip" :class="{ 'chip-danger': (latest?.issues || 0) > 0 }">
            {{ t('admin.reconcile.issuesBadge', { n: latest?.issues || 0 }) }}
          </span>
        </div>
      </div>
      <el-table :data="issues" style="width: 100%">
        <el-table-column :label="t('admin.reconcile.colType')" width="120">
          <template #default="{ row }">
            <el-tag :type="typeOf(row.type)" size="small" effect="light">{{ typeLabel(row.type) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="entity" :label="t('admin.reconcile.colEntity')" min-width="220" show-overflow-tooltip />
        <el-table-column :label="t('admin.reconcile.colExpected')" width="150">
          <template #default="{ row }">
            <span class="money-cell">{{ row.expected }}<small class="muted">（{{ yuanOf(row.expected) }} {{ t('common.yuanUnit') }}）</small></span>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.reconcile.colActual')" width="150">
          <template #default="{ row }">
            <span class="money-cell">{{ row.actual }}<small class="muted">（{{ yuanOf(row.actual) }} {{ t('common.yuanUnit') }}）</small></span>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.reconcile.colDiff')" width="150">
          <template #default="{ row }">
            <span :class="{ diff: row.diff !== 0 }">
              {{ row.diff }}<small class="muted">（{{ yuanOf(row.diff) }} {{ t('common.yuanUnit') }}）</small>
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="message" :label="t('admin.reconcile.colMessage')" min-width="320" show-overflow-tooltip />
        <template #empty>
          <div class="empty">{{ latest ? t('admin.reconcile.noIssue') : t('admin.reconcile.noReport') }}</div>
        </template>
      </el-table>
      <div v-if="skippedRows.length" class="skipped-tip">
        <el-icon><InfoFilled /></el-icon>
        <span>
          {{ t('admin.reconcile.skippedTip', { n: skippedRows.length, names: skippedRows.map((row) => row.entity).join('、') }) }}
        </span>
      </div>
    </div>

    <div class="table-card history-card">
      <div class="card-head">
        <h2>{{ t('admin.reconcile.historyTitle') }}</h2>
        <span class="sub">{{ t('admin.reconcile.historySub') }}</span>
      </div>
      <el-collapse v-if="history.length" class="report-collapse">
        <el-collapse-item v-for="item in history" :key="item.id" :name="item.id">
          <template #title>
            <div class="report-title">
              <b>{{ item.created_at }}</b>
              <span class="chip blue">{{ t('admin.reconcile.historyChecked', { n: item.checked }) }}</span>
              <span class="chip" :class="{ 'chip-danger': item.issues > 0 }">{{ t('admin.reconcile.historyIssues', { n: item.issues }) }}</span>
              <span class="small muted">{{ t('admin.reconcile.historyDuration', { n: item.duration_ms }) }}</span>
            </div>
          </template>
          <el-table
            v-if="item.details.filter((row) => row.type !== 'skipped').length"
            :data="item.details.filter((row) => row.type !== 'skipped')"
            size="small"
            style="width: 100%"
          >
            <el-table-column :label="t('admin.reconcile.colType')" width="110">
              <template #default="{ row }">
                <el-tag :type="typeOf(row.type)" size="small" effect="light">{{ typeLabel(row.type) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="entity" :label="t('admin.reconcile.colEntity')" min-width="200" show-overflow-tooltip />
            <el-table-column prop="expected" :label="t('admin.reconcile.colExpectedCent')" width="110" />
            <el-table-column prop="actual" :label="t('admin.reconcile.colActualCent')" width="110" />
            <el-table-column prop="diff" :label="t('admin.reconcile.colDiffCent')" width="110" />
            <el-table-column prop="message" :label="t('admin.reconcile.colMessage')" min-width="260" show-overflow-tooltip />
          </el-table>
          <div v-else class="empty" style="padding: 16px 0">{{ t('admin.reconcile.noIssue') }}</div>
        </el-collapse-item>
      </el-collapse>
      <div v-else class="empty">{{ t('admin.reconcile.historyEmpty') }}</div>
    </div>
  </div>
</template>

<style scoped>
.baseline-card {
  margin-bottom: 18px;
}

.warn-tip {
  color: #d97706;
}

.stat-value.danger {
  color: #e11d48;
}

.report-time {
  font-size: 16px;
  line-height: 1.6;
}

.money-cell small,
.diff small {
  font-size: 11.5px;
}

.diff {
  color: #e11d48;
  font-weight: 600;
}

.chip-danger {
  background: var(--danger-soft);
  color: var(--danger-text);
}

.skipped-tip {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin: 12px 18px 16px;
  padding: 8px 12px;
  font-size: 12.5px;
  color: #92400e;
  background: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 8px;
}

.history-card {
  margin-top: 18px;
}

.report-collapse {
  padding: 0 18px 14px;
}

.report-title {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
}
</style>

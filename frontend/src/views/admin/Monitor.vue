<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import http from '../../api'

const { t } = useI18n()
const data = ref(null)
const loading = ref(false)
const perf = ref(null)
let timer = null

const engine = computed(() => data.value?.engine || {})
const throughput = computed(() => data.value?.throughput || {})
const channels = computed(() => data.value?.channels || { items: [] })
const alerts = computed(() => data.value?.alerts || {})
const tasks = computed(() => data.value?.tasks || {})
const storage = computed(() => data.value?.storage || {})

const LEVELS = {
  info: 'admin.alerts.levelInfo',
  warning: 'admin.alerts.levelWarning',
  critical: 'admin.alerts.levelCritical'
}

function levelType(level) {
  if (level === 'critical') return 'danger'
  if (level === 'warning') return 'warning'
  return 'info'
}

function alertStatus(status) {
  if (status === 'sent') return { label: t('admin.alerts.pushSent'), type: 'success' }
  if (status === 'failed') return { label: t('admin.alerts.pushFailed'), type: 'danger' }
  return { label: t('admin.alerts.pushPending'), type: 'info' }
}

async function load(silent = false) {
  if (!silent) loading.value = true
  loadPerformance()
  try {
    data.value = await http.get('/admin/monitor')
  } catch {
    /* 轮询失败静默，保留上一次数据 */
  } finally {
    if (!silent) loading.value = false
  }
}

async function loadPerformance() {
  try {
    perf.value = await http.get('/admin/observability', { silent: true })
  } catch {
    // 采集接口异常时卡片仅显示占位，不影响主看板
    perf.value = null
  }
}

onMounted(() => {
  load()
  // 每 10 秒自动刷新一次运行指标
  timer = setInterval(() => load(true), 10000)
})
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h1>{{ t('admin.monitor.title') }}</h1>
        <p>{{ t('admin.monitor.subtitle') }}</p>
      </div>
      <div class="actions">
        <span class="small muted">{{ t('admin.monitor.lastRefresh', { time: data?.generated_at || '—' }) }}</span>
        <el-button :loading="loading" @click="load()">
          <el-icon style="margin-right: 4px"><Refresh /></el-icon>{{ t('admin.monitor.refresh') }}
        </el-button>
      </div>
    </div>

    <div class="stat-grid monitor-stats">
      <div class="stat">
        <div class="stat-label">{{ t('admin.monitor.engineState') }}</div>
        <div class="stat-value engine-state" :class="{ down: data && !engine.running }">
          {{ data ? (engine.running ? t('admin.monitor.running') : t('admin.monitor.stopped')) : '—' }}
        </div>
        <div class="stat-foot">{{ t('admin.monitor.engineFoot', { sending: engine.sending_campaigns || 0, queued: engine.queued_campaigns || 0 }) }}</div>
        <div class="stat-icon green" aria-hidden="true"><el-icon><Cpu /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.monitor.pendingQueue') }}</div>
        <div class="stat-value">{{ engine.pending_messages || 0 }}<small>{{ t('common.messagesUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.monitor.retryWaiting', { n: engine.retry_waiting || 0 }) }}</div>
        <div class="stat-icon" aria-hidden="true"><el-icon><List /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.monitor.pausedCampaigns') }}</div>
        <div class="stat-value">{{ engine.paused_campaigns || 0 }}<small>{{ t('admin.dashboard.itemUnit') }}</small></div>
        <div class="stat-foot">
          {{ t('admin.monitor.scheduleFoot', { n: tasks.schedules_enabled || 0, next: tasks.next_run_at || '—' }) }}
        </div>
        <div class="stat-icon orange" aria-hidden="true"><el-icon><VideoPause /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.monitor.todayRate') }}</div>
        <div class="stat-value">{{ throughput.today_rate || 0 }}<small>%</small></div>
        <div class="stat-foot">{{ t('admin.monitor.todayRateFoot', { success: throughput.today_success || 0, total: throughput.today_total || 0 }) }}</div>
        <div class="stat-icon indigo" aria-hidden="true"><el-icon><TrendCharts /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.monitor.hourSent') }}</div>
        <div class="stat-value">{{ throughput.hour_total || 0 }}<small>{{ t('common.messagesUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.monitor.hourSuccess', { n: throughput.hour_success || 0 }) }}</div>
        <div class="stat-icon violet" aria-hidden="true"><el-icon><Promotion /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.monitor.dbSize') }}</div>
        <div class="stat-value">{{ storage.database_mb || 0 }}<small>MB</small></div>
        <div class="stat-foot" :title="storage.path">
          {{ t('admin.monitor.exportFoot', { pending: tasks.export_pending || 0, running: tasks.export_running || 0 }) }}
        </div>
        <div class="stat-icon" aria-hidden="true"><el-icon><Coin /></el-icon></div>
      </div>
    </div>

    <div class="grid-2">
      <div class="table-card">
        <div class="card-head">
          <h2>{{ t('admin.monitor.channelHealth') }}</h2>
          <span class="sub">{{ t('admin.monitor.channelHealthSub') }}</span>
          <div class="actions">
            <span class="chip blue">{{ t('admin.monitor.enabledCount', { n: channels.enabled || 0 }) }}</span>
            <span class="chip">{{ t('admin.monitor.disabledCount', { n: channels.disabled || 0 }) }}</span>
          </div>
        </div>
        <el-table :data="channels.items" style="width: 100%">
          <el-table-column :label="t('admin.monitor.colChannel')" min-width="180">
            <template #default="{ row }">
              <div class="row" style="gap: 6px">
                <b>{{ row.name }}</b>
                <span v-if="row.is_default" class="chip blue">{{ t('admin.monitor.isDefault') }}</span>
              </div>
              <div class="small muted">{{ row.provider_name }}（{{ row.provider }}）</div>
            </template>
          </el-table-column>
          <el-table-column :label="t('common.status')" width="110">
            <template #default="{ row }">
              <el-tag :type="row.status === 'enabled' ? 'success' : 'info'" size="small" effect="light">
                {{ row.status === 'enabled' ? t('admin.monitor.channelEnabled') : t('admin.monitor.channelDisabled') }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="t('admin.monitor.colFailStreak')" width="100">
            <template #default="{ row }">
              <span :class="{ 'fail-streak': row.fail_streak > 0 }">{{ row.fail_streak }}</span>
            </template>
          </el-table-column>
          <el-table-column :label="t('admin.monitor.colWeekVolume')" width="110">
            <template #default="{ row }">{{ row.total }}</template>
          </el-table-column>
          <el-table-column :label="t('admin.monitor.colWeekRate')" width="110">
            <template #default="{ row }">{{ row.rate }}%</template>
          </el-table-column>
          <template #empty><div class="empty">{{ t('admin.monitor.emptyChannels') }}</div></template>
        </el-table>
        <div v-if="channels.items.some((i) => i.disabled_reason)" class="breaker-list">
          <div v-for="row in channels.items.filter((i) => i.disabled_reason)" :key="row.id" class="breaker-tip">
            <el-icon><WarningFilled /></el-icon>
            <span>{{ row.name }}：{{ row.disabled_reason }}</span>
          </div>
        </div>
      </div>

      <div class="stack">
        <div class="card card-pad">
          <div class="row-between" style="margin-bottom: 12px">
            <b>{{ t('admin.monitor.alerts24h') }}</b>
            <span class="small muted">{{ t('admin.monitor.alertsTotal', { n: alerts.total || 0 }) }}</span>
          </div>
          <div class="alert-counts">
            <div class="alert-count">
              <span class="small muted">{{ t('admin.alerts.levelInfo') }}</span>
              <b>{{ alerts.info || 0 }}</b>
            </div>
            <div class="alert-count warning">
              <span class="small muted">{{ t('admin.alerts.levelWarning') }}</span>
              <b>{{ alerts.warning || 0 }}</b>
            </div>
            <div class="alert-count critical">
              <span class="small muted">{{ t('admin.alerts.levelCritical') }}</span>
              <b>{{ alerts.critical || 0 }}</b>
            </div>
          </div>
          <div class="soft-divider"></div>
          <div v-if="!(alerts.recent || []).length" class="empty" style="padding: 26px 0">{{ t('admin.alerts.empty') }}</div>
          <div v-for="item in alerts.recent || []" :key="item.id" class="alert-row">
            <div class="row" style="gap: 6px">
              <el-tag :type="levelType(item.level)" size="small" effect="light">
                {{ LEVELS[item.level] ? t(LEVELS[item.level]) : item.level }}
              </el-tag>
              <span class="alert-title">{{ item.title }}</span>
            </div>
            <div class="row-between" style="margin-top: 4px">
              <span class="small muted">{{ item.created_at }}</span>
              <el-tag :type="alertStatus(item.status).type" size="small" effect="plain">
                {{ alertStatus(item.status).label }}
              </el-tag>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="table-card perf-card">
      <div class="card-head">
        <h2>{{ t('admin.monitor.perfTitle') }}</h2>
        <span class="sub">{{ t('admin.monitor.perfSub') }}</span>
        <div class="actions">
          <span class="chip blue">{{ t('admin.monitor.requests', { n: perf?.summary?.total ?? '—' }) }}</span>
          <span class="chip">{{ t('admin.monitor.errors', { n: perf?.summary?.errors ?? '—' }) }}</span>
          <span class="chip" :class="{ 'chip-danger': (perf?.summary?.error_rate || 0) >= 5 }">
            {{ t('admin.monitor.errorRate', { value: perf ? `${perf.summary.error_rate}%` : '—' }) }}
          </span>
        </div>
      </div>
      <el-table :data="perf?.slow_paths || []" style="width: 100%">
        <el-table-column prop="path" :label="t('admin.monitor.colPath')" min-width="280" show-overflow-tooltip />
        <el-table-column :label="t('admin.monitor.colCount')" width="100">
          <template #default="{ row }">{{ row.count }}</template>
        </el-table-column>
        <el-table-column :label="t('admin.monitor.colAvgMs')" width="120">
          <template #default="{ row }">{{ row.avg_ms }} ms</template>
        </el-table-column>
        <el-table-column label="P95" width="110">
          <template #default="{ row }">{{ row.p95_ms }} ms</template>
        </el-table-column>
        <el-table-column :label="t('admin.monitor.colMaxMs')" width="120">
          <template #default="{ row }">{{ row.max_ms }} ms</template>
        </el-table-column>
        <template #empty>
          <div class="empty">{{ perf ? t('admin.monitor.perfEmpty') : t('admin.monitor.perfUnavailable') }}</div>
        </template>
      </el-table>
    </div>
  </div>
</template>

<style scoped>
.monitor-stats {
  grid-template-columns: repeat(6, minmax(0, 1fr));
}

.engine-state {
  font-size: 22px;
  color: var(--ok-text);
}

.engine-state.down {
  color: #be123c;
}

.fail-streak {
  color: #be123c;
  font-weight: 600;
}

.breaker-list {
  padding: 0 18px 14px;
}

.breaker-tip {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: #be123c;
  background: #fff1f2;
  border: 1px solid #ffd7dd;
  border-radius: 8px;
  padding: 7px 10px;
  margin-top: 8px;
}

.alert-counts {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
}

.alert-count {
  display: flex;
  flex-direction: column;
  gap: 2px;
  /* 跟随主题的浅底，避免暗色主题下出现亮白卡片 */
  background: var(--panel-bg-soft);
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 8px 12px;
}

.alert-count b {
  font-size: 18px;
}

.alert-count.warning b {
  color: var(--warn-text);
}

.alert-count.critical b {
  color: #be123c;
}

.alert-row {
  padding: 9px 0;
  border-bottom: 1px dashed var(--line);
}

.alert-row:last-child {
  border-bottom: none;
}

.alert-title {
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.perf-card {
  margin-top: 18px;
}

.chip-danger {
  background: #fff1f2;
  color: #be123c;
}

@media (max-width: 1400px) {
  .monitor-stats {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 900px) {
  .monitor-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>

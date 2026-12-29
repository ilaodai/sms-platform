<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import http from '../../api'
import EChart from '../../components/EChart.vue'
import { money } from '../../utils/format'

const { t } = useI18n()
const router = useRouter()
const data = ref(null)
const loading = ref(false)
const isFullscreen = ref(false)
let timer = null

const overview = computed(() => data.value?.overview || {})
const alerts = computed(() => data.value?.alerts || {})
const channels = computed(() => data.value?.channels || [])

const metrics = computed(() => [
  {
    label: t('admin.screen.metricEnterprises'),
    value: overview.value.enterprises || 0,
    unit: t('admin.dashboard.companyUnit'),
    foot: t('admin.screen.metricEnterprisesFoot', { n: overview.value.new_enterprises || 0 }),
    tone: 'indigo'
  },
  {
    label: t('admin.screen.metricTodaySent'),
    value: overview.value.today_sent || 0,
    unit: t('common.messagesUnit'),
    foot: t('admin.screen.metricTodaySuccessFoot', { n: overview.value.today_success || 0 }),
    tone: 'cyan'
  },
  {
    label: t('admin.screen.metricTodayRate'),
    value: overview.value.today_rate || 0,
    unit: '%',
    foot: t('admin.screen.metricRateFoot'),
    tone: 'green'
  },
  {
    label: t('admin.screen.metricTodayRevenue'),
    value: money(overview.value.today_revenue),
    unit: t('common.yuanUnit'),
    foot: t('admin.screen.metricRevenueFoot'),
    tone: 'amber'
  },
  {
    label: t('admin.screen.metricQueue'),
    value: overview.value.queue_total || 0,
    unit: t('admin.dashboard.itemUnit'),
    foot: t('admin.screen.metricQueueFoot', {
      campaigns: overview.value.queue_campaigns || 0,
      messages: overview.value.queue_messages || 0
    }),
    tone: 'violet'
  },
  {
    label: t('admin.screen.metricAlerts'),
    value: overview.value.alerts || 0,
    unit: t('common.messagesUnit'),
    foot: t('admin.screen.metricAlertsFoot', {
      critical: alerts.value.critical || 0,
      warning: alerts.value.warning || 0
    }),
    tone: 'rose'
  }
])

const trendOption = computed(() => {
  const trend = data.value?.trend || []
  return {
    grid: { left: 10, right: 20, top: 42, bottom: 6, containLabel: true },
    tooltip: { trigger: 'axis', backgroundColor: 'rgba(9,17,32,0.92)', borderColor: 'rgba(99,102,241,0.4)', textStyle: { color: '#e2e8f0' } },
    legend: { right: 0, top: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 10, textStyle: { color: '#93a4bd' } },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: trend.map((i) => i.date),
      axisLine: { lineStyle: { color: 'rgba(148,163,184,0.25)' } },
      axisTick: { show: false },
      axisLabel: { color: '#7d8fab' }
    },
    yAxis: {
      type: 'value',
      splitLine: { lineStyle: { color: 'rgba(148,163,184,0.12)' } },
      axisLabel: { color: '#7d8fab' }
    },
    series: [
      {
        name: t('admin.dashboard.sentVolume'),
        type: 'line',
        smooth: true,
        symbolSize: 6,
        data: trend.map((i) => i.total),
        itemStyle: { color: '#6366f1' },
        lineStyle: { width: 2.5 },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              { offset: 0, color: 'rgba(99,102,241,0.42)' },
              { offset: 1, color: 'rgba(99,102,241,0.02)' }
            ]
          }
        }
      },
      {
        name: t('console.reports.metricSuccessVolume'),
        type: 'line',
        smooth: true,
        symbolSize: 5,
        data: trend.map((i) => i.success),
        itemStyle: { color: '#22d3ee' },
        lineStyle: { width: 2, type: 'dashed' }
      }
    ]
  }
})

const topOption = computed(() => {
  const rows = [...(data.value?.top_enterprises || [])].reverse()
  return {
    grid: { left: 10, right: 40, top: 12, bottom: 6, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, backgroundColor: 'rgba(9,17,32,0.92)', borderColor: 'rgba(99,102,241,0.4)', textStyle: { color: '#e2e8f0' } },
    xAxis: {
      type: 'value',
      splitLine: { lineStyle: { color: 'rgba(148,163,184,0.12)' } },
      axisLabel: { color: '#7d8fab' }
    },
    yAxis: {
      type: 'category',
      data: rows.map((i) => i.name),
      axisLine: { lineStyle: { color: 'rgba(148,163,184,0.25)' } },
      axisTick: { show: false },
      axisLabel: { color: '#b6c2d6', width: 120, overflow: 'truncate' }
    },
    series: [
      {
        name: t('admin.dashboard.sentVolume'),
        type: 'bar',
        barWidth: 16,
        data: rows.map((i) => i.count),
        itemStyle: {
          borderRadius: [0, 8, 8, 0],
          color: {
            type: 'linear',
            x: 0,
            y: 0,
            x2: 1,
            y2: 0,
            colorStops: [
              { offset: 0, color: '#4f46e5' },
              { offset: 1, color: '#22d3ee' }
            ]
          }
        },
        label: { show: true, position: 'right', color: '#c7d2fe', fontSize: 11 }
      }
    ]
  }
})

// 告警级别文案复用告警中心的 status/级别 key
const LEVEL_KEYS = {
  info: 'admin.alerts.levelInfo',
  warning: 'admin.alerts.levelWarning',
  critical: 'admin.alerts.levelCritical'
}

function levelLabel(level) {
  return LEVEL_KEYS[level] ? t(LEVEL_KEYS[level]) : level
}

async function load(silent = false) {
  if (!silent) loading.value = true
  try {
    data.value = await http.get('/admin/screen')
  } catch {
    /* 轮询失败静默，保留上一次数据 */
  } finally {
    loading.value = false
  }
}

async function toggleFullscreen() {
  try {
    if (document.fullscreenElement) {
      await document.exitFullscreen()
    } else {
      await document.documentElement.requestFullscreen()
    }
  } catch {
    /* 浏览器不支持或被拒绝时保持原样 */
  }
}

function syncFullscreen() {
  isFullscreen.value = !!document.fullscreenElement
}

onMounted(() => {
  load()
  timer = setInterval(() => load(true), 15000)
  document.addEventListener('fullscreenchange', syncFullscreen)
})

onUnmounted(() => {
  clearInterval(timer)
  document.removeEventListener('fullscreenchange', syncFullscreen)
})
</script>

<template>
  <!-- 运营大屏全屏展示，单独声明主内容地标 -->
  <div class="screen" role="main">
    <!-- 页头位于主内容地标内部，这里用普通容器避免出现嵌套的 banner 地标 -->
    <div class="screen-head">
      <div class="title-block">
        <h1>{{ t('admin.screen.title') }}</h1>
        <p>{{ t('admin.screen.subtitle') }}</p>
      </div>
      <div class="head-right">
        <span class="updated">{{ t('admin.screen.refreshedAt', { time: data?.updated_at || '—' }) }}</span>
        <el-button plain size="small" @click="router.push('/admin/dashboard')">
          <el-icon style="margin-right: 4px"><Back /></el-icon>{{ t('admin.screen.backToAdmin') }}
        </el-button>
        <el-button plain size="small" :loading="loading" @click="load()">
          <el-icon style="margin-right: 4px"><Refresh /></el-icon>{{ t('common.refresh') }}
        </el-button>
        <el-button type="primary" size="small" @click="toggleFullscreen">
          <el-icon style="margin-right: 4px"><FullScreen /></el-icon>{{ isFullscreen ? t('admin.screen.exitFullscreen') : t('admin.screen.fullscreen') }}
        </el-button>
      </div>
    </div>

    <div class="metric-row">
      <div v-for="item in metrics" :key="item.label" class="metric" :class="item.tone">
        <div class="metric-label">{{ item.label }}</div>
        <div class="metric-value">{{ item.value }}<small>{{ item.unit }}</small></div>
        <div class="metric-foot">{{ item.foot }}</div>
      </div>
    </div>

    <div class="chart-row">
      <section class="panel">
        <div class="panel-head">
          <h2>{{ t('admin.screen.trendTitle') }}</h2>
          <span class="sub">{{ t('admin.screen.trendSub') }}</span>
        </div>
        <div class="chart-body">
          <EChart :option="trendOption" height="100%" />
        </div>
      </section>
      <section class="panel">
        <div class="panel-head">
          <h2>{{ t('admin.screen.topTitle') }}</h2>
          <span class="sub">{{ t('admin.screen.topSub') }}</span>
        </div>
        <div class="chart-body">
          <EChart v-if="(data?.top_enterprises || []).length" :option="topOption" height="100%" />
          <div v-else class="empty">{{ t('admin.screen.topEmpty') }}</div>
        </div>
      </section>
    </div>

    <div class="bottom-row">
      <section class="panel">
        <div class="panel-head">
          <h2>{{ t('admin.screen.channelTitle') }}</h2>
          <span class="sub">{{ t('admin.screen.channelSub') }}</span>
        </div>
        <div class="channel-list">
          <div v-for="item in channels" :key="item.id" class="channel-card">
            <div class="channel-top">
              <b>{{ item.name }}</b>
              <span class="dot" :class="item.status === 'enabled' ? 'on' : 'off'"></span>
              <span class="channel-status">{{ item.status === 'enabled' ? t('admin.screen.channelOn') : t('admin.screen.channelOff') }}</span>
              <span v-if="item.is_default" class="chip">{{ t('admin.screen.channelDefault') }}</span>
            </div>
            <div class="channel-meta">{{ item.provider_name }}（{{ item.provider }}）</div>
            <div class="channel-nums">
              <span>{{ t('admin.screen.channelVolumePrefix') }} <b>{{ item.total }}</b> {{ t('common.messagesUnit') }}</span>
              <span>{{ t('admin.channels.statRate') }} <b>{{ item.rate }}%</b></span>
            </div>
            <div class="bar"><i :style="{ width: `${Math.min(100, item.rate)}%` }"></i></div>
          </div>
          <div v-if="!channels.length" class="empty">{{ t('admin.screen.channelEmpty') }}</div>
        </div>
      </section>

      <section class="panel">
        <div class="panel-head">
          <h2>{{ t('admin.screen.alertsTitle') }}</h2>
          <span class="sub">{{ t('admin.screen.alertsSub', { n: alerts.total || 0 }) }}</span>
        </div>
        <div class="alert-list">
          <div v-for="item in alerts.recent || []" :key="item.id" class="alert-row">
            <span class="level" :class="item.level">{{ levelLabel(item.level) }}</span>
            <span class="alert-title">{{ item.title }}</span>
            <span class="alert-time">{{ item.created_at }}</span>
          </div>
          <div v-if="!(alerts.recent || []).length" class="empty">{{ t('admin.screen.alertsEmpty') }}</div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.screen {
  min-height: 100vh;
  overflow-y: auto;
  padding: 20px 24px 26px;
  color: #e2e8f0;
  background:
    radial-gradient(1100px 520px at 12% -10%, rgba(79, 70, 229, 0.28), transparent 60%),
    radial-gradient(900px 480px at 92% 0%, rgba(34, 211, 238, 0.16), transparent 62%),
    #070d1a;
}

.screen-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  margin-bottom: 18px;
}

.title-block h1 {
  margin: 0;
  font-size: 24px;
  letter-spacing: 2px;
  background: linear-gradient(90deg, #c7d2fe, #22d3ee);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.title-block p {
  margin: 6px 0 0;
  font-size: 12.5px;
  color: #7d8fab;
  letter-spacing: 0.6px;
}

.head-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.updated {
  font-size: 12.5px;
  color: #8fa1bd;
  font-variant-numeric: tabular-nums;
}

.metric-row {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 14px;
}

.metric {
  position: relative;
  padding: 14px 16px 15px;
  border-radius: 14px;
  background: rgba(148, 163, 184, 0.07);
  border: 1px solid rgba(148, 163, 184, 0.16);
  overflow: hidden;
}

.metric::after {
  content: '';
  position: absolute;
  inset: 0 auto 0 0;
  width: 3px;
  background: var(--tone, #6366f1);
}

.metric.indigo {
  --tone: #6366f1;
}
.metric.cyan {
  --tone: #22d3ee;
}
.metric.green {
  --tone: #34d399;
}
.metric.amber {
  --tone: #fbbf24;
}
.metric.violet {
  --tone: #a78bfa;
}
.metric.rose {
  --tone: #fb7185;
}

.metric-label {
  font-size: 12.5px;
  color: #8fa1bd;
}

.metric-value {
  margin-top: 8px;
  font-size: 27px;
  font-weight: 700;
  color: #f1f5f9;
  font-variant-numeric: tabular-nums;
  line-height: 1.1;
}

.metric-value small {
  font-size: 12px;
  font-weight: 400;
  color: #8fa1bd;
  margin-left: 4px;
}

.metric-foot {
  margin-top: 6px;
  font-size: 11.5px;
  color: #6f819e;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.chart-row {
  display: grid;
  grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr);
  gap: 14px;
  margin-bottom: 14px;
}

.panel {
  display: flex;
  flex-direction: column;
  padding: 14px 16px 16px;
  border-radius: 14px;
  background: rgba(15, 23, 42, 0.55);
  border: 1px solid rgba(99, 102, 241, 0.18);
  min-height: 0;
}

.panel-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  margin-bottom: 8px;
}

.panel-head h2 {
  margin: 0;
  font-size: 14.5px;
  color: #e2e8f0;
  letter-spacing: 0.4px;
}

.panel-head .sub {
  font-size: 11.5px;
  color: #6f819e;
}

.chart-body {
  height: 296px;
}

.chart-body .empty {
  height: 100%;
}

.bottom-row {
  display: grid;
  grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr);
  gap: 14px;
}

.channel-list {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
  gap: 10px;
}

.channel-card {
  padding: 10px 12px 12px;
  border-radius: 11px;
  background: rgba(148, 163, 184, 0.06);
  border: 1px solid rgba(148, 163, 184, 0.14);
}

.channel-top {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: #e2e8f0;
}

.channel-top b {
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #64748b;
}

.dot.on {
  background: #34d399;
  box-shadow: 0 0 8px rgba(52, 211, 153, 0.9);
}

.dot.off {
  background: #f87171;
  box-shadow: 0 0 8px rgba(248, 113, 113, 0.8);
}

.channel-status {
  font-size: 11.5px;
  color: #8fa1bd;
}

.chip {
  margin-left: auto;
  font-size: 10.5px;
  color: var(--chip-blue-text);
  border: 1px solid rgba(129, 140, 248, 0.45);
  border-radius: 6px;
  padding: 1px 6px;
}

.channel-meta {
  margin-top: 5px;
  font-size: 11.5px;
  color: #6f819e;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.channel-nums {
  display: flex;
  justify-content: space-between;
  margin-top: 8px;
  font-size: 11.5px;
  color: #8fa1bd;
}

.channel-nums b {
  color: #f1f5f9;
  font-size: 12.5px;
}

.bar {
  margin-top: 7px;
  height: 5px;
  border-radius: 4px;
  background: rgba(148, 163, 184, 0.16);
  overflow: hidden;
}

.bar i {
  display: block;
  height: 100%;
  border-radius: 4px;
  background: linear-gradient(90deg, #4f46e5, #22d3ee);
}

.alert-list {
  display: flex;
  flex-direction: column;
}

.alert-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 0;
  border-bottom: 1px dashed rgba(148, 163, 184, 0.16);
  font-size: 12.5px;
}

.alert-row:last-child {
  border-bottom: none;
}

.level {
  flex: 0 0 auto;
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 6px;
  border: 1px solid rgba(148, 163, 184, 0.3);
  color: #8fa1bd;
}

.level.warning {
  color: #fbbf24;
  border-color: rgba(251, 191, 36, 0.45);
}

.level.critical {
  color: #fb7185;
  border-color: rgba(251, 113, 133, 0.5);
}

.alert-title {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #d7e0ee;
}

.alert-time {
  flex: 0 0 auto;
  font-size: 11px;
  color: #6f819e;
  font-variant-numeric: tabular-nums;
}

.empty {
  flex: 1;
  display: grid;
  place-items: center;
  min-height: 120px;
  font-size: 12.5px;
  color: #6f819e;
}

@media (max-width: 1400px) {
  .metric-row {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 900px) {
  .screen {
    padding: 16px;
  }

  .metric-row {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .chart-row,
  .bottom-row {
    grid-template-columns: minmax(0, 1fr);
  }

  .chart-body {
    min-height: 220px;
  }
}
</style>

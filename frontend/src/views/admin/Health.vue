<script setup>
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import http from '../../api'
import EChart from '../../components/EChart.vue'

const { t } = useI18n()
const data = ref(null)
const loading = ref(false)
const running = ref(false)
// 等级筛选：all 表示全部
const level = ref('all')
// 趋势弹窗
const dialogVisible = ref(false)
const trendLoading = ref(false)
const trend = ref({ name: '', items: [] })

const items = computed(() => data.value?.items || [])
const summary = computed(() => data.value?.summary || { total: 0, healthy: 0, watch: 0, risk: 0 })

// 等级 → 标签色与进度条颜色：健康绿、关注橙、风险红
const LEVEL_STYLE = {
  healthy: { tag: 'success', color: '#16a34a' },
  watch: { tag: 'warning', color: '#f59e0b' },
  risk: { tag: 'danger', color: '#ef4444' }
}

function tagType(row) {
  return LEVEL_STYLE[row.level]?.tag || 'info'
}

function barColor(row) {
  return LEVEL_STYLE[row.level]?.color || '#6366f1'
}

// 趋势折线：分值 0-100，虚线标注 80（健康）与 60（关注）两条分界线
const trendOption = computed(() => {
  const rows = trend.value.items || []
  return {
    grid: { left: 8, right: 20, top: 30, bottom: 0, containLabel: true },
    tooltip: { trigger: 'axis' },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: rows.map((item) => item.date.slice(5)),
      axisLine: { lineStyle: { color: '#e6ecf5' } },
      axisTick: { show: false },
      axisLabel: { color: '#8a97ab' }
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 100,
      splitLine: { lineStyle: { color: '#f0f4fa' } },
      axisLabel: { color: '#8a97ab' }
    },
    series: [
      {
        name: t('admin.health.colScore'),
        type: 'line',
        smooth: true,
        symbolSize: 6,
        data: rows.map((item) => item.score),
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
              { offset: 0, color: 'rgba(99,102,241,0.28)' },
              { offset: 1, color: 'rgba(99,102,241,0.02)' }
            ]
          }
        },
        markLine: {
          silent: true,
          symbol: 'none',
          label: { color: '#94a3b8', formatter: '{c}' },
          lineStyle: { type: 'dashed', color: '#cbd5e1' },
          data: [{ yAxis: 80 }, { yAxis: 60 }]
        }
      }
    ]
  }
})

async function load() {
  loading.value = true
  try {
    data.value = await http.get('/admin/health', {
      params: { level: level.value === 'all' ? '' : level.value, sort: 'score', order: 'asc' }
    })
  } finally {
    loading.value = false
  }
}

async function runNow() {
  running.value = true
  try {
    const stats = await http.post('/admin/health/run')
    ElMessage.success(
      t('admin.health.runSuccess', {
        total: stats.total,
        healthy: stats.healthy,
        watch: stats.watch,
        risk: stats.risk,
        alerted: stats.alerted
      })
    )
    await load()
  } finally {
    running.value = false
  }
}

async function openTrend(row) {
  dialogVisible.value = true
  trendLoading.value = true
  trend.value = { name: row.name, items: [] }
  try {
    trend.value = await http.get(`/admin/health/${row.enterprise_id}/trend`, { params: { days: 30 } })
  } finally {
    trendLoading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h1>{{ t('admin.health.title') }}</h1>
        <p>{{ t('admin.health.subtitle') }}</p>
      </div>
      <div class="actions">
        <span class="small muted">{{ t('admin.health.snapshotDate', { date: data?.date || '—' }) }}</span>
        <el-button type="primary" :loading="running" @click="runNow">
          <el-icon style="margin-right: 4px"><Refresh /></el-icon>{{ t('admin.health.runNow') }}
        </el-button>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat">
        <div class="stat-label">{{ t('admin.health.statHealthy') }}</div>
        <div class="stat-value">{{ summary.healthy }}<small>{{ t('admin.health.enterpriseUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.health.statHealthyFoot') }}</div>
        <div class="stat-icon green"><el-icon><CircleCheck /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.health.statWatch') }}</div>
        <div class="stat-value">{{ summary.watch }}<small>{{ t('admin.health.enterpriseUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.health.statWatchFoot') }}</div>
        <div class="stat-icon orange"><el-icon><Warning /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.health.statRisk') }}</div>
        <div class="stat-value" :class="{ danger: summary.risk > 0 }">
          {{ summary.risk }}<small>{{ t('admin.health.enterpriseUnit') }}</small>
        </div>
        <div class="stat-foot">{{ t('admin.health.statRiskFoot') }}</div>
        <div class="stat-icon violet"><el-icon><WarningFilled /></el-icon></div>
      </div>
    </div>

    <div class="table-card">
      <div class="card-head">
        <h2>{{ t('admin.health.listTitle') }}</h2>
        <span class="sub">{{ t('admin.health.listSub') }}</span>
        <div class="actions">
          <el-select v-model="level" style="width: 140px" :aria-label="t('admin.health.colLevel')" @change="load">
            <el-option :label="t('admin.health.filterAll')" value="all" />
            <el-option :label="t('admin.health.levelHealthy')" value="healthy" />
            <el-option :label="t('admin.health.levelWatch')" value="watch" />
            <el-option :label="t('admin.health.levelRisk')" value="risk" />
          </el-select>
        </div>
      </div>
      <el-table :data="items" style="width: 100%">
        <el-table-column :label="t('admin.health.colEnterprise')" min-width="220">
          <template #default="{ row }">
            {{ row.name }}<small class="muted"> #{{ row.enterprise_id }}</small>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.health.colScore')" width="220">
          <template #default="{ row }">
            <el-progress :percentage="row.score" :color="barColor(row)" :stroke-width="12" />
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.health.colLevel')" width="110">
          <template #default="{ row }">
            <el-tag :type="tagType(row)" size="small" effect="light">{{ row.level_label }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.health.colReasons')" min-width="300" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.reasons">{{ row.reasons }}</span>
            <span v-else class="small muted">{{ t('admin.health.noReason') }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="updated_at" :label="t('admin.health.colUpdated')" width="170" />
        <el-table-column :label="t('admin.health.colActions')" width="110">
          <template #default="{ row }">
            <el-button link type="primary" @click="openTrend(row)">{{ t('admin.health.viewTrend') }}</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty">{{ t('admin.health.noData') }}</div>
        </template>
      </el-table>
    </div>

    <el-dialog v-model="dialogVisible" :title="t('admin.health.trendTitle', { name: trend.name })" width="760px">
      <div v-loading="trendLoading">
        <EChart v-if="trend.items.length" :option="trendOption" height="300px" />
        <div v-else class="empty" style="padding: 24px 0">{{ t('admin.health.trendEmpty') }}</div>
      </div>
    </el-dialog>
  </div>
</template>

<style scoped>
.stat-value.danger {
  color: #e11d48;
}

.table-card {
  margin-top: 18px;
}
</style>

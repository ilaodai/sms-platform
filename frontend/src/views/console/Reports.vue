<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import dayjs from 'dayjs'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http, { download } from '../../api'
import EChart from '../../components/EChart.vue'
import { campaignStatus, campaignStatusKeys, money, statusOf } from '../../utils/format'
import { confirmDanger } from '../../utils/security'

const { t } = useI18n()
const activeTab = ref('overview')
const days = ref(30)
const range = ref(null)
const dimension = ref('template')
const data = ref(null)
const loading = ref(false)

// 维度标签走 i18n，value 为接口字段名
const dimensionTabs = [
  { value: 'template', labelKey: 'console.reports.dimTemplate' },
  { value: 'signature', labelKey: 'console.reports.dimSignature' },
  { value: 'channel', labelKey: 'console.reports.dimChannel' },
  { value: 'group', labelKey: 'console.reports.dimGroup' }
]

const queryParams = computed(() => {
  if (range.value?.length === 2) return { start: range.value[0], end: range.value[1] }
  return { days: days.value }
})

const dimensionRows = computed(() => {
  const map = {
    template: data.value?.by_template,
    signature: data.value?.by_signature,
    channel: data.value?.by_channel,
    group: data.value?.by_group
  }
  return map[dimension.value] || []
})

const dimensionNameLabel = computed(() => {
  const map = {
    template: 'console.reports.nameTemplate',
    signature: 'console.reports.nameSignature',
    channel: 'console.reports.nameChannel',
    group: 'console.reports.nameGroup'
  }
  return map[dimension.value] ? t(map[dimension.value]) : t('console.reports.nameFallback')
})

const chartOption = computed(() => {
  const series = data.value?.series || []
  return {
    grid: { left: 10, right: 16, top: 34, bottom: 4, containLabel: true },
    tooltip: { trigger: 'axis' },
    legend: { top: 0, right: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 10, textStyle: { color: '#64748b' } },
    xAxis: {
      type: 'category',
      data: series.map((i) => i.date),
      axisLine: { lineStyle: { color: '#e6ecf5' } },
      axisTick: { show: false },
      axisLabel: { color: '#8a97ab' }
    },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#f0f4fa' } }, axisLabel: { color: '#8a97ab' } },
    series: [
      {
        name: t('console.reports.metricTotal'),
        type: 'bar',
        barMaxWidth: 18,
        data: series.map((i) => i.total),
        itemStyle: { color: '#2563eb', borderRadius: [4, 4, 0, 0] }
      },
      {
        name: t('console.reports.metricSuccess'),
        type: 'line',
        smooth: true,
        symbolSize: 6,
        data: series.map((i) => i.success),
        itemStyle: { color: '#16a34a' },
        lineStyle: { width: 2 }
      },
      {
        name: t('console.reports.metricFail'),
        type: 'line',
        smooth: true,
        symbolSize: 5,
        data: series.map((i) => i.fail),
        itemStyle: { color: '#f59e0b' },
        lineStyle: { width: 1.6, type: 'dashed' }
      }
    ]
  }
})

const hourOption = computed(() => {
  const items = data.value?.by_hour || []
  return {
    grid: { left: 10, right: 16, top: 30, bottom: 4, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    legend: { top: 0, right: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 10, textStyle: { color: '#64748b' } },
    xAxis: {
      type: 'category',
      data: items.map((i) => i.label),
      axisLine: { lineStyle: { color: '#e6ecf5' } },
      axisTick: { show: false },
      axisLabel: { color: '#8a97ab', interval: 1 }
    },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#f0f4fa' } }, axisLabel: { color: '#8a97ab' } },
    series: [
      {
        name: t('console.reports.metricTotal'),
        type: 'bar',
        barMaxWidth: 14,
        data: items.map((i) => i.total),
        itemStyle: { color: '#2563eb', borderRadius: [4, 4, 0, 0] }
      },
      {
        name: t('console.reports.metricSuccessVolume'),
        type: 'bar',
        barMaxWidth: 14,
        data: items.map((i) => i.success),
        itemStyle: { color: '#16a34a', borderRadius: [4, 4, 0, 0] }
      }
    ]
  }
})

// 发送量最高的小时，用于给出建议时段
const peakHour = computed(() => {
  const items = data.value?.by_hour || []
  let best = null
  for (const item of items) {
    if (!best || item.total > best.total) best = item
  }
  return best && best.total > 0 ? best : null
})

const failOption = computed(() => {
  const items = data.value?.fail_reasons || []
  return {
    grid: { left: 0, right: 20, top: 6, bottom: 0, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: { type: 'value', splitLine: { lineStyle: { color: '#f0f4fa' } }, axisLabel: { color: '#8a97ab' } },
    yAxis: {
      type: 'category',
      data: items.map((i) => i.reason),
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: '#64748b', width: 120, overflow: 'truncate' }
    },
    series: [
      {
        type: 'bar',
        data: items.map((i) => i.count),
        barMaxWidth: 14,
        itemStyle: { color: '#f59e0b', borderRadius: [0, 6, 6, 0] }
      }
    ]
  }
})

function changeText(value, suffix = '%') {
  if (value === null || value === undefined) return '—'
  return `${value > 0 ? '+' : ''}${value}${suffix}`
}

function changeClass(value) {
  if (value === null || value === undefined || Number(value) === 0) return 'muted'
  return Number(value) > 0 ? 'up' : 'down'
}

async function load() {
  loading.value = true
  try {
    data.value = await http.get('/console/reports/overview', { params: queryParams.value })
  } finally {
    loading.value = false
  }
}

function changeDays() {
  range.value = null
  load()
}

function changeRange(value) {
  if (value) load()
}

async function exportAll() {
  await confirmDanger('导出将包含所选区间的全部发送明细，请确认操作。', '导出')
  const params = range.value?.length === 2 ? { start: range.value[0], end: range.value[1] } : { days: days.value }
  const name = range.value?.length === 2 ? `短信发送明细_${range.value[0]}_${range.value[1]}.xlsx` : `短信发送明细_近${days.value}天.xlsx`
  await download('/console/reports/export', params, name)
  ElMessage.success('导出已开始')
}

// ---------------- 自助分析 ----------------
const pivotDimensionOptions = [
  { value: 'template', labelKey: 'console.reports.dimNameTemplate' },
  { value: 'signature', labelKey: 'console.reports.dimNameSignature' },
  { value: 'channel', labelKey: 'console.reports.dimNameChannel' },
  { value: 'group', labelKey: 'console.reports.dimNameGroup' },
  { value: 'level', labelKey: 'console.reports.dimNameLevel' },
  { value: 'campaign', labelKey: 'console.reports.dimNameCampaign' },
  { value: 'day', labelKey: 'console.reports.dimNameDay' },
  { value: 'hour', labelKey: 'console.reports.dimNameHour' }
]

const pivotMetricOptions = [
  { value: 'total', labelKey: 'console.reports.metricTotal' },
  { value: 'success', labelKey: 'console.reports.metricSuccess' },
  { value: 'fail', labelKey: 'console.reports.metricFail' },
  { value: 'rate', labelKey: 'console.reports.metricRate' },
  { value: 'cost', labelKey: 'console.reports.metricCost' }
]

function defaultPivotRange() {
  return [dayjs().subtract(29, 'day').format('YYYY-MM-DD'), dayjs().format('YYYY-MM-DD')]
}

const pivotRange = ref(defaultPivotRange())
const pivotForm = reactive({ dimensions: ['template'], metrics: ['total', 'success', 'rate', 'cost'] })
const pivotLimit = ref(20)
const pivotResult = ref(null)
const pivotLoading = ref(false)
const views = ref([])
const selectedView = ref(null)
const saveVisible = ref(false)
const saveName = ref('')

const pivotConfig = computed(() => ({
  start: pivotRange.value?.[0] || '',
  end: pivotRange.value?.[1] || '',
  dimensions: [...pivotForm.dimensions],
  metrics: [...pivotForm.metrics],
  limit: pivotLimit.value
}))

// total 指标在结果行中的下标（未勾选 total 时返回 -1，不渲染图表）
const pivotTotalIndex = computed(() => {
  const result = pivotResult.value
  if (!result || !result.metrics?.includes('total')) return -1
  return result.dimensions.length + result.metrics.indexOf('total')
})

const pivotChartOption = computed(() => {
  const result = pivotResult.value
  const totalIndex = pivotTotalIndex.value
  if (!result || totalIndex < 0 || !result.rows?.length) return null
  const dayIndex = result.dimensions.indexOf('day')
  const labels = result.rows.map((row) => row.slice(0, result.dimensions.length).join(' / '))
  const values = result.rows.map((row) => row[totalIndex])
  return {
    grid: { left: 10, right: 16, top: 24, bottom: 4, containLabel: true },
    tooltip: { trigger: 'axis' },
    xAxis: {
      type: 'category',
      data: labels,
      axisLine: { lineStyle: { color: '#e6ecf5' } },
      axisTick: { show: false },
      axisLabel: { color: '#8a97ab', rotate: labels.length > 8 ? 30 : 0 }
    },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#f0f4fa' } }, axisLabel: { color: '#8a97ab' } },
    series: [
      {
        name: t('console.reports.metricTotal'),
        // 含「日期」维度时看趋势用折线，其他维度用柱状对比
        type: dayIndex >= 0 ? 'line' : 'bar',
        smooth: dayIndex >= 0,
        symbolSize: 6,
        barMaxWidth: 26,
        data: values,
        itemStyle: { color: '#2563eb', borderRadius: dayIndex >= 0 ? 0 : [4, 4, 0, 0] },
        lineStyle: { width: 2 }
      }
    ]
  }
})

const pivotChartTitle = computed(() =>
  pivotResult.value?.dimensions?.includes('day')
    ? t('console.reports.pivotTrend')
    : t('console.reports.pivotDistribution')
)

async function runPivot() {
  if (!pivotForm.dimensions.length) {
    ElMessage.warning('请至少选择一个维度')
    return
  }
  if (!pivotForm.metrics.length) {
    ElMessage.warning('请至少选择一个指标')
    return
  }
  pivotLoading.value = true
  try {
    pivotResult.value = await http.post('/console/reports/pivot', pivotConfig.value)
  } finally {
    pivotLoading.value = false
  }
}

async function loadViews() {
  const response = await http.get('/console/reports/views')
  views.value = response.items || []
}

function openSaveView() {
  if (!pivotResult.value) {
    ElMessage.warning('请先生成分析结果')
    return
  }
  saveName.value = ''
  saveVisible.value = true
}

async function saveView() {
  const name = saveName.value.trim()
  if (!name) {
    ElMessage.warning('请填写视图名称')
    return
  }
  await http.post('/console/reports/views', { name, config: pivotConfig.value })
  saveVisible.value = false
  ElMessage.success('视图已保存')
  await loadViews()
}

// 加载已保存视图：回填条件后立即重新查询
function applyView(viewId) {
  const view = views.value.find((item) => item.id === viewId)
  const config = view?.config || {}
  pivotRange.value = config.start && config.end ? [config.start, config.end] : defaultPivotRange()
  pivotForm.dimensions = (config.dimensions || ['template']).slice(0, 2)
  pivotForm.metrics = config.metrics?.length ? [...config.metrics] : ['total', 'success', 'rate', 'cost']
  pivotLimit.value = config.limit || 20
  if (pivotForm.dimensions.length) runPivot()
}

async function deleteView() {
  const view = views.value.find((item) => item.id === selectedView.value)
  if (!view) return
  try {
    await ElMessageBox.confirm(`确定删除视图「${view.name}」？`, '删除确认', { type: 'warning' })
  } catch {
    return
  }
  await http.delete(`/console/reports/views/${view.id}`)
  selectedView.value = null
  ElMessage.success('已删除')
  await loadViews()
}

onMounted(() => {
  load()
  loadViews()
})
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.reports.title') }}</h1>
        <p>{{ t('console.reports.subtitle') }}</p>
      </div>
    </div>

    <el-tabs v-model="activeTab" class="report-tabs">
      <el-tab-pane :label="t('console.reports.tabOverview')" name="overview">
        <div v-loading="loading">
          <div class="toolbar">
            <el-radio-group v-model="days" size="small" @change="changeDays">
              <el-radio-button :value="7">{{ t('console.reports.last7') }}</el-radio-button>
              <el-radio-button :value="30">{{ t('console.reports.last30') }}</el-radio-button>
              <el-radio-button :value="90">{{ t('console.reports.last90') }}</el-radio-button>
            </el-radio-group>
            <el-date-picker
              v-model="range"
              type="daterange"
              size="small"
              value-format="YYYY-MM-DD"
              :start-placeholder="t('console.reports.startDate')"
              :end-placeholder="t('console.reports.endDate')"
              style="width: 250px"
              @change="changeRange"
            />
            <el-button size="small" @click="exportAll"><el-icon style="margin-right: 4px"><Download /></el-icon>{{ t('console.reports.exportDetail') }}</el-button>
            <el-button size="small" type="primary" plain @click="$router.push('/console/subscriptions')">
              <el-icon style="margin-right: 4px"><Bell /></el-icon>{{ t('console.reports.subscribe') }}
            </el-button>
          </div>

          <div class="stat-grid">
            <div class="stat">
              <div class="stat-label">{{ t('console.reports.totalSent') }}</div>
              <div class="stat-value">{{ data?.total || 0 }}<small>{{ t('common.messagesUnit') }}</small></div>
              <div class="stat-foot">
                {{ t('console.reports.vsPrevious') }} <span :class="changeClass(data?.comparison?.total_change)">{{ changeText(data?.comparison?.total_change) }}</span>
              </div>
              <div class="stat-icon"><el-icon><Promotion /></el-icon></div>
            </div>
            <div class="stat">
              <div class="stat-label">{{ t('console.reports.successCount') }}</div>
              <div class="stat-value">{{ data?.success || 0 }}<small>{{ t('common.messagesUnit') }}</small></div>
              <div class="stat-foot">
                {{ t('console.reports.vsPrevious') }} <span :class="changeClass(data?.comparison?.success_change)">{{ changeText(data?.comparison?.success_change) }}</span>
              </div>
              <div class="stat-icon green"><el-icon><CircleCheck /></el-icon></div>
            </div>
            <div class="stat">
              <div class="stat-label">{{ t('console.reports.successRate') }}</div>
              <div class="stat-value">{{ data?.rate || 0 }}<small>%</small></div>
              <div class="stat-foot">
                {{ t('console.reports.prevRate', { rate: data?.comparison?.prev_rate || 0 }) }}
                <span :class="changeClass(data?.comparison?.rate_change)">{{ changeText(data?.comparison?.rate_change, t('console.reports.pointSuffix')) }}</span>
              </div>
              <div class="stat-icon orange"><el-icon><WarningFilled /></el-icon></div>
            </div>
            <div class="stat">
              <div class="stat-label">{{ t('console.reports.smsCost') }}</div>
              <div class="stat-value">{{ money(data?.cost) }}<small>{{ t('common.yuanUnit') }}</small></div>
              <div class="stat-foot">
                {{ t('console.reports.vsPrevious') }} <span :class="changeClass(data?.comparison?.cost_change)">{{ changeText(data?.comparison?.cost_change) }}</span>
              </div>
              <div class="stat-icon indigo"><el-icon><Wallet /></el-icon></div>
            </div>
          </div>

          <div class="card" style="margin-bottom: 16px">
            <div class="card-head">
              <h2>{{ t('console.reports.trendTitle') }}</h2>
              <span class="sub">
                {{ data?.range ? t('console.reports.rangeText', { start: data.range.start, end: data.range.end }) : t('console.reports.defaultRange') }}{{ t('console.reports.trendHint') }}
              </span>
            </div>
            <div class="card-pad"><EChart :option="chartOption" height="300px" /></div>
          </div>

          <div class="card" style="margin-bottom: 16px">
            <div class="card-head">
              <h2>{{ t('console.reports.hourTitle') }}</h2>
              <span class="sub">{{ t('console.reports.hourHint') }}</span>
            </div>
            <div class="card-pad">
              <el-alert
                v-if="peakHour"
                type="success"
                :closable="false"
                show-icon
                style="margin-bottom: 12px"
                :title="t('console.reports.peakHint', { label: peakHour.label, hour: String((peakHour.hour + 1) % 24).padStart(2, '0'), total: peakHour.total })"
              />
              <el-alert
                v-else
                type="info"
                :closable="false"
                show-icon
                style="margin-bottom: 12px"
                :title="t('console.reports.noHourData')"
              />
              <EChart v-if="data?.by_hour?.some((i) => i.total)" :option="hourOption" height="260px" />
              <div v-else class="empty" style="padding: 60px 0">{{ t('console.reports.noRecord') }}</div>
            </div>
          </div>

          <div class="card" style="margin-bottom: 16px">
            <div class="card-head">
              <h2>{{ t('console.reports.dimensionTitle') }}</h2>
              <span class="sub">{{ t('console.reports.dimensionHint') }}</span>
            </div>
            <div class="card-pad">
              <el-tabs v-model="dimension" class="dimension-tabs">
                <el-tab-pane v-for="tab in dimensionTabs" :key="tab.value" :label="t(tab.labelKey)" :name="tab.value" />
              </el-tabs>
              <el-table :data="dimensionRows" style="width: 100%" size="default">
                <el-table-column prop="name" :label="dimensionNameLabel" min-width="180" show-overflow-tooltip />
                <el-table-column prop="total" :label="t('console.reports.metricTotal')" width="110" />
                <el-table-column prop="success" :label="t('console.reports.metricSuccess')" width="100" />
                <el-table-column prop="fail" :label="t('console.reports.metricFail')" width="100" />
                <el-table-column :label="t('console.reports.metricRate')" width="110">
                  <template #default="{ row }">{{ row.rate }}%</template>
                </el-table-column>
                <el-table-column :label="t('console.reports.metricCost')" width="120">
                  <template #default="{ row }">{{ t('console.campaignCreate.moneyYuan', { amount: money(row.cost) }) }}</template>
                </el-table-column>
                <template #empty><div class="empty">{{ t('console.reports.noRecord') }}</div></template>
              </el-table>
            </div>
          </div>

          <div class="grid-2">
            <div class="table-card">
              <div class="table-toolbar">
                <h2 style="margin: 0; font-size: 15px">{{ t('console.reports.rankingTitle') }}</h2>
                <span class="small muted">{{ t('console.reports.rankingHint') }}</span>
              </div>
              <el-table :data="data?.campaigns || []" style="width: 100%">
                <el-table-column prop="title" :label="t('console.reports.colCampaign')" min-width="170" show-overflow-tooltip />
                <el-table-column :label="t('common.status')" width="96">
                  <template #default="{ row }">
                    <el-tag :type="statusOf(campaignStatus, row.status, campaignStatusKeys, t).type" size="small" effect="light">
                      {{ statusOf(campaignStatus, row.status, campaignStatusKeys, t).text }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column :label="t('console.reports.colSuccessTotal')" width="130">
                  <template #default="{ row }">
                    <span>{{ row.success_count }} / {{ row.total_count }}</span>
                  </template>
                </el-table-column>
                <el-table-column :label="t('console.reports.metricCost')" width="90">
                  <template #default="{ row }">{{ t('console.campaignCreate.moneyYuan', { amount: money(row.total_cost) }) }}</template>
                </el-table-column>
                <template #empty><div class="empty">{{ t('console.reports.noCampaign') }}</div></template>
              </el-table>
            </div>

            <div class="card">
              <div class="card-head"><h2>{{ t('console.reports.failTitle') }}</h2><span class="sub">Top 6</span></div>
              <div class="card-pad">
                <EChart v-if="data?.fail_reasons?.length" :option="failOption" height="260px" />
                <div v-else class="empty" style="padding: 70px 0">{{ t('console.reports.noFail') }}</div>
              </div>
            </div>
          </div>
        </div>
      </el-tab-pane>

      <el-tab-pane :label="t('console.reports.tabPivot')" name="pivot">
        <div v-loading="pivotLoading">
          <div class="card" style="margin-bottom: 16px">
            <div class="card-head">
              <h2>{{ t('console.reports.pivotCondition') }}</h2>
              <span class="sub">{{ t('console.reports.pivotConditionHint', { limit: pivotLimit }) }}</span>
            </div>
            <div class="card-pad pivot-form">
              <el-date-picker
                v-model="pivotRange"
                type="daterange"
                size="small"
                value-format="YYYY-MM-DD"
                :start-placeholder="t('console.reports.startDate')"
                :end-placeholder="t('console.reports.endDate')"
                style="width: 250px"
              />
              <el-select
                v-model="pivotForm.dimensions"
                multiple
                :multiple-limit="2"
                collapse-tags
                collapse-tags-tooltip
                size="small"
                :placeholder="t('console.reports.chooseDimension')"
                style="width: 260px"
              >
                <el-option v-for="item in pivotDimensionOptions" :key="item.value" :label="t(item.labelKey)" :value="item.value" />
              </el-select>
              <span class="small muted">{{ t('console.reports.dimensionLimit') }}</span>
              <el-checkbox-group v-model="pivotForm.metrics" size="small">
                <el-checkbox v-for="item in pivotMetricOptions" :key="item.value" :value="item.value">{{ t(item.labelKey) }}</el-checkbox>
              </el-checkbox-group>
              <el-button size="small" type="primary" @click="runPivot">{{ t('console.reports.runPivot') }}</el-button>
              <el-button size="small" @click="openSaveView">{{ t('console.reports.saveView') }}</el-button>
              <el-select
                v-model="selectedView"
                size="small"
                clearable
                :placeholder="t('console.reports.loadView')"
                style="width: 180px"
                @change="applyView"
              >
                <el-option v-for="item in views" :key="item.id" :label="item.name" :value="item.id" />
              </el-select>
              <el-button size="small" link type="danger" :disabled="!selectedView" @click="deleteView">{{ t('console.reports.deleteView') }}</el-button>
            </div>
          </div>

          <div class="card" style="margin-bottom: 16px">
            <div class="card-head">
              <h2>{{ t('console.reports.pivotResult') }}</h2>
              <span class="sub">
                <template v-if="pivotResult">
                  {{ t('console.reports.pivotResultHint', { start: pivotResult.range.start, end: pivotResult.range.end, total: pivotResult.total_rows, shown: pivotResult.rows.length }) }}
                </template>
              </span>
            </div>
            <div class="card-pad">
              <el-table v-if="pivotResult?.rows?.length" :data="pivotResult.rows" style="width: 100%">
                <el-table-column
                  v-for="(name, index) in pivotResult.columns"
                  :key="index"
                  :label="name"
                  min-width="120"
                  show-overflow-tooltip
                >
                  <template #default="{ row }">{{ row[index] }}</template>
                </el-table-column>
              </el-table>
              <div v-else class="empty" style="padding: 60px 0">
                {{ pivotResult ? t('console.reports.pivotEmpty') : t('console.reports.pivotIdle') }}
              </div>
            </div>
          </div>

          <div v-if="pivotChartOption" class="card">
            <div class="card-head">
              <h2>{{ pivotChartTitle }}</h2>
              <span class="sub">{{ t('console.reports.pivotChartHint') }}</span>
            </div>
            <div class="card-pad"><EChart :option="pivotChartOption" height="300px" /></div>
          </div>
        </div>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="saveVisible" :title="t('console.reports.saveViewTitle')" width="420px">
      <el-form label-width="80px">
        <el-form-item :label="t('console.reports.viewName')">
          <el-input v-model="saveName" maxlength="60" :placeholder="t('console.reports.viewNamePlaceholder')" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="saveVisible = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" @click="saveView">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.up {
  color: var(--ok-text);
  font-weight: 600;
}

.down {
  color: #e11d48;
  font-weight: 600;
}

.dimension-tabs {
  margin-bottom: 6px;
}

.report-tabs {
  margin-top: 4px;
}

.toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 16px;
}

.pivot-form {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}
</style>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import http from '../../api'
import EChart from '../../components/EChart.vue'
import { money, shortDate, statusOf, txType, txTypeKeys } from '../../utils/format'

const { t } = useI18n()
const tab = ref('margin')

const rows = ref([])
const total = ref(0)
const enterprises = ref([])
const loading = ref(false)
const query = reactive({ page: 1, size: 20, type: '', enterprise_id: null })

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.type) params.type = query.type
    if (query.enterprise_id) params.enterprise_id = query.enterprise_id
    const data = await http.get('/admin/transactions', { params })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

// ---------------- 毛利分析 ----------------
function dayStr(date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

const today = new Date()
const monthAgo = new Date()
monthAgo.setDate(today.getDate() - 29)

const marginRange = ref([dayStr(monthAgo), dayStr(today)])
const marginData = ref(null)
const marginLoading = ref(false)

async function loadMargin() {
  marginLoading.value = true
  try {
    const [start, end] = marginRange.value || []
    marginData.value = await http.get('/admin/finance/margin', {
      params: { start: start || '', end: end || '' }
    })
  } finally {
    marginLoading.value = false
  }
}

const marginSummary = computed(() => marginData.value?.summary || {})

const marginChart = computed(() => {
  const trend = marginData.value?.trend || []
  return {
    grid: { left: 8, right: 16, top: 32, bottom: 0, containLabel: true },
    tooltip: { trigger: 'axis' },
    legend: { right: 0, top: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 10, textStyle: { color: '#64748b' } },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: trend.map((i) => i.date),
      axisLine: { lineStyle: { color: '#e6ecf5' } },
      axisTick: { show: false },
      axisLabel: { color: '#8a97ab' }
    },
    yAxis: {
      type: 'value',
      name: t('common.yuanUnit'),
      splitLine: { lineStyle: { color: '#f0f4fa' } },
      axisLabel: { color: '#8a97ab' }
    },
    series: [
      {
        name: t('admin.finance.revenue'),
        type: 'line',
        smooth: true,
        symbolSize: 6,
        data: trend.map((i) => i.revenue),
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
              { offset: 0, color: 'rgba(99,102,241,0.26)' },
              { offset: 1, color: 'rgba(99,102,241,0.02)' }
            ]
          }
        }
      },
      {
        name: t('admin.finance.cost'),
        type: 'line',
        smooth: true,
        symbolSize: 5,
        data: trend.map((i) => i.cost),
        itemStyle: { color: '#f59e0b' },
        lineStyle: { width: 1.8, type: 'dashed' }
      },
      {
        name: t('admin.finance.profit'),
        type: 'line',
        smooth: true,
        symbolSize: 5,
        data: trend.map((i) => i.profit),
        itemStyle: { color: '#16a34a' },
        lineStyle: { width: 2 }
      }
    ]
  }
})

onMounted(async () => {
  load()
  loadMargin()
  try {
    const data = await http.get('/admin/enterprises', { params: { size: 200 } })
    enterprises.value = data.items
  } catch {
    /* 当前管理员角色无企业模块权限时忽略，仅影响企业名称显示 */
  }
})
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.finance.title') }}</h1>
        <p>{{ t('admin.finance.subtitle') }}</p>
      </div>
    </div>

    <el-tabs v-model="tab">
      <el-tab-pane :label="t('console.billing.ledger')" name="flow">
        <div class="table-card">
          <div class="table-toolbar">
            <el-select v-model="query.enterprise_id" :placeholder="t('admin.finance.allEnterprises')" clearable filterable style="width: 220px" @change="query.page = 1; load()">
              <el-option v-for="item in enterprises" :key="item.id" :label="item.name" :value="item.id" />
            </el-select>
            <el-select v-model="query.type" :placeholder="t('console.billing.allTypes')" clearable style="width: 130px" @change="query.page = 1; load()">
              <el-option :label="t('status.tx.recharge')" value="recharge" />
              <el-option :label="t('status.tx.consume')" value="consume" />
              <el-option :label="t('status.tx.adjust')" value="adjust" />
            </el-select>
            <div class="grow"></div>
            <span class="small muted">{{ t('admin.finance.totalFlow', { n: total }) }}</span>
          </div>

          <el-table v-loading="loading" :data="rows" style="width: 100%">
            <el-table-column prop="enterprise_name" :label="t('admin.enterprises.colEnterprise')" min-width="190" show-overflow-tooltip />
            <el-table-column :label="t('console.billing.colType')" width="90">
              <template #default="{ row }">
                <el-tag :type="statusOf(txType, row.type, txTypeKeys, t).type" size="small" effect="light">
                  {{ statusOf(txType, row.type, txTypeKeys, t).text }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column :label="t('console.billing.colAmountYuan')" width="120">
              <template #default="{ row }">
                <span class="money" :style="{ color: row.amount > 0 ? 'var(--ok)' : 'var(--ink)' }">
                  {{ row.amount > 0 ? '+' : '' }}{{ money(row.amount) }}
                </span>
              </template>
            </el-table-column>
            <el-table-column :label="t('admin.finance.colBalanceAfter')" width="120">
              <template #default="{ row }">{{ money(row.balance_after) }}</template>
            </el-table-column>
            <el-table-column prop="remark" :label="t('console.billing.colRemark')" min-width="240" show-overflow-tooltip />
            <el-table-column prop="operator" :label="t('console.logs.colActor')" width="110" />
            <el-table-column :label="t('console.billing.colTime')" width="160">
              <template #default="{ row }">{{ shortDate(row.created_at) }}</template>
            </el-table-column>
            <template #empty><div class="empty">{{ t('console.billing.emptyLedger') }}</div></template>
          </el-table>

          <div class="pager">
            <el-pagination
              v-model:current-page="query.page"
              :page-size="query.size"
              :total="total"
              layout="total, prev, pager, next"
              @current-change="load"
            />
          </div>
        </div>
      </el-tab-pane>

      <el-tab-pane :label="t('admin.finance.marginTab')" name="margin">
        <div v-loading="marginLoading">
          <div class="table-card" style="margin-bottom: 16px">
            <div class="table-toolbar">
              <el-date-picker
                v-model="marginRange"
                type="daterange"
                value-format="YYYY-MM-DD"
                :start-placeholder="t('console.reports.startDate')"
                :end-placeholder="t('console.reports.endDate')"
                unlink-panels
                style="width: 260px"
                @change="loadMargin"
              />
              <span class="small muted">{{ t('admin.finance.rangeHint') }}</span>
              <div class="grow"></div>
              <span class="small muted">
                {{ t('admin.finance.rangeValue', { start: marginData?.start || '-', end: marginData?.end || '-' }) }}
              </span>
              <el-button @click="loadMargin"><el-icon style="margin-right: 4px"><Refresh /></el-icon>{{ t('common.refresh') }}</el-button>
            </div>
          </div>

          <div class="stat-grid">
            <div class="stat">
              <div class="stat-label">{{ t('admin.finance.revenue') }}</div>
              <div class="stat-value">{{ money(marginSummary.revenue) }}<small>{{ t('common.yuanUnit') }}</small></div>
              <div class="stat-foot">{{ t('admin.finance.revenueFoot', { n: marginSummary.count || 0 }) }}</div>
              <div class="stat-icon"><el-icon><Money /></el-icon></div>
            </div>
            <div class="stat">
              <div class="stat-label">{{ t('admin.finance.channelCost') }}</div>
              <div class="stat-value">{{ money(marginSummary.cost) }}<small>{{ t('common.yuanUnit') }}</small></div>
              <div class="stat-foot">{{ t('admin.finance.costFoot') }}</div>
              <div class="stat-icon orange"><el-icon><Wallet /></el-icon></div>
            </div>
            <div class="stat">
              <div class="stat-label">{{ t('admin.finance.profit') }}</div>
              <div class="stat-value" :style="{ color: marginSummary.profit < 0 ? 'var(--danger)' : 'var(--ok)' }">
                {{ money(marginSummary.profit) }}<small>{{ t('common.yuanUnit') }}</small>
              </div>
              <div class="stat-foot">{{ t('admin.finance.profitFoot') }}</div>
              <div class="stat-icon green"><el-icon><TrendCharts /></el-icon></div>
            </div>
            <div class="stat">
              <div class="stat-label">{{ t('admin.finance.marginRate') }}</div>
              <div class="stat-value">{{ marginSummary.margin || 0 }}<small>%</small></div>
              <div class="stat-foot">{{ t('admin.finance.marginRateFoot') }}</div>
              <div class="stat-icon violet"><el-icon><DataLine /></el-icon></div>
            </div>
          </div>

          <div class="card" style="margin-bottom: 16px">
            <div class="card-head">
              <h2>{{ t('admin.finance.trendTitle') }}</h2>
              <span class="sub">{{ t('admin.finance.trendSub') }}</span>
            </div>
            <div class="card-pad"><EChart :option="marginChart" height="300px" /></div>
          </div>

          <div class="table-card">
            <div class="card-head">
              <h2>{{ t('admin.finance.detailTitle') }}</h2>
              <span class="sub">{{ t('admin.finance.detailSub') }}</span>
            </div>
            <el-table :data="marginData?.items || []" style="width: 100%">
              <el-table-column prop="enterprise_name" :label="t('admin.enterprises.colEnterprise')" min-width="200" show-overflow-tooltip />
              <el-table-column :label="t('admin.finance.colSuccessCount')" width="110">
                <template #default="{ row }">{{ row.count }}</template>
              </el-table-column>
              <el-table-column :label="t('admin.finance.colRevenue')" width="120">
                <template #default="{ row }">{{ money(row.revenue) }}</template>
              </el-table-column>
              <el-table-column :label="t('admin.finance.colCost')" width="120">
                <template #default="{ row }">{{ money(row.cost) }}</template>
              </el-table-column>
              <el-table-column :label="t('admin.finance.colProfit')" width="120">
                <template #default="{ row }">
                  <span class="money" :style="{ color: row.profit < 0 ? 'var(--danger)' : 'var(--ok)' }">
                    {{ money(row.profit) }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column :label="t('admin.finance.marginRate')" width="100">
                <template #default="{ row }">{{ row.margin }}%</template>
              </el-table-column>
              <template #empty><div class="empty">{{ t('admin.finance.empty') }}</div></template>
            </el-table>
          </div>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import http from '../../api'
import EChart from '../../components/EChart.vue'
import { campaignStatus, campaignStatusKeys, money, statusOf } from '../../utils/format'

const router = useRouter()
const { t } = useI18n()
const data = ref(null)
const loading = ref(true)

const chartOption = computed(() => {
  const trend = data.value?.trend || []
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
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#f0f4fa' } }, axisLabel: { color: '#8a97ab' } },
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
              { offset: 0, color: 'rgba(99,102,241,0.28)' },
              { offset: 1, color: 'rgba(99,102,241,0.02)' }
            ]
          }
        }
      },
      {
        name: t('console.reports.metricFail'),
        type: 'line',
        smooth: true,
        symbolSize: 5,
        data: trend.map((i) => i.fail),
        itemStyle: { color: '#f59e0b' },
        lineStyle: { width: 1.8, type: 'dashed' }
      }
    ]
  }
})

const pendingItems = computed(() => {
  const pending = data.value?.pending || {}
  return [
    { key: 'enterprise', labelKey: 'admin.dashboard.pendingEnterprise', count: pending.enterprises || 0, icon: 'OfficeBuilding', color: '#2563eb' },
    { key: 'signature', labelKey: 'admin.dashboard.pendingSignature', count: pending.signatures || 0, icon: 'Postcard', color: '#7c3aed' },
    { key: 'template', labelKey: 'admin.dashboard.pendingTemplate', count: pending.templates || 0, icon: 'Document', color: '#0891b2' },
    { key: 'campaign', labelKey: 'admin.dashboard.pendingCampaign', count: pending.campaigns || 0, icon: 'Promotion', color: '#d97706' },
    { key: 'recharge', labelKey: 'admin.dashboard.pendingRecharge', count: pending.recharges || 0, icon: 'Wallet', color: '#16a34a' }
  ]
})

const pendingTotal = computed(() => pendingItems.value.reduce((sum, i) => sum + i.count, 0))

async function load() {
  loading.value = true
  try {
    data.value = await http.get('/admin/dashboard')
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h1>{{ t('admin.dashboard.title') }}</h1>
        <p>{{ t('admin.dashboard.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button @click="load"><el-icon style="margin-right: 4px"><Refresh /></el-icon>{{ t('admin.dashboard.refresh') }}</el-button>
        <el-button type="primary" @click="router.push('/admin/enterprises')">{{ t('admin.dashboard.createEnterprise') }}</el-button>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat">
        <div class="stat-label">{{ t('admin.dashboard.enterprises') }}</div>
        <div class="stat-value">{{ data?.enterprises?.total || 0 }}<small>{{ t('admin.dashboard.companyUnit') }}</small></div>
        <div class="stat-foot">
          {{ t('admin.dashboard.enterpriseBreakdown', { active: data?.enterprises?.active || 0, pending: data?.enterprises?.pending || 0, disabled: data?.enterprises?.disabled || 0 }) }}
        </div>
        <div class="stat-icon" aria-hidden="true"><el-icon><OfficeBuilding /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.dashboard.todaySent') }}</div>
        <div class="stat-value">{{ data?.today?.messages || 0 }}<small>{{ t('common.messagesUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.dashboard.todayFoot', { rate: data?.today?.rate || 0, fail: data?.today?.fail || 0 }) }}</div>
        <div class="stat-icon green" aria-hidden="true"><el-icon><Promotion /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.dashboard.monthRevenue') }}</div>
        <div class="stat-value">{{ money(data?.totals?.revenue) }}<small>{{ t('common.yuanUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.dashboard.todayRevenue', { amount: money(data?.today?.revenue) }) }}</div>
        <div class="stat-icon orange" aria-hidden="true"><el-icon><Money /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.dashboard.pendingTitle') }}</div>
        <div class="stat-value">{{ pendingTotal }}<small>{{ t('admin.dashboard.itemUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.dashboard.pendingFoot') }}</div>
        <div class="stat-icon violet" aria-hidden="true"><el-icon><Stamp /></el-icon></div>
      </div>
    </div>

    <div class="grid-2" style="margin-bottom: 16px">
      <div class="card">
        <div class="card-head">
          <h2>{{ t('admin.dashboard.trendTitle') }}</h2>
          <span class="sub">{{ t('admin.dashboard.trendSub') }}</span>
        </div>
        <div class="card-pad"><EChart :option="chartOption" height="286px" /></div>
      </div>

      <div class="card">
        <div class="card-head">
          <h2>{{ t('admin.dashboard.pendingReview') }}</h2>
          <div class="actions">
            <el-button link type="primary" @click="router.push('/admin/audits')">{{ t('admin.dashboard.goAudits') }}</el-button>
          </div>
        </div>
        <div class="card-pad">
          <div class="pending-list">
            <div v-for="item in pendingItems" :key="item.key" class="pending-row" @click="router.push(`/admin/audits?type=${item.key}`)">
              <span class="pending-icon" :style="{ background: item.color + '14', color: item.color }">
                <el-icon><component :is="item.icon" /></el-icon>
              </span>
              <span>{{ t(item.labelKey) }}</span>
              <b :style="{ color: item.count ? '#ef4444' : '#94a3b8' }">{{ item.count }}</b>
              <el-icon class="chev"><ArrowRight /></el-icon>
            </div>
          </div>
          <div class="soft-divider"></div>
          <div class="row-between small muted">
            <span>{{ t('admin.dashboard.totalBalance') }}</span>
            <b style="color: var(--ink)">{{ t('console.campaignCreate.moneyYuan', { amount: money(data?.totals?.balance) }) }}</b>
          </div>
          <div class="row-between small muted" style="margin-top: 8px">
            <span>{{ t('admin.dashboard.totalMessages') }}</span>
            <b style="color: var(--ink)">{{ t('console.campaignCreate.partsCount', { n: data?.totals?.messages || 0 }) }}</b>
          </div>
        </div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-head"><h2>{{ t('admin.dashboard.topEnterprises') }}</h2></div>
        <div class="card-pad">
          <div v-if="data?.top_enterprises?.length" class="stack">
            <div v-for="(item, index) in data.top_enterprises" :key="item.name" class="rank-row">
              <span class="rank-no" :class="`rank-${index + 1}`">{{ index + 1 }}</span>
              <span class="rank-name">{{ item.name }}</span>
              <div class="rank-bar">
                <div
                  class="rank-bar-inner"
                  :style="{ width: `${Math.max(8, (item.count / data.top_enterprises[0].count) * 100)}%` }"
                ></div>
              </div>
              <b>{{ item.count }}</b>
            </div>
          </div>
          <div v-else class="empty">{{ t('admin.dashboard.noRecord') }}</div>
        </div>
      </div>

      <div class="table-card">
        <div class="card-head"><h2>{{ t('admin.dashboard.latestCampaigns') }}</h2></div>
        <el-table :data="data?.recent_campaigns || []" style="width: 100%">
          <el-table-column :label="t('admin.dashboard.colEnterpriseTask')" min-width="200">
            <template #default="{ row }">
              <div style="font-weight: 600">{{ row.title }}</div>
              <div class="small muted">{{ row.enterprise_name }}</div>
            </template>
          </el-table-column>
          <el-table-column :label="t('common.status')" width="96">
            <template #default="{ row }">
              <el-tag :type="statusOf(campaignStatus, row.status, campaignStatusKeys, t).type" size="small" effect="light">
                {{ statusOf(campaignStatus, row.status, campaignStatusKeys, t).text }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="t('console.campaigns.colReceivers')" width="80">
            <template #default="{ row }">{{ row.total_count }} {{ t('common.peopleUnit') }}</template>
          </el-table-column>
          <el-table-column :label="t('console.reports.metricCost')" width="90">
            <template #default="{ row }">{{ t('console.campaignCreate.moneyYuan', { amount: money(row.total_cost) }) }}</template>
          </el-table-column>
          <template #empty><div class="empty">{{ t('admin.dashboard.noCampaign') }}</div></template>
        </el-table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.pending-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.pending-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 10px;
  border-radius: 10px;
  cursor: pointer;
  font-size: 13.5px;
  transition: background 0.15s;
}

.pending-row:hover {
  background: #f6f9ff;
}

.pending-icon {
  width: 30px;
  height: 30px;
  border-radius: 9px;
  display: grid;
  place-items: center;
  font-size: 15px;
}

.pending-row b {
  margin-left: auto;
  font-size: 15px;
}

.chev {
  color: #c3cfe0;
  font-size: 13px;
}

.rank-row {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
}

.rank-no {
  width: 20px;
  height: 20px;
  border-radius: 6px;
  display: grid;
  place-items: center;
  font-size: 11px;
  font-weight: 700;
  background: #f1f5fb;
  color: #64748b;
}

.rank-1 {
  background: #fef3c7;
  color: #b45309;
}
.rank-2 {
  background: #e2e8f0;
  color: #475569;
}
.rank-3 {
  background: #ffedd5;
  color: #c2410c;
}

.rank-name {
  width: 140px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.rank-bar {
  flex: 1;
  height: 8px;
  background: #f1f5fb;
  border-radius: 5px;
  overflow: hidden;
}

.rank-bar-inner {
  height: 100%;
  border-radius: 5px;
  background: linear-gradient(90deg, #6366f1, #818cf8);
}

.rank-row b {
  width: 50px;
  text-align: right;
  font-size: 13px;
}

/* 小屏：企业名称列收窄，给进度条留出空间 */
@media (max-width: 768px) {
  .rank-name {
    width: 92px;
  }

  .pending-row {
    padding: 9px 6px;
  }
}
</style>

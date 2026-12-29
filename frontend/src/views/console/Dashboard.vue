<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import http from '../../api'
import { auth, can, fetchMe } from '../../stores/auth'
import { dismissOnboarding, loadOnboarding, onboarding, onboardingVisible } from '../../stores/onboarding'
import EChart from '../../components/EChart.vue'
import { campaignStatus, campaignStatusKeys, money, statusOf } from '../../utils/format'

const router = useRouter()
const { t } = useI18n()
const data = ref(null)
const loading = ref(true)
// 新手引导卡片折叠状态
const guideCollapsed = ref(false)

const enterprise = computed(() => auth.enterprise)
const guide = computed(() => onboarding.data)
const showGuide = computed(() => onboardingVisible())
const guidePercent = computed(() => {
  const total = guide.value?.total || 0
  return total ? Math.round(((guide.value?.completed || 0) / total) * 100) : 0
})
// 签名审核通过前不允许新建群发
const signatureDone = computed(() => Boolean(guide.value?.steps?.find((i) => i.key === 'signature')?.done))
// 引导步骤按钮文案：key 与后端步骤 key 对应，未收录时使用通用「去完成」
const guideActionKeys = {
  profile: 'console.dashboard.actionProfile',
  signature: 'console.dashboard.actionSignature',
  template: 'console.dashboard.actionTemplate',
  member: 'console.dashboard.actionMember',
  recharge: 'console.dashboard.actionRecharge',
  campaign: 'console.dashboard.actionCampaign'
}

const chartOption = computed(() => {
  const trend = data.value?.trend || []
  return {
    grid: { left: 10, right: 18, top: 30, bottom: 6, containLabel: true },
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
      splitLine: { lineStyle: { color: '#f0f4fa' } },
      axisLabel: { color: '#8a97ab' }
    },
    series: [
      {
        name: t('console.reports.metricTotal'),
        type: 'line',
        smooth: true,
        symbolSize: 6,
        data: trend.map((i) => i.total),
        itemStyle: { color: '#2563eb' },
        lineStyle: { width: 2.5 },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              { offset: 0, color: 'rgba(37,99,235,0.26)' },
              { offset: 1, color: 'rgba(37,99,235,0.02)' }
            ]
          }
        }
      },
      {
        name: t('console.reports.metricSuccess'),
        type: 'line',
        smooth: true,
        symbolSize: 6,
        data: trend.map((i) => i.success),
        itemStyle: { color: '#16a34a' },
        lineStyle: { width: 2 }
      }
    ]
  }
})

const dailyUsage = computed(() => {
  const limit = data.value?.daily_limit || 0
  const sent = data.value?.today?.sent || 0
  return limit ? Math.min(100, Number(((sent / limit) * 100).toFixed(1))) : 0
})

async function load() {
  loading.value = true
  try {
    data.value = await http.get('/console/dashboard')
  } finally {
    loading.value = false
  }
}

function guideAction(step) {
  const key = guideActionKeys[step.key]
  return key ? t(key) : t('console.dashboard.actionDefault')
}

function dismissGuide() {
  dismissOnboarding()
}

onMounted(async () => {
  await Promise.all([load(), fetchMe().catch(() => {}), loadOnboarding()])
})
</script>

<template>
  <div v-loading="loading">
    <div v-if="showGuide" class="card guide-card">
      <div class="card-head">
        <h2>{{ t('console.dashboard.guideTitle') }}</h2>
        <span class="sub">{{ t('console.dashboard.guideSub', { completed: guide.completed, total: guide.total }) }}</span>
        <div class="actions">
          <el-button link type="primary" aria-controls="guide-steps" :aria-expanded="!guideCollapsed" @click="guideCollapsed = !guideCollapsed">
            {{ guideCollapsed ? t('console.dashboard.expand') : t('console.dashboard.collapse') }}
          </el-button>
          <el-button link @click="dismissGuide">{{ t('console.dashboard.dismiss') }}</el-button>
        </div>
      </div>
      <div class="card-pad">
        <div class="guide-progress">
          <el-progress :percentage="guidePercent" :stroke-width="10" :show-text="false" color="#2563eb" :aria-label="t('console.dashboard.guidePercent')" />
          <span class="small muted">{{ guidePercent }}%</span>
        </div>
        <div id="guide-steps" v-show="!guideCollapsed" class="guide-steps">
          <div v-for="(step, index) in guide.steps" :key="step.key" class="guide-step" :class="{ done: step.done }">
            <div class="guide-icon" aria-hidden="true">
              <el-icon><CircleCheck v-if="step.done" /><Clock v-else /></el-icon>
            </div>
            <div class="guide-copy">
              <div class="guide-title">
                <span>{{ index + 1 }}. {{ step.title }}</span>
                <span v-if="step.count" class="chip" style="margin-left: 6px">{{ step.count }}</span>
              </div>
              <div class="small muted">{{ step.description }}</div>
            </div>
            <div class="guide-action">
              <span v-if="step.done" class="small guide-done-text">{{ t('console.dashboard.stepDone') }}</span>
              <el-tooltip
                v-else-if="step.key === 'campaign' && !signatureDone"
                :content="t('console.dashboard.signatureFirst')"
                placement="top"
              >
                <span><el-button size="small" disabled>{{ t('console.campaigns.newCampaign') }}</el-button></span>
              </el-tooltip>
              <el-button v-else size="small" type="primary" plain @click="router.push(step.link)">
                {{ guideAction(step) }}
              </el-button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="hero-card">
      <div class="hero-copy">
        <div class="hero-kicker">{{ t('app.consoleName') }}</div>
        <h1>{{ enterprise?.name || t('console.dashboard.myEnterprise') }}</h1>
        <p>
          {{ t('console.dashboard.heroPrefix') }} <b>{{ money(data?.price) }}</b> {{ t('console.dashboard.heroUnitPrice') }}
          <b>{{ data?.today?.sent || 0 }}</b> {{ t('common.messagesUnit') }}{{ t('console.dashboard.heroSent') }}
          <b>{{ Math.max(0, (data?.daily_limit || 0) - (data?.today?.sent || 0)) }}</b> {{ t('console.dashboard.heroQuotaLeft') }}
        </p>
        <div class="row">
          <el-button v-if="can('campaign:write')" type="primary" @click="router.push('/console/campaigns/create')">
            <el-icon style="margin-right: 4px" aria-hidden="true"><Promotion /></el-icon>{{ t('console.dashboard.createCampaign') }}
          </el-button>
          <el-button v-if="can('member:write')" @click="router.push('/console/members')">
            <el-icon style="margin-right: 4px" aria-hidden="true"><Upload /></el-icon>{{ t('console.dashboard.importMembers') }}
          </el-button>
          <el-button @click="router.push('/console/billing')">{{ t('console.billing.title') }}</el-button>
        </div>
      </div>
      <div class="hero-balance">
        <span>{{ t('console.dashboard.balanceLabel') }}</span>
        <strong>{{ money(data?.balance) }}</strong>
        <div class="hero-balance-foot">
          <span>{{ t('console.dashboard.monthCost', { amount: money(data?.month_cost) }) }}</span>
          <el-tag v-if="data?.pending_campaigns" type="warning" size="small" effect="light">
            {{ t('console.dashboard.pendingCampaigns', { n: data.pending_campaigns }) }}
          </el-tag>
        </div>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat">
        <div class="stat-label">{{ t('admin.dashboard.todaySent') }}</div>
        <div class="stat-value">{{ data?.today?.sent || 0 }}<small>{{ t('common.messagesUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.dashboard.quotaUsage', { percent: dailyUsage }) }}</div>
        <div class="stat-icon" aria-hidden="true"><el-icon><Promotion /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.dashboard.todayRate') }}</div>
        <div class="stat-value">{{ data?.today?.rate || 0 }}<small>%</small></div>
        <div class="stat-foot">{{ t('console.dashboard.failedCount', { n: data?.today?.fail || 0 }) }}</div>
        <div class="stat-icon green" aria-hidden="true"><el-icon><CircleCheck /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.members.total') }}</div>
        <div class="stat-value">{{ data?.member_total || 0 }}<small>{{ t('common.peopleUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.dashboard.totalCampaigns', { n: data?.campaign_total || 0 }) }}</div>
        <div class="stat-icon indigo" aria-hidden="true"><el-icon><User /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.dashboard.monthCostLabel') }}</div>
        <div class="stat-value">{{ money(data?.month_cost) }}<small>{{ t('common.yuanUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.dashboard.unitPriceFoot', { price: money(data?.price) }) }}</div>
        <div class="stat-icon orange" aria-hidden="true"><el-icon><Wallet /></el-icon></div>
      </div>
    </div>

    <div class="grid-2" style="margin-bottom: 16px">
      <div class="card">
        <div class="card-head">
          <h2>{{ t('console.dashboard.trendTitle') }}</h2>
          <span class="sub">{{ t('console.dashboard.trendSub') }}</span>
          <div class="actions">
            <el-button link type="primary" @click="router.push('/console/reports')">{{ t('console.dashboard.viewReport') }}</el-button>
          </div>
        </div>
        <div class="card-pad"><EChart :option="chartOption" height="268px" /></div>
      </div>

      <div class="card">
        <div class="card-head">
          <h2>{{ t('console.dashboard.qualityTitle') }}</h2>
          <span class="sub">{{ t('console.dashboard.qualitySub') }}</span>
        </div>
        <div class="card-pad stack">
          <div>
            <div class="row-between small" style="margin-bottom: 6px">
              <span class="muted">{{ t('console.dashboard.delivered') }}</span>
              <b>{{ data?.today?.success || 0 }} / {{ data?.today?.sent || 0 }}</b>
            </div>
            <el-progress :percentage="Number(data?.today?.rate || 0)" :stroke-width="10" :show-text="false" color="#16a34a" :aria-label="t('console.dashboard.deliveredRatio')" />
          </div>
          <div>
            <div class="row-between small" style="margin-bottom: 6px">
              <span class="muted">{{ t('console.dashboard.quotaUsed') }}</span>
              <b>{{ dailyUsage }}%</b>
            </div>
            <el-progress :percentage="dailyUsage" :stroke-width="10" :show-text="false" color="#2563eb" :aria-label="t('console.dashboard.quotaUsed')" />
          </div>
          <div class="soft-divider"></div>
          <div class="grid-3" style="gap: 10px">
            <div>
              <div class="small muted">{{ t('console.dashboard.metricFailed') }}</div>
              <div style="font-size: 19px; font-weight: 650">{{ data?.today?.fail || 0 }}</div>
            </div>
            <div>
              <div class="small muted">{{ t('console.dashboard.metricPending') }}</div>
              <div style="font-size: 19px; font-weight: 650">{{ data?.pending_campaigns || 0 }}</div>
            </div>
            <div>
              <div class="small muted">{{ t('console.dashboard.metricTotal') }}</div>
              <div style="font-size: 19px; font-weight: 650">{{ data?.campaign_total || 0 }}</div>
            </div>
          </div>
          <div class="hint-box">
            短信内容需先通过签名与模板审核，群发任务提交后由平台人工复核；含敏感词的短信将被自动拦截。
          </div>
        </div>
      </div>
    </div>

    <div class="table-card">
      <div class="card-head">
        <h2>{{ t('console.dashboard.recentTitle') }}</h2>
        <div class="actions">
          <el-button link type="primary" @click="router.push('/console/campaigns')">{{ t('console.campaigns.tabAll') }}</el-button>
        </div>
      </div>
      <el-table :data="data?.recent_campaigns || []" style="width: 100%">
        <el-table-column prop="title" :label="t('console.campaignCreate.taskName')" min-width="190" show-overflow-tooltip />
        <el-table-column prop="signature_text" :label="t('console.campaigns.colSignature')" width="110" />
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tag :type="statusOf(campaignStatus, row.status, campaignStatusKeys, t).type" size="small" effect="light">
              {{ statusOf(campaignStatus, row.status, campaignStatusKeys, t).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.campaigns.colProgress')" width="170">
          <template #default="{ row }">
            <span class="small">{{ row.success_count + row.fail_count }} / {{ row.total_count || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.reports.metricCost')" width="100">
          <template #default="{ row }">
            <span class="money">{{ money(row.total_cost) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" :label="t('common.createdAt')" width="170" />
        <el-table-column :label="t('common.actions')" width="80" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="router.push(`/console/campaigns/${row.id}`)">{{ t('console.campaigns.detail') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.dashboard.emptyCampaign') }}</div></template>
      </el-table>
    </div>
  </div>
</template>

<style scoped>
/* ---------------- 新手引导 ---------------- */
.guide-card {
  margin-bottom: 18px;
}

.guide-progress {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
}

.guide-progress .el-progress {
  flex: 1;
}

.guide-steps {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.guide-step {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: #fbfdff;
}

.guide-step.done {
  background: #f6fbf7;
  border-color: #d8ecdd;
}

.guide-icon {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #eef4ff;
  color: #2563eb;
  flex-shrink: 0;
}

.guide-step.done .guide-icon {
  background: #e8f8ee;
  color: #16a34a;
}

.guide-copy {
  flex: 1;
  min-width: 0;
}

.guide-title {
  font-size: 13.5px;
  font-weight: 600;
  margin-bottom: 2px;
}

.guide-action {
  flex-shrink: 0;
}

.guide-done-text {
  color: #16a34a;
}

@media (max-width: 768px) {
  .guide-steps {
    grid-template-columns: minmax(0, 1fr);
  }
}

.hero-card {
  background: linear-gradient(120deg, #13224a 0%, #1e3a8a 52%, #312e81 100%);
  border-radius: 18px;
  color: #fff;
  padding: 24px 26px;
  display: flex;
  gap: 20px;
  align-items: center;
  flex-wrap: wrap;
  margin-bottom: 18px;
  position: relative;
  overflow: hidden;
}

.hero-card::after {
  content: '';
  position: absolute;
  width: 320px;
  height: 320px;
  right: -80px;
  top: -140px;
  background: radial-gradient(circle, rgba(96, 165, 250, 0.45), transparent 65%);
}

.hero-copy {
  flex: 1;
  min-width: 280px;
  position: relative;
  z-index: 2;
}

.hero-kicker {
  font-size: 12px;
  letter-spacing: 2px;
  color: #a5c4ff;
  margin-bottom: 6px;
}

.hero-copy h1 {
  margin: 0 0 8px;
  font-size: 24px;
}

.hero-copy p {
  margin: 0 0 16px;
  color: #c7d6f5;
  font-size: 13px;
}

.hero-copy b {
  color: #fff;
}

.hero-copy .el-button {
  border: none;
}

.hero-balance {
  position: relative;
  z-index: 2;
  background: rgba(255, 255, 255, 0.1);
  border: 1px solid rgba(255, 255, 255, 0.18);
  border-radius: 14px;
  padding: 18px 22px;
  min-width: 230px;
  /* Safari 18 之前需要 -webkit- 前缀，否则毛玻璃效果退化为纯色块 */
  -webkit-backdrop-filter: blur(6px);
  backdrop-filter: blur(6px);
}

.hero-balance span {
  font-size: 12px;
  color: #c7d6f5;
}

.hero-balance strong {
  display: block;
  font-size: 30px;
  margin: 4px 0 10px;
  letter-spacing: -0.5px;
}

.hero-balance-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #c7d6f5;
}

/* 小屏：横幅改为纵向堆叠，按钮占满宽度 */
@media (max-width: 768px) {
  .hero-card {
    padding: 18px;
    gap: 14px;
  }

  .hero-copy {
    min-width: 0;
  }

  .hero-copy h1 {
    font-size: 20px;
  }

  .hero-copy .row {
    flex-wrap: wrap;
    gap: 10px;
  }

  .hero-copy .el-button {
    flex: 1 1 100%;
    margin-left: 0;
  }

  .hero-balance {
    min-width: 0;
    width: 100%;
    padding: 14px 16px;
  }

  .hero-balance strong {
    font-size: 26px;
  }
}
</style>

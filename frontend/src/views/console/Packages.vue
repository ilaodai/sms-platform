<script setup>
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { can } from '../../stores/auth'
import { money } from '../../utils/format'

const { t } = useI18n()
const packages = ref([])
const mine = ref([])
const loading = ref(false)
const buying = ref('')
// 到期与余额提醒：由 /console/reminders 返回，存在风险时顶部展示提示条
const reminders = ref({ tips: [], balance: {}, has_risk: false })
const reminderTips = computed(() => reminders.value.tips || [])
const pkgSection = ref(null)

const activePackage = computed(() =>
  mine.value.find((item) => item.status === 'active' && item.remaining > 0) || null
)
const totalRemaining = computed(() =>
  mine.value.reduce((sum, item) => (item.status === 'active' ? sum + item.remaining : sum), 0)
)

const statusTag = { active: 'success', used_up: 'info', expired: 'warning' }

async function load() {
  loading.value = true
  try {
    const data = await http.get('/console/packages')
    packages.value = data.items || []
    mine.value = data.mine || []
  } finally {
    loading.value = false
  }
}

async function loadReminders() {
  try {
    reminders.value = await http.get('/console/reminders')
  } catch {
    reminders.value = { tips: [], balance: {}, has_risk: false }
  }
}

// 提示条按钮：滚动到可购买套餐区，便于直接续费
function goPurchase() {
  pkgSection.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

async function purchase(item) {
  await ElMessageBox.confirm(
    `确认购买「${item.name}」？共 ${item.sms_count} 条，价格 ${money(item.price)} 元，有效期 ${item.valid_days} 天。`,
    '购买套餐',
    { type: 'info', confirmButtonText: '确认购买' }
  )
  buying.value = item.id
  try {
    const data = await http.post(`/console/packages/${item.id}/purchase`)
    ElMessage.success(`购买成功，已到账 ${data.total} 条，有效期至 ${String(data.expire_at).slice(0, 10)}`)
    load()
  } finally {
    buying.value = ''
  }
}

function unitPrice(item) {
  return item.sms_count ? money(item.price_cent / item.sms_count) : '0.00'
}

onMounted(() => {
  load()
  loadReminders()
})
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h1>{{ t('console.packages.title') }}</h1>
        <p>{{ t('console.packages.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button plain @click="$router.push('/console/billing')">
          <el-icon style="margin-right: 4px"><Wallet /></el-icon>{{ t('console.billing.title') }}
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="reminderTips.length"
      type="warning"
      show-icon
      :closable="false"
      style="margin-bottom: 16px"
    >
      <template #title><span>套餐与余额提醒</span></template>
      <div class="reminder-tips">
        <div v-for="tip in reminderTips" :key="tip">{{ tip }}</div>
        <el-button size="small" type="primary" plain @click="goPurchase">去续费</el-button>
      </div>
    </el-alert>

    <div class="stat-grid">
      <div class="stat">
        <div class="stat-label">{{ t('console.packages.availableQuota') }}</div>
        <div class="stat-value">{{ totalRemaining }}<small>{{ t('common.messagesUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.packages.availableQuotaFoot') }}</div>
        <div class="stat-icon"><el-icon><Box /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.packages.activePackage') }}</div>
        <div class="stat-value" style="font-size: 18px">{{ activePackage?.package_name || t('console.packages.none') }}</div>
        <div class="stat-foot">
          {{ activePackage ? t('console.packages.activePackageFoot', { n: activePackage.remaining, date: String(activePackage.expire_at).slice(0, 10) }) : t('console.packages.activePackageEmpty') }}
        </div>
        <div class="stat-icon green"><el-icon><Present /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.packages.purchased') }}</div>
        <div class="stat-value">{{ mine.length }}<small>{{ t('console.packages.countUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.packages.purchasedFoot') }}</div>
        <div class="stat-icon indigo"><el-icon><Tickets /></el-icon></div>
      </div>
    </div>

    <div ref="pkgSection" class="card" style="margin-bottom: 16px">
      <div class="card-head">
        <h2>{{ t('console.packages.availableTitle') }}</h2>
        <div class="actions"><span class="chip blue">{{ t('console.packages.mockPay') }}</span></div>
      </div>
      <div class="card-pad">
        <div v-if="packages.length" class="pkg-grid">
          <div v-for="item in packages" :key="item.id" class="pkg-card">
            <div class="pkg-name">{{ item.name }}</div>
            <div class="pkg-price"><span>¥</span>{{ money(item.price) }}</div>
            <div class="pkg-count">{{ t('console.packages.smsCount', { n: item.sms_count }) }}</div>
            <div class="pkg-meta">
              <span>{{ t('console.packages.unitPrice', { price: unitPrice(item) }) }}</span>
              <span>{{ t('console.packages.validDays', { n: item.valid_days }) }}</span>
            </div>
            <div class="pkg-desc">{{ item.description || t('console.packages.descFallback') }}</div>
            <el-button
              type="primary"
              :disabled="!can('billing:write')"
              :loading="buying === item.id"
              @click="purchase(item)"
            >
              {{ can('billing:write') ? t('console.packages.buyNow') : t('console.packages.noPermission') }}
            </el-button>
          </div>
        </div>
        <div v-else class="empty">{{ t('console.packages.empty') }}</div>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>{{ t('console.packages.mine') }}</h2>
        <div class="actions"><span class="small muted">{{ t('console.packages.mineCount', { n: mine.length }) }}</span></div>
      </div>
      <div class="card-pad">
        <div v-if="mine.length" class="pkg-grid">
          <div v-for="item in mine" :key="item.id" class="pkg-card mine">
            <div class="row-between">
              <div class="pkg-name">{{ item.package_name }}</div>
              <el-tag :type="statusTag[item.status] || 'info'" size="small" effect="light">
                {{ item.status_label }}
              </el-tag>
            </div>
            <el-progress
              :percentage="Math.min(item.progress, 100)"
              :stroke-width="10"
              :status="item.status === 'used_up' ? 'success' : undefined"
              style="margin: 10px 0"
            />
            <div class="pkg-meta">
              <span>{{ t('console.packages.used', { used: item.used, total: item.total }) }}</span>
              <span>{{ t('console.packages.remaining', { n: item.remaining }) }}</span>
            </div>
            <div class="pkg-meta">
              <span>{{ t('console.packages.purchasedAt', { time: item.purchased_at }) }}</span>
            </div>
            <div class="pkg-meta">
              <span>{{ t('console.packages.expireAt', { time: item.expire_at }) }}</span>
              <span class="money">{{ t('console.campaignCreate.moneyYuan', { amount: money(item.price) }) }}</span>
            </div>
          </div>
        </div>
        <div v-else class="empty">{{ t('console.packages.emptyMine') }}</div>
      </div>
    </div>

    <div class="hint-box" style="margin-top: 16px">
      计费说明：发送成功时优先消耗有效期内的套餐额度（每条短信消耗 1 条套餐额度），套餐额度不足时按账户单价从余额扣费；
      套餐额度用完或过期后将自动回落到余额扣费，余额不足时任务会暂停等待充值。
    </div>
  </div>
</template>

<style scoped>
.reminder-tips {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  line-height: 1.6;
}
.reminder-tips .el-button {
  align-self: flex-start;
  margin-top: 4px;
}
.pkg-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 14px;
}
.pkg-card {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  background: linear-gradient(180deg, #f8fbff 0%, #fff 60%);
}
.pkg-name {
  font-size: 15px;
  font-weight: 600;
}
.pkg-price {
  font-size: 26px;
  font-weight: 700;
  color: var(--brand);
}
.pkg-price span {
  font-size: 14px;
  margin-right: 2px;
}
.pkg-count {
  font-size: 13px;
  font-weight: 600;
}
.pkg-meta {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  color: var(--muted);
}
.pkg-desc {
  font-size: 12px;
  color: var(--muted);
  min-height: 32px;
}
@media (max-width: 768px) {
  .pkg-grid {
    grid-template-columns: 1fr;
  }
}
</style>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import http, { download } from '../../api'
import { auth, can, fetchMe } from '../../stores/auth'
import {
  money,
  paymentStatus,
  paymentStatusKeys,
  recordStatus,
  recordStatusKeys,
  statusOf,
  txType,
  txTypeKeys
} from '../../utils/format'

const { t } = useI18n()
const router = useRouter()
const summary = ref({})
const transactions = ref([])
const txTotal = ref(0)
const recharges = ref([])
const rechargeTotal = ref(0)
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const paying = ref(false)
const orders = ref([])
// 到期与余额提醒：由 /console/reminders 返回，存在风险时顶部展示提示条
const reminders = ref({ tips: [], balance: {}, has_risk: false })
const reminderTips = computed(() => reminders.value.tips || [])
const txQuery = reactive({ page: 1, size: 20, type: '' })
const form = reactive({ amount: 1000, method: '线下转账', remark: '' })
const payForm = reactive({ amount: 1000, method: '支付宝' })
const statementMonth = ref(new Date().toISOString().slice(0, 7))

const amounts = [500, 1000, 2000, 5000, 10000]
const methods = ['线下转账', '支付宝转账', '微信转账', '对公汇款']
const payMethods = ['支付宝', '微信支付', '银联云闪付']
const lowBalance = computed(() => {
  const threshold = Number(auth.settings?.balance_alert_cent || 0)
  return threshold > 0 && Number(summary.value.balance || 0) < threshold / 100
})

// 余额自动充值规则：阈值与单次充值金额均为元
const autoRecharge = reactive({ enabled: false, threshold: 0, amount: 0 })
const autoSaving = ref(false)

async function loadAutoRecharge() {
  const data = await http.get('/console/billing/auto-recharge')
  Object.assign(autoRecharge, {
    enabled: Boolean(data.enabled),
    threshold: Number(data.threshold || 0),
    amount: Number(data.amount || 0)
  })
}

async function saveAutoRecharge() {
  const threshold = Math.max(Number(autoRecharge.threshold) || 0, 0)
  const amount = Math.max(Number(autoRecharge.amount) || 0, 0)
  if (autoRecharge.enabled && amount <= 0) return ElMessage.warning('请填写单次自动充值金额')
  if (amount < threshold) return ElMessage.warning('单次充值金额不能小于触发阈值')
  if (amount > 10000) return ElMessage.warning('单次自动充值金额不能超过 10000 元')
  autoSaving.value = true
  try {
    const data = await http.put('/console/billing/auto-recharge', {
      enabled: autoRecharge.enabled,
      threshold,
      amount
    })
    Object.assign(autoRecharge, {
      enabled: Boolean(data.enabled),
      threshold: Number(data.threshold || 0),
      amount: Number(data.amount || 0)
    })
    ElMessage.success(data.enabled ? '自动充值规则已保存' : '已关闭余额自动充值')
    loadSummary()
  } finally {
    autoSaving.value = false
  }
}

async function loadSummary() {
  summary.value = await http.get('/console/billing/summary')
}

async function loadReminders() {
  try {
    reminders.value = await http.get('/console/reminders')
  } catch {
    reminders.value = { tips: [], balance: {}, has_risk: false }
  }
}

// 提示条按钮：余额偏低直接打开充值弹窗，否则跳转套餐中心
function goReminderAction() {
  if (reminders.value.balance?.low && can('billing:write')) {
    dialog.value = true
    return
  }
  router.push('/console/packages')
}

async function loadTx() {
  loading.value = true
  try {
    const params = { page: txQuery.page, size: txQuery.size }
    if (txQuery.type) params.type = txQuery.type
    const data = await http.get('/console/billing/transactions', { params })
    transactions.value = data.items
    txTotal.value = data.total
  } finally {
    loading.value = false
  }
}

async function loadRecharges() {
  const data = await http.get('/console/billing/recharge-requests', { params: { size: 10 } })
  recharges.value = data.items
  rechargeTotal.value = data.total
}

async function loadOrders() {
  const data = await http.get('/console/billing/payment-orders', { params: { size: 5 } })
  orders.value = data.items
}

function refresh() {
  loadSummary()
  loadTx()
  loadRecharges()
  loadOrders()
  loadAutoRecharge()
  loadReminders()
}

async function submitRecharge() {
  if (!form.amount || Number(form.amount) <= 0) return ElMessage.warning('请输入正确的充值金额')
  saving.value = true
  try {
    await http.post('/console/billing/recharge-requests', { ...form, amount: Number(form.amount) })
    ElMessage.success('充值申请已提交，平台审核通过后自动到账')
    dialog.value = false
    form.remark = ''
    refresh()
  } finally {
    saving.value = false
  }
}

async function payNow() {
  if (!payForm.amount || Number(payForm.amount) <= 0) return ElMessage.warning('请输入正确的支付金额')
  paying.value = true
  try {
    const order = await http.post('/console/billing/payment-orders', {
      amount: Number(payForm.amount),
      method: payForm.method
    })
    await http.post(`/console/billing/payment-orders/${order.id}/pay`)
    ElMessage.success(`支付成功，${money(order.amount)} 元已到账`)
    refresh()
    fetchMe().catch(() => {})
  } finally {
    paying.value = false
  }
}

async function cancelOrder(row) {
  await http.post(`/console/billing/payment-orders/${row.id}/cancel`)
  ElMessage.success('订单已取消')
  refresh()
}

function exportStatement() {
  download(
    '/console/billing/statement',
    { month: statementMonth.value },
    `短信充值对账单_${statementMonth.value}.xlsx`
  ).then(() => ElMessage.success('对账单导出已开始'))
}

onMounted(refresh)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.billing.title') }}</h1>
        <p>{{ t('console.billing.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button v-if="can('billing:read')" plain @click="$router.push('/console/packages')"><el-icon style="margin-right: 4px"><Present /></el-icon>{{ t('console.billing.goPackages') }}</el-button>
        <el-button v-if="can('billing:write')" type="primary" @click="dialog = true"><el-icon style="margin-right: 4px"><Wallet /></el-icon>{{ t('console.billing.applyRecharge') }}</el-button>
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
        <el-button size="small" type="primary" plain @click="goReminderAction">
          {{ reminders.balance?.low ? '去续费' : '去购买' }}
        </el-button>
      </div>
    </el-alert>

    <!-- 提醒接口已覆盖余额时不再重复展示旧提示，避免同一页出现两条相同告警 -->
    <el-alert
      v-if="lowBalance && !reminderTips.length"
      type="warning"
      show-icon
      :closable="false"
      :title="t('console.billing.lowBalanceTitle')"
      :description="t('console.billing.lowBalanceDesc', { amount: money(summary.balance) })"
      style="margin-bottom: 16px"
    />

    <div class="stat-grid">
      <div class="stat">
        <div class="stat-label">{{ t('console.billing.accountBalance') }}</div>
        <div class="stat-value">{{ money(summary.balance) }}<small>{{ t('common.yuanUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.billing.currentPrice', { price: money(summary.price) }) }}</div>
        <div class="stat-icon"><el-icon><Wallet /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.billing.totalRecharge') }}</div>
        <div class="stat-value">{{ money(summary.total_recharge) }}<small>{{ t('common.yuanUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.billing.rechargeFoot') }}</div>
        <div class="stat-icon green"><el-icon><Money /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.billing.totalConsume') }}</div>
        <div class="stat-value">{{ money(summary.total_consume) }}<small>{{ t('common.yuanUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.billing.consumeFoot') }}</div>
        <div class="stat-icon orange"><el-icon><Wallet /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('console.billing.pendingRecharge') }}</div>
        <div class="stat-value">{{ summary.pending_recharge || 0 }}<small>{{ t('console.billing.recordsUnit') }}</small></div>
        <div class="stat-foot">{{ t('console.billing.pendingFoot') }}</div>
        <div class="stat-icon indigo"><el-icon><Tickets /></el-icon></div>
      </div>
    </div>

    <div v-if="can('billing:write')" class="card" style="margin-bottom: 16px">
      <div class="card-head">
        <h2>{{ t('console.billing.onlineRecharge') }}</h2>
        <div class="actions"><span class="chip blue">{{ t('console.billing.mockGateway') }}</span></div>
      </div>
      <div class="card-pad">
        <div class="grid-2">
          <div class="stack">
            <el-form label-width="84px">
              <el-form-item :label="t('console.billing.rechargeAmount')">
                <el-input v-model.number="payForm.amount" type="number">
                  <template #append>{{ t('common.yuanUnit') }}</template>
                </el-input>
                <div class="row wrap" style="margin-top: 8px">
                  <el-button v-for="item in amounts" :key="item" size="small" plain @click="payForm.amount = item">
                    {{ t('console.campaignCreate.moneyYuan', { amount: item }) }}
                  </el-button>
                </div>
              </el-form-item>
              <el-form-item :label="t('console.billing.payMethod')">
                <el-radio-group v-model="payForm.method">
                  <el-radio-button v-for="item in payMethods" :key="item" :value="item">{{ item }}</el-radio-button>
                </el-radio-group>
              </el-form-item>
            </el-form>
            <el-button type="primary" size="large" :loading="paying" @click="payNow">
              <el-icon style="margin-right: 4px"><Wallet /></el-icon>{{ t('console.billing.payNow') }}
            </el-button>
            <div class="hint-box">
              演示环境使用模拟支付网关，点击后直接支付成功并入账；生产环境可替换为支付宝 / 微信下单与异步回调通知。
            </div>
          </div>
          <div>
            <div class="row-between" style="margin-bottom: 8px">
              <span class="small" style="font-weight: 600">{{ t('console.billing.recentOrders') }}</span>
              <span class="small muted">{{ t('console.billing.recentOrdersHint') }}</span>
            </div>
            <el-table :data="orders" size="small" style="width: 100%">
              <el-table-column prop="order_no" :label="t('console.billing.colOrderNo')" min-width="170" show-overflow-tooltip />
              <el-table-column :label="t('console.billing.colAmount')" width="95">
                <template #default="{ row }">{{ t('console.campaignCreate.moneyYuan', { amount: money(row.amount) }) }}</template>
              </el-table-column>
              <el-table-column :label="t('common.status')" width="90">
                <template #default="{ row }">
                  <el-tag :type="statusOf(paymentStatus, row.status, paymentStatusKeys, t).type" size="small" effect="light">
                    {{ statusOf(paymentStatus, row.status, paymentStatusKeys, t).text }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column :label="t('common.actions')" width="80">
                <template #default="{ row }">
                  <el-button v-if="row.status === 'pending'" link type="danger" @click="cancelOrder(row)">{{ t('common.cancel') }}</el-button>
                  <span v-else class="muted small">-</span>
                </template>
              </el-table-column>
              <template #empty><div class="empty">{{ t('console.billing.emptyOrders') }}</div></template>
            </el-table>
          </div>
        </div>
      </div>
    </div>

    <div v-if="can('billing:write')" class="card" style="margin-bottom: 16px">
      <div class="card-head">
        <h2>{{ t('console.billing.autoRecharge') }}</h2>
        <div class="actions"><span class="chip blue">{{ t('console.billing.autoRechargeHint') }}</span></div>
      </div>
      <div class="card-pad">
        <div class="grid-2">
          <div class="stack">
            <div class="row-between">
              <div>
                <div style="font-size: 13.5px; font-weight: 600">{{ t('console.billing.enableAuto') }}</div>
                <div class="small muted">余额低于设定值时自动创建充值订单并入账，避免群发任务因欠费中断</div>
              </div>
              <el-switch v-model="autoRecharge.enabled" :aria-label="t('console.billing.enableAuto')" />
            </div>
            <el-form label-width="140px">
              <el-form-item :label="t('console.billing.thresholdLabel')">
                <el-input v-model.number="autoRecharge.threshold" type="number" style="width: 180px">
                  <template #append>{{ t('common.yuanUnit') }}</template>
                </el-input>
              </el-form-item>
              <el-form-item :label="t('console.billing.autoAmountLabel')">
                <el-input v-model.number="autoRecharge.amount" type="number" style="width: 180px">
                  <template #append>{{ t('common.yuanUnit') }}</template>
                </el-input>
              </el-form-item>
            </el-form>
            <div class="actions">
              <el-button type="primary" :loading="autoSaving" @click="saveAutoRecharge">{{ t('console.billing.saveRule') }}</el-button>
            </div>
          </div>
          <div class="stack">
            <div class="row-between small">
              <span class="muted">{{ t('console.billing.currentBalance') }}</span>
              <span class="money">{{ t('console.campaignCreate.moneyYuan', { amount: money(summary.balance) }) }}</span>
            </div>
            <div class="row-between small">
              <span class="muted">{{ t('console.billing.ruleStatus') }}</span>
              <el-tag :type="autoRecharge.enabled ? 'success' : 'info'" size="small" effect="light">
                {{ autoRecharge.enabled ? t('console.billing.enabled') : t('console.billing.disabled') }}
              </el-tag>
            </div>
            <div class="hint-box">
              单次充值金额需不低于触发阈值，且不超过 10000 元；每次自动充值会生成充值订单（支付方式 auto）、
              充值流水与站内消息，并记录一条平台通知告警。24 小时内不会重复自动充值。
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="grid-2">
      <div class="table-card">
        <div class="table-toolbar">
          <h2 style="margin: 0; font-size: 15px">{{ t('console.billing.ledger') }}</h2>
          <div class="grow"></div>
          <el-date-picker
            v-model="statementMonth"
            type="month"
            value-format="YYYY-MM"
            :clearable="false"
            :aria-label="t('console.billing.statement')"
            style="width: 130px"
          />
          <el-button plain @click="exportStatement">
            <el-icon style="margin-right: 4px"><Download /></el-icon>{{ t('console.billing.statement') }}
          </el-button>
          <el-select v-model="txQuery.type" :aria-label="t('console.billing.colType')" :placeholder="t('console.billing.allTypes')" clearable style="width: 140px" @change="txQuery.page = 1; loadTx()">
            <el-option :label="t('status.tx.recharge')" value="recharge" />
            <el-option :label="t('status.tx.consume')" value="consume" />
            <el-option :label="t('status.tx.adjust')" value="adjust" />
          </el-select>
        </div>
        <el-table v-loading="loading" :data="transactions" style="width: 100%">
          <el-table-column :label="t('console.billing.colType')" width="80">
            <template #default="{ row }">
              <el-tag :type="statusOf(txType, row.type, txTypeKeys, t).type" size="small" effect="light">
                {{ statusOf(txType, row.type, txTypeKeys, t).text }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="t('console.billing.colAmountYuan')" width="110">
            <template #default="{ row }">
              <span class="money" :style="{ color: row.amount > 0 ? 'var(--ok)' : 'var(--ink)' }">
                {{ row.amount > 0 ? '+' : '' }}{{ money(row.amount) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column prop="remark" :label="t('console.billing.colRemark')" min-width="200" show-overflow-tooltip />
          <el-table-column prop="created_at" :label="t('console.billing.colTime')" width="160" />
          <template #empty><div class="empty">{{ t('console.billing.emptyLedger') }}</div></template>
        </el-table>
        <div class="pager">
          <el-pagination
            v-model:current-page="txQuery.page"
            :page-size="txQuery.size"
            :total="txTotal"
            layout="total, prev, pager, next"
            @current-change="loadTx"
          />
        </div>
      </div>

      <div class="table-card">
        <div class="table-toolbar">
          <h2 style="margin: 0; font-size: 15px">{{ t('console.billing.rechargeRecords') }}</h2>
        </div>
        <el-table :data="recharges" style="width: 100%">
          <el-table-column :label="t('console.billing.colAmount')" width="100">
            <template #default="{ row }"><span class="money">{{ money(row.amount) }}</span></template>
          </el-table-column>
          <el-table-column prop="method" :label="t('console.billing.colMethod')" width="110" />
          <el-table-column :label="t('common.status')" width="90">
            <template #default="{ row }">
              <el-tag :type="statusOf(recordStatus, row.status, recordStatusKeys, t).type" size="small" effect="light">
                {{ statusOf(recordStatus, row.status, recordStatusKeys, t).text }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="created_at" :label="t('console.billing.colSubmittedAt')" width="160" />
          <template #empty><div class="empty">{{ t('console.billing.emptyRecharges') }}</div></template>
        </el-table>
      </div>
    </div>

    <el-dialog v-model="dialog" :title="t('console.billing.applyRecharge')" width="460px">
      <el-form label-width="80px">
        <el-form-item :label="t('console.billing.rechargeAmount')">
          <el-input v-model.number="form.amount" type="number">
            <template #append>{{ t('common.yuanUnit') }}</template>
          </el-input>
          <div class="row wrap" style="margin-top: 8px">
            <el-button v-for="item in amounts" :key="item" size="small" plain @click="form.amount = item">
              {{ t('console.campaignCreate.moneyYuan', { amount: item }) }}
            </el-button>
          </div>
        </el-form-item>
        <el-form-item :label="t('console.billing.payMethod')">
          <el-select v-model="form.method" style="width: 100%">
            <el-option v-for="item in methods" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('console.billing.colRemark')">
          <el-input v-model="form.remark" type="textarea" :rows="2" :placeholder="t('console.billing.remarkPlaceholder')" />
        </el-form-item>
      </el-form>
      <div class="hint-box">
        提交后请联系平台客户经理确认款项，管理员审核通过后余额自动增加。充值金额仅用于短信发送消费。
      </div>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="submitRecharge">{{ t('console.billing.submitApply') }}</el-button>
      </template>
    </el-dialog>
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
</style>

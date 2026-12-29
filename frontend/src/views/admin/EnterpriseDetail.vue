<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { campaignStatus, enterpriseStatus, money, shortDate, statusOf, txType } from '../../utils/format'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const id = route.params.id
const data = ref(null)
const loading = ref(true)
const rechargeDialog = ref(false)
const rechargeForm = reactive({ amount: 1000, remark: '' })
const quotaDialog = ref(false)
const quotaForm = reactive({ daily_limit: 5000, minute_limit: 60, cost_price_cent: 3 })

function openQuota() {
  quotaForm.daily_limit = data.value?.daily_limit || 5000
  quotaForm.minute_limit = data.value?.minute_limit || 0
  quotaForm.cost_price_cent = data.value?.cost_price_cent ?? 3
  quotaDialog.value = true
}

async function saveQuota() {
  await http.put(`/admin/enterprises/${id}`, {
    daily_limit: Number(quotaForm.daily_limit),
    minute_limit: Number(quotaForm.minute_limit),
    cost_price_cent: Number(quotaForm.cost_price_cent)
  })
  ElMessage.success('发送额度已更新')
  quotaDialog.value = false
  load()
}

async function load() {
  loading.value = true
  try {
    data.value = await http.get(`/admin/enterprises/${id}`)
  } finally {
    loading.value = false
  }
}

async function submitRecharge() {
  const res = await http.post(`/admin/enterprises/${id}/recharge`, rechargeForm)
  ElMessage.success(`操作成功，当前余额 ${res.balance} 元`)
  rechargeDialog.value = false
  load()
}

async function toggleStatus() {
  const next = data.value.status === 'active' ? 'disabled' : 'active'
  await ElMessageBox.confirm(`确定${next === 'active' ? '启用' : '停用'}该企业吗？`, '状态变更', { type: 'warning' })
  await http.post(`/admin/enterprises/${id}/status`, { status: next, note: '' })
  ElMessage.success('状态已更新')
  load()
}

async function resetPassword() {
  await ElMessageBox.confirm('确定重置该企业主账号密码为 Sms123456 吗？', '重置密码', { type: 'warning' })
  const res = await http.post(`/admin/enterprises/${id}/reset-password`, { password: '' })
  ElMessageBox.alert(`账号：${res.username}，新密码：${res.password}`, '密码已重置', { type: 'success' })
}

onMounted(load)
</script>

<template>
  <div v-loading="loading">
    <template v-if="data">
      <div class="page-head">
        <div>
          <div class="row" style="gap: 10px">
            <h1 style="margin: 0">{{ data.name }}</h1>
            <el-tag :type="statusOf(enterpriseStatus, data.status).type" effect="light">
              {{ statusOf(enterpriseStatus, data.status).text }}
            </el-tag>
          </div>
          <p>{{ data.code }} · {{ data.industry || t('admin.enterpriseDetail.industryEmpty') }} · {{ t('admin.enterpriseDetail.joinedAt', { time: data.created_at }) }}</p>
        </div>
        <div class="actions">
          <el-button @click="router.push('/admin/enterprises')">{{ t('admin.enterpriseDetail.backToList') }}</el-button>
          <el-button type="primary" @click="rechargeDialog = true">{{ t('admin.enterpriseDetail.adjustBalance') }}</el-button>
          <el-button :type="data.status === 'active' ? 'warning' : 'success'" plain @click="toggleStatus">
            {{ data.status === 'active' ? t('admin.enterpriseDetail.disableEnterprise') : t('admin.enterpriseDetail.enableEnterprise') }}
          </el-button>
          <el-button plain @click="resetPassword">{{ t('admin.enterpriseDetail.resetPassword') }}</el-button>
        </div>
      </div>

      <div class="stat-grid">
        <div class="stat">
          <div class="stat-label">{{ t('admin.enterpriseDetail.statBalance') }}</div>
          <div class="stat-value">{{ money(data.balance) }}<small>{{ t('common.yuanUnit') }}</small></div>
          <div class="stat-foot">{{ t('admin.enterpriseDetail.statBalanceFoot', { price: money(data.price), cost: data.cost_price_cent ?? 0 }) }}</div>
          <div class="stat-icon"><el-icon><Wallet /></el-icon></div>
        </div>
        <div class="stat">
          <div class="stat-label">{{ t('admin.enterpriseDetail.statMembers') }}</div>
          <div class="stat-value">{{ data.stats?.members || 0 }}<small>{{ t('common.peopleUnit') }}</small></div>
          <div class="stat-foot">{{ t('admin.enterpriseDetail.statMembersFoot', { n: data.stats?.campaigns || 0 }) }}</div>
          <div class="stat-icon indigo"><el-icon><User /></el-icon></div>
        </div>
        <div class="stat">
          <div class="stat-label">{{ t('admin.enterpriseDetail.statSent') }}</div>
          <div class="stat-value">{{ data.stats?.messages || 0 }}<small>{{ t('common.messagesUnit') }}</small></div>
          <div class="stat-foot">{{ t('admin.enterpriseDetail.statSentFoot', { n: data.stats?.month_messages || 0 }) }}</div>
          <div class="stat-icon green"><el-icon><Promotion /></el-icon></div>
        </div>
        <div class="stat">
          <div class="stat-label">{{ t('admin.enterpriseDetail.statDailyLimit') }}</div>
          <div class="stat-value">{{ data.daily_limit }}<small>{{ t('common.messagesUnit') }}</small></div>
          <div class="stat-foot">{{ t('admin.enterpriseDetail.statDailyLimitFoot') }}</div>
          <div class="stat-icon orange"><el-icon><Odometer /></el-icon></div>
        </div>
        <div class="stat">
          <div class="stat-label">{{ t('admin.enterpriseDetail.statMinuteLimit') }}</div>
          <div class="stat-value">{{ data.minute_limit || 0 }}<small>{{ t('common.messagesUnit') }}</small></div>
          <div class="stat-foot">
            <el-button link type="primary" @click="openQuota">{{ t('admin.enterpriseDetail.adjustQuota') }}</el-button>
          </div>
          <div class="stat-icon"><el-icon><Timer /></el-icon></div>
        </div>
      </div>

      <div class="grid-2" style="margin-bottom: 16px">
        <div class="card">
          <div class="card-head"><h2>{{ t('admin.enterpriseDetail.profileTitle') }}</h2></div>
          <div class="card-pad">
            <div class="info-grid">
              <div><span class="muted small">{{ t('admin.enterpriseDetail.colContact') }}</span><b>{{ data.contact_name || '-' }}</b></div>
              <div><span class="muted small">{{ t('admin.enterpriseDetail.colPhone') }}</span><b>{{ data.contact_phone || '-' }}</b></div>
              <div><span class="muted small">{{ t('admin.enterpriseDetail.colEmail') }}</span><b>{{ data.email || '-' }}</b></div>
              <div><span class="muted small">{{ t('admin.enterpriseDetail.colCostPrice') }}</span><b>{{ t('admin.enterpriseDetail.costValue', { n: data.cost_price_cent ?? 0 }) }}</b></div>
              <div><span class="muted small">{{ t('admin.enterpriseDetail.colActivatedAt') }}</span><b>{{ data.activated_at || '-' }}</b></div>
              <div><span class="muted small">{{ t('admin.enterpriseDetail.colRemark') }}</span><b>{{ data.remark || '-' }}</b></div>
              <div><span class="muted small">{{ t('admin.enterpriseDetail.colAuditNote') }}</span><b>{{ data.audit_note || '-' }}</b></div>
            </div>
            <div class="soft-divider"></div>
            <div class="section-title">{{ t('admin.enterpriseDetail.accountsTitle') }}</div>
            <div class="stack" style="gap: 8px">
              <div v-for="user in data.users" :key="user.id" class="row-between" style="font-size: 13px">
                <span>
                  <span class="mono">{{ user.username }}</span>
                  <span class="muted small" style="margin-left: 8px">{{ user.name }}</span>
                </span>
                <span class="row" style="gap: 8px">
                  <span class="chip">{{ user.sub_role === 'owner' ? t('admin.enterpriseDetail.roleOwner') : t('admin.enterpriseDetail.roleSub') }}</span>
                  <span class="small muted">{{ user.last_login_at || t('admin.enterpriseDetail.neverLogin') }}</span>
                </span>
              </div>
            </div>
          </div>
        </div>

        <div class="table-card">
          <div class="card-head">
            <h2>{{ t('admin.enterpriseDetail.transactionsTitle') }}</h2>
            <div class="actions">
              <el-button link type="primary" @click="router.push('/admin/finance')">{{ t('admin.enterpriseDetail.allTransactions') }}</el-button>
            </div>
          </div>
          <el-table :data="data.transactions" style="width: 100%">
            <el-table-column :label="t('admin.enterpriseDetail.colType')" width="80">
              <template #default="{ row }">
                <el-tag :type="statusOf(txType, row.type).type" size="small" effect="light">
                  {{ statusOf(txType, row.type).text }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column :label="t('admin.enterpriseDetail.colAmount')" width="100">
              <template #default="{ row }">
                <span class="money" :style="{ color: row.amount > 0 ? 'var(--ok)' : 'var(--ink)' }">
                  {{ row.amount > 0 ? '+' : '' }}{{ money(row.amount) }}
                </span>
              </template>
            </el-table-column>
            <el-table-column prop="remark" :label="t('admin.enterpriseDetail.colRemark2')" min-width="150" show-overflow-tooltip />
            <el-table-column :label="t('admin.enterpriseDetail.colTime')" width="110">
              <template #default="{ row }">{{ shortDate(row.created_at) }}</template>
            </el-table-column>
            <template #empty><div class="empty">{{ t('admin.enterpriseDetail.emptyTransactions') }}</div></template>
          </el-table>
        </div>
      </div>

      <div class="table-card">
        <div class="card-head">
          <h2>{{ t('admin.enterpriseDetail.campaignsTitle') }}</h2>
          <div class="actions">
            <el-button link type="primary" @click="router.push(`/admin/messages?enterprise_id=${id}`)">{{ t('admin.enterpriseDetail.viewMessages') }}</el-button>
          </div>
        </div>
        <el-table :data="data.campaigns" style="width: 100%">
          <el-table-column prop="title" :label="t('admin.enterpriseDetail.colTaskName')" min-width="190" show-overflow-tooltip />
          <el-table-column prop="signature_text" :label="t('admin.enterpriseDetail.colSignature')" width="110" />
          <el-table-column :label="t('common.status')" width="96">
            <template #default="{ row }">
              <el-tag :type="statusOf(campaignStatus, row.status).type" size="small" effect="light">
                {{ statusOf(campaignStatus, row.status).text }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="t('admin.enterpriseDetail.colSuccessTotal')" width="120">
            <template #default="{ row }">{{ row.success_count }} / {{ row.total_count }}</template>
          </el-table-column>
          <el-table-column :label="t('admin.enterpriseDetail.colCost')" width="90">
            <template #default="{ row }">{{ money(row.total_cost) }} {{ t('common.yuanUnit') }}</template>
          </el-table-column>
          <el-table-column prop="created_at" :label="t('common.createdAt')" width="165" />
          <template #empty><div class="empty">{{ t('admin.enterpriseDetail.emptyCampaigns') }}</div></template>
        </el-table>
      </div>

      <el-dialog v-model="quotaDialog" :title="t('admin.enterpriseDetail.quotaTitle')" width="420px">
        <el-form label-width="100px">
          <el-form-item :label="t('admin.enterpriseDetail.formDailyLimit')">
            <el-input v-model.number="quotaForm.daily_limit" type="number">
              <template #append>{{ t('admin.enterpriseDetail.dailyLimitAppend') }}</template>
            </el-input>
          </el-form-item>
          <el-form-item :label="t('admin.enterpriseDetail.formMinuteLimit')">
            <el-input v-model.number="quotaForm.minute_limit" type="number">
              <template #append>{{ t('admin.enterpriseDetail.minuteLimitAppend') }}</template>
            </el-input>
            <div class="small muted" style="margin-top: 6px">{{ t('admin.enterpriseDetail.minuteHint') }}</div>
          </el-form-item>
          <el-form-item :label="t('admin.enterpriseDetail.formCostPrice')">
            <el-input v-model.number="quotaForm.cost_price_cent" type="number" min="0" max="100">
              <template #append>{{ t('admin.enterpriseDetail.costAppend') }}</template>
            </el-input>
            <div class="small muted" style="margin-top: 6px">{{ t('admin.enterpriseDetail.costHint') }}</div>
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button @click="quotaDialog = false">{{ t('common.cancel') }}</el-button>
          <el-button type="primary" @click="saveQuota">{{ t('common.save') }}</el-button>
        </template>
      </el-dialog>

      <el-dialog v-model="rechargeDialog" :title="t('admin.enterpriseDetail.rechargeTitle')" width="420px">
        <el-form label-width="80px">
          <el-form-item :label="t('admin.enterpriseDetail.formAmount')">
            <el-input v-model.number="rechargeForm.amount" type="number" />
            <div class="small muted" style="margin-top: 6px">{{ t('admin.enterpriseDetail.amountHint') }}</div>
          </el-form-item>
          <el-form-item :label="t('admin.enterpriseDetail.formRemark')">
            <el-input v-model="rechargeForm.remark" type="textarea" :rows="2" />
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button @click="rechargeDialog = false">{{ t('common.cancel') }}</el-button>
          <el-button type="primary" @click="submitRecharge">{{ t('common.confirm') }}</el-button>
        </template>
      </el-dialog>
    </template>
  </div>
</template>

<style scoped>
.info-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.info-grid > div {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 13px;
}

/* 小屏：信息区改为单列 */
@media (max-width: 768px) {
  .info-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { auth } from '../../stores/auth'
import { enterpriseStatus, enterpriseStatusKeys, money, shortDate, statusOf } from '../../utils/format'

const router = useRouter()
const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const query = reactive({ page: 1, size: 20, keyword: '', status: '' })

const createDialog = ref(false)
const saving = ref(false)
const createForm = reactive({
  name: '',
  industry: '',
  contact_name: '',
  contact_phone: '',
  email: '',
  username: '',
  password: '',
  price: 0.05,
  cost_price_cent: 3,
  daily_limit: 5000,
  minute_limit: 60,
  balance: 0,
  remark: ''
})

const rechargeDialog = ref(false)
const rechargeForm = reactive({ id: null, name: '', amount: 1000, remark: '' })

const industries = ['零售电商', '教育培训', '餐饮连锁', '美业门店', '地产中介', '汽车服务', '金融保险', '其他']

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.keyword) params.keyword = query.keyword
    if (query.status) params.status = query.status
    const data = await http.get('/admin/enterprises', { params })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function openCreate() {
  Object.assign(createForm, {
    name: '',
    industry: '',
    contact_name: '',
    contact_phone: '',
    email: '',
    username: '',
    password: '',
    price: 0.05,
    cost_price_cent: 3,
    daily_limit: 5000,
    minute_limit: 60,
    balance: 0,
    remark: ''
  })
  createDialog.value = true
}

async function createEnterprise() {
  if (!createForm.name.trim()) return ElMessage.warning('请输入企业名称')
  if (!createForm.username.trim()) return ElMessage.warning('请设置企业主账号')
  saving.value = true
  try {
    await http.post('/admin/enterprises', createForm)
    ElMessage.success('企业账户已开通')
    createDialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

function openRecharge(row) {
  Object.assign(rechargeForm, { id: row.id, name: row.name, amount: 1000, remark: '' })
  rechargeDialog.value = true
}

async function submitRecharge() {
  saving.value = true
  try {
    const data = await http.post(`/admin/enterprises/${rechargeForm.id}/recharge`, {
      amount: rechargeForm.amount,
      remark: rechargeForm.remark
    })
    ElMessage.success(`操作成功，当前余额 ${data.balance} 元`)
    rechargeDialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

async function toggleStatus(row) {
  const next = row.status === 'active' ? 'disabled' : 'active'
  const label = next === 'active' ? '启用' : '停用'
  await ElMessageBox.confirm(`确定${label}企业「${row.name}」吗？`, `${label}企业`, { type: 'warning' })
  await http.post(`/admin/enterprises/${row.id}/status`, { status: next, note: `管理员${label}` })
  ElMessage.success(`已${label}`)
  load()
}

async function resetPassword(row) {
  await ElMessageBox.confirm(`将重置「${row.name}」主账号的登录密码为 123456，是否继续？`, '重置密码', { type: 'warning' })
  const data = await http.post(`/admin/enterprises/${row.id}/reset-password`, { password: '' })
  ElMessageBox.alert(`账号：${data.username}，新密码：${data.password}`, '密码已重置', { type: 'success' })
}

// 客服代登录：只拿一次性票据，在新标签页用票据换取代登录令牌，避免顶掉当前管理员的登录态
async function impersonate(row) {
  const data = await http.post(`/admin/enterprises/${row.id}/impersonate`, {})
  window.open(`/console?imp_ticket=${encodeURIComponent(data.ticket)}`, '_blank')
  ElMessage.success(t('admin.enterprises.impersonateSuccess'))
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.enterprises.title') }}</h1>
        <p>{{ t('admin.enterprises.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button type="primary" @click="openCreate"><el-icon style="margin-right: 4px"><Plus /></el-icon>{{ t('admin.enterprises.create') }}</el-button>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-input
          v-model="query.keyword"
          :placeholder="t('admin.enterprises.searchPlaceholder')"
          clearable
          style="width: 250px"
          @keyup.enter="query.page = 1; load()"
          @clear="load"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-select v-model="query.status" :aria-label="t('common.status')" :placeholder="t('console.campaignDetail.allStatus')" clearable style="width: 140px" @change="query.page = 1; load()">
          <el-option :label="t('status.enterprise.active')" value="active" />
          <el-option :label="t('status.enterprise.pending')" value="pending" />
          <el-option :label="t('status.enterprise.disabled')" value="disabled" />
          <el-option :label="t('status.enterprise.rejected')" value="rejected" />
        </el-select>
        <div class="grow"></div>
        <span class="small muted">{{ t('admin.enterprises.totalCount', { n: total }) }}</span>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('admin.enterprises.colEnterprise')" min-width="220">
          <template #default="{ row }">
            <div style="font-weight: 600">{{ row.name }}</div>
            <div class="small muted mono">{{ row.code }} · {{ row.industry || t('admin.enterprises.industryEmpty') }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.enterprises.colContact')" width="150">
          <template #default="{ row }">
            <div>{{ row.contact_name || '-' }}</div>
            <div class="small muted">{{ row.contact_phone }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.enterprises.colOwner')" width="120">
          <template #default="{ row }"><span class="mono small">{{ row.owner || '-' }}</span></template>
        </el-table-column>
        <el-table-column :label="t('admin.enterprises.colBalance')" width="110">
          <template #default="{ row }"><span class="money">{{ money(row.balance) }}</span></template>
        </el-table-column>
        <el-table-column :label="t('console.campaignCreate.unitPrice')" width="90">
          <template #default="{ row }">{{ money(row.price) }}</template>
        </el-table-column>
        <el-table-column :label="t('admin.enterprises.colMembers')" width="90">
          <template #default="{ row }">{{ row.member_count }}</template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-tag :type="statusOf(enterpriseStatus, row.status, enterpriseStatusKeys, t).type" size="small" effect="light">
              {{ statusOf(enterpriseStatus, row.status, enterpriseStatusKeys, t).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.enterprises.colCreatedAt')" width="140">
          <template #default="{ row }">{{ shortDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="290" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="router.push(`/admin/enterprises/${row.id}`)">{{ t('console.campaigns.detail') }}</el-button>
            <el-button link type="primary" @click="openRecharge(row)">{{ t('admin.enterprises.recharge') }}</el-button>
            <el-button link :type="row.status === 'active' ? 'warning' : 'success'" @click="toggleStatus(row)">
              {{ row.status === 'active' ? t('admin.enterprises.disable') : t('admin.enterprises.enable') }}
            </el-button>
            <el-button v-if="auth.user?.admin_role === 'owner'" link type="warning" @click="impersonate(row)">
              {{ t('admin.enterprises.impersonate') }}
            </el-button>
            <el-dropdown trigger="click" style="margin-left: 6px">
              <el-button link>{{ t('common.more') }}<el-icon><ArrowDown /></el-icon></el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item @click="resetPassword(row)">{{ t('admin.enterprises.resetPassword') }}</el-dropdown-item>
                  <el-dropdown-item @click="router.push(`/admin/enterprises/${row.id}`)">{{ t('admin.enterprises.viewRecords') }}</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('admin.enterprises.empty') }}</div></template>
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

    <el-dialog v-model="createDialog" :title="t('admin.enterprises.createTitle')" width="560px">
      <el-form label-width="96px">
        <el-form-item :label="t('admin.enterprises.formName')" required>
          <el-input v-model="createForm.name" :placeholder="t('admin.enterprises.namePlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('admin.enterprises.formIndustry')">
          <el-select v-model="createForm.industry" style="width: 100%" :placeholder="t('admin.enterprises.industryPlaceholder')">
            <el-option v-for="item in industries" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
          <el-form-item :label="t('admin.enterprises.colContact')">
            <el-input v-model="createForm.contact_name" />
          </el-form-item>
          <el-form-item :label="t('admin.enterprises.formContactPhone')">
            <el-input v-model="createForm.contact_phone" />
          </el-form-item>
        </div>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
          <el-form-item :label="t('admin.enterprises.colOwner')">
            <el-input v-model="createForm.username" :placeholder="t('admin.enterprises.usernamePlaceholder')" />
          </el-form-item>
          <el-form-item :label="t('admin.enterprises.formPassword')">
            <el-input v-model="createForm.password" :placeholder="t('admin.enterprises.passwordPlaceholder')" />
          </el-form-item>
        </div>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px">
          <el-form-item :label="t('admin.enterprises.formPrice')">
            <el-input v-model.number="createForm.price" type="number" step="0.01" />
          </el-form-item>
          <el-form-item :label="t('admin.enterprises.formCostPrice')">
            <el-input v-model.number="createForm.cost_price_cent" type="number" min="0" max="100">
              <template #append>{{ t('admin.enterprises.costUnit') }}</template>
            </el-input>
          </el-form-item>
          <el-form-item :label="t('admin.enterprises.formDailyLimit')">
            <el-input v-model.number="createForm.daily_limit" type="number" />
          </el-form-item>
          <el-form-item :label="t('admin.enterprises.formMinuteLimit')">
            <el-input v-model.number="createForm.minute_limit" type="number" />
          </el-form-item>
          <el-form-item :label="t('admin.enterprises.formInitBalance')">
            <el-input v-model.number="createForm.balance" type="number" />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="createDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="createEnterprise">{{ t('admin.enterprises.confirmCreate') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="rechargeDialog" :title="t('admin.enterprises.adjustTitle', { name: rechargeForm.name })" width="420px">
      <el-form label-width="80px">
        <el-form-item :label="t('admin.enterprises.formAmount')">
          <el-input v-model.number="rechargeForm.amount" type="number">
            <template #append>{{ t('common.yuanUnit') }}</template>
          </el-input>
          <div class="small muted" style="margin-top: 6px">正数为充值入账，负数为扣减调账</div>
        </el-form-item>
        <el-form-item :label="t('console.billing.colRemark')">
          <el-input v-model="rechargeForm.remark" type="textarea" :rows="2" :placeholder="t('admin.enterprises.adjustRemarkPlaceholder')" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="rechargeDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="submitRecharge">{{ t('common.confirm') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

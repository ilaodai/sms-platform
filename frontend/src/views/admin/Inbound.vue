<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import http from '../../api'

const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const summary = ref({})
const enterprises = ref([])
const loading = ref(false)
const query = reactive({ page: 1, size: 20, keyword: '', action: '', enterprise_id: null })

// 处理结果文案与标签类型：文案走 i18n，key 与后端 action 枚举一致
const actionMap = {
  opt_out: { labelKey: 'status.inboundAction.optOut', type: 'danger' },
  none: { labelKey: 'status.inboundAction.none', type: 'info' }
}

function actionOf(action) {
  const item = actionMap[action]
  return { text: item ? t(item.labelKey) : action, type: item?.type || 'info' }
}

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.keyword) params.keyword = query.keyword
    if (query.action) params.action = query.action
    if (query.enterprise_id) params.enterprise_id = query.enterprise_id
    const data = await http.get('/admin/inbound', { params })
    rows.value = data.items
    total.value = data.total
    summary.value = data.summary || {}
  } finally {
    loading.value = false
  }
}

function search() {
  query.page = 1
  load()
}

onMounted(async () => {
  load()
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
        <h1>{{ t('admin.inboundAdmin.title') }}</h1>
        <p>{{ t('admin.inboundAdmin.subtitle') }}</p>
      </div>
    </div>

    <div class="stat-grid">
      <div class="stat">
        <div class="stat-label">{{ t('admin.inboundAdmin.statTotal') }}</div>
        <div class="stat-value">{{ summary.total || 0 }}<small>{{ t('common.messagesUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.inboundAdmin.statTotalFoot') }}</div>
        <div class="stat-icon"><el-icon><ChatDotSquare /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.inboundAdmin.statOptOut') }}</div>
        <div class="stat-value">{{ summary.opt_out || 0 }}<small>{{ t('common.messagesUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.inboundAdmin.statOptOutFoot') }}</div>
        <div class="stat-icon orange"><el-icon><CircleClose /></el-icon></div>
      </div>
      <div class="stat">
        <div class="stat-label">{{ t('admin.inboundAdmin.statToday') }}</div>
        <div class="stat-value">{{ summary.today || 0 }}<small>{{ t('common.messagesUnit') }}</small></div>
        <div class="stat-foot">{{ t('admin.inboundAdmin.statTodayFoot') }}</div>
        <div class="stat-icon green"><el-icon><ChatLineSquare /></el-icon></div>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-select v-model="query.enterprise_id" :aria-label="t('admin.inboundAdmin.colEnterprise')" :placeholder="t('admin.inboundAdmin.allEnterprises')" clearable filterable style="width: 220px" @change="search">
          <el-option v-for="item in enterprises" :key="item.id" :label="item.name" :value="item.id" />
        </el-select>
        <el-select v-model="query.action" :aria-label="t('admin.inboundAdmin.colAction')" :placeholder="t('admin.inboundAdmin.allActions')" clearable style="width: 150px" @change="search">
          <el-option :label="t('status.inboundAction.optOut')" value="opt_out" />
          <el-option :label="t('status.inboundAction.none')" value="none" />
        </el-select>
        <el-input
          v-model="query.keyword"
          :placeholder="t('admin.inboundAdmin.searchPlaceholder')"
          clearable
          style="width: 200px"
          @keyup.enter="search"
          @clear="search"
        />
        <div class="grow"></div>
        <span class="small muted">{{ t('admin.inboundAdmin.totalCount', { n: total }) }}</span>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="enterprise_name" :label="t('admin.inboundAdmin.colEnterprise')" min-width="190" show-overflow-tooltip>
          <template #default="{ row }">{{ row.enterprise_name || t('admin.inboundAdmin.unmatchedEnterprise') }}</template>
        </el-table-column>
        <el-table-column prop="phone" :label="t('admin.inboundAdmin.colPhone')" width="140" />
        <el-table-column prop="content" :label="t('admin.inboundAdmin.colContent')" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">{{ row.content || '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('admin.inboundAdmin.colAction')" width="110">
          <template #default="{ row }">
            <el-tag :type="actionOf(row.action).type" size="small" effect="light">
              {{ actionOf(row.action).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.inboundAdmin.colCampaign')" width="130">
          <template #default="{ row }">
            <span v-if="row.campaign_id" class="mono">#{{ row.campaign_id }}</span>
            <span v-else class="muted">-</span>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" :label="t('admin.inboundAdmin.colReceivedAt')" width="170" />
        <template #empty><div class="empty">{{ t('admin.inboundAdmin.empty') }}</div></template>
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
  </div>
</template>

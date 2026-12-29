<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { can } from '../../stores/auth'
import { campaignStatus, campaignStatusKeys, money, statusOf } from '../../utils/format'
import { confirmDanger } from '../../utils/security'

const router = useRouter()
const { t } = useI18n()
const loading = ref(false)
const rows = ref([])
const total = ref(0)
const query = reactive({ page: 1, size: 20, status: '', keyword: '' })

// 标签与说明文案走 i18n，value 为后端状态枚举，保持不变
const tabs = [
  { labelKey: 'console.campaigns.tabAll', value: '' },
  { labelKey: 'status.campaign.pendingReview', value: 'pending_review' },
  { labelKey: 'status.campaign.pendingFinal', value: 'pending_final' },
  { labelKey: 'status.campaign.sending', value: 'sending' },
  { labelKey: 'status.campaign.finished', value: 'finished' },
  { labelKey: 'console.campaigns.tabPaused', value: 'paused' },
  { labelKey: 'status.campaign.canceled', value: 'canceled' }
]

const filteredHint = computed(() => {
  const map = {
    '': 'console.campaigns.hintAll',
    pending_review: 'console.campaigns.hintPendingReview',
    pending_final: 'console.campaigns.hintPendingFinal',
    sending: 'console.campaigns.hintSending',
    finished: 'console.campaigns.hintFinished',
    paused: 'console.campaigns.hintPaused',
    canceled: 'console.campaigns.hintCanceled'
  }
  const key = map[query.status]
  return key ? t(key) : ''
})

/** 状态标签：类型沿用中文映射，文案按当前语言输出 */
function statusTag(status) {
  return statusOf(campaignStatus, status, campaignStatusKeys, t)
}

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.status) params.status = query.status
    if (query.keyword) params.keyword = query.keyword
    const data = await http.get('/console/campaigns', { params })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function switchTab(value) {
  query.status = value
  query.page = 1
  load()
}

function progressOf(row) {
  if (!row.total_count) return 0
  return Math.min(100, Math.round(((row.success_count + row.fail_count) / row.total_count) * 100))
}

async function cancel(row) {
  await ElMessageBox.confirm(`确定取消任务「${row.title}」吗？已发送部分不可撤回。`, '取消任务', { type: 'warning' })
  await http.post(`/console/campaigns/${row.id}/cancel`)
  ElMessage.success('任务已取消')
  load()
}

async function submit(row) {
  await http.post(`/console/campaigns/${row.id}/submit`)
  ElMessage.success('任务已提交')
  load()
}

async function resume(row) {
  await http.post(`/console/campaigns/${row.id}/resume`)
  ElMessage.success('任务已恢复发送')
  load()
}

async function remove(row) {
  await confirmDanger(`确定删除任务「${row.title}」吗？删除后可在回收站恢复。`, '删除', '删除任务')
  await http.delete(`/console/campaigns/${row.id}`)
  ElMessage.success('已删除')
  load()
}

function edit(row) {
  router.push(`/console/campaigns/create?edit=${row.id}`)
}

async function copy(row) {
  const data = await http.post(`/console/campaigns/${row.id}/copy`)
  ElMessage.success('已复制为新草稿')
  router.push(`/console/campaigns/${data.id}`)
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.campaigns.title') }}</h1>
        <p>{{ filteredHint }}</p>
      </div>
      <div class="actions">
        <el-input
          v-model="query.keyword"
          :placeholder="t('console.campaigns.searchPlaceholder')"
          clearable
          style="width: 200px"
          @keyup.enter="query.page = 1; load()"
          @clear="load"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-button v-if="can('campaign:write')" type="primary" @click="router.push('/console/campaigns/create')">
          <el-icon style="margin-right: 4px"><Plus /></el-icon>{{ t('console.campaigns.newCampaign') }}
        </el-button>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-radio-group :model-value="query.status" size="small" @update:model-value="switchTab">
          <el-radio-button v-for="tab in tabs" :key="tab.value" :value="tab.value">{{ t(tab.labelKey) }}</el-radio-button>
        </el-radio-group>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('console.campaigns.colInfo')" min-width="250">
          <template #default="{ row }">
            <div style="font-weight: 600; margin-bottom: 3px">
              <router-link :to="`/console/campaigns/${row.id}`" class="link">{{ row.title }}</router-link>
            </div>
            <div class="small muted ellipsis">{{ row.content }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.campaigns.colSignature')" width="110">
          <template #default="{ row }">
            <span class="chip blue">【{{ row.signature_text }}】</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="104">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status).type" size="small" effect="light">
              {{ statusTag(row.status).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.campaigns.colReceivers')" width="90">
          <template #default="{ row }">{{ row.total_count }} {{ t('common.peopleUnit') }}</template>
        </el-table-column>
        <el-table-column :label="t('console.campaigns.colProgress')" width="190">
          <template #default="{ row }">
            <el-progress
              :percentage="progressOf(row)"
              :stroke-width="7"
              :status="row.fail_count ? 'warning' : undefined"
              :show-text="false"
              :aria-label="`${t('console.campaigns.colProgress')} ${progressOf(row)}%`"
            />
            <div class="small muted" style="margin-top: 4px">
              {{ t('console.campaigns.progressSummary', { success: row.success_count, fail: row.fail_count }) }}
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="t('console.campaigns.colCost')" width="96">
          <template #default="{ row }"><span class="money">{{ money(row.total_cost) }}</span></template>
        </el-table-column>
        <el-table-column prop="created_at" :label="t('common.createdAt')" width="165" />
        <el-table-column :label="t('common.actions')" width="150" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="router.push(`/console/campaigns/${row.id}`)">{{ t('console.campaigns.detail') }}</el-button>
            <el-button v-if="can('campaign:write') && ['draft', 'rejected'].includes(row.status)" link type="primary" @click="submit(row)">
              {{ t('common.submit') }}
            </el-button>
            <el-button v-if="can('campaign:write') && row.status === 'paused'" link type="warning" @click="resume(row)">{{ t('console.campaigns.resume') }}</el-button>
            <el-dropdown v-if="can('campaign:write')" trigger="click" style="margin-left: 6px">
              <el-button link>{{ t('common.more') }}<el-icon><ArrowDown /></el-icon></el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item
                    v-if="['draft', 'rejected'].includes(row.status)"
                    @click="edit(row)"
                  >
                    {{ t('console.campaigns.editTask') }}
                  </el-dropdown-item>
                  <el-dropdown-item @click="copy(row)">{{ t('console.campaigns.copyTask') }}</el-dropdown-item>
                  <el-dropdown-item
                    v-if="['draft', 'pending_review', 'pending_final', 'queued', 'sending', 'paused'].includes(row.status)"
                    @click="cancel(row)"
                  >
                    {{ t('console.campaigns.cancelTask') }}
                  </el-dropdown-item>
                  <el-dropdown-item
                    v-if="['draft', 'canceled', 'rejected', 'finished', 'queued', 'pending_final'].includes(row.status)"
                    @click="remove(row)"
                  >
                    {{ t('console.campaigns.deleteTask') }}
                  </el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.campaigns.empty') }}</div></template>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="query.page"
          v-model:page-size="query.size"
          :total="total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @current-change="load"
          @size-change="query.page = 1; load()"
        />
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessageBox } from 'element-plus'
import { ElMessage } from 'element-plus'
import http from '../../api'
import { auth, can } from '../../stores/auth'

const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const query = reactive({ page: 1, size: 20, keyword: '' })
const form = reactive({ phonesText: '', reason: '' })

const freqHours = ref(auth.settings.freq_limit_hours || '24')

// 号码来源文案走 i18n，key 与后端 source 枚举一致
const sourceMap = {
  manual: 'console.blacklist.sourceManual',
  member: 'console.blacklist.sourceMember',
  api: 'console.blacklist.sourceApi',
  campaign: 'console.blacklist.sourceCampaign'
}

function sourceLabel(source) {
  return sourceMap[source] ? t(sourceMap[source]) : source
}

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.keyword) params.keyword = query.keyword
    const data = await http.get('/console/blacklist', { params })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

async function submit() {
  const phones = form.phonesText
    .split(/[\n,，;；\s]+/)
    .map((i) => i.trim())
    .filter(Boolean)
  if (!phones.length) return ElMessage.warning('请填写需要退订的手机号')
  saving.value = true
  try {
    const data = await http.post('/console/blacklist', { phones, reason: form.reason })
    ElMessage.success(`已加入黑名单 ${data.created} 个号码`)
    dialog.value = false
    form.phonesText = ''
    form.reason = ''
    query.page = 1
    load()
  } finally {
    saving.value = false
  }
}

async function remove(row) {
  await ElMessageBox.confirm(`确定将 ${row.phone} 移出黑名单吗？移出后该号码可再次接收短信。`, '移出黑名单', { type: 'warning' })
  await http.delete(`/console/blacklist/${row.id}`)
  ElMessage.success('已移出黑名单')
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.blacklist.title') }}</h1>
        <p>{{ t('console.blacklist.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button v-if="can('blacklist:write')" type="primary" @click="dialog = true">
          <el-icon style="margin-right: 4px"><Plus /></el-icon>{{ t('console.blacklist.add') }}
        </el-button>
      </div>
    </div>

    <div class="grid-2" style="margin-bottom: 16px">
      <div class="card">
        <div class="card-head"><h2>{{ t('console.blacklist.rulesTitle') }}</h2></div>
        <div class="card-pad stack">
          <div class="row-between small">
            <span class="muted">{{ t('console.blacklist.statNumbers') }}</span>
            <b>{{ t('console.blacklist.numbersCount', { n: total }) }}</b>
          </div>
          <div class="soft-divider"></div>
          <div class="row-between small">
            <span class="muted">{{ t('console.blacklist.freqWindow') }}</span>
            <span>{{ Number(freqHours) > 0 ? t('console.blacklist.hoursValue', { n: freqHours }) : t('console.blacklist.closed') }}</span>
          </div>
          <div class="row-between small">
            <span class="muted">{{ t('console.blacklist.campaignsLabel') }}</span>
            <span>{{ t('console.blacklist.campaignsValue') }}</span>
          </div>
          <div class="hint-box">
            {{ t('console.blacklist.rulesHint') }}
          </div>
        </div>
      </div>
      <div class="card">
        <div class="card-head"><h2>{{ t('console.blacklist.sourcesTitle') }}</h2></div>
        <div class="card-pad stack">
          <div class="row-between small"><span class="muted">{{ t('console.blacklist.sourceManual') }}</span><span>{{ t('console.blacklist.sourceManualDesc') }}</span></div>
          <div class="row-between small"><span class="muted">{{ t('console.blacklist.sourceMember') }}</span><span>{{ t('console.blacklist.sourceMemberDesc') }}</span></div>
          <div class="row-between small"><span class="muted">{{ t('console.blacklist.sourceApi') }}</span><span>{{ t('console.blacklist.sourceApiDesc') }}</span></div>
          <div class="hint-box">{{ t('console.blacklist.sourcesHint') }}</div>
        </div>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-input
          v-model="query.keyword"
          :placeholder="t('console.campaignDetail.searchPhone')"
          clearable
          style="width: 220px"
          @keyup.enter="query.page = 1; load()"
          @clear="load"
        />
        <div class="grow"></div>
        <span class="small muted">{{ t('console.blacklist.totalCount', { n: total }) }}</span>
      </div>
      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="phone" :label="t('console.campaignDetail.colPhone')" width="150" />
        <el-table-column :label="t('console.blacklist.colSource')" width="120">
          <template #default="{ row }">
            <el-tag size="small" effect="light" type="info">{{ sourceLabel(row.source) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="reason" :label="t('console.blacklist.colReason')" min-width="220" show-overflow-tooltip>
          <template #default="{ row }">{{ row.reason || '-' }}</template>
        </el-table-column>
        <el-table-column prop="created_at" :label="t('console.blacklist.colAddedAt')" width="170" />
        <el-table-column :label="t('common.actions')" width="100" fixed="right">
          <template #default="{ row }">
            <el-button v-if="can('blacklist:write')" link type="danger" @click="remove(row)">{{ t('console.blacklist.remove') }}</el-button>
            <span v-else class="small muted">—</span>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.blacklist.empty') }}</div></template>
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

    <el-dialog v-model="dialog" :title="t('console.blacklist.dialogTitle')" width="520px">
      <el-form label-width="80px">
        <el-form-item :label="t('console.campaignDetail.colPhone')">
          <el-input
            v-model="form.phonesText"
            type="textarea"
            :rows="6"
            :placeholder="t('console.blacklist.phonesPlaceholder')"
          />
        </el-form-item>
        <el-form-item :label="t('console.blacklist.formReason')">
          <el-input v-model="form.reason" :placeholder="t('console.blacklist.reasonPlaceholder')" />
        </el-form-item>
      </el-form>
      <div class="hint-box">{{ t('console.blacklist.dialogHint') }}</div>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="submit">{{ t('console.blacklist.confirmAdd') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

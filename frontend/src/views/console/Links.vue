<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'

const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const totalClicks = ref(0)
const loading = ref(false)
const dialog = ref(false)
const saving = ref(false)
const query = reactive({ page: 1, size: 20, keyword: '' })
const form = reactive({ title: '', target_url: '' })

async function load() {
  loading.value = true
  try {
    const data = await http.get('/console/links', { params: query })
    rows.value = data.items || []
    total.value = data.total || 0
    totalClicks.value = data.total_clicks || 0
  } finally {
    loading.value = false
  }
}

function fullUrl(row) {
  return `${window.location.origin}${row.path}`
}

async function copy(row) {
  try {
    await navigator.clipboard.writeText(fullUrl(row))
    ElMessage.success('短链已复制')
  } catch {
    ElMessage.warning(`请手动复制：${fullUrl(row)}`)
  }
}

function openCreate() {
  form.title = ''
  form.target_url = ''
  dialog.value = true
}

async function save() {
  if (!form.target_url.trim()) {
    ElMessage.warning('请填写目标链接')
    return
  }
  saving.value = true
  try {
    await http.post('/console/links', { title: form.title, target_url: form.target_url })
    ElMessage.success('短链已创建')
    dialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

async function remove(row) {
  await ElMessageBox.confirm('删除后该短链将无法访问，确定删除？', '删除确认', { type: 'warning' })
  await http.delete(`/console/links/${row.id}`)
  ElMessage.success('已删除')
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.links.title') }}</h1>
        <p>{{ t('console.links.subtitle') }}</p>
      </div>
      <el-button type="primary" @click="openCreate">{{ t('console.links.create') }}</el-button>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-input
          v-model="query.keyword"
          :placeholder="t('console.links.searchPlaceholder')"
          clearable
          style="width: 250px"
          @keyup.enter="query.page = 1; load()"
          @clear="load"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <div class="grow"></div>
        <span class="small muted">{{ t('console.links.totalCount', { n: total, clicks: totalClicks }) }}</span>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="title" :label="t('console.links.colTitle')" min-width="150" show-overflow-tooltip />
        <el-table-column :label="t('console.links.colShortUrl')" min-width="260">
          <template #default="{ row }">
            <div class="mono small">{{ fullUrl(row) }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="target_url" :label="t('console.links.colTarget')" min-width="220" show-overflow-tooltip />
        <el-table-column :label="t('console.links.colClicks')" width="100">
          <template #default="{ row }"><b>{{ row.clicks }}</b> {{ t('common.timesUnit') }}</template>
        </el-table-column>
        <el-table-column :label="t('console.links.colLastClick')" width="170">
          <template #default="{ row }">
            <span class="small muted">{{ row.last_click_at || t('console.links.noClick') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="140" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="copy(row)">{{ t('common.copy') }}</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">{{ t('common.delete') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.links.empty') }}</div></template>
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

    <el-dialog v-model="dialog" :title="t('console.links.dialogTitle')" width="520px">
      <el-form label-width="88px">
        <el-form-item :label="t('console.links.formTitle')">
          <el-input v-model="form.title" :placeholder="t('console.links.titlePlaceholder')" maxlength="60" />
        </el-form-item>
        <el-form-item :label="t('console.links.formTarget')" required>
          <el-input v-model="form.target_url" placeholder="https://example.com/activity" />
          <div class="small muted" style="margin-top: 6px">{{ t('console.links.urlHint') }}</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('console.links.submit') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

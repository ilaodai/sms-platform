<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { can } from '../../stores/auth'
import { confirmDanger } from '../../utils/security'

const { t } = useI18n()
// 标签文案走 i18n，value 为后端回收站类型枚举
const tabs = [
  { labelKey: 'console.recycle.tabCampaign', value: 'campaign' },
  { labelKey: 'console.recycle.tabMember', value: 'member' },
  { labelKey: 'console.recycle.tabTemplate', value: 'template' }
]

const type = ref('campaign')
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const query = reactive({ page: 1, size: 20 })

async function load() {
  loading.value = true
  try {
    const data = await http.get('/console/recycle', {
      params: { type: type.value, page: query.page, size: query.size }
    })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function switchType() {
  query.page = 1
  load()
}

async function restore(row) {
  await ElMessageBox.confirm(`确定恢复「${row.name}」吗？恢复后将重新出现在列表中。`, '恢复记录', {
    type: 'warning'
  })
  await http.post(`/console/recycle/${type.value}/${row.id}/restore`)
  ElMessage.success('已恢复')
  load()
}

async function purge(row) {
  await confirmDanger(`彻底删除「${row.name}」后不可恢复，是否继续？`, '删除', '彻底删除')
  await http.delete(`/console/recycle/${type.value}/${row.id}`)
  ElMessage.success('已彻底删除')
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.recycle.title') }}</h1>
        <p>{{ t('console.recycle.subtitle') }}</p>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-tabs v-model="type" @tab-change="switchType">
          <el-tab-pane v-for="tab in tabs" :key="tab.value" :label="t(tab.labelKey)" :name="tab.value" />
        </el-tabs>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column :label="t('console.recycle.colName')" min-width="200">
          <template #default="{ row }">
            <div style="font-weight: 600">{{ row.name }}</div>
            <div v-if="row.phone" class="small muted mono">{{ row.phone }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="summary" :label="t('console.recycle.colSummary')" min-width="260" />
        <el-table-column prop="deleted_at" :label="t('console.recycle.colDeletedAt')" width="170" />
        <el-table-column :label="t('common.actions')" width="180" fixed="right">
          <template #default="{ row }">
            <el-button v-if="can('campaign:write')" link type="primary" @click="restore(row)">{{ t('console.recycle.restore') }}</el-button>
            <el-button v-if="can('campaign:write')" link type="danger" @click="purge(row)">{{ t('console.recycle.purge') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('console.recycle.empty') }}</div></template>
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

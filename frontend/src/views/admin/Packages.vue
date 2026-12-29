<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { money, shortDate } from '../../utils/format'

const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const query = reactive({ page: 1, size: 20, keyword: '' })

const dialog = ref(false)
const saving = ref(false)
const form = reactive({
  id: null,
  name: '',
  sms_count: 10000,
  price: 400,
  valid_days: 365,
  description: '',
  enabled: true
})

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.keyword) params.keyword = query.keyword
    const data = await http.get('/admin/packages', { params })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function openCreate() {
  Object.assign(form, {
    id: null,
    name: '',
    sms_count: 10000,
    price: 400,
    valid_days: 365,
    description: '',
    enabled: true
  })
  dialog.value = true
}

function openEdit(row) {
  Object.assign(form, {
    id: row.id,
    name: row.name,
    sms_count: row.sms_count,
    price: Number(row.price || 0),
    valid_days: row.valid_days,
    description: row.description,
    enabled: Boolean(row.enabled)
  })
  dialog.value = true
}

async function save() {
  if (!form.name.trim()) return ElMessage.warning('请输入套餐名称')
  if (!form.sms_count || Number(form.sms_count) <= 0) return ElMessage.warning('套餐条数必须大于 0')
  if (!form.price || Number(form.price) <= 0) return ElMessage.warning('套餐价格必须大于 0')
  if (!form.valid_days || Number(form.valid_days) <= 0) return ElMessage.warning('有效期天数必须大于 0')
  saving.value = true
  try {
    const payload = {
      name: form.name.trim(),
      sms_count: Number(form.sms_count),
      price: Number(form.price),
      valid_days: Number(form.valid_days),
      description: form.description || '',
      enabled: form.enabled
    }
    if (form.id) await http.put(`/admin/packages/${form.id}`, payload)
    else await http.post('/admin/packages', payload)
    ElMessage.success('已保存')
    dialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

async function toggle(row) {
  await http.put(`/admin/packages/${row.id}`, {
    name: row.name,
    sms_count: row.sms_count,
    price: Number(row.price || 0),
    valid_days: row.valid_days,
    description: row.description,
    enabled: !row.enabled
  })
  ElMessage.success(row.enabled ? '套餐已下架' : '套餐已上架')
  load()
}

async function remove(row) {
  await ElMessageBox.confirm(
    `确定删除套餐「${row.name}」吗？已有企业购买记录时将改为下架停用。`,
    '删除套餐',
    { type: 'warning' }
  )
  const data = await http.delete(`/admin/packages/${row.id}`)
  ElMessage.success(data.message)
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.packages.title') }}</h1>
        <p>{{ t('admin.packages.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button type="primary" @click="openCreate">
          <el-icon style="margin-right: 4px"><Plus /></el-icon>{{ t('admin.packages.create') }}
        </el-button>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-input
          v-model="query.keyword"
          :placeholder="t('admin.packages.searchPlaceholder')"
          clearable
          style="width: 220px"
          @keyup.enter="query.page = 1; load()"
          @clear="load"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <div class="grow"></div>
        <span class="small muted">{{ t('admin.packages.totalCount', { n: total }) }}</span>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="name" :label="t('admin.packages.colName')" min-width="180">
          <template #default="{ row }"><span style="font-weight: 600">{{ row.name }}</span></template>
        </el-table-column>
        <el-table-column :label="t('admin.packages.colCount')" width="110">
          <template #default="{ row }">{{ row.sms_count }} {{ t('common.messagesUnit') }}</template>
        </el-table-column>
        <el-table-column :label="t('admin.packages.colPrice')" width="110">
          <template #default="{ row }"><span class="money">{{ money(row.price) }}</span></template>
        </el-table-column>
        <el-table-column :label="t('admin.packages.colUnitPrice')" width="110">
          <template #default="{ row }">
            {{ row.sms_count ? money(row.price_cent / row.sms_count) : '-' }}
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.packages.colValidDays')" width="100">
          <template #default="{ row }">{{ row.valid_days }} {{ t('common.daysUnit') }}</template>
        </el-table-column>
        <el-table-column prop="description" :label="t('admin.packages.colDesc')" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ row.description || '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('admin.packages.colBuyers')" width="100">
          <template #default="{ row }">{{ row.enterprise_count || 0 }} {{ t('admin.dashboard.companyUnit') }}</template>
        </el-table-column>
        <el-table-column :label="t('admin.packages.colUsed')" width="110">
          <template #default="{ row }">{{ row.used_count || 0 }} {{ t('common.messagesUnit') }}</template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="100">
          <template #default="{ row }">
            <el-switch :model-value="row.enabled" :aria-label="`${row.name} ${t('common.enable')}`" @change="toggle(row)" />
          </template>
        </el-table-column>
        <el-table-column :label="t('common.createdAt')" width="150">
          <template #default="{ row }">{{ shortDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="130" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEdit(row)">{{ t('common.edit') }}</el-button>
            <el-button link type="danger" @click="remove(row)">{{ t('common.delete') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('admin.packages.empty') }}</div></template>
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

    <el-dialog v-model="dialog" :title="form.id ? t('admin.packages.editTitle') : t('admin.packages.createTitle')" width="520px">
      <el-form label-width="100px">
        <el-form-item :label="t('admin.packages.colName')">
          <el-input v-model="form.name" maxlength="60" :placeholder="t('admin.packages.namePlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('admin.packages.formCount')">
          <el-input v-model.number="form.sms_count" type="number">
            <template #append>{{ t('common.messagesUnit') }}</template>
          </el-input>
        </el-form-item>
        <el-form-item :label="t('admin.packages.formPrice')">
          <el-input v-model.number="form.price" type="number">
            <template #append>{{ t('common.yuanUnit') }}</template>
          </el-input>
        </el-form-item>
        <el-form-item :label="t('admin.packages.formValidDays')">
          <el-input v-model.number="form.valid_days" type="number">
            <template #append>{{ t('common.daysUnit') }}</template>
          </el-input>
        </el-form-item>
        <el-form-item :label="t('admin.packages.formDesc')">
          <el-input
            v-model="form.description"
            type="textarea"
            :rows="2"
            maxlength="200"
            :placeholder="t('admin.packages.descPlaceholder')"
          />
        </el-form-item>
        <el-form-item :label="t('common.enable')">
          <el-switch v-model="form.enabled" :aria-label="t('common.enable')" />
        </el-form-item>
      </el-form>
      <div class="hint-box">
        {{ t('admin.packages.hint') }}
      </div>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { shortDate } from '../../utils/format'

const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const query = reactive({ page: 1, size: 50, keyword: '', level: '', category: '' })

const dialog = ref(false)
const saving = ref(false)
const form = reactive({ id: null, word: '', level: 'block', category: '', enabled: true })

const importDialog = ref(false)
const importForm = reactive({ words: '', level: 'block', category: '', loading: false })

// 词库分类：提交给后端的是中文值，展示时按当前语言映射
const categories = ['广告', '金融', '医疗', '其他']
const categoryKeys = {
  广告: 'admin.words.categoryAd',
  金融: 'admin.words.categoryFinance',
  医疗: 'admin.words.categoryMedical',
  其他: 'admin.words.categoryOther'
}

function categoryLabel(value) {
  if (!value) return t('admin.words.categoryEmpty')
  const key = categoryKeys[value]
  return key ? t(key) : value
}

async function load() {
  loading.value = true
  try {
    const params = { page: query.page, size: query.size }
    if (query.keyword) params.keyword = query.keyword
    if (query.level) params.level = query.level
    if (query.category) params.category = query.category
    const data = await http.get('/admin/sensitive-words', { params })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function openCreate() {
  Object.assign(form, { id: null, word: '', level: 'block', category: '', enabled: true })
  dialog.value = true
}

function openEdit(row) {
  Object.assign(form, row)
  dialog.value = true
}

async function save() {
  if (!form.word.trim()) return ElMessage.warning('请输入敏感词')
  saving.value = true
  try {
    if (form.id) await http.put(`/admin/sensitive-words/${form.id}`, form)
    else await http.post('/admin/sensitive-words', form)
    ElMessage.success('已保存')
    dialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

async function toggle(row) {
  await http.put(`/admin/sensitive-words/${row.id}`, { ...row, enabled: !row.enabled })
  load()
}

async function remove(row) {
  await ElMessageBox.confirm(`确定删除敏感词「${row.word}」吗？`, '删除', { type: 'warning' })
  await http.delete(`/admin/sensitive-words/${row.id}`)
  ElMessage.success('已删除')
  load()
}

async function submitImport() {
  if (!importForm.words.trim()) return ElMessage.warning('请输入要导入的敏感词')
  importForm.loading = true
  try {
    const data = await http.post('/admin/sensitive-words/import', {
      words: importForm.words,
      level: importForm.level,
      category: importForm.category
    })
    ElMessage.success(`新增 ${data.created} 个敏感词`)
    importDialog.value = false
    importForm.words = ''
    load()
  } finally {
    importForm.loading = false
  }
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('admin.words.title') }}</h1>
        <p>{{ t('admin.words.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button @click="importDialog = true"><el-icon style="margin-right: 4px"><Upload /></el-icon>{{ t('admin.words.importWords') }}</el-button>
        <el-button type="primary" @click="openCreate"><el-icon style="margin-right: 4px"><Plus /></el-icon>{{ t('admin.words.create') }}</el-button>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-input
          v-model="query.keyword"
          :placeholder="t('admin.words.searchPlaceholder')"
          clearable
          style="width: 200px"
          @keyup.enter="query.page = 1; load()"
          @clear="load"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-select v-model="query.level" :aria-label="t('admin.words.colLevel')" :placeholder="t('admin.words.allLevels')" clearable style="width: 140px" @change="query.page = 1; load()">
          <el-option :label="t('status.sensitiveWord.block')" value="block" />
          <el-option :label="t('status.sensitiveWord.warn')" value="warn" />
        </el-select>
        <el-select v-model="query.category" :aria-label="t('admin.words.colCategory')" :placeholder="t('admin.words.allCategories')" clearable style="width: 150px" @change="query.page = 1; load()">
          <el-option v-for="item in categories" :key="item" :label="categoryLabel(item)" :value="item" />
        </el-select>
        <div class="grow"></div>
        <span class="small muted">{{ t('admin.words.totalCount', { n: total }) }}</span>
      </div>

      <el-table v-loading="loading" :data="rows" style="width: 100%">
        <el-table-column prop="word" :label="t('admin.words.colWord')" min-width="180">
          <template #default="{ row }"><span style="font-weight: 600">{{ row.word }}</span></template>
        </el-table-column>
        <el-table-column :label="t('admin.words.colLevel')" width="120">
          <template #default="{ row }">
            <el-tag :type="row.level === 'block' ? 'danger' : 'warning'" size="small" effect="light">
              {{ row.level === 'block' ? t('status.sensitiveWord.block') : t('status.sensitiveWord.warn') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.words.colCategory')" width="130">
          <template #default="{ row }">
            <span :class="{ muted: !row.category }">{{ categoryLabel(row.category) }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.status')" width="120">
          <template #default="{ row }">
            <el-switch :model-value="row.enabled" :aria-label="`${row.word} ${t('common.enable')}`" @change="toggle(row)" />
          </template>
        </el-table-column>
        <el-table-column :label="t('common.createdAt')" width="170">
          <template #default="{ row }">{{ shortDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="130">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEdit(row)">{{ t('common.edit') }}</el-button>
            <el-button link type="danger" @click="remove(row)">{{ t('common.delete') }}</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">{{ t('admin.words.empty') }}</div></template>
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

    <el-dialog v-model="dialog" :title="form.id ? t('admin.words.editTitle') : t('admin.words.createTitle')" width="420px">
      <el-form label-width="80px">
        <el-form-item :label="t('admin.words.formWord')">
          <el-input v-model="form.word" :placeholder="t('admin.words.wordPlaceholder')" maxlength="30" />
        </el-form-item>
        <el-form-item :label="t('admin.words.formLevel')">
          <el-radio-group v-model="form.level">
            <el-radio value="block">{{ t('status.sensitiveWord.block') }}</el-radio>
            <el-radio value="warn">{{ t('status.sensitiveWord.warn') }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="t('admin.words.formCategory')">
          <el-select v-model="form.category" :placeholder="t('admin.words.categoryEmpty')" clearable style="width: 100%">
            <el-option v-for="item in categories" :key="item" :label="categoryLabel(item)" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('common.enable')">
          <el-switch v-model="form.enabled" :aria-label="t('common.enable')" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="importDialog" :title="t('admin.words.importTitle')" width="480px">
      <el-form label-width="80px">
        <el-form-item :label="t('admin.words.formWord')">
          <el-input v-model="importForm.words" type="textarea" :rows="6" :placeholder="t('admin.words.importPlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('admin.words.formLevel')">
          <el-radio-group v-model="importForm.level">
            <el-radio value="block">{{ t('status.sensitiveWord.block') }}</el-radio>
            <el-radio value="warn">{{ t('status.sensitiveWord.warn') }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="t('admin.words.formCategory')">
          <el-select v-model="importForm.category" :placeholder="t('admin.words.categoryEmpty')" clearable style="width: 100%">
            <el-option v-for="item in categories" :key="item" :label="categoryLabel(item)" :value="item" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="importDialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="importForm.loading" @click="submitImport">{{ t('admin.words.startImport') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

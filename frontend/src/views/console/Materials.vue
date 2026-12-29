<script setup>
import { onMounted, onUnmounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'
import { can } from '../../stores/auth'

const { t } = useI18n()
const rows = ref([])
const total = ref(0)
const loading = ref(false)
// 类型筛选：空字符串表示全部，与后端 type 参数一致
const query = reactive({ page: 1, size: 24, type: '', keyword: '' })

// 图片缩略图：文件接口需要 Bearer 鉴权，浏览器 img 无法带令牌，
// 因此统一用 axios 取回 blob 再转成本地 objectURL 渲染
const thumbs = reactive({})
// 素材类型文案走 i18n，value 为后端 type 枚举
const typeLabels = {
  text: 'console.materials.typeText',
  link: 'console.materials.typeLink',
  image: 'console.materials.typeImage'
}
const filters = [
  { value: '', labelKey: 'console.materials.filterAll' },
  { value: 'text', labelKey: 'console.materials.typeText' },
  { value: 'link', labelKey: 'console.materials.typeLink' },
  { value: 'image', labelKey: 'console.materials.typeImage' }
]

function typeLabel(type) {
  return typeLabels[type] ? t(typeLabels[type]) : type
}

const dialog = ref(false)
const uploadDialog = ref(false)
const saving = ref(false)
const uploading = ref(false)
const form = reactive({ id: null, type: 'text', name: '', content: '' })
const uploadName = ref('')
const MAX_IMAGE_BYTES = 2 * 1024 * 1024
const ALLOWED_IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/gif', 'image/webp']

const isImageEdit = () => form.type === 'image'

async function loadThumb(item) {
  if (thumbs[item.id]) return
  try {
    const blob = await http.get(`/console/materials/${item.id}/file`, { responseType: 'blob' })
    thumbs[item.id] = URL.createObjectURL(blob)
  } catch {
    /* 缩略图加载失败时卡片留空，不影响其它操作 */
  }
}

async function load() {
  loading.value = true
  try {
    const data = await http.get('/console/materials', { params: query })
    rows.value = data.items || []
    total.value = data.total || 0
    rows.value.filter((item) => item.type === 'image').forEach(loadThumb)
  } finally {
    loading.value = false
  }
}

function reload() {
  query.page = 1
  load()
}

function copyText(text, tip = '已复制到剪贴板') {
  navigator.clipboard
    .writeText(text)
    .then(() => ElMessage.success(tip))
    .catch(() => ElMessage.warning(`请手动复制：${text}`))
}

function imageUrl(row) {
  return `${window.location.origin}/api/console/materials/${row.id}/file`
}

function formatSize(bytes) {
  if (!bytes) return '0 KB'
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(2)} MB` : `${Math.round(bytes / 1024)} KB`
}

function openCreate(type) {
  // 图片走独立的上传弹窗，文案与链接共用表单弹窗
  if (type === 'image') {
    uploadName.value = ''
    uploadDialog.value = true
    return
  }
  Object.assign(form, { id: null, type, name: '', content: '' })
  dialog.value = true
}

function openEdit(row) {
  Object.assign(form, { id: row.id, type: row.type, name: row.name, content: row.content })
  dialog.value = true
}

async function save() {
  if (!form.name.trim()) return ElMessage.warning('请填写素材名称')
  if (!isImageEdit()) {
    if (!form.content.trim()) return ElMessage.warning('请填写素材内容')
    if (form.type === 'link' && !/^https?:\/\//.test(form.content.trim())) {
      return ElMessage.warning('链接需以 http:// 或 https:// 开头')
    }
  }
  saving.value = true
  try {
    const payload = { name: form.name, content: isImageEdit() ? '' : form.content }
    if (form.id) await http.put(`/console/materials/${form.id}`, payload)
    else await http.post(`/console/materials/${form.type}`, payload)
    ElMessage.success(form.id ? '素材已更新' : '素材已创建')
    dialog.value = false
    load()
  } finally {
    saving.value = false
  }
}

function beforeUpload(file) {
  if (!ALLOWED_IMAGE_TYPES.includes(file.type)) {
    ElMessage.warning('仅支持 jpg、png、gif、webp 格式的图片')
    return false
  }
  if (file.size > MAX_IMAGE_BYTES) {
    ElMessage.warning('图片不能超过 2MB，请压缩后再上传')
    return false
  }
  return true
}

// 自定义上传：走项目统一的 axios 实例，自动带上登录令牌
async function doUpload(options) {
  const data = new FormData()
  data.append('file', options.file)
  if (uploadName.value.trim()) data.append('name', uploadName.value.trim())
  uploading.value = true
  try {
    await http.post('/console/materials/image', data)
    ElMessage.success('图片已上传')
    uploadDialog.value = false
    uploadName.value = ''
    reload()
  } finally {
    uploading.value = false
  }
}

async function remove(row) {
  await ElMessageBox.confirm(`确定删除${typeLabel(row.type)}「${row.name}」吗？`, '删除素材', { type: 'warning' })
  await http.delete(`/console/materials/${row.id}`)
  ElMessage.success('已删除')
  load()
}

onMounted(load)

onUnmounted(() => {
  Object.values(thumbs).forEach((url) => URL.revokeObjectURL(url))
})
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>{{ t('console.materials.title') }}</h1>
        <p>{{ t('console.materials.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-dropdown v-if="can('template:write')" trigger="click" @command="openCreate">
          <el-button type="primary">{{ t('console.materials.newMaterial') }}<el-icon style="margin-left: 4px"><ArrowDown /></el-icon></el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="text">{{ t('console.materials.newText') }}</el-dropdown-item>
              <el-dropdown-item command="link">{{ t('console.materials.newLink') }}</el-dropdown-item>
              <el-dropdown-item command="image">{{ t('console.materials.uploadImage') }}</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <el-radio-group v-model="query.type" size="small" @change="reload">
          <el-radio-button v-for="item in filters" :key="item.value" :value="item.value">{{ t(item.labelKey) }}</el-radio-button>
        </el-radio-group>
        <el-input
          v-model="query.keyword"
          :placeholder="t('console.materials.searchPlaceholder')"
          clearable
          style="width: 240px"
          @keyup.enter="reload"
          @clear="reload"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <div class="grow"></div>
        <span class="small muted">{{ t('console.materials.totalCount', { n: total }) }}</span>
      </div>

      <div v-loading="loading" class="material-wrap">
        <div v-if="rows.length" class="material-grid">
          <div v-for="row in rows" :key="row.id" class="material-card">
            <template v-if="row.type === 'image'">
              <el-image
                class="material-thumb"
                :src="thumbs[row.id]"
                :preview-src-list="thumbs[row.id] ? [thumbs[row.id]] : []"
                fit="cover"
                preview-teleported
                hide-on-click-modal
              >
                <template #error><div class="thumb-empty">{{ t('console.materials.loading') }}</div></template>
              </el-image>
              <div class="material-body">
                <div class="material-name">{{ row.name }}</div>
                <div class="small muted">{{ t('console.materials.imageMeta', { size: formatSize(row.size_bytes) }) }}</div>
                <div class="material-actions">
                  <el-button link type="primary" size="small" @click="copyText(imageUrl(row), '图片链接已复制')">{{ t('console.materials.copyLink') }}</el-button>
                  <template v-if="can('template:write')">
                    <el-button link type="primary" size="small" @click="openEdit(row)">{{ t('console.materials.rename') }}</el-button>
                    <el-button link type="danger" size="small" @click="remove(row)">{{ t('common.delete') }}</el-button>
                  </template>
                </div>
              </div>
            </template>
            <template v-else>
              <div class="material-body">
                <div class="row" style="gap: 6px; align-items: center">
                  <span class="chip" :class="{ blue: row.type === 'link' }">{{ typeLabel(row.type) }}</span>
                  <span class="material-name">{{ row.name }}</span>
                </div>
                <div class="material-preview" :class="{ mono: row.type === 'link' }">{{ row.content }}</div>
                <div class="material-actions">
                  <el-button link type="primary" size="small" @click="copyText(row.content, '内容已复制')">{{ t('common.copy') }}</el-button>
                  <template v-if="can('template:write')">
                    <el-button link type="primary" size="small" @click="openEdit(row)">{{ t('common.edit') }}</el-button>
                    <el-button link type="danger" size="small" @click="remove(row)">{{ t('common.delete') }}</el-button>
                  </template>
                  <span class="small muted" style="margin-left: auto">{{ row.created_at }}</span>
                </div>
              </div>
            </template>
          </div>
        </div>
        <div v-else-if="!loading" class="empty">
          {{ t('console.materials.empty') }}
        </div>
      </div>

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

    <el-dialog v-model="dialog" :title="form.id ? t('console.materials.editTitle') : form.type === 'link' ? t('console.materials.createLinkTitle') : t('console.materials.createTextTitle')" width="520px">
      <el-form label-width="80px">
        <el-form-item :label="t('console.materials.formName')" required>
          <el-input v-model="form.name" :placeholder="t('console.materials.namePlaceholder')" maxlength="60" show-word-limit />
        </el-form-item>
        <el-form-item v-if="!isImageEdit()" :label="form.type === 'link' ? t('console.materials.formLink') : t('console.materials.formContent')" required>
          <el-input
            v-model="form.content"
            :type="form.type === 'link' ? 'text' : 'textarea'"
            :rows="5"
            :placeholder="form.type === 'link' ? t('console.materials.linkPlaceholder') : t('console.materials.contentPlaceholder')"
            maxlength="500"
            show-word-limit
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="uploadDialog" :title="t('console.materials.uploadDialogTitle')" width="520px">
      <el-form label-width="80px">
        <el-form-item :label="t('console.materials.formName')">
          <el-input v-model="uploadName" :placeholder="t('console.materials.uploadNamePlaceholder')" maxlength="60" show-word-limit />
        </el-form-item>
      </el-form>
      <el-upload
        drag
        :show-file-list="false"
        :before-upload="beforeUpload"
        :http-request="doUpload"
        accept="image/jpeg,image/png,image/gif,image/webp"
        style="width: 100%"
      >
        <div class="upload-area" v-loading="uploading">
          <el-icon style="font-size: 30px; color: var(--brand)"><UploadFilled /></el-icon>
          <div style="margin-top: 8px">{{ t('console.materials.uploadArea') }}</div>
          <div class="small muted" style="margin-top: 6px">{{ t('console.materials.uploadHint') }}</div>
        </div>
      </el-upload>
      <template #footer>
        <el-button @click="uploadDialog = false">{{ t('common.close') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.material-wrap {
  padding: 4px 16px 16px;
  min-height: 140px;
}

.material-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 14px;
}

.material-card {
  display: flex;
  flex-direction: column;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: #fff;
  overflow: hidden;
  transition: box-shadow 0.15s, border-color 0.15s;
}

.material-card:hover {
  border-color: #b9cdf5;
  box-shadow: 0 6px 18px rgba(37, 99, 235, 0.08);
}

.material-thumb {
  width: 100%;
  height: 140px;
  background: #f4f6fa;
  cursor: zoom-in;
}

.thumb-empty {
  height: 140px;
  display: grid;
  place-items: center;
  color: var(--muted);
  font-size: 12px;
}

.material-body {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px 14px;
  flex: 1;
}

.material-name {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--ink);
  word-break: break-all;
}

.material-preview {
  font-size: 12.8px;
  line-height: 1.7;
  color: #3a4a61;
  word-break: break-all;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.material-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: auto;
  padding-top: 6px;
  border-top: 1px dashed var(--line);
}

.upload-area {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 22px 12px;
}
</style>

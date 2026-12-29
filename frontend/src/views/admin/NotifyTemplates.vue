<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../../api'

const { t } = useI18n()
const loading = ref(false)
const saving = ref(false)
const previewing = ref(false)
const scenes = ref([])
const placeholders = ref([])
const activeScene = ref('alert')
const activeChannel = ref('email')

const form = reactive({
  id: null,
  subject: '',
  body: '',
  enabled: true,
  is_default: true,
  updated_at: null
})

const previewVisible = ref(false)
const preview = reactive({ subject: '', body: '' })

const currentScene = computed(() => scenes.value.find((item) => item.scene === activeScene.value))
const channels = computed(() => currentScene.value?.channels || [])
const current = computed(() => channels.value.find((item) => item.channel === activeChannel.value))
const sceneSummary = (scene) => (scene.channels || []).filter((item) => !item.is_default).length

function applyCurrent() {
  const item = current.value
  if (!item) return
  Object.assign(form, {
    id: item.id,
    subject: item.subject,
    body: item.body,
    enabled: item.enabled,
    is_default: item.is_default,
    updated_at: item.updated_at
  })
}

async function load() {
  loading.value = true
  try {
    const data = await http.get('/admin/notify-templates')
    scenes.value = data.scenes || []
    placeholders.value = data.placeholders || []
    if (!scenes.value.some((item) => item.scene === activeScene.value)) {
      activeScene.value = scenes.value[0]?.scene || ''
    }
    if (!channels.value.some((item) => item.channel === activeChannel.value)) {
      activeChannel.value = channels.value[0]?.channel || ''
    }
    applyCurrent()
  } finally {
    loading.value = false
  }
}

function switchScene(scene) {
  activeScene.value = scene.scene
  activeChannel.value = scene.channels?.[0]?.channel || 'email'
}

async function save() {
  if (!form.id) return ElMessage.warning('模板尚未初始化，请重启后端写入默认模板')
  if (!form.subject.trim()) return ElMessage.warning('请填写模板主题')
  saving.value = true
  try {
    await http.put(`/admin/notify-templates/${form.id}`, {
      subject: form.subject,
      body: form.body,
      enabled: form.enabled
    })
    ElMessage.success('通知模板已保存')
    await load()
  } finally {
    saving.value = false
  }
}

async function restore() {
  if (!form.id) return ElMessage.warning('模板尚未初始化，请重启后端写入默认模板')
  await ElMessageBox.confirm('恢复后将覆盖当前主题与正文，确定恢复为内置默认文案吗？', '恢复默认', {
    type: 'warning'
  })
  saving.value = true
  try {
    await http.post(`/admin/notify-templates/${form.id}/reset`)
    ElMessage.success('已恢复内置默认文案')
    await load()
  } finally {
    saving.value = false
  }
}

async function openPreview() {
  previewing.value = true
  try {
    const data = await http.post('/admin/notify-templates/preview', {
      scene: activeScene.value,
      channel: activeChannel.value,
      subject: form.subject,
      body: form.body
    })
    preview.subject = data.subject
    preview.body = data.body
    previewVisible.value = true
  } finally {
    previewing.value = false
  }
}

// 切换场景 / 渠道或重新加载后，把当前模板内容同步到编辑区
watch([current, () => scenes.value.length], () => applyCurrent())

onMounted(load)
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h1>{{ t('admin.notifyTemplates.title') }}</h1>
        <p>{{ t('admin.notifyTemplates.subtitle') }}</p>
      </div>
    </div>

    <div style="display: grid; grid-template-columns: 240px minmax(0, 1fr); gap: 16px; align-items: start">
      <div class="card">
        <div class="card-head"><h2>{{ t('admin.notifyTemplates.scenesTitle') }}</h2></div>
        <div class="card-pad stack">
          <div
            v-for="scene in scenes"
            :key="scene.scene"
            class="scene-item"
            :class="{ active: scene.scene === activeScene }"
            @click="switchScene(scene)"
          >
            <div class="row-between">
              <b>{{ scene.label }}</b>
              <el-tag v-if="sceneSummary(scene)" size="small" effect="light" type="warning">
                {{ t('admin.notifyTemplates.modified', { n: sceneSummary(scene) }) }}
              </el-tag>
            </div>
            <div class="small muted">{{ scene.channels.map((item) => item.channel_label).join(' / ') }}</div>
          </div>
        </div>
      </div>

      <div class="card" v-if="current">
        <div class="card-head">
          <h2>{{ currentScene.label }}</h2>
          <span class="sub">{{ current.channel_label }}</span>
          <div class="actions">
            <el-tag v-if="form.is_default" size="small" effect="plain">{{ t('admin.notifyTemplates.builtinDefault') }}</el-tag>
            <el-tag v-else size="small" effect="light" type="success">{{ t('admin.notifyTemplates.customized') }}</el-tag>
          </div>
        </div>
        <div class="card-pad stack">
          <el-tabs v-model="activeChannel">
            <el-tab-pane v-for="channel in channels" :key="channel.channel" :label="channel.channel_label" :name="channel.channel" />
          </el-tabs>

          <el-form label-width="72px">
            <el-form-item :label="t('admin.notifyTemplates.formEnabled')">
              <div class="row">
                <el-switch v-model="form.enabled" />
                <span class="small muted">{{ t('admin.notifyTemplates.enabledHint') }}</span>
              </div>
            </el-form-item>
            <el-form-item :label="t('admin.notifyTemplates.formSubject')">
              <el-input v-model="form.subject" maxlength="120" show-word-limit :placeholder="t('admin.notifyTemplates.subjectPlaceholder')" />
            </el-form-item>
            <el-form-item :label="t('admin.notifyTemplates.formBody')">
              <el-input
                v-model="form.body"
                type="textarea"
                :rows="10"
                :placeholder="t('admin.notifyTemplates.bodyPlaceholder')"
              />
            </el-form-item>
          </el-form>

          <div class="hint-box">
            <div class="row wrap" style="gap: 6px">
              <span>{{ t('admin.notifyTemplates.placeholdersTitle') }}</span>
              <span v-for="item in placeholders" :key="item.key" class="chip">
                {{ '{' + item.key + '}' }} {{ item.label }}
              </span>
            </div>
            <div style="margin-top: 6px">
              {{ t('admin.notifyTemplates.placeholderHint') }}
            </div>
            <div v-if="form.updated_at" style="margin-top: 6px">{{ t('admin.notifyTemplates.updatedAt', { time: form.updated_at }) }}</div>
          </div>

          <div class="row" style="justify-content: flex-end">
            <el-button :loading="previewing" @click="openPreview">
              <el-icon style="margin-right: 4px"><View /></el-icon>{{ t('admin.notifyTemplates.preview') }}
            </el-button>
            <el-button @click="restore">
              <el-icon style="margin-right: 4px"><RefreshLeft /></el-icon>{{ t('admin.notifyTemplates.restore') }}
            </el-button>
            <el-button type="primary" :loading="saving" @click="save">{{ t('admin.notifyTemplates.save') }}</el-button>
          </div>
        </div>
      </div>

      <div class="card" v-else>
        <div class="empty">{{ t('admin.notifyTemplates.empty') }}</div>
      </div>
    </div>

    <el-dialog v-model="previewVisible" :title="t('admin.notifyTemplates.previewTitle')" width="560px">
      <div class="stack">
        <div>
          <div class="small muted">{{ t('admin.notifyTemplates.previewSubject') }}</div>
          <div style="font-weight: 600; margin-top: 4px">{{ preview.subject }}</div>
        </div>
        <div class="soft-divider" style="margin: 4px 0"></div>
        <div>
          <div class="small muted">{{ t('admin.notifyTemplates.previewBody') }}</div>
          <pre class="preview-body">{{ preview.body }}</pre>
        </div>
        <div class="small muted">{{ t('admin.notifyTemplates.previewHint') }}</div>
      </div>
      <template #footer>
        <el-button type="primary" @click="previewVisible = false">{{ t('common.close') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.scene-item {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px;
  cursor: pointer;
  transition: all 0.15s ease;
}
.scene-item:hover {
  border-color: #cfdefa;
  background: #f7faff;
}
.scene-item.active {
  border-color: var(--brand);
  background: var(--brand-soft);
}
.preview-body {
  margin: 6px 0 0;
  padding: 12px 14px;
  background: #f7faff;
  border: 1px solid var(--line);
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
}
</style>

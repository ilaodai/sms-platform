<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import http from '../../api'
import { auditStatus, auditStatusKeys, statusOf } from '../../utils/format'

const router = useRouter()
const { t } = useI18n()

const content = ref('')
const checking = ref(false)
const result = ref(null)
const loading = ref(false)
const overview = ref({ items: [], stats: { template_total: 0, risk_templates: 0, block_words: 0, warn_words: 0 } })
let timer = null

const stats = computed(() => overview.value.stats || {})

// 实时检测：输入停止 400ms 后自动请求，也可手动点击「立即检测」
function onInput() {
  clearTimeout(timer)
  if (!content.value.trim()) {
    result.value = null
    return
  }
  timer = setTimeout(runCheck, 400)
}

async function runCheck() {
  clearTimeout(timer)
  if (!content.value.trim()) {
    result.value = null
    return
  }
  checking.value = true
  try {
    result.value = await http.post('/console/compliance/check', { content: content.value }, { silent: true })
  } catch {
    result.value = null
  } finally {
    checking.value = false
  }
}

function clearContent() {
  content.value = ''
  result.value = null
}

async function loadOverview() {
  loading.value = true
  try {
    overview.value = await http.get('/console/compliance/overview')
  } finally {
    loading.value = false
  }
}

function goTemplate() {
  router.push('/console/templates')
}

function riskText(row) {
  if (row.block_count) return `拦截 ${row.block_count} 个`
  if (row.warn_count) return `提醒 ${row.warn_count} 个`
  return '无'
}

function riskType(row) {
  if (row.block_count) return 'danger'
  if (row.warn_count) return 'warning'
  return 'success'
}

onMounted(loadOverview)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>内容合规</h1>
        <p>发送前先自查：拦截级敏感词会拒绝提交，提醒级敏感词仅提示不阻断</p>
      </div>
      <div class="actions">
        <el-button :loading="loading" @click="loadOverview">刷新清单</el-button>
      </div>
    </div>

    <section class="card" style="margin-bottom: 16px">
      <div class="card-head">
        <h2>内容检测</h2>
        <div class="actions">
          <el-button @click="clearContent">清空</el-button>
          <el-button type="primary" :loading="checking" @click="runCheck">立即检测</el-button>
        </div>
      </div>
      <div class="card-pad">
        <el-input
          v-model="content"
          type="textarea"
          :rows="5"
          maxlength="500"
          show-word-limit
          placeholder="粘贴或输入短信内容，系统会按词库级别实时检测"
          @input="onInput"
        />

        <div v-if="result" class="check-result">
          <div class="row wrap" style="gap: 8px; align-items: center">
            <el-tag :type="result.ok ? 'success' : 'danger'" effect="dark" size="small">
              {{ result.ok ? '校验通过' : '存在拦截级敏感词' }}
            </el-tag>
            <span class="small muted">
              拦截级 {{ result.blocked.length }} 个 · 提醒级 {{ result.warned.length }} 个
            </span>
          </div>

          <div v-if="result.blocked.length" class="hit-row">
            <span class="small muted">拦截级：</span>
            <el-tag v-for="item in result.blocked" :key="`b-${item.word}`" type="danger" size="small" effect="light">
              {{ item.word }}<template v-if="item.category"> · {{ item.category }}</template>
            </el-tag>
          </div>

          <div v-if="result.warned.length" class="hit-row">
            <span class="small muted">提醒级：</span>
            <el-tag v-for="item in result.warned" :key="`w-${item.word}`" type="warning" size="small" effect="light">
              {{ item.word }}<template v-if="item.category"> · {{ item.category }}</template>
            </el-tag>
          </div>

          <div v-if="result.suggestion" class="hint-box" style="margin-top: 10px">{{ result.suggestion }}</div>
          <div v-else-if="result.ok" class="hint-box" style="margin-top: 10px">未命中敏感词，可以放心提交。</div>
        </div>
        <div v-else class="small muted" style="margin-top: 10px">
          词库共 {{ stats.block_words || 0 }} 个拦截词、{{ stats.warn_words || 0 }} 个提醒词，检测结果仅用于发送前自查。
        </div>
      </div>
    </section>

    <div class="grid-2" style="margin-bottom: 16px">
      <div class="card">
        <div class="card-head"><h2>模板统计</h2></div>
        <div class="card-pad stack">
          <div class="row-between small"><span class="muted">模板总数</span><b>{{ stats.template_total || 0 }}</b></div>
          <div class="row-between small"><span class="muted">含风险模板数</span><b style="color: var(--warn-text)">{{ stats.risk_templates || 0 }}</b></div>
          <div class="hint-box">含风险指当前内容命中拦截级或提醒级敏感词的模板数量，建议逐条自查后重新提交审核。</div>
        </div>
      </div>
      <div class="card">
        <div class="card-head"><h2>词库分级</h2></div>
        <div class="card-pad stack">
          <div class="row-between small"><span class="muted">拦截级词条</span><b>{{ stats.block_words || 0 }}</b></div>
          <div class="row-between small"><span class="muted">提醒级词条</span><b>{{ stats.warn_words || 0 }}</b></div>
          <div class="hint-box">词库由平台管理员维护，提醒级词条不会阻断提交，但可能影响审核通过率。</div>
        </div>
      </div>
    </div>

    <div class="table-card">
      <div class="table-toolbar">
        <h2 style="margin: 0; font-size: 15px">模板报备清单</h2>
        <div class="grow"></div>
        <span class="small muted">共 {{ stats.template_total || 0 }} 个模板</span>
      </div>

      <el-table v-loading="loading" :data="overview.items" style="width: 100%">
        <el-table-column label="模板" min-width="220">
          <template #default="{ row }">
            <div style="font-weight: 600">{{ row.title }}</div>
            <div class="small muted">{{ row.category || '未分类' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="statusOf(auditStatus, row.status, auditStatusKeys, t).type" size="small" effect="light">
              {{ statusOf(auditStatus, row.status, auditStatusKeys, t).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="最近检查时间" width="170">
          <template #default="{ row }">{{ row.checked_at || '-' }}</template>
        </el-table-column>
        <el-table-column label="风险" width="200">
          <template #default="{ row }">
            <el-tag :type="riskType(row)" size="small" effect="light">{{ riskText(row) }}</el-tag>
            <div v-if="row.blocked_words?.length || row.warned_words?.length" class="small muted" style="margin-top: 4px">
              {{ [...row.blocked_words, ...row.warned_words].join('、') }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="110" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="goTemplate(row)">去修改</el-button>
          </template>
        </el-table-column>
        <template #empty><div class="empty">暂无短信模板</div></template>
      </el-table>
    </div>
  </div>
</template>

<style scoped>
.check-result {
  margin-top: 12px;
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--panel-bg-soft);
}

.hit-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
}
</style>

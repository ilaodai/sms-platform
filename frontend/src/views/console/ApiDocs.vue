<script setup>
import { computed, h, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { useRouter } from 'vue-router'
import http from '../../api'

const { t } = useI18n()
const router = useRouter()
const docs = ref(null)
const loading = ref(false)
const active = ref('auth')

const fmt = (value) => JSON.stringify(value, null, 2)

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text || '')
    ElMessage.success('已复制到剪贴板')
  } catch {
    ElMessage.warning('当前浏览器不支持自动复制，请手动选择复制')
  }
}

// 代码块：右上角带复制按钮，统一等宽浅色样式
const CodeBlock = ({ label, code }) =>
  h('div', { class: 'code-wrap' }, [
    h('div', { class: 'code-head' }, [
      h('span', { class: 'code-label' }, label),
      h('button', { class: 'copy-btn', type: 'button', onClick: () => copy(code) }, t('common.copy'))
    ]),
    h('pre', { class: 'code-block' }, code)
  ])

const auth = computed(() => docs.value?.auth || {})
const baseUrl = computed(() => docs.value?.base_url || '')
const authHeader = computed(() => `X-Api-Key: ${auth.value.example || 'access_key_here'}`)
const quota = computed(() => docs.value?.notes?.quota || {})
const retry = computed(() => docs.value?.notes?.retry || [])
const tips = computed(() => docs.value?.notes?.tips || [])
const errorCodes = computed(() => docs.value?.notes?.error_codes || [])

const curlSample = computed(
  () => `curl ${baseUrl.value}/balance \\
  -H "${auth.value.example || 'access_key_here'}"`
)

const sections = computed(() => {
  if (!docs.value) return []
  const endpoints = docs.value.endpoints || []
  const find = (key) => endpoints.find((item) => item.key === key)
  const blocksOf = (endpoint) => {
    const list = []
    if (endpoint.request_example) list.push({ label: t('console.apiDocs.requestSample'), code: fmt(endpoint.request_example) })
    list.push({ label: t('console.apiDocs.responseSample'), code: fmt(endpoint.response_example) })
    return list
  }
  const toSub = (endpoint) => ({
    method: endpoint.method,
    path: endpoint.path,
    title: endpoint.title,
    desc: endpoint.description,
    blocks: blocksOf(endpoint),
    responseFields: endpoint.response_fields || [],
    errors: endpoint.errors || []
  })
  const toSection = (id, key) => {
    const endpoint = find(key)
    if (!endpoint) return null
    return {
      id,
      title: endpoint.title,
      badge: `${endpoint.method} ${endpoint.path}`,
      desc: endpoint.description,
      blocks: blocksOf(endpoint),
      fields: endpoint.fields || [],
      fieldsTitle: t('console.apiDocs.fieldsTitle'),
      responseFields: endpoint.response_fields || [],
      errors: endpoint.errors || []
    }
  }

  const list = [
    {
      id: 'auth',
      title: t('console.apiDocs.sectionAuth'),
      badge: auth.value.header || 'X-Api-Key',
      desc: auth.value.description || '',
      blocks: [
        { label: t('console.apiDocs.headerSample'), code: authHeader.value },
        { label: t('console.apiDocs.curlSample'), code: curlSample.value }
      ],
      fields: [
        { name: 'X-Api-Key', type: 'string', required: true, desc: '必填，密钥的 Access Key；缺失、停用或删除返回 401' },
        { name: 'Content-Type', type: 'string', required: false, desc: '发送短信等 POST 请求固定为 application/json' }
      ],
      fieldsTitle: t('console.apiDocs.sectionAuthFields')
    },
    toSection('send', 'send'),
    toSection('balance', 'balance'),
    {
      id: 'others',
      title: t('console.apiDocs.sectionOthers'),
      badge: 'GET',
      desc: '签名查询与任务状态查询，参数全部走 URL，返回结构与发送接口一致（code + data）。',
      subs: ['signatures', 'status'].map(find).filter(Boolean).map(toSub)
    },
    {
      id: 'errors',
      title: t('console.apiDocs.sectionErrors'),
      desc: '接口成功时 HTTP 200 且返回 {"code": 0, ...}；失败时使用 HTTP 状态码并以 {"detail": "..."} 返回原因（422 为字段校验数组）。'
    }
  ].filter(Boolean)

  return list
})

const navItems = computed(() => sections.value.map((item) => ({ id: item.id, label: item.title })))

function jump(id) {
  active.value = id
  const el = document.getElementById(id)
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

async function load() {
  loading.value = true
  try {
    docs.value = await http.get('/console/api-docs')
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h1>{{ t('console.apiDocs.title') }}</h1>
        <p>{{ t('console.apiDocs.subtitle') }}</p>
      </div>
      <div class="actions">
        <el-button @click="router.push('/console/api-keys')">
          <el-icon style="margin-right: 4px"><Key /></el-icon>{{ t('console.apiDocs.manageKeys') }}
        </el-button>
      </div>
    </div>

    <div class="card connect-card">
      <div class="card-pad">
        <div class="connect-row">
          <div class="connect-label">Base URL</div>
          <code class="connect-value">{{ baseUrl }}</code>
          <el-button link type="primary" @click="copy(baseUrl)">{{ t('common.copy') }}</el-button>
        </div>
        <div class="connect-row">
          <div class="connect-label">{{ t('console.apiDocs.authHeader') }}</div>
          <code class="connect-value">{{ authHeader }}</code>
          <el-button link type="primary" @click="copy(authHeader)">{{ t('common.copy') }}</el-button>
        </div>
        <div v-if="auth.is_placeholder" class="hint-box" style="margin-top: 10px">
          {{ t('console.apiDocs.placeholderHint') }}
        </div>
        <div v-else class="small muted" style="margin-top: 10px">
          {{ t('console.apiDocs.exampleKey', { name: auth.key_name, key: auth.example }) }}<span v-if="auth.ip_whitelist">{{ t('console.apiDocs.ipWhitelistSuffix', { list: auth.ip_whitelist }) }}</span>
        </div>
      </div>
    </div>

    <div class="doc-layout">
      <aside class="doc-nav" :aria-label="t('console.apiDocs.toc')">
        <div class="doc-nav-title">{{ t('console.apiDocs.toc') }}</div>
        <a
          v-for="item in navItems"
          :key="item.id"
          class="doc-nav-item"
          :class="{ active: active === item.id }"
          href="javascript:void(0)"
          @click="jump(item.id)"
        >{{ item.label }}</a>
        <div class="doc-nav-tip">{{ t('console.apiDocs.navTip') }}</div>
      </aside>

      <div class="doc-body">
        <section v-for="s in sections" :id="s.id" :key="s.id" class="card doc-section">
          <div class="card-head">
            <h2>{{ s.title }}</h2>
            <div v-if="s.badge" class="actions"><span class="chip blue mono">{{ s.badge }}</span></div>
          </div>
          <div class="card-pad">
            <p class="doc-desc">{{ s.desc }}</p>

            <div v-if="s.id === 'auth'" class="quota-box">
              <div class="quota-title">{{ t('console.apiDocs.quotaTitle') }}</div>
              <div class="quota-grid">
                <div class="quota-item">
                  <span>{{ t('console.apiDocs.quotaDaily') }}</span>
                  <b>{{ auth.is_placeholder ? t('console.apiDocs.noKey') : quota.unlimited ? t('console.apiDocs.noLimit') : t('console.apiDocs.quotaPerDay', { n: quota.daily_quota }) }}</b>
                </div>
                <div class="quota-item">
                  <span>{{ t('console.apiDocs.quotaUsedToday') }}</span>
                  <b>{{ t('console.apiDocs.quotaUsed', { n: quota.used_today }) }}</b>
                </div>
              </div>
              <p class="small muted" style="margin: 8px 0 0">{{ quota.description }}</p>
            </div>

            <CodeBlock v-for="b in (s.blocks || [])" :key="b.label" :label="b.label" :code="b.code" />

            <div v-if="s.fields && s.fields.length" class="doc-table-wrap">
              <div class="doc-table-title">{{ s.fieldsTitle || t('console.apiDocs.fieldsTitle') }}</div>
              <table class="doc-table">
                <thead>
                  <tr>
                    <th>{{ t('console.apiDocs.colField') }}</th>
                    <th>{{ t('console.apiDocs.colType') }}</th>
                    <th>{{ t('console.apiDocs.colRequired') }}</th>
                    <th>{{ t('console.apiDocs.colDesc') }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="f in s.fields" :key="f.name">
                    <td class="mono">{{ f.name }}</td>
                    <td class="mono">{{ f.type || '-' }}</td>
                    <td>{{ f.required ? t('console.apiDocs.yes') : t('console.apiDocs.no') }}</td>
                    <td>{{ f.desc }}</td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div v-if="s.responseFields && s.responseFields.length" class="doc-table-wrap">
              <div class="doc-table-title">{{ t('console.apiDocs.responseFieldsTitle') }}</div>
              <table class="doc-table">
                <thead>
                  <tr><th>{{ t('console.apiDocs.colField') }}</th><th>{{ t('console.apiDocs.colDesc') }}</th></tr>
                </thead>
                <tbody>
                  <tr v-for="f in s.responseFields" :key="f.name">
                    <td class="mono">{{ f.name }}</td>
                    <td>{{ f.desc }}</td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div v-if="s.errors && s.errors.length" class="doc-table-wrap">
              <div class="doc-table-title">{{ t('console.apiDocs.errorTitle') }}</div>
              <div v-for="e in s.errors" :key="`${e.status}-${e.detail}`" class="doc-error">
                <span class="err-code" :class="{ warn: e.status >= 429 }">{{ e.status }}</span>
                <span class="mono err-detail">{{ e.detail }}</span>
                <span class="small muted">{{ e.desc }}</span>
              </div>
            </div>

            <template v-for="sub in (s.subs || [])" :key="sub.path">
              <div class="doc-sub">
                <div class="doc-sub-head">
                  <span class="chip blue mono">{{ sub.method }}</span>
                  <code class="mono">{{ sub.path }}</code>
                  <span class="small muted">{{ sub.title }}</span>
                </div>
                <p class="doc-desc">{{ sub.desc }}</p>
                <CodeBlock v-for="b in sub.blocks" :key="b.label" :label="b.label" :code="b.code" />
                <div v-if="sub.responseFields.length" class="doc-table-wrap">
                  <div class="doc-table-title">{{ t('console.apiDocs.responseFieldsTitle') }}</div>
                  <table class="doc-table">
                    <thead>
                      <tr><th>{{ t('console.apiDocs.colField') }}</th><th>{{ t('console.apiDocs.colDesc') }}</th></tr>
                    </thead>
                    <tbody>
                      <tr v-for="f in sub.responseFields" :key="f.name">
                        <td class="mono">{{ f.name }}</td>
                        <td>{{ f.desc }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
                <div v-if="sub.errors.length" class="doc-table-wrap">
                  <div class="doc-table-title">{{ t('console.apiDocs.errorTitle') }}</div>
                  <div v-for="e in sub.errors" :key="`${e.status}-${e.detail}`" class="doc-error">
                    <span class="err-code" :class="{ warn: e.status >= 429 }">{{ e.status }}</span>
                    <span class="mono err-detail">{{ e.detail }}</span>
                    <span class="small muted">{{ e.desc }}</span>
                  </div>
                </div>
              </div>
            </template>

            <template v-if="s.id === 'errors'">
              <div class="doc-table-wrap">
                <div class="doc-table-title">{{ t('console.apiDocs.errorCodesTitle') }}</div>
                <table class="doc-table">
                  <thead>
                    <tr>
                      <th style="width: 90px">{{ t('console.apiDocs.colStatusCode') }}</th>
                      <th style="width: 320px">{{ t('console.apiDocs.colErrorMessage') }}</th>
                      <th>{{ t('console.apiDocs.colDesc') }}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="e in errorCodes" :key="`${e.status}-${e.detail}`">
                      <td><span class="err-code" :class="{ warn: e.status >= 429 }">{{ e.status }}</span></td>
                      <td class="mono">{{ e.detail }}</td>
                      <td>{{ e.desc }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <div class="doc-table-title" style="margin-top: 16px">{{ t('console.apiDocs.retryTitle') }}</div>
              <ul class="doc-list">
                <li v-for="r in retry" :key="r">{{ r }}</li>
              </ul>
              <div class="doc-table-title" style="margin-top: 16px">{{ t('console.apiDocs.tipsTitle') }}</div>
              <ul class="doc-list">
                <li v-for="tip in tips" :key="tip">{{ tip }}</li>
              </ul>
            </template>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.connect-card {
  margin-bottom: 16px;
}

.connect-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 0;
}

.connect-row + .connect-row {
  border-top: 1px dashed var(--line);
}

.connect-label {
  width: 84px;
  flex: none;
  font-size: 12.5px;
  color: var(--muted);
}

.connect-value {
  flex: 1;
  min-width: 0;
  font-family: 'SFMono-Regular', ui-monospace, Menlo, Consolas, monospace;
  font-size: 12.5px;
  color: var(--text-sub);
  background: var(--panel-bg-soft);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 7px 10px;
  word-break: break-all;
}

.doc-layout {
  display: grid;
  grid-template-columns: 168px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

.doc-nav {
  position: sticky;
  top: 16px;
  background: var(--panel-bg);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow-sm);
  padding: 12px 10px;
}

.doc-nav-title {
  font-size: 12px;
  color: var(--muted);
  padding: 2px 8px 8px;
}

.doc-nav-item {
  display: block;
  padding: 7px 10px;
  border-radius: 8px;
  font-size: 13px;
  color: var(--chip-text);
  text-decoration: none;
}

.doc-nav-item:hover {
  background: var(--hover-bg);
  color: var(--brand-link);
}

.doc-nav-item.active {
  background: var(--brand-soft);
  color: var(--brand-link);
  font-weight: 600;
}

.doc-nav-tip {
  margin-top: 10px;
  padding: 8px 10px 2px;
  border-top: 1px dashed var(--line);
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--muted);
}

.doc-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}

.doc-section {
  scroll-margin-top: 16px;
}

.doc-desc {
  margin: 0 0 12px;
  font-size: 13px;
  line-height: 1.8;
  color: var(--hint-text);
}

.quota-box {
  background: var(--hint-bg);
  border: 1px solid var(--hint-border);
  border-radius: 10px;
  padding: 12px 14px;
  margin-bottom: 14px;
}

.quota-title {
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 8px;
}

.quota-grid {
  display: flex;
  gap: 28px;
  flex-wrap: wrap;
}

.quota-item {
  font-size: 12.5px;
  color: var(--muted);
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.quota-item b {
  font-size: 15px;
  color: var(--text-main);
  font-variant-numeric: tabular-nums;
}

.doc-sub {
  border-top: 1px dashed var(--line);
  padding-top: 14px;
  margin-top: 6px;
}

.doc-sub-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.doc-table-wrap {
  margin: 4px 0 12px;
}

.doc-table-title {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-sub);
  margin-bottom: 8px;
}

.doc-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}

.doc-table th,
.doc-table td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid var(--border-color);
  vertical-align: top;
  line-height: 1.7;
}

.doc-table th {
  background: var(--panel-bg-soft);
  color: var(--text-muted);
  font-weight: 600;
}

.doc-error {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 6px 0;
  border-bottom: 1px solid var(--border-color);
  flex-wrap: wrap;
}

.err-code {
  display: inline-block;
  min-width: 34px;
  text-align: center;
  font-family: 'SFMono-Regular', ui-monospace, Menlo, Consolas, monospace;
  font-size: 11.5px;
  padding: 1px 6px;
  border-radius: 5px;
  background: #fdeaea;
  color: #b4322c;
}

.err-code.warn {
  background: #fff3e2;
  color: #8a5300;
}

.err-detail {
  font-size: 12.5px;
  color: var(--text-sub);
}

.doc-list {
  margin: 0 0 4px;
  padding-left: 18px;
  font-size: 12.5px;
  line-height: 1.9;
  color: var(--hint-text);
}

@media (max-width: 992px) {
  .doc-layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .doc-nav {
    position: static;
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    align-items: center;
  }

  .doc-nav-title,
  .doc-nav-tip {
    display: none;
  }
}
</style>

<!--
  代码块由函数式组件 CodeBlock（渲染函数 h()）生成，节点上不会带上 scoped 的 data-v 属性，
  放在上面 scoped 块里的样式对它们不生效（浏览器会退回原生 button 样式，暗色下对比度不足）。
  因此这部分规则单独放在非 scoped 块中；类名仅本页使用，不会影响其它页面。
-->
<style>
.code-wrap {
  border: 1px solid var(--line);
  border-radius: 10px;
  overflow: hidden;
  background: var(--panel-bg-soft);
  margin-bottom: 12px;
}

.code-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px 6px 12px;
  background: var(--panel-bg-soft);
  border-bottom: 1px solid var(--line);
}

.code-label {
  font-size: 12px;
  color: var(--text-muted);
}

.copy-btn {
  margin-left: auto;
  border: 1px solid var(--line);
  background: var(--panel-bg);
  color: var(--brand-link);
  border-radius: 6px;
  font-size: 12px;
  padding: 2px 10px;
  cursor: pointer;
  line-height: 18px;
}

.copy-btn:hover {
  border-color: var(--brand);
  background: var(--brand-soft);
}

.code-block {
  margin: 0;
  padding: 14px 16px;
  font-family: 'SFMono-Regular', ui-monospace, Menlo, Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--text-sub);
  overflow-x: auto;
  white-space: pre;
}
</style>

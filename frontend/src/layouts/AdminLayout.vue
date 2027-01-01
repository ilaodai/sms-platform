<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessageBox } from 'element-plus'
import http from '../api'
import { adminPerms, auth, logout } from '../stores/auth'
import { resolveRouteTitleKey } from '../i18n'
import HeaderActions from '../components/HeaderActions.vue'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()
const summary = ref({})
// 移动端（≤992px）抽屉侧边栏开关
const drawer = ref(false)
// 主内容容器引用：skip link 跳转后把焦点交给主内容区
const mainRef = ref()
let timer = null

// 顶栏标题按当前语言显示，未收录的页面回退到平台概览
const routeTitleKey = computed(() => resolveRouteTitleKey(route.path) || 'menu.admin.dashboard')

// 分组与菜单项均使用 i18n key，中文原文见 locales/zh-CN.js
// item.module 对应管理端权限模块，按当前管理员角色过滤
const navGroups = [
  {
    key: 'menu.groupMonitor',
    items: [
      { key: 'menu.admin.dashboard', path: '/admin/dashboard', icon: 'DataBoard', module: 'dashboard' },
      { key: 'menu.admin.screen', path: '/admin/screen', icon: 'FullScreen', module: 'dashboard' },
      { key: 'menu.admin.enterprises', path: '/admin/enterprises', icon: 'OfficeBuilding', module: 'enterprise' },
      { key: 'menu.admin.audits', path: '/admin/audits', icon: 'Stamp', badge: 'audit', module: 'audit' }
    ]
  },
  {
    key: 'menu.groupOps',
    items: [
      { key: 'menu.admin.channels', path: '/admin/channels', icon: 'Connection', module: 'channel' },
      { key: 'menu.admin.words', path: '/admin/words', icon: 'Filter', module: 'word' },
      { key: 'menu.admin.messages', path: '/admin/messages', icon: 'ChatLineSquare', module: 'message' },
      { key: 'menu.admin.inbound', path: '/admin/inbound', icon: 'ChatDotSquare', module: 'inbound' },
      { key: 'menu.admin.apiLogs', path: '/admin/api-logs', icon: 'Key', module: 'log' }
    ]
  },
  {
    key: 'menu.groupFinance',
    items: [
      { key: 'menu.admin.finance', path: '/admin/finance', icon: 'Money', module: 'finance' },
      { key: 'menu.admin.packages', path: '/admin/packages', icon: 'Present', module: 'finance' },
      { key: 'menu.admin.payments', path: '/admin/payments', icon: 'Wallet', module: 'payment' },
      { key: 'menu.admin.invoices', path: '/admin/invoices', icon: 'Document', module: 'invoice' },
      { key: 'menu.admin.logs', path: '/admin/logs', icon: 'Tickets', module: 'log' },
      { key: 'menu.admin.monitor', path: '/admin/monitor', icon: 'Monitor', module: 'monitor' },
      { key: 'menu.admin.health', path: '/admin/health', icon: 'Odometer', module: 'monitor' },
      { key: 'menu.admin.clientErrors', path: '/admin/client-errors', icon: 'Warning', module: 'monitor' },
      { key: 'menu.admin.reconcile', path: '/admin/reconcile', icon: 'DocumentChecked', module: 'monitor' },
      { key: 'menu.admin.alerts', path: '/admin/alerts', icon: 'Bell', module: 'alert' },
      { key: 'menu.admin.tickets', path: '/admin/tickets', icon: 'Headset', module: 'ticket' },
      { key: 'menu.admin.settings', path: '/admin/settings', icon: 'Tools', module: 'setting' },
      { key: 'menu.admin.backups', path: '/admin/backups', icon: 'FolderOpened', module: 'setting' },
      { key: 'menu.admin.notifyTemplates', path: '/admin/notify-templates', icon: 'Message', module: 'setting' },
      { key: 'menu.admin.admins', path: '/admin/admins', icon: 'Avatar', module: 'admin_account' },
      // 账号设置：当前管理员的改密入口（生产环境默认口令登录会被强制跳到这里）
      { key: 'menu.admin.account', path: '/admin/account', icon: 'User' }
    ]
  }
]

const menus = computed(() =>
  navGroups
    .map((group) => ({ ...group, items: group.items.filter((item) => adminPerms(item.module)) }))
    .filter((group) => group.items.length)
)

const roleLabel = computed(() => auth.user?.admin_role_label || t('topbar.roleAdmin'))

const auditTotal = computed(() =>
  Object.values(summary.value || {}).reduce((sum, value) => sum + (Number(value) || 0), 0)
)

function isActive(path) {
  return route.path === path || route.path.startsWith(`${path}/`)
}

// 切换菜单后自动收起移动端抽屉
watch(
  () => route.path,
  () => {
    drawer.value = false
  }
)

async function loadSummary() {
  if (route.meta.fullscreen || !adminPerms('audit')) return
  try {
    summary.value = await http.get('/admin/audits/summary')
  } catch {
    /* 静默 */
  }
}

onMounted(() => {
  loadSummary()
  timer = setInterval(loadSummary, 30000)
})
onUnmounted(() => clearInterval(timer))

async function handleLogout() {
  await ElMessageBox.confirm(t('topbar.logoutConfirmAdmin'), t('topbar.logout'), {
    type: 'warning',
    confirmButtonText: t('common.confirm'),
    cancelButtonText: t('common.cancel')
  })
  logout()
  router.replace('/login')
}

// 「跳到主要内容」：跳过侧栏与顶栏，直接聚焦主内容区，键盘/读屏用户可继续 Tab 浏览
function skipToMain() {
  const target = mainRef.value
  if (!target) return
  target.focus()
  target.scrollIntoView({ block: 'start' })
}
</script>

<template>
  <!-- 全屏页面（如运营大屏）不套用后台侧边栏与顶栏 -->
  <router-view v-if="route.meta.fullscreen" />
  <div v-else class="shell">
    <!-- 键盘 / 读屏用户第一个 Tab 即可跳过导航，直接进入正文 -->
    <a class="skip-link" href="#main-content" @click.prevent="skipToMain">{{ t('topbar.skipToContent') }}</a>
    <aside id="admin-sidebar" class="sidebar dark" :class="{ open: drawer }">
      <div class="brand">
        <div class="brand-mark" aria-hidden="true">管</div>
        <div class="brand-text">
          <b>{{ t('app.adminName') }}</b>
          <span>{{ t('app.adminSlogan') }}</span>
        </div>
      </div>
      <nav class="nav-group">
        <template v-for="group in menus" :key="group.key">
          <div class="nav-label">{{ t(group.key) }}</div>
          <router-link
            v-for="item in group.items"
            :key="item.path"
            :to="item.path"
            class="nav-item"
            :class="{ active: isActive(item.path) }"
            :aria-current="isActive(item.path) ? 'page' : undefined"
            @click="drawer = false"
          >
            <el-icon aria-hidden="true"><component :is="item.icon" /></el-icon>
            <span>{{ t(item.key) }}</span>
            <span v-if="item.badge === 'audit' && auditTotal" class="nav-badge">{{ auditTotal }}</span>
          </router-link>
        </template>
      </nav>
      <div class="sidebar-foot">
        <div class="side-user">
          <div class="avatar" aria-hidden="true">{{ (auth.user?.name || 'A').slice(0, 1) }}</div>
          <div class="side-user-info">
            <b>{{ auth.user?.name || auth.user?.username }}</b>
            <span>{{ roleLabel }}</span>
          </div>
          <el-tooltip :content="t('topbar.logout')" placement="top">
            <el-button link :aria-label="t('topbar.logout')" @click="handleLogout">
              <el-icon aria-hidden="true"><SwitchButton /></el-icon>
            </el-button>
          </el-tooltip>
        </div>
      </div>
    </aside>

    <!-- 移动端抽屉遮罩，点击关闭（纯装饰，不进入无障碍树） -->
    <div v-if="drawer" class="drawer-mask" aria-hidden="true" @click="drawer = false"></div>

    <div class="main">
      <header class="topbar">
        <button
          class="nav-toggle"
          type="button"
          :aria-label="t('topbar.openMenu')"
          aria-controls="admin-sidebar"
          :aria-expanded="drawer"
          @click="drawer = !drawer"
        >
          <el-icon aria-hidden="true"><Fold v-if="!drawer" /><Expand v-else /></el-icon>
        </button>
        <div class="topbar-title">{{ t(routeTitleKey) }}</div>
        <div class="topbar-sub">{{ t('app.adminSubtitle') }}</div>
        <div class="topbar-right">
          <el-badge v-if="adminPerms('audit')" :value="auditTotal" :hidden="!auditTotal" class="audit-badge">
            <el-button plain size="default" :aria-label="t('topbar.pendingAudit')" @click="router.push('/admin/audits')">
              <el-icon aria-hidden="true"><Stamp /></el-icon><span class="btn-text">{{ t('topbar.pendingAudit') }}</span>
            </el-button>
          </el-badge>
          <el-button v-if="adminPerms('enterprise')" size="default" :aria-label="t('topbar.createEnterprise')" @click="router.push('/admin/enterprises')">
            <el-icon aria-hidden="true"><Plus /></el-icon><span class="btn-text">{{ t('topbar.createEnterprise') }}</span>
          </el-button>
          <HeaderActions />
        </div>
      </header>
      <div
        id="main-content"
        ref="mainRef"
        class="content"
        role="main"
        tabindex="-1"
      >
        <router-view :key="route.fullPath" />
      </div>
    </div>
  </div>
</template>

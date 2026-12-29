<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessageBox } from 'element-plus'
import http from '../api'
import { auth, can, fetchMe, logout } from '../stores/auth'
import { loadOnboarding, onboardingVisible } from '../stores/onboarding'
import { resolveRouteTitleKey } from '../i18n'
import { theme } from '../utils/theme'
import HeaderActions from '../components/HeaderActions.vue'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()
const collapsed = ref(false)
// 移动端（≤992px）抽屉侧边栏开关
const drawer = ref(false)
const unread = ref(0)
// 主内容容器引用：skip link 跳转后把焦点交给主内容区
const mainRef = ref()
let timer = null

// 侧边栏在暗色主题下复用 .sidebar.dark 配色
const isDark = computed(() => theme.value === 'dark')
// 顶栏标题按当前语言显示，未收录的页面回退到工作台
const routeTitleKey = computed(() => resolveRouteTitleKey(route.path) || 'menu.console.dashboard')

// key 为 i18n 文案 key，中文原文见 locales/zh-CN.js
const navItems = [
  { key: 'menu.console.dashboard', path: '/console/dashboard', icon: 'Odometer' },
  { key: 'menu.console.notifications', path: '/console/notifications', icon: 'Bell', badge: true },
  { key: 'menu.console.members', path: '/console/members', icon: 'User', perm: 'member:read' },
  { key: 'menu.console.tagRules', path: '/console/tag-rules', icon: 'PriceTag', perm: 'member:read' },
  { key: 'menu.console.blacklist', path: '/console/blacklist', icon: 'CircleClose', perm: 'blacklist:read' },
  { key: 'menu.console.campaigns', path: '/console/campaigns', icon: 'ChatDotRound', match: '/console/campaigns', perm: 'campaign:read' },
  { key: 'menu.console.records', path: '/console/records', icon: 'ChatLineSquare', perm: 'campaign:read' },
  { key: 'menu.console.schedules', path: '/console/schedules', icon: 'Timer', perm: 'campaign:read' },
  { key: 'menu.console.links', path: '/console/links', icon: 'Link', perm: 'campaign:read' },
  { key: 'menu.console.inbound', path: '/console/inbound', icon: 'ChatDotSquare', perm: 'inbound:read' },
  { key: 'menu.console.templates', path: '/console/templates', icon: 'Document', perm: 'template:read' },
  { key: 'menu.console.materials', path: '/console/materials', icon: 'FolderOpened', perm: 'template:read' },
  { key: 'menu.console.compliance', path: '/console/compliance', icon: 'CircleCheck', perm: 'template:read' },
  { key: 'menu.console.signatures', path: '/console/signatures', icon: 'Postcard', perm: 'signature:read' },
  { key: 'menu.console.billing', path: '/console/billing', icon: 'Wallet', perm: 'billing:read' },
  { key: 'menu.console.packages', path: '/console/packages', icon: 'Present', perm: 'billing:read' },
  { key: 'menu.console.invoices', path: '/console/invoices', icon: 'Tickets', perm: 'invoice:read' },
  { key: 'menu.console.reports', path: '/console/reports', icon: 'TrendCharts', perm: 'report:read' },
  { key: 'menu.console.subscriptions', path: '/console/subscriptions', icon: 'Bell', perm: 'report:read' },
  { key: 'menu.console.downloads', path: '/console/downloads', icon: 'Download', perm: 'report:read' },
  { key: 'menu.console.apiKeys', path: '/console/api-keys', icon: 'Key', perm: 'apikey:read' },
  { key: 'menu.console.apiDocs', path: '/console/api-docs', icon: 'Document', perm: 'apikey:read' },
  { key: 'menu.console.team', path: '/console/team', icon: 'UserFilled', perm: 'team:read' },
  { key: 'menu.console.logs', path: '/console/logs', icon: 'Tickets', perm: 'log:read' },
  { key: 'menu.console.recycle', path: '/console/recycle', icon: 'Delete', perm: 'campaign:read' },
  { key: 'menu.console.tickets', path: '/console/tickets', icon: 'Headset', perm: 'ticket:read' }
]

const visibleNavItems = computed(() => navItems.filter((item) => can(item.perm)))
const enterprise = computed(() => auth.enterprise)
const balance = computed(() => Number(enterprise.value?.balance || 0).toFixed(2))
const pending = computed(() => enterprise.value?.status === 'pending')
const disabled = computed(() => enterprise.value?.status === 'disabled' || enterprise.value?.status === 'rejected')
const lowBalance = computed(() => {
  const threshold = Number(auth.settings?.balance_alert_cent || 0)
  const current = Number(enterprise.value?.balance || 0)
  return threshold > 0 && current < threshold
})
// 引导未完成且用户未关闭提示时，新建群发入口显示小圆点
const guideTip = computed(() => onboardingVisible())

function isActive(item) {
  return route.path === item.path || route.path.startsWith(`${item.match || item.path}/`)
}

async function loadUnread() {
  try {
    const data = await http.get('/console/notifications/unread')
    unread.value = data.count || 0
  } catch {
    /* 静默失败 */
  }
}

async function refresh() {
  try {
    await fetchMe()
  } catch {
    /* 静默失败 */
  }
  loadUnread()
  loadOnboarding()
}

watch(
  () => route.path,
  () => {
    // 切换菜单后自动收起移动端抽屉
    drawer.value = false
    loadUnread()
    loadOnboarding()
  }
)

onMounted(() => {
  refresh()
  timer = setInterval(refresh, 60000)
})

onUnmounted(() => clearInterval(timer))

async function handleLogout() {
  await ElMessageBox.confirm(t('topbar.logoutConfirm'), t('topbar.logout'), {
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
  <div class="shell">
    <!-- 键盘 / 读屏用户第一个 Tab 即可跳过导航，直接进入正文 -->
    <a class="skip-link" href="#main-content" @click.prevent="skipToMain">{{ t('topbar.skipToContent') }}</a>
    <aside id="console-sidebar" class="sidebar" :class="{ collapsed, open: drawer, dark: isDark }">
      <div class="brand">
        <div class="brand-mark" aria-hidden="true">云</div>
        <div class="brand-text">
          <b>{{ auth.settings.platform_name || t('app.brandShort') }}</b>
          <span>{{ t('app.consoleName') }}</span>
        </div>
      </div>
      <nav class="nav-group">
        <div class="nav-label">{{ t('menu.groupOps') }}</div>
        <router-link
          v-for="item in visibleNavItems"
          :key="item.path"
          :to="item.path"
          class="nav-item"
          :class="{ active: isActive(item) }"
          :aria-current="isActive(item) ? 'page' : undefined"
          @click="drawer = false"
        >
          <el-icon aria-hidden="true"><component :is="item.icon" /></el-icon>
          <span>{{ t(item.key) }}</span>
          <span v-if="guideTip && item.path === '/console/campaigns'" class="nav-guide-dot" aria-hidden="true" :title="t('topbar.guideTip')"></span>
          <span v-if="item.badge && unread" class="nav-badge">{{ unread > 99 ? '99+' : unread }}</span>
        </router-link>
        <div class="nav-label">{{ t('menu.groupAccount') }}</div>
        <router-link
          to="/console/settings"
          class="nav-item"
          :class="{ active: route.path === '/console/settings' }"
          :aria-current="route.path === '/console/settings' ? 'page' : undefined"
          @click="drawer = false"
        >
          <el-icon aria-hidden="true"><Setting /></el-icon>
          <span>{{ t('menu.console.settings') }}</span>
        </router-link>
      </nav>
      <div class="sidebar-foot">
        <div class="side-user">
          <div class="avatar" aria-hidden="true">{{ (auth.user?.name || 'U').slice(0, 1) }}</div>
          <div class="side-user-info">
            <b>{{ auth.user?.name || auth.user?.username }}</b>
            <span>{{ auth.user?.role_label || t('topbar.roleEnterprise') }}</span>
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
          aria-controls="console-sidebar"
          :aria-expanded="drawer"
          @click="drawer = !drawer"
        >
          <el-icon aria-hidden="true"><Fold v-if="!drawer" /><Expand v-else /></el-icon>
        </button>
        <div class="topbar-title">{{ t(routeTitleKey) }}</div>
        <div class="topbar-sub">{{ enterprise?.name || '' }}</div>
        <div class="topbar-right">
          <div class="balance-chip">
            <el-icon aria-hidden="true"><Wallet /></el-icon>
            <span class="chip-label">{{ t('topbar.balance') }}</span><b>{{ balance }}</b><span class="chip-label">{{ t('topbar.balanceUnit') }}</span>
          </div>
          <el-button
            v-if="can('campaign:write')"
            type="primary"
            size="default"
            :aria-label="t('topbar.newCampaign')"
            @click="router.push('/console/campaigns/create')"
          >
            <el-icon aria-hidden="true"><Promotion /></el-icon><span class="btn-text">{{ t('topbar.newCampaign') }}</span>
            <span v-if="guideTip" class="btn-guide-dot" aria-hidden="true" :title="t('topbar.guideTip')"></span>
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
        <el-alert
          v-if="pending"
          type="warning"
          show-icon
          :closable="false"
          :title="t('notice.pendingTitle')"
          :description="t('notice.pendingDesc')"
          style="margin-bottom: 16px"
        />
        <el-alert
          v-else-if="disabled"
          type="error"
          show-icon
          :closable="false"
          :title="t('notice.disabledTitle')"
          :description="enterprise?.audit_note || t('notice.disabledDesc')"
          style="margin-bottom: 16px"
        />
        <el-alert
          v-else-if="lowBalance"
          type="warning"
          show-icon
          :closable="false"
          :title="t('notice.lowBalanceTitle')"
          :description="t('notice.lowBalanceDesc', { balance, threshold: (Number(auth.settings.balance_alert_cent) / 100).toFixed(2) })"
          style="margin-bottom: 16px"
        />
        <router-view :key="route.fullPath" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.nav-badge {
  margin-left: auto;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 9px;
  background: #dc2626;
  color: #fff;
  font-size: 11px;
  line-height: 18px;
  text-align: center;
}

/* 引导未完成提示点：菜单项与顶部新建群发按钮各一个 */
.nav-guide-dot,
.btn-guide-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #f59e0b;
  flex-shrink: 0;
}

.nav-guide-dot {
  margin-left: auto;
}

.btn-guide-dot {
  margin-left: 4px;
  background: #ffd479;
}
</style>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import http from '../api'
import { auth, can, fetchMe, isImpersonating, logout, logoutImpersonation } from '../stores/auth'
import { loadOnboarding, onboardingVisible } from '../stores/onboarding'
import { resolveRouteTitleKey } from '../i18n'
import { theme } from '../utils/theme'
import { parseLocalTime } from '../utils/impersonation'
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

// 固定不参与分组的首页入口（工作台），始终排在分组最上方
const homeItem = { key: 'menu.console.dashboard', path: '/console/dashboard', icon: 'Odometer', tier: 'simple' }

// 导航按业务分组：key 为分组标题的 i18n key，中文原文见 locales/zh-CN.js；
// 每项 tier 决定精简模式是否展示：simple 常用入口，pro 高级功能
const navGroups = [
  {
    key: 'menu.groupSms',
    items: [
      { key: 'menu.console.sendSms', path: '/console/campaigns', icon: 'ChatDotRound', match: '/console/campaigns', perm: 'campaign:read', tier: 'simple' },
      { key: 'menu.console.sendWizard', path: '/console/send', icon: 'MagicStick', perm: 'campaign:write', tier: 'simple' },
      { key: 'menu.console.records', path: '/console/records', icon: 'ChatLineSquare', perm: 'campaign:read', tier: 'simple' },
      { key: 'menu.console.templates', path: '/console/templates', icon: 'Document', perm: 'template:read', tier: 'simple' },
      { key: 'menu.console.signatures', path: '/console/signatures', icon: 'Postcard', perm: 'signature:read', tier: 'simple' }
    ]
  },
  {
    key: 'menu.groupContacts',
    items: [
      { key: 'menu.console.members', path: '/console/members', icon: 'User', perm: 'member:read', tier: 'simple' },
      { key: 'menu.console.tagRules', path: '/console/tag-rules', icon: 'PriceTag', perm: 'member:read', tier: 'simple' },
      { key: 'menu.console.blacklist', path: '/console/blacklist', icon: 'CircleClose', perm: 'blacklist:read', tier: 'simple' }
    ]
  },
  {
    key: 'menu.groupData',
    items: [
      { key: 'menu.console.reports', path: '/console/reports', icon: 'TrendCharts', perm: 'report:read', tier: 'simple' },
      { key: 'menu.console.notifications', path: '/console/notifications', icon: 'Bell', badge: true, tier: 'simple' }
    ]
  },
  {
    key: 'menu.groupAccount',
    items: [
      { key: 'menu.console.billing', path: '/console/billing', icon: 'Wallet', perm: 'billing:read', tier: 'simple' },
      { key: 'menu.console.packages', path: '/console/packages', icon: 'Present', perm: 'billing:read', tier: 'simple' },
      { key: 'menu.console.invoices', path: '/console/invoices', icon: 'Tickets', perm: 'invoice:read', tier: 'simple' },
      { key: 'menu.console.team', path: '/console/team', icon: 'UserFilled', perm: 'team:read', tier: 'simple' },
      { key: 'menu.console.settings', path: '/console/settings', icon: 'Setting', tier: 'simple' }
    ]
  },
  {
    key: 'menu.groupSystem',
    items: [
      { key: 'menu.console.schedules', path: '/console/schedules', icon: 'Timer', perm: 'campaign:read', tier: 'pro' },
      { key: 'menu.console.links', path: '/console/links', icon: 'Link', perm: 'campaign:read', tier: 'pro' },
      { key: 'menu.console.inbound', path: '/console/inbound', icon: 'ChatDotSquare', perm: 'inbound:read', tier: 'pro' },
      { key: 'menu.console.materials', path: '/console/materials', icon: 'FolderOpened', perm: 'template:read', tier: 'pro' },
      { key: 'menu.console.compliance', path: '/console/compliance', icon: 'CircleCheck', perm: 'template:read', tier: 'pro' },
      { key: 'menu.console.subscriptions', path: '/console/subscriptions', icon: 'Bell', perm: 'report:read', tier: 'pro' },
      { key: 'menu.console.downloads', path: '/console/downloads', icon: 'Download', perm: 'report:read', tier: 'pro' },
      { key: 'menu.console.apiKeys', path: '/console/api-keys', icon: 'Key', perm: 'apikey:read', tier: 'pro' },
      { key: 'menu.console.apiDocs', path: '/console/api-docs', icon: 'Document', perm: 'apikey:read', tier: 'pro' },
      { key: 'menu.console.channels', path: '/console/channels', icon: 'Connection', perm: 'billing:read', tier: 'pro' },
      { key: 'menu.console.logs', path: '/console/logs', icon: 'Tickets', perm: 'log:read', tier: 'pro' },
      { key: 'menu.console.recycle', path: '/console/recycle', icon: 'Delete', perm: 'campaign:read', tier: 'pro' },
      { key: 'menu.console.tickets', path: '/console/tickets', icon: 'Headset', perm: 'ticket:read', tier: 'pro' }
    ]
  }
]

// 精简 / 专业模式：默认精简，选择结果持久化到 localStorage
const NAV_MODE_KEY = 'console_nav_mode'
function readNavMode() {
  try {
    const saved = localStorage.getItem(NAV_MODE_KEY)
    if (saved === 'simple' || saved === 'pro') return saved
  } catch {
    /* 隐私模式等场景下忽略存储异常 */
  }
  return 'simple'
}
const navMode = ref(readNavMode())
const isPro = computed(() => navMode.value === 'pro')
// 开关只切换菜单可见性，不触碰路由，当前页面保持不变
const modeSwitch = computed({
  get: () => isPro.value,
  set: (value) => {
    navMode.value = value ? 'pro' : 'simple'
    try {
      localStorage.setItem(NAV_MODE_KEY, navMode.value)
    } catch {
      /* 忽略存储异常 */
    }
  }
})

// 先按权限与当前模式过滤菜单项，过滤后没有可见项的分组整组不渲染
const visibleGroups = computed(() =>
  navGroups
    .map((group) => ({
      key: group.key,
      items: group.items.filter((item) => can(item.perm) && (isPro.value || item.tier === 'simple'))
    }))
    .filter((group) => group.items.length)
)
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

// ---------------- 客服务代登录：顶部横幅与倒计时 ----------------
const impersonating = computed(() => Boolean(auth.impersonation) && isImpersonating())
const impRemainSeconds = ref(0)
let impTimer = null

function syncImpRemain() {
  const expiresAt = parseLocalTime(auth.impersonation?.expires_at)
  impRemainSeconds.value = expiresAt
    ? Math.max(0, Math.ceil((expiresAt.getTime() - Date.now()) / 1000))
    : 0
}
// 剩余分钟数向上取整，最小显示 1 分钟，避免「剩余 0 分钟」仍在操作
const impRemainMinutes = computed(() => Math.max(1, Math.ceil(impRemainSeconds.value / 60)))

function exitImpersonation(expired = false) {
  if (impTimer) {
    clearInterval(impTimer)
    impTimer = null
  }
  // 无论是否已过期，都只清空代登录键，绝不动管理员在 localStorage 的登录态
  logoutImpersonation()
  if (expired) ElMessage.warning(t('console.impersonate.expired'))
  router.replace('/login')
}

function tickImpersonation() {
  if (!impersonating.value) return
  syncImpRemain()
  if (impRemainSeconds.value <= 0) exitImpersonation(true)
}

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
  if (impersonating.value) {
    syncImpRemain()
    impTimer = setInterval(tickImpersonation, 1000)
  }
})

onUnmounted(() => {
  clearInterval(timer)
  if (impTimer) clearInterval(impTimer)
})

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
        <router-link
          :to="homeItem.path"
          class="nav-item"
          :class="{ active: isActive(homeItem) }"
          :aria-current="isActive(homeItem) ? 'page' : undefined"
          @click="drawer = false"
        >
          <el-icon aria-hidden="true"><component :is="homeItem.icon" /></el-icon>
          <span>{{ t(homeItem.key) }}</span>
        </router-link>
        <template v-for="group in visibleGroups" :key="group.key">
          <div class="nav-label">{{ t(group.key) }}</div>
          <router-link
            v-for="item in group.items"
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
        </template>
      </nav>
      <div class="sidebar-foot">
        <!-- 精简 / 专业模式开关：折叠时只保留 switch，文字隐藏 -->
        <div class="mode-switch" :class="{ compact: collapsed }" :title="t('menu.modeTip')">
          <span v-if="!collapsed" class="mode-switch-label">{{ isPro ? t('menu.modePro') : t('menu.modeSimple') }}</span>
          <el-switch v-model="modeSwitch" size="small" :aria-label="t('menu.modeTip')" />
        </div>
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
      <!-- 客服代登录提示条：醒目但浅底深字，浅色与深色主题都可读 -->
      <div v-if="impersonating" class="imp-banner" role="status" aria-live="polite">
        <el-icon class="imp-icon" aria-hidden="true"><WarningFilled /></el-icon>
        <span class="imp-text">
          {{
            t('console.impersonate.banner', {
              enterprise: auth.enterprise?.name || '-',
              account: auth.user?.name || auth.user?.username || '-',
              minutes: impRemainMinutes
            })
          }}
        </span>
        <el-button size="small" type="warning" plain class="imp-exit" @click="exitImpersonation(false)">
          {{ t('console.impersonate.exit') }}
        </el-button>
      </div>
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
            @click="router.push(isPro ? '/console/campaigns/create' : '/console/send')"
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
/* 精简 / 专业模式开关：位于侧栏底部用户信息上方 */
.mode-switch {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 2px 8px 10px;
  font-size: 12px;
  color: var(--muted);
}

.mode-switch.compact {
  justify-content: center;
}

.mode-switch-label {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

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

/* 客服代登录横幅：浅色/深色主题都使用主题变量的浅底深字，保证可读性 */
.imp-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  background: var(--stat-orange-bg);
  border-bottom: 1px solid var(--border-color);
  color: var(--warn-text);
  font-size: 13px;
  font-weight: 600;
}

.imp-text {
  flex: 1;
  min-width: 0;
  line-height: 1.5;
}

.imp-icon {
  font-size: 16px;
  flex-shrink: 0;
}

.imp-exit {
  flex-shrink: 0;
}
</style>

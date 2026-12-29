/**
 * 路由级预取：登录后利用浏览器空闲时间提前拉取高频页面的分包，
 * 用户点击导航时直接命中已下载的模块，避免二次进入时的白屏等待。
 *
 * 只预取「高频且体积小」的页面：图表页（echarts）体积大，不在预取范围内，
 * 保持 echarts 懒加载策略不变。
 */

// 各角色高频页面（不含当前落点页与图表页）
const HIGH_FREQUENCY_ROUTES = {
  enterprise: ['/console/records', '/console/campaigns', '/console/members'],
  admin: ['/admin/enterprises', '/admin/audits', '/admin/messages']
}

// 已发起过预取的路由，避免重复触发 import()
const prefetched = new Set()

/**
 * 浏览器空闲回调：Safari / WebKit 不支持 requestIdleCallback，退化为短延时 setTimeout，
 * 保证首屏渲染任务结束后再预取，不抢占主线程。
 */
function whenIdle(callback) {
  if (typeof window.requestIdleCallback === 'function') {
    window.requestIdleCallback(callback, { timeout: 3000 })
  } else {
    window.setTimeout(callback, 300)
  }
}

/** 按当前登录角色挑选预取清单 */
function routesFor(pathname) {
  if (pathname.startsWith('/console')) return HIGH_FREQUENCY_ROUTES.enterprise
  if (pathname.startsWith('/admin')) return HIGH_FREQUENCY_ROUTES.admin
  return []
}

/** 取路由配置里的懒加载函数并触发一次导入（模块由浏览器缓存，后续导航直接复用） */
function prefetchRoute(router, path) {
  if (prefetched.has(path)) return
  prefetched.add(path)
  // matched 数组最后一个才是页面组件，前面是布局（布局此时已随当前页面加载过）
  const matched = router.resolve(path)?.matched || []
  const loader = matched.length ? matched[matched.length - 1].components?.default : null
  if (typeof loader === 'function') {
    try {
      loader()
    } catch {
      /* 预取失败不影响正常导航：真正进入页面时还会重新加载 */
    }
  }
}

/**
 * 安装预取：仅在已登录的布局下生效，且每次都按当前路由角色取清单，
 * 因此登录后跳转到控制台 / 平台后台时才真正开始预取。
 */
export function prefetchHighFrequency(router) {
  const run = () => {
    if (!localStorage.getItem('sms_token')) return
    const targets = routesFor(window.location.pathname)
    if (!targets.length) return
    whenIdle(() => {
      targets.forEach((path) => prefetchRoute(router, path))
    })
  }

  // 首次进入即登录态（直接打开控制台链接）与登录后跳转两种情况都覆盖
  run()
  router.afterEach((to) => {
    if (to.path.startsWith('/console') || to.path.startsWith('/admin')) run()
  })
}

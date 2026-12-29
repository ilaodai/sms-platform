#!/usr/bin/env node
/**
 * 首屏性能采集脚本（可重复执行）
 *
 * 用法：
 *   node scripts/perf.mjs                        # 默认采集 3 个页面各 1 次
 *   node scripts/perf.mjs --runs 3               # 每页采集 3 次，输出中位数
 *   node scripts/perf.mjs --out perf-after.json  # 指定 JSON 输出文件
 *   node scripts/perf.mjs --base-url http://127.0.0.1:8010
 *
 * 采集内容（Chromium + CDP）：
 *   - FCP / LCP（PerformanceObserver，脚本注入保证在首屏前注册）
 *   - DOMContentLoaded / load（PerformanceNavigationTiming）
 *   - JS / CSS 传输字节与请求数（CDP Network.loadingFinished 的 encodedDataLength）
 *
 * 说明：该脚本为手动执行的性能脚本，不进入 CI 强制流程。
 */
import fs from 'node:fs'
import path from 'node:path'
import { chromium } from '@playwright/test'

const args = process.argv.slice(2)
function arg(name, fallback) {
  const i = args.indexOf(`--${name}`)
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback
}

const BASE_URL = (arg('base-url', process.env.E2E_BASE_URL || 'http://127.0.0.1:8000')).replace(/\/$/, '')
const RUNS = Math.max(1, Number(arg('runs', 1)))
const OUT = path.resolve(process.cwd(), arg('out', 'perf-report.json'))
const LABEL = arg('label', '')

// 待测页面：登录页匿名访问，工作台 / 运营大屏分别用演示账号登录后访问
const TARGETS = [
  { name: '登录页', path: '/login', account: null },
  { name: '企业工作台', path: '/console/dashboard', account: { username: 'demo', password: 'demo123' } },
  { name: '运营大屏', path: '/admin/screen', account: { username: 'admin', password: 'admin123' } }
]

/** 接口登录，返回 token（避免 UI 登录影响首屏指标） */
async function login(account) {
  const response = await fetch(`${BASE_URL}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(account)
  })
  if (!response.ok) throw new Error(`登录失败：HTTP ${response.status}`)
  const { token } = await response.json()
  return token
}

/** 在页面脚本执行前注册 FCP / LCP 观察器，避免错过首屏条目 */
const INIT_OBSERVERS = `
  window.__perf = { fcp: 0, lcp: 0, lcpElement: '' }
  try {
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        if (entry.name === 'first-contentful-paint') window.__perf.fcp = entry.startTime
      }
    }).observe({ type: 'paint', buffered: true })
  } catch (e) { /* 老内核不支持 paint 类型时退化为后面读取 entry */ }
  try {
    new PerformanceObserver((list) => {
      const entries = list.getEntries()
      const last = entries[entries.length - 1]
      if (last) {
        window.__perf.lcp = last.startTime
        const el = last.element
        window.__perf.lcpElement = el ? el.tagName.toLowerCase() + (el.className ? '.' + String(el.className).split(' ')[0] : '') : ''
      }
    }).observe({ type: 'largest-contentful-paint', buffered: true })
  } catch (e) { /* 不支持时 LCP 记为 null */ }
`

/** 采集单个页面的指标 */
async function measure(context, target, token) {
  const page = await context.newPage()
  const client = await context.newCDPSession(page)

  // requestId → { type, mimeType }，用于把传输字节按 JS / CSS / 其它分类
  const requests = new Map()
  const finished = []

  await client.send('Network.enable')
  client.on('Network.responseReceived', (event) => {
    requests.set(event.requestId, {
      type: event.type,
      mimeType: event.response.mimeType || '',
      url: event.response.url || ''
    })
  })
  client.on('Network.loadingFinished', (event) => {
    const meta = requests.get(event.requestId)
    if (meta) finished.push({ ...meta, bytes: event.encodedDataLength || 0 })
  })

  if (token) {
    await page.addInitScript((value) => localStorage.setItem('sms_token', value), token)
  }
  await page.addInitScript(INIT_OBSERVERS)

  const started = Date.now()
  await page.goto(`${BASE_URL}${target.path}`, { waitUntil: 'load', timeout: 60_000 })
  // load 事件时刻的资源快照：即首屏必须加载完的资源（不含之后的空闲预取 / 懒加载）
  const atLoad = finished.slice()
  // 等待懒加载分包 / 图表渲染完成，再读取指标，保证与用户感知一致
  await page.waitForLoadState('networkidle').catch(() => {})
  await page.waitForTimeout(500)

  const metrics = await page.evaluate(() => {
    const nav = performance.getEntriesByType('navigation')[0] || {}
    const paint = performance.getEntriesByType('paint') || []
    const fcpEntry = paint.find((item) => item.name === 'first-contentful-paint')
    return {
      fcp: window.__perf?.fcp || fcpEntry?.startTime || null,
      lcp: window.__perf?.lcp || null,
      lcpElement: window.__perf?.lcpElement || '',
      domContentLoaded: nav.domContentLoadedEventEnd ?? null,
      load: nav.loadEventEnd ?? null,
      transferSize: nav.transferSize ?? null
    }
  })

  const byType = finished.reduce((acc, item) => {
    const key = classify(item.mimeType)
    acc[key].bytes += item.bytes
    acc[key].count += 1
    return acc
  }, emptyBuckets())

  const loadBuckets = atLoad.reduce((acc, item) => {
    const key = classify(item.mimeType)
    acc[key].bytes += item.bytes
    acc[key].count += 1
    return acc
  }, emptyBuckets())

  const total = finished.reduce((sum, item) => sum + item.bytes, 0)
  const loadTotal = atLoad.reduce((sum, item) => sum + item.bytes, 0)

  await page.close()
  await client.detach().catch(() => {})

  return {
    ...metrics,
    totalBytes: total,
    requestCount: finished.length,
    jsBytes: byType.js.bytes,
    jsRequests: byType.js.count,
    cssBytes: byType.css.bytes,
    cssRequests: byType.css.count,
    imageBytes: byType.image.bytes,
    fontBytes: byType.font.bytes,
    otherBytes: byType.other.bytes,
    // 首屏（load 之前完成）的资源量，用于排除预取 / 懒加载带来的干扰
    loadJsBytes: loadBuckets.js.bytes,
    loadJsRequests: loadBuckets.js.count,
    loadCssBytes: loadBuckets.css.bytes,
    loadCssRequests: loadBuckets.css.count,
    loadTotalBytes: loadTotal,
    loadRequestCount: atLoad.length,
    wallTime: Date.now() - started
  }
}

/** 按 MIME 类型归类请求 */
function classify(mimeType) {
  if (mimeType.includes('javascript')) return 'js'
  if (mimeType.includes('css')) return 'css'
  if (mimeType.includes('image')) return 'image'
  if (mimeType.includes('font')) return 'font'
  return 'other'
}

function emptyBuckets() {
  return {
    js: { bytes: 0, count: 0 },
    css: { bytes: 0, count: 0 },
    image: { bytes: 0, count: 0 },
    font: { bytes: 0, count: 0 },
    other: { bytes: 0, count: 0 }
  }
}

/** 多次采集取中位数，降低单次抖动 */
function median(runs, key) {
  const values = runs.map((item) => item[key]).filter((value) => typeof value === 'number')
  if (!values.length) return null
  values.sort((a, b) => a - b)
  return values[Math.floor(values.length / 2)]
}

function kb(bytes) {
  return bytes === null || bytes === undefined ? '-' : `${(bytes / 1024).toFixed(1)}KB`
}

function ms(value) {
  return value === null || value === undefined ? '-' : `${Math.round(value)}ms`
}

async function main() {
  const browser = await chromium.launch()
  const results = []

  for (const target of TARGETS) {
    const token = target.account ? await login(target.account) : null
    const runs = []
    for (let i = 0; i < RUNS; i += 1) {
      // 每次采集用全新上下文，模拟冷启动（不共享缓存）
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
      try {
        runs.push(await measure(context, target, token))
      } finally {
        await context.close()
      }
    }
    const summary = {}
    for (const key of ['fcp', 'lcp', 'domContentLoaded', 'load', 'totalBytes', 'requestCount', 'jsBytes', 'jsRequests', 'cssBytes', 'cssRequests', 'imageBytes', 'fontBytes', 'loadJsBytes', 'loadJsRequests', 'loadCssBytes', 'loadCssRequests', 'loadTotalBytes', 'loadRequestCount']) {
      summary[key] = median(runs, key)
    }
    summary.lcpElement = runs[runs.length - 1].lcpElement
    results.push({ name: target.name, path: target.path, runs, summary })
    console.log(
      `[perf] ${target.name} ${target.path} FCP=${ms(summary.fcp)} LCP=${ms(summary.lcp)} ` +
        `DCL=${ms(summary.domContentLoaded)} load=${ms(summary.load)} | ` +
        `首屏 JS=${kb(summary.loadJsBytes)}/${summary.loadJsRequests}个 CSS=${kb(summary.loadCssBytes)}/${summary.loadCssRequests}个 ` +
        `总计=${kb(summary.loadTotalBytes)} 请求${summary.loadRequestCount}个 | ` +
        `含预取/懒加载 JS=${kb(summary.jsBytes)} 总计=${kb(summary.totalBytes)} 请求${summary.requestCount}个`
    )
  }

  await browser.close()

  const report = {
    label: LABEL || undefined,
    baseUrl: BASE_URL,
    browser: 'chromium',
    runs: RUNS,
    collectedAt: new Date().toISOString(),
    pages: results
  }
  fs.mkdirSync(path.dirname(OUT), { recursive: true })
  fs.writeFileSync(OUT, JSON.stringify(report, null, 2), 'utf8')
  console.log(`\n[perf] JSON 已写入 ${OUT}`)
}

main().catch((error) => {
  console.error(error)
  process.exit(1)
})

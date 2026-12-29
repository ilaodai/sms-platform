import { reactive } from 'vue'
import http from '../api'
import { auth } from './auth'

// 「不再提示」状态按企业 id 分开保存，多租户互不影响
function dismissKey() {
  return `sms_onboarding_dismissed_${auth.enterprise?.id || 0}`
}

export const onboarding = reactive({
  data: null,
  dismissed: false,
  loading: false
})

export function onboardingVisible() {
  return Boolean(onboarding.data) && !onboarding.data.all_done && !onboarding.dismissed
}

export async function loadOnboarding() {
  if (onboarding.loading) return
  onboarding.loading = true
  onboarding.dismissed = localStorage.getItem(dismissKey()) === '1'
  try {
    onboarding.data = await http.get('/console/onboarding')
  } catch {
    onboarding.data = null
  } finally {
    onboarding.loading = false
  }
}

export function dismissOnboarding() {
  onboarding.dismissed = true
  localStorage.setItem(dismissKey(), '1')
}

import { request } from '@playwright/test'
import {
  ADMIN_ACCOUNT,
  BASE_URL,
  ENTERPRISE_ACCOUNT,
  STORAGE_STATE,
  writeStorageState
} from './helpers/auth.js'

/**
 * 全局初始化：接口登录 demo / admin，把 token 写入 storageState。
 * 任何一个账号登录失败都直接中断，避免后续用例给出误导性的失败信息。
 */
export default async function globalSetup() {
  const api = await request.newContext({ baseURL: BASE_URL })

  try {
    for (const [file, account] of [
      [STORAGE_STATE.enterprise, ENTERPRISE_ACCOUNT],
      [STORAGE_STATE.admin, ADMIN_ACCOUNT]
    ]) {
      const response = await api.post('/api/auth/login', { data: account })
      if (!response.ok()) {
        throw new Error(
          `接口登录失败（${account.username}）：HTTP ${response.status()} ${await response.text()}`
        )
      }
      const { token } = await response.json()
      writeStorageState(file, token)
    }
  } finally {
    await api.dispose()
  }
}

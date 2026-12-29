// 多租户短信平台 k6 压测脚本（可选工具，环境未安装 k6，仅保证语法与场景正确）
//
// 场景：smoke（1 VU，10s）→ load（20 VU，30s，在 smoke 结束后启动）
// 阈值：p95 < 500ms；请求错误率 < 1%
// 只压读接口与「仅计算、不落库」的 /api/console/estimate，不产生发送、扣费与业务数据。
//
// 用法：
//   k6 run scripts/k6.js
//   BASE_URL=http://127.0.0.1:8000 SMS_TOKEN=xxx SMS_ADMIN_TOKEN=yyy k6 run scripts/k6.js

import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE = (__ENV.BASE_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');

// estimate 用手输号码，后端只在内存中构造收件人，不写库
const ESTIMATE_BODY = JSON.stringify({
  content: '【压测】您的验证码为 123456，5 分钟内有效，请勿泄露。',
  recipient: { phones: ['13800000001', '13800000002', '13800000003'] },
});

export const options = {
  scenarios: {
    smoke: {
      executor: 'constant-vus',
      vus: 1,
      duration: '10s',
      tags: { scenario: 'smoke' },
    },
    load: {
      executor: 'constant-vus',
      vus: 20,
      duration: '30s',
      startTime: '12s',
      tags: { scenario: 'load' },
    },
  },
  thresholds: {
    http_req_duration: ['p(95)<500'],
    http_req_failed: ['rate<0.01'],
  },
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

// 登录一次并复用 token：登录接口有同 IP 每分钟 20 次限制，不能在 VU 内反复登录
function login(username, password) {
  const res = http.post(`${BASE}/api/auth/login`, JSON.stringify({ username, password }), {
    headers: { 'Content-Type': 'application/json' },
    tags: { name: '/api/auth/login' },
  });
  if (res.status !== 200) {
    throw new Error(`登录失败 ${username}: HTTP ${res.status} ${res.body}`);
  }
  return res.json('token');
}

export function setup() {
  const userToken = __ENV.SMS_TOKEN || login('demo', 'demo123');
  let adminToken = __ENV.SMS_ADMIN_TOKEN || '';
  if (!adminToken) {
    try {
      adminToken = login('admin', 'admin123');
    } catch (err) {
      // 管理员登录失败时降级为仅压企业端接口，不中断整个测试
      console.warn(`管理员登录失败，跳过管理端接口：${err}`);
      adminToken = '';
    }
  }
  return { userToken, adminToken };
}

export default function (data) {
  const userHeaders = { Authorization: `Bearer ${data.userToken}` };

  check(
    http.get(`${BASE}/api/console/members`, { headers: userHeaders, tags: { name: '/api/console/members' } }),
    { '成员列表 200': (r) => r.status === 200 },
  );
  check(
    http.get(`${BASE}/api/console/messages`, { headers: userHeaders, tags: { name: '/api/console/messages' } }),
    { '短信记录 200': (r) => r.status === 200 },
  );
  check(
    http.get(`${BASE}/api/console/reports/overview`, {
      headers: userHeaders,
      tags: { name: '/api/console/reports/overview' },
    }),
    { '报表概览 200': (r) => r.status === 200 },
  );
  check(
    http.get(`${BASE}/api/console/dashboard`, { headers: userHeaders, tags: { name: '/api/console/dashboard' } }),
    { '工作台 200': (r) => r.status === 200 },
  );
  check(
    http.get(`${BASE}/api/console/campaigns`, { headers: userHeaders, tags: { name: '/api/console/campaigns' } }),
    { '发送任务 200': (r) => r.status === 200 },
  );
  check(
    http.post(`${BASE}/api/console/estimate`, ESTIMATE_BODY, {
      headers: { ...userHeaders, 'Content-Type': 'application/json' },
      tags: { name: '/api/console/estimate' },
    }),
    { '发送预估 200': (r) => r.status === 200 },
  );

  if (data.adminToken) {
    const adminHeaders = { Authorization: `Bearer ${data.adminToken}` };
    check(
      http.get(`${BASE}/api/admin/monitor`, { headers: adminHeaders, tags: { name: '/api/admin/monitor' } }),
      { '运维监控 200': (r) => r.status === 200 },
    );
    check(
      http.get(`${BASE}/api/admin/screen`, { headers: adminHeaders, tags: { name: '/api/admin/screen' } }),
      { '运营大屏 200': (r) => r.status === 200 },
    );
    check(
      http.get(`${BASE}/api/admin/dashboard`, { headers: adminHeaders, tags: { name: '/api/admin/dashboard' } }),
      { '平台概览 200': (r) => r.status === 200 },
    );
  }

  sleep(0.1);
}

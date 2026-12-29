#!/usr/bin/env bash
# PostgreSQL 冒烟脚本：用 PG 连接串起一套真实服务，跑通「建表 → 启动 → 只读接口」链路。
#
# 用途：
#   切换演练 / 上线后第一轮验证。只调用只读接口（health、登录、会员列表、报表概览、
#   发送预估），不会发送短信、不扣费、不写业务数据，可以反复执行。
#
# 用法：
#   bash scripts/pg_smoke.sh [PG_URL] [PORT]
#     PG_URL  默认 $DATABASE_URL，再默认 postgresql+psycopg://sms:sms@127.0.0.1:5432/sms
#     PORT    默认 $PG_SMOKE_PORT，再默认 8020
#   环境变量：
#     SMOKE_USER / SMOKE_PASSWORD   登录账号，默认 demo / demo123（企业账号）
#     SKIP_MIGRATE=1                跳过 alembic upgrade head（表已建好时加快重跑）
#
# 前置条件：
#   1. 目标 PostgreSQL 已就绪，且 DATABASE_URL 里的账号有建表权限；
#   2. 后端依赖已安装（fastapi/uvicorn/alembic/psycopg[binary]）；
#   3. 如需验证「有数据」的报表，先执行 scripts/migrate_to_pg.py 迁移数据：
#      未迁移数据时服务能起来但会员/报表为空，脚本会把空数据判为 WARN 而非 FAIL。
#
# 退出码：0 全部 PASS（或仅有 WARN）；1 有 FAIL。
# 切换与回滚的完整步骤见 scripts/migrate_to_pg.py 文件头注释。

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

PG_URL="${1:-${DATABASE_URL:-postgresql+psycopg://sms:sms@127.0.0.1:5432/sms}}"
PORT="${2:-${PG_SMOKE_PORT:-8020}}"
BASE="http://127.0.0.1:${PORT}"
SMOKE_USER="${SMOKE_USER:-demo}"
SMOKE_PASSWORD="${SMOKE_PASSWORD:-demo123}"
LOG_FILE="$(mktemp -t pg-smoke-XXXXXX.log)"
UVICORN_PID=""

PASS_COUNT=0
WARN_COUNT=0
FAIL_COUNT=0

cleanup() {
  if [ -n "$UVICORN_PID" ] && kill -0 "$UVICORN_PID" 2>/dev/null; then
    kill "$UVICORN_PID" 2>/dev/null || true
    # 给 uvicorn 最多 5 秒优雅退出（会触发 lifespan 关闭后台线程）
    for _ in $(seq 1 50); do
      kill -0 "$UVICORN_PID" 2>/dev/null || break
      sleep 0.1
    done
    kill -9 "$UVICORN_PID" 2>/dev/null || true
    wait "$UVICORN_PID" 2>/dev/null || true
  fi
  UVICORN_PID=""
}
trap cleanup EXIT INT TERM

pass() { PASS_COUNT=$((PASS_COUNT + 1)); echo "    [PASS] $1"; }
warn() { WARN_COUNT=$((WARN_COUNT + 1)); echo "    [WARN] $1"; }
fail() { FAIL_COUNT=$((FAIL_COUNT + 1)); echo "    [FAIL] $1"; }

dump_log_tail() {
  echo
  echo "--- 服务日志尾部（$LOG_FILE，共 $(wc -l < "$LOG_FILE" 2>/dev/null || echo 0) 行）---"
  tail -n 40 "$LOG_FILE" 2>/dev/null || echo "(日志为空)"
  echo "--- 日志结束 ---"
}

abort() {
  echo
  echo "==> 冒烟中止：$1"
  dump_log_tail
  exit 1
}

# 从 JSON 里取字段：只依赖 python3 标准库，避免环境缺 jq
json_get() {
  python3 -c 'import json,sys
try:
    data = json.load(sys.stdin)
except Exception:
    print(""); raise SystemExit(0)
for key in sys.argv[1].split("."):
    if isinstance(data, list):
        try:
            data = data[int(key)]
        except Exception:
            print(""); raise SystemExit(0)
    elif isinstance(data, dict):
        data = data.get(key)
    else:
        print(""); raise SystemExit(0)
print("" if data is None else data)' "$1" 2>/dev/null
}

# 带 token 的 GET 校验在第 [5/6] 步的 check_get 中实现

echo "== PG 冒烟（PostgreSQL 切换验证）=="
echo "目标库: $PG_URL"
echo "基地址: $BASE"
echo "日志  : $LOG_FILE"
echo

echo "==> [1/6] 环境检查"
command -v python3 > /dev/null 2>&1 || abort "未找到 python3"
command -v curl > /dev/null 2>&1 || abort "未找到 curl"
(cd "$BACKEND_DIR" && python3 -c "import uvicorn, alembic, sqlalchemy, psycopg" 2>/dev/null) \
  || abort "缺少依赖：请先 pip install -r requirements.txt（含 psycopg[binary]）"
echo "    依赖检查通过：uvicorn / alembic / sqlalchemy / psycopg"

# 数据库连通性：用 SQLAlchemy 建立连接并 SELECT 1，连不上直接给出明确原因
(cd "$BACKEND_DIR" && DATABASE_URL="$PG_URL" python3 - <<'PY' > /dev/null 2>>"$LOG_FILE"
import os
from sqlalchemy import create_engine, text

engine = create_engine(os.environ["DATABASE_URL"])
with engine.connect() as conn:
    conn.execute(text("SELECT 1"))
engine.dispose()
PY
) || abort "PostgreSQL 连接失败（检查账号/密码/端口/库是否存在）：$PG_URL"
echo "    PostgreSQL 连接成功：$PG_URL"

echo
echo "==> [2/6] alembic upgrade head"
if [ "${SKIP_MIGRATE:-0}" = "1" ]; then
  echo "    SKIP_MIGRATE=1，跳过建表"
else
  (cd "$BACKEND_DIR" && DATABASE_URL="$PG_URL" python3 -m alembic upgrade head >> "$LOG_FILE" 2>&1) \
    || abort "alembic upgrade head 失败"
  CURRENT="$(cd "$BACKEND_DIR" && DATABASE_URL="$PG_URL" python3 -m alembic current 2>>"$LOG_FILE" | tail -n 1)"
  echo "    当前版本：$CURRENT"
  case "$CURRENT" in
    *0004_notify_template*) pass "表结构已升级到 head（0004_notify_template）" ;;
    *) fail "当前版本不是 head：$CURRENT" ;;
  esac
fi

echo
echo "==> [3/6] 启动 uvicorn（端口 $PORT）"
# 直接后台起 python 进程（不套子 shell），确保 $UVICORN_PID 就是 uvicorn 本体，能被可靠回收
cd "$BACKEND_DIR" || abort "无法进入 $BACKEND_DIR"
DATABASE_URL="$PG_URL" SECRET_KEY="${SECRET_KEY:-pg-smoke-secret}" \
  python3 -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" --log-level info >> "$LOG_FILE" 2>&1 &
UVICORN_PID=$!
cd "$SCRIPT_DIR" || true

READY=0
for _ in $(seq 1 90); do
  if ! kill -0 "$UVICORN_PID" 2>/dev/null; then
    abort "uvicorn 进程已退出（启动失败，见日志）"
  fi
  CODE="$(curl -sS --max-time 2 -o /dev/null -w '%{http_code}' "$BASE/api/health" 2>/dev/null)"
  if [ "$CODE" = "200" ]; then
    READY=1
    break
  fi
  sleep 1
done
[ "$READY" = "1" ] || abort "90 秒内未等到 /api/health 返回 200"
pass "/api/health 返回 200（启动耗时正常）"

echo
echo "==> [4/6] 登录（$SMOKE_USER）"
TOKEN=""
LOGIN_BODY="$(curl -sS --max-time 10 -X POST "$BASE/api/auth/login" \
  -H 'Content-Type: application/json' \
  -d "{\"username\":\"${SMOKE_USER}\",\"password\":\"${SMOKE_PASSWORD}\"}" 2>/dev/null)"
TOKEN="$(printf '%s' "$LOGIN_BODY" | json_get token)"
if [ -n "$TOKEN" ]; then
  pass "登录成功，已获取 access token"
else
  # PG 库为空（未迁移数据）时登录必然失败：直接判 FAIL 并提示先迁移数据
  fail "登录失败：$(printf '%s' "$LOGIN_BODY" | cut -c1-200)"
  echo
  echo "    提示：若这是全新空库，请先迁移数据：python3 scripts/migrate_to_pg.py --source sqlite:///data/sms.db --target '$PG_URL'"
  dump_log_tail
  echo
  echo "==> 冒烟结果：PASS ${PASS_COUNT} / WARN ${WARN_COUNT} / FAIL ${FAIL_COUNT}"
  exit 1
fi

echo
echo "==> [5/6] 只读接口校验"
BODY_FILE="/tmp/pg-smoke-body.$$"
BODY=""

# 带 token 的 GET：结果写入 BODY，PASS/FAIL 直接在主 shell 打印（避免命令替换丢计数器）
check_get() {
  local path="$1"
  local code
  code="$(curl -sS --max-time 15 -o "$BODY_FILE" -w '%{http_code}' \
    -H "Authorization: Bearer ${TOKEN}" "${BASE}${path}" 2>/dev/null)"
  BODY="$(cat "$BODY_FILE" 2>/dev/null)"
  if [ "$code" = "200" ]; then
    pass "GET $path → 200"
  else
    fail "GET $path → $code $(printf '%s' "$BODY" | cut -c1-160)"
  fi
}

check_get '/api/console/members?page=1&size=20'
MEMBERS_TOTAL="$(printf '%s' "$BODY" | json_get total)"
if [ -n "$MEMBERS_TOTAL" ] && [ "$MEMBERS_TOTAL" != "0" ]; then
  pass "会员列表有数据：total=$MEMBERS_TOTAL"
elif [ -n "$MEMBERS_TOTAL" ]; then
  warn "会员列表为空（total=0）：可能是空库，建议先迁移数据"
fi

check_get '/api/console/reports/overview?days=30'
REPORT_BODY="$BODY"
REPORT_TOTAL="$(printf '%s' "$REPORT_BODY" | json_get total)"
REPORT_RATE="$(printf '%s' "$REPORT_BODY" | json_get rate)"
if [ -n "$REPORT_TOTAL" ]; then
  pass "报表概览返回聚合字段：total=$REPORT_TOTAL，rate=$REPORT_RATE"
else
  warn "报表概览缺少 total 字段（空库或口径变更）"
fi

check_get '/api/console/dashboard'

echo
echo "    发送预估（只计算不落库）："
ESTIMATE_BODY='{"content":"【冒烟】您的验证码为 123456，5 分钟内有效。","recipient":{"phones":["13800000001","13800000002"]}}'
ESTIMATE_CODE="$(curl -sS --max-time 15 -o /tmp/pg-smoke-estimate.$$ -w '%{http_code}' \
  -X POST "$BASE/api/console/estimate" \
  -H "Authorization: Bearer ${TOKEN}" -H 'Content-Type: application/json' \
  -d "$ESTIMATE_BODY" 2>/dev/null)"
ESTIMATE_JSON="$(cat /tmp/pg-smoke-estimate.$$ 2>/dev/null)"
if [ "$ESTIMATE_CODE" = "200" ]; then
  pass "POST /api/console/estimate → 200（count=$(printf '%s' "$ESTIMATE_JSON" | json_get count)，cost=$(printf '%s' "$ESTIMATE_JSON" | json_get cost)）"
else
  fail "POST /api/console/estimate → $ESTIMATE_CODE $(printf '%s' "$ESTIMATE_JSON" | cut -c1-160)"
fi

echo
echo "==> [6/6] 关闭服务并汇总"
cleanup

rm -f /tmp/pg-smoke-body.$$ /tmp/pg-smoke-estimate.$$ 2>/dev/null || true

if [ "$FAIL_COUNT" -gt 0 ]; then
  dump_log_tail
fi

echo
echo "==> 冒烟结果：PASS ${PASS_COUNT} / WARN ${WARN_COUNT} / FAIL ${FAIL_COUNT}"
if [ "$FAIL_COUNT" -gt 0 ]; then
  echo "    结论：FAIL —— 先修问题再切流量。"
  exit 1
fi
echo "    结论：PASS —— PostgreSQL 连接串下服务可启动、可登录、只读接口可用。"
exit 0

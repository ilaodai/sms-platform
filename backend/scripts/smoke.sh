#!/usr/bin/env bash
# 冒烟回归脚本：语法编译 → 后端回归测试 → 前端构建 → 产物与健康检查
# 用法：bash backend/scripts/smoke.sh
#   环境变量 SKIP_BUILD=1   跳过前端构建（仅校验已有 dist）
#   环境变量 BASE_URL=...   指定健康检查地址，默认 http://127.0.0.1:8000
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
FRONTEND_DIR="$(cd "$BACKEND_DIR/../frontend" && pwd)"
BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
SKIP_BUILD="${SKIP_BUILD:-0}"

STATUS_COMPILE=2
STATUS_TEST=2
STATUS_BUILD=2
STATUS_DIST=2
STATUS_HEALTH=2

echo "==> [1/4] 后端语法检查：python3 -m compileall -q app"
(cd "$BACKEND_DIR" && python3 -m compileall -q app)
STATUS_COMPILE=$?
if [ "$STATUS_COMPILE" -eq 0 ]; then
  echo "    编译通过"
else
  echo "    编译失败，终止后续步骤"
  exit 1
fi

echo
echo "==> [2/4] 后端回归测试：pytest -q（使用临时数据库，不影响 backend/data/sms.db）"
(cd "$BACKEND_DIR" && python3 -m pytest -q)
STATUS_TEST=$?
[ "$STATUS_TEST" -eq 0 ] && echo "    测试全部通过" || echo "    测试失败，请查看上方输出"

echo
echo "==> [3/4] 前端生产构建：npm run build"
if [ "$SKIP_BUILD" = "1" ]; then
  echo "    SKIP_BUILD=1，跳过构建"
  STATUS_BUILD=0
elif [ -d "$FRONTEND_DIR" ] && command -v npm > /dev/null 2>&1; then
  (cd "$FRONTEND_DIR" && npm run build)
  STATUS_BUILD=$?
else
  echo "    未找到 frontend 目录或 npm 命令，跳过前端构建"
fi

echo
echo "==> [4/4] 产物与健康检查"
if [ -f "$FRONTEND_DIR/dist/index.html" ]; then
  echo "    dist/index.html 存在"
  STATUS_DIST=0
else
  echo "    未找到 $FRONTEND_DIR/dist/index.html"
fi

if curl -fsS --max-time 3 "$BASE_URL/api/health" > /dev/null 2>&1; then
  echo "    服务健康检查通过：$BASE_URL/api/health"
  STATUS_HEALTH=0
else
  echo "    未探测到运行中的服务（$BASE_URL/api/health），若服务未启动属正常"
fi

echo
echo "==> 冒烟结果：编译 ${STATUS_COMPILE}，测试 ${STATUS_TEST}，构建 ${STATUS_BUILD}，产物 ${STATUS_DIST}，健康检查 ${STATUS_HEALTH}"
echo "    退出码 0 表示通过；健康检查未探测到服务（2）与前端构建被跳过（0）不影响结论。"
if [ "$STATUS_TEST" -ne 0 ] || [ "$STATUS_BUILD" -ne 0 ] || [ "$STATUS_DIST" -ne 0 ]; then
  exit 1
fi
exit 0

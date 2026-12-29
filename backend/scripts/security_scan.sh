#!/usr/bin/env bash
# 依赖安全扫描脚本：后端 Python 依赖（pip-audit）与前端生产依赖（npm audit）
# 用法：bash backend/scripts/security_scan.sh
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
FRONTEND_DIR="$(cd "$BACKEND_DIR/../frontend" && pwd)"

# pip-audit 会新建临时环境解析 requirements.txt，默认镜像源若无 >=0.0.31 会直接解析失败，
# 因此索引源可配置：内网私有环境用 PIP_AUDIT_INDEX 指向内网源
PIP_AUDIT_INDEX="${PIP_AUDIT_INDEX:-https://pypi.org/simple}"

echo "==> [1/2] 后端 Python 依赖扫描：python3 -m pip_audit（索引源 $PIP_AUDIT_INDEX）"
if python3 -m pip_audit --version > /dev/null 2>&1; then
  (cd "$BACKEND_DIR" && python3 -m pip_audit -r requirements.txt --index-url "$PIP_AUDIT_INDEX")
  PY_STATUS=$?
else
  echo "未安装 pip-audit，请先执行：python3 -m pip install pip-audit"
  PY_STATUS=2
fi

echo
echo "==> [2/2] 前端依赖扫描：npm audit --omit=dev"
if [ -d "$FRONTEND_DIR" ] && command -v npm > /dev/null 2>&1; then
  (cd "$FRONTEND_DIR" && npm audit --omit=dev)
  NPM_STATUS=$?
  # 部分镜像源未实现 audit 接口，回退到官方源重试
  if [ "$NPM_STATUS" -ne 0 ]; then
    echo "默认源 audit 失败，改用官方源重试：npm audit --omit=dev --registry=https://registry.npmjs.org"
    (cd "$FRONTEND_DIR" && npm audit --omit=dev --registry=https://registry.npmjs.org)
    NPM_STATUS=$?
  fi
else
  echo "未找到 frontend 目录或 npm 命令，跳过前端扫描"
  NPM_STATUS=2
fi

echo
echo "==> 扫描结束：pip-audit 退出码 ${PY_STATUS}，npm audit 退出码 ${NPM_STATUS}（0 表示未发现漏洞，2 表示未执行）"
exit $(( PY_STATUS != 0 || NPM_STATUS != 0 ? 1 : 0 ))

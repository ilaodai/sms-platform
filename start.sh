#!/usr/bin/env bash
# 生产模式启动：构建前端后由 FastAPI 统一托管（默认 http://localhost:8000）
set -e
cd "$(dirname "$0")"
[ -f .env ] && set -a && . ./.env && set +a

if [ ! -d frontend/dist ]; then
  echo "==> 首次启动，安装并构建前端"
  (cd frontend && npm install --no-audit --no-fund && npm run build)
fi

cd backend
if ! python3 -c "import fastapi, sqlalchemy, openpyxl, httpx" >/dev/null 2>&1; then
  echo "==> 安装后端依赖"
  python3 -m pip install -r requirements.txt
fi

exec python3 -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"

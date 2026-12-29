#!/usr/bin/env bash
# 开发模式：后端 8000 + 前端 5173（Vite 热更新，自动代理 /api）
set -e
cd "$(dirname "$0")"
[ -f .env ] && set -a && . ./.env && set +a

(cd backend && python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload) &
BACKEND_PID=$!
trap "kill $BACKEND_PID" EXIT

cd frontend
[ -d node_modules ] || npm install --no-audit --no-fund
exec npm run dev

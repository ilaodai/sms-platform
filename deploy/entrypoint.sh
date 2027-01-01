#!/bin/bash
# =============================================================================
# 容器启动入口（Dockerfile 的 CMD 指向本脚本）
#
# 顺序：
#   1. 切到后端工作目录（镜像内 /app/backend，仓库内 deploy/entrypoint.sh 的上上级）；
#   2. 执行 `python -m app.migrate` 做数据库迁移引导：
#        全新空库            -> init_db() 建表 + alembic stamp head
#        存量库（无版本表）  -> init_db() 补列 + alembic stamp head
#        有版本表且落后      -> alembic upgrade head
#      迁移引导失败会直接非零退出，绝不带着不一致的表结构启动服务；
#   3. exec 拉起 uvicorn（PID 1 交给 uvicorn，信号能正常传递）。
#
# 监听端口：优先取环境变量 $PORT（Render/Railway 等 PaaS 会注入），未设置时用 8000。
# 运行用户：镜像内以 uid 10001 的 appuser 运行（非 root）。
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "${SCRIPT_DIR}/../backend/alembic.ini" ]; then
  # 仓库内直接执行：deploy/entrypoint.sh -> 仓库根目录/backend
  APP_DIR="$(cd "${SCRIPT_DIR}/../backend" && pwd)"
else
  # 镜像内布局：/app/deploy/entrypoint.sh -> /app/backend
  APP_DIR="/app/backend"
fi
cd "$APP_DIR"

echo "[entrypoint] 工作目录：$(pwd)"
echo "[entrypoint] 开始数据库迁移引导（python -m app.migrate）..."
python -m app.migrate
echo "[entrypoint] 迁移引导成功，启动 uvicorn（端口 ${PORT:-8000}）"

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"

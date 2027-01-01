# syntax=docker/dockerfile:1
# =============================================================================
# 多租户短信平台 —— 生产镜像（多阶段构建）
#
# 阶段 web：node:20-alpine，安装前端依赖并 vite build，产出静态资源 dist
# 阶段 api：python:3.12-slim，安装后端依赖，由 FastAPI 同源托管前端与 /api
#
# 目录约定（改任何 COPY 目标前请先读 app/main.py）：
#   main.py 中 FRONTEND_DIST = BASE_DIR.parent / "frontend" / "dist"
#   BASE_DIR = app/config.py 所在包的上级 = /app/backend
#   因此运行时布局必须是同级的：
#     /app/backend         -> 工作目录，内含 app 包（uvicorn app.main:app）
#     /app/frontend/dist   -> 前端构建产物（BASE_DIR.parent/frontend/dist）
#   两者一旦不再是兄弟目录，静态资源与 SPA 兜底路由会 404。
# =============================================================================

# ---------------------------- 阶段一：前端构建 ----------------------------
FROM node:20-alpine AS web
WORKDIR /app/frontend
# 先只复制依赖清单，最大化利用构建缓存；有 lock 文件时用 npm ci 保证可重现
COPY frontend/package*.json ./
RUN if [ -f package-lock.json ]; then \
      npm ci --no-audit --no-fund; \
    else \
      npm install --no-audit --no-fund; \
    fi
# 源码（node_modules、dist 已被 .dockerignore 排除，不会覆盖容器内依赖）
COPY frontend/ ./
RUN npm run build

# ---------------------------- 阶段二：Python 运行时 ----------------------------
FROM python:3.12-slim AS api

# 默认走官方源：其中 python-multipart>=0.0.31 等安全版本在国内镜像站可能滞后甚至缺失。
# 国内本地构建想加速可覆盖：--build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ARG PIP_INDEX_URL=https://pypi.org/simple

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Shanghai \
    PIP_INDEX_URL=${PIP_INDEX_URL}

WORKDIR /app

# tzdata 保证容器内 TZ=Asia/Shanghai 生效（业务按 Asia/Shanghai 统计与定时任务）
RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/*

# 先装依赖再复制代码，代码变动不会触发依赖层重建
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install -r backend/requirements.txt

# 只复制运行所需的 app 包（tests/scripts 等不进镜像）
COPY backend/app ./backend/app

# Alembic 迁移脚本与配置：启动期迁移引导（app/migrate.py）依赖它们。
# 缺少这两个路径时会退回到 create_all + COLUMN_PATCHES 补列的老路，结构不可维护。
COPY backend/alembic ./backend/alembic
COPY backend/alembic.ini ./backend/alembic.ini

# 容器入口：先执行数据库迁移引导，成功后再拉起 uvicorn（见 deploy/entrypoint.sh）
COPY deploy/entrypoint.sh ./deploy/entrypoint.sh

# 前端静态资源：必须与 /app/backend 同级，见文件头目录约定
COPY --from=web /app/frontend/dist ./frontend/dist

# 非 root 运行：固定 uid 10001，便于宿主机挂载目录 chown 10001:10001 后直接可写
# 入口脚本必须对 uid 10001 可执行（下面 chmod +x 并 chown 到 appuser）
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin appuser \
 && mkdir -p /app/backend/data \
 && chmod +x /app/deploy/entrypoint.sh \
 && chown -R appuser:appuser /app/backend/data /app/deploy

USER appuser
WORKDIR /app/backend
EXPOSE 8000

# 健康检查走 /api/health；镜像内不装 curl，直接用 python 标准库发请求
# 端口优先取环境变量 $PORT（Render/Railway 等 PaaS 会注入），未设置时回落到 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/api/health', timeout=3).read()" || exit 1

# 多 worker / 多实例启动方式（调度器、导出队列、验证码、启动补列均已做跨进程互斥，
# 见 app/services/locks.py 的 service_locks 表；通知类任务不加锁）：
#   在 deploy/entrypoint.sh 末尾给 uvicorn 追加 --workers 2，
#   或用环境变量 WEB_CONCURRENCY=2 声明进程数（写在 .env / docker-compose.yml）。
# 注意：SQLite 下多 worker 写并发能力有限，建议改用 PostgreSQL；
# app/db.py 在 SQLite + 多 worker 启动时会打印警告，不阻断启动。
#
# 入口：deploy/entrypoint.sh 先跑 `python -m app.migrate`（全新库/存量库 stamp head、
# 落后库 upgrade head），迁移失败直接非零退出，绝不会以结构不一致的状态启动。
# 监听端口优先取 $PORT（PaaS 注入），本地/compose 未设时回落到 8000（在入口脚本里处理）。
CMD ["/app/deploy/entrypoint.sh"]

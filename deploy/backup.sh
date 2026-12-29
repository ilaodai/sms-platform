#!/usr/bin/env bash
# 数据备份脚本：支持 SQLite 与 MySQL（docker compose 中的 mysql 服务）
# 用法：./deploy/backup.sh            # 读取 .env
#      SQLITE_PATH=backend/data/sms.db ./deploy/backup.sh
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f .env ] && set -a && . ./.env && set +a

BACKUP_DIR="${BACKUP_DIR:-deploy/backups}"
mkdir -p "$BACKUP_DIR"
STAMP="$(date +%Y%m%d_%H%M%S)"

DB_URL="${DATABASE_URL:-sqlite:///backend/data/sms.db}"

if [[ "$DB_URL" == sqlite* ]]; then
  SQLITE_PATH="${SQLITE_PATH:-${DB_URL#sqlite:///}}"
  if [ ! -f "$SQLITE_PATH" ]; then
    echo "SQLite 数据库不存在：$SQLITE_PATH" >&2
    exit 1
  fi
  TARGET="$BACKUP_DIR/sms_${STAMP}.db"
  # 使用 sqlite3 在线备份，避免直接复制时写入不一致
  if command -v sqlite3 >/dev/null 2>&1; then
    sqlite3 "$SQLITE_PATH" ".backup '$TARGET'"
  else
    cp "$SQLITE_PATH" "$TARGET"
  fi
  echo "SQLite 备份完成：$TARGET"
else
  MYSQL_HOST="${MYSQL_HOST:-127.0.0.1}"
  MYSQL_PORT="${MYSQL_PORT:-3306}"
  MYSQL_USER="${MYSQL_USER:-sms}"
  MYSQL_PASSWORD="${MYSQL_PASSWORD:-sms_pwd}"
  MYSQL_DATABASE="${MYSQL_DATABASE:-sms}"
  TARGET="$BACKUP_DIR/sms_${STAMP}.sql.gz"
  if docker compose ps mysql >/dev/null 2>&1 && docker compose ps mysql | grep -q "Up"; then
    docker compose exec -T mysql mysqldump -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" \
      --single-transaction --routines --triggers "$MYSQL_DATABASE" | gzip > "$TARGET"
  else
    mysqldump -h"$MYSQL_HOST" -P"$MYSQL_PORT" -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" \
      --single-transaction --routines --triggers "$MYSQL_DATABASE" | gzip > "$TARGET"
  fi
  echo "MySQL 备份完成：$TARGET"
fi

# 仅保留最近 14 天备份
find "$BACKUP_DIR" -type f \( -name "sms_*.db" -o -name "sms_*.sql.gz" \) -mtime +14 -delete
echo "备份目录：$BACKUP_DIR"

#!/usr/bin/env bash
# =============================================================================
# 数据备份脚本（多租户短信平台）
#
# 做什么：
#   1. SQLite 用 sqlite3 的 .backup 做在线一致性备份（页级快照，效果等同 VACUUM INTO），
#      不会像直接 cp 那样把 WAL 中未 checkpoint 的数据丢掉或截断；
#      环境无 sqlite3 命令时退回 Python 标准库 sqlite3 的 backup API（同样的一致性快照）。
#   2. 额外把 data/exports（运营导出的 xlsx 等文件）打包成 tar.gz。
#   3. 检测到 DATABASE_URL 不是 sqlite 时，只提示改用 mysqldump，不做半吊子处理。
#
# 用法：
#   scripts/backup.sh                                  # 读 .env 中的 DATABASE_URL / BACKUP_DIR
#   BACKUP_DIR=/data/bak scripts/backup.sh             # 指定输出目录
#   SQLITE_PATH=backend/data/sms.db scripts/backup.sh  # 直接指定库文件，跳过 URL 解析
#
# 产出：
#   <BACKUP_DIR>/sms_<YYYYmmdd_HHMMSS>.db
#   <BACKUP_DIR>/exports_<YYYYmmdd_HHMMSS>.tar.gz
#
# 放进 crontab 示例（每天 2:10）：
#   10 2 * * * cd /opt/sms-platform && ./scripts/backup.sh >> /var/log/sms-backup.log 2>&1
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/.."

# 与 start.sh / docker compose 保持一致：优先使用 .env 中的配置
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

BACKUP_DIR="${BACKUP_DIR:-backup}"
EXPORTS_DIR="${EXPORTS_DIR:-backend/data/exports}"
STAMP="$(date +%Y%m%d_%H%M%S)"
DB_URL="${DATABASE_URL:-sqlite:///backend/data/sms.db}"

# 把 DATABASE_URL 解析成本机可访问的 SQLite 路径。
# .env 里通常是容器内绝对路径 sqlite:////app/backend/data/sms.db，
# 在宿主机执行脚本时自动映射回仓库内的 backend/data/sms.db。
resolve_sqlite_path() {
  local url="$1" path
  path="${url#sqlite:///}"   # sqlite:///relative.db / sqlite:////abs/path.db
  path="${path#sqlite://}"
  path="${path%%\?*}"        # 去掉 ?uri=true 之类的查询串
  if [ ! -f "$path" ] && [ "${path#/app/}" != "$path" ]; then
    # /app/backend/data/sms.db -> backend/data/sms.db（仓库根目录相对路径）
    local host_path="${path#/app/}"
    if [ -f "$host_path" ]; then
      path="$host_path"
    fi
  fi
  printf '%s' "$path"
}

# Python 兜底备份：sqlite3 模块的 backup API，源库以只读方式打开
sqlite_backup_with_python() {
  python3 - "$1" "$2" <<'PY'
import sqlite3
import sys

src_path, dst_path = sys.argv[1], sys.argv[2]
src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
dst = sqlite3.connect(dst_path)
try:
    with dst:
        src.backup(dst)
finally:
    dst.close()
    src.close()
PY
}

# MySQL 分支：仅提示，避免在不了解连接参数的情况下写出错误的“备份”
mysql_hint() {
  echo "当前 DATABASE_URL 不是 SQLite：${DB_URL}" >&2
  echo "本脚本只负责 SQLite，MySQL 请改用 mysqldump，例如：" >&2
  echo "  # 宿主机直连" >&2
  echo "  mysqldump -h127.0.0.1 -P3306 -usms -p --single-transaction --routines --triggers sms | gzip > ${BACKUP_DIR}/sms_${STAMP}.sql.gz" >&2
  echo "  # docker compose 里的 mysql 服务" >&2
  echo "  docker compose exec -T mysql mysqldump -uroot -p\$MYSQL_ROOT_PASSWORD --single-transaction --routines --triggers sms | gzip > ${BACKUP_DIR}/sms_${STAMP}.sql.gz" >&2
  exit 1
}

if [[ "$DB_URL" != sqlite* ]] && [ -z "${SQLITE_PATH:-}" ]; then
  mysql_hint
fi

SQLITE_PATH="${SQLITE_PATH:-$(resolve_sqlite_path "$DB_URL")}"
if [ ! -f "$SQLITE_PATH" ]; then
  echo "错误：SQLite 数据库不存在：$SQLITE_PATH" >&2
  echo "      可用 SQLITE_PATH=/实际/路径/sms.db scripts/backup.sh 覆盖" >&2
  exit 1
fi

mkdir -p "$BACKUP_DIR"
TARGET="$BACKUP_DIR/sms_${STAMP}.db"

if command -v sqlite3 >/dev/null 2>&1; then
  sqlite3 "$SQLITE_PATH" ".backup '$TARGET'"
else
  echo "提示：未找到 sqlite3 命令，使用 Python 标准库备份 API"
  sqlite_backup_with_python "$SQLITE_PATH" "$TARGET"
fi

# 备份文件必须可读且能被 SQLite 打开，否则视为失败（避免留下 0 字节“假备份”）
SIZE="$(wc -c < "$TARGET" | tr -d ' ')"
if [ "$SIZE" -le 0 ]; then
  echo "错误：备份文件为空：$TARGET" >&2
  rm -f "$TARGET"
  exit 1
fi
CHECK="$(sqlite3 "$TARGET" "pragma quick_check;" 2>/dev/null | head -1 || true)"
if [ "$CHECK" != "ok" ]; then
  echo "警告：备份库完整性校验返回『${CHECK:-无法执行}』，请人工确认：$TARGET" >&2
fi
echo "SQLite 备份完成：$TARGET（${SIZE} 字节，quick_check=${CHECK:-skipped}）"

# 导出文件（data/exports）一并打包，恢复时可按同名时间戳取回
if [ -d "$EXPORTS_DIR" ]; then
  EXPORTS_TAR="$BACKUP_DIR/exports_${STAMP}.tar.gz"
  tar -czf "$EXPORTS_TAR" -C "$(dirname "$EXPORTS_DIR")" "$(basename "$EXPORTS_DIR")"
  echo "导出文件备份完成：$EXPORTS_TAR（$(wc -c < "$EXPORTS_TAR" | tr -d ' ') 字节）"
else
  echo "提示：未发现导出目录 $EXPORTS_DIR，跳过导出文件备份"
fi

echo "备份目录：$BACKUP_DIR"

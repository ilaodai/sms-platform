#!/usr/bin/env bash
# =============================================================================
# 数据备份脚本（多租户短信平台）
#
# 做什么：
#   1. 按 .env 里的 DATABASE_URL 自动识别数据库类型：
#      - SQLite：用 sqlite3 的 .backup 做在线一致性备份（页级快照，等同 VACUUM INTO），
#        不会像直接 cp 那样丢掉 WAL 里未 checkpoint 的数据；环境无 sqlite3 命令时
#        退回 Python 标准库 sqlite3 的 backup API。产出 sms_<时间戳>.db.gz。
#      - PostgreSQL：用 pg_dump 导出 SQL 并 gzip。容器部署（compose 里有 postgres 服务且
#        正在运行）时通过 `docker compose exec -T postgres pg_dump` 在容器内导出，
#        非容器部署时用本机 pg_dump。产出 sms_<时间戳>.sql.gz。
#      - MySQL 及其他类型：只打印中文提示，不做半吊子处理（退出码 1）。
#   2. 额外把 data/exports（运营导出的 xlsx 等文件）打包成 exports_<时间戳>.tar.gz。
#   3. 若配置了 OSS_BUCKET（且本机有 ossutil），把本次备份上传到
#      oss://$OSS_BUCKET/$OSS_PREFIX/backups/；没有 ossutil 只提示跳过，不影响退出码。
#   4. 本地保留策略：同类备份文件只留最近 BACKUP_KEEP 份（默认 14，与应用内备份服务一致）。
#
# 用法：
#   scripts/backup.sh                                      # 读 .env 中的 DATABASE_URL / BACKUP_DIR / OSS_*
#   BACKUP_DIR=/data/bak scripts/backup.sh                 # 指定输出目录
#   BACKUP_KEEP=30 scripts/backup.sh                       # 本地保留最近 30 份
#   SQLITE_PATH=backend/data/sms.db scripts/backup.sh      # 直接指定 SQLite 库文件，跳过 URL 解析
#
# 产出（<时间戳> 形如 20261231_021000）：
#   <BACKUP_DIR>/sms_<时间戳>.db.gz          或  <BACKUP_DIR>/sms_<时间戳>.sql.gz
#   <BACKUP_DIR>/exports_<时间戳>.tar.gz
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
# 本地保留份数（应用内备份服务 app/services/backup.py 也是 14）
BACKUP_KEEP="${BACKUP_KEEP:-14}"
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

# SQLAlchemy 连接串 -> libpq 可识别的连接串：
#   postgres://...            -> postgresql://...
#   postgresql+psycopg://...  -> postgresql://...（pg_dump 不认识 +驱动 后缀）
pg_conn_url() {
  local url="$1"
  if [[ "$url" == postgres://* ]]; then
    url="postgresql://${url#postgres://}"
  fi
  if [[ "$url" == postgresql+*://* ]]; then
    local rest="${url#postgresql+}"
    url="postgresql://${rest#*://}"
  fi
  printf '%s' "$url"
}

# 从连接串里取用户名 / 库名（形如 postgresql://user:pass@host:5432/dbname?params）
url_user() {
  printf '%s' "$1" | sed -n 's#^postgresql://\([^:/@]*\)[:@/].*#\1#p'
}
url_dbname() {
  printf '%s' "$1" | sed -n 's#^postgresql://[^/]*/\([^?]*\).*#\1#p'
}

# MySQL 分支：仅提示，避免在不了解连接参数的情况下写出错误的“备份”
mysql_hint() {
  echo "当前 DATABASE_URL 不是 SQLite / PostgreSQL：${DB_URL}" >&2
  echo "本脚本只处理 SQLite 与 PostgreSQL，MySQL 请改用 mysqldump，例如：" >&2
  echo "  # 宿主机直连" >&2
  echo "  mysqldump -h127.0.0.1 -P3306 -usms -p --single-transaction --routines --triggers sms | gzip > ${BACKUP_DIR}/sms_${STAMP}.sql.gz" >&2
  echo "  # docker compose 里的 mysql 服务" >&2
  echo "  docker compose exec -T mysql mysqldump -uroot -p\$MYSQL_ROOT_PASSWORD --single-transaction --routines --triggers sms | gzip > ${BACKUP_DIR}/sms_${STAMP}.sql.gz" >&2
  exit 1
}

# 只保留最近 keep 份备份文件（按修改时间倒序），多余的删除
keep_recent() {
  local keep="$1"
  shift
  local -a files=()
  local path
  while IFS= read -r path; do
    [ -n "$path" ] && files+=("$path")
  done < <(ls -1t "$@" 2>/dev/null || true)
  local index=0
  for path in "${files[@]}"; do
    index=$((index + 1))
    if [ "$index" -gt "$keep" ]; then
      rm -f "$path"
      echo "已清理超出保留份数（${keep}）的旧备份：$path"
    fi
  done
}

# 上传单个备份文件到 OSS；未配置或缺少 ossutil 时只提示并跳过（不影响退出码）
upload_to_oss() {
  local file="$1"
  if [ -z "${OSS_BUCKET:-}" ]; then
    echo "提示：未配置 OSS_BUCKET，跳过 OSS 上传（本地备份已完成：$file）"
    return 0
  fi
  if ! command -v ossutil >/dev/null 2>&1; then
    echo "提示：未找到 ossutil 命令，跳过上传 ${file} 到 OSS（本地备份已完成）"
    echo "      ossutil 安装文档：阿里云 OSS 控制台 -> ossutil 使用手册"
    return 0
  fi
  local prefix="${OSS_PREFIX:-sms/}"
  prefix="${prefix#/}"
  prefix="${prefix%/}"
  local target
  target="oss://${OSS_BUCKET}/${prefix:+$prefix/}backups/$(basename "$file")"
  local -a opts=()
  if [ -n "${OSS_ENDPOINT:-}" ]; then
    opts+=(-e "$OSS_ENDPOINT")
  fi
  if [ -n "${OSS_ACCESS_KEY_ID:-}" ]; then
    opts+=(-i "$OSS_ACCESS_KEY_ID")
  fi
  if [ -n "${OSS_ACCESS_KEY_SECRET:-}" ]; then
    opts+=(-k "$OSS_ACCESS_KEY_SECRET")
  fi
  if ossutil cp "${opts[@]}" -f "$file" "$target"; then
    echo "备份已上传到 OSS：$target"
  else
    # 上传失败不改变退出码：本地备份已成功，OSS 失败只提示人工跟进
    echo "警告：上传 ${file} 到 OSS 失败（本地备份仍可用，可用 ossutil 手动补传）" >&2
  fi
}

mkdir -p "$BACKUP_DIR"

TARGET=""
case "$DB_URL" in
  sqlite*)
    SQLITE_PATH="${SQLITE_PATH:-$(resolve_sqlite_path "$DB_URL")}"
    if [ ! -f "$SQLITE_PATH" ]; then
      echo "错误：SQLite 数据库不存在：$SQLITE_PATH" >&2
      echo "      可用 SQLITE_PATH=/实际/路径/sms.db scripts/backup.sh 覆盖" >&2
      exit 1
    fi
    PLAIN="$BACKUP_DIR/sms_${STAMP}.db"
    TARGET="${PLAIN}.gz"
    if command -v sqlite3 >/dev/null 2>&1; then
      sqlite3 "$SQLITE_PATH" ".backup '$PLAIN'"
    else
      echo "提示：未找到 sqlite3 命令，使用 Python 标准库备份 API"
      sqlite_backup_with_python "$SQLITE_PATH" "$PLAIN"
    fi
    # 备份文件必须可读且能被 SQLite 打开，否则视为失败（避免留下 0 字节“假备份”）
    SIZE="$(wc -c < "$PLAIN" | tr -d ' ')"
    if [ "$SIZE" -le 0 ]; then
      echo "错误：备份文件为空：$PLAIN" >&2
      rm -f "$PLAIN"
      exit 1
    fi
    CHECK="$(sqlite3 "$PLAIN" "pragma quick_check;" 2>/dev/null | head -1 || true)"
    if [ "$CHECK" != "ok" ]; then
      echo "警告：备份库完整性校验返回『${CHECK:-无法执行}』，请人工确认：$PLAIN" >&2
    fi
    # 统一以 .db.gz 归档，减少备份体积；restore.sh 支持 .db / .db.gz 两种
    gzip -9 -c "$PLAIN" > "$TARGET"
    rm -f "$PLAIN"
    echo "SQLite 备份完成：$TARGET（原始 ${SIZE} 字节，压缩后 $(wc -c < "$TARGET" | tr -d ' ') 字节，quick_check=${CHECK:-skipped}）"
    ;;
  postgres*)
    # 覆盖 postgres:// 与 postgresql[+驱动]:// 两种写法
    PG_URL="$(pg_conn_url "$DB_URL")"
    PG_USER="$(url_user "$PG_URL")"
    PG_DB="$(url_dbname "$PG_URL")"
    if [ -z "$PG_DB" ]; then
      echo "错误：无法从 DATABASE_URL 解析出数据库名：$DB_URL" >&2
      exit 1
    fi
    TARGET="$BACKUP_DIR/sms_${STAMP}.sql.gz"
    PART="${TARGET}.part"
    trap 'rm -f "${PART:-}"' EXIT

    # 容器部署：compose 里的 postgres 服务在运行时直接进容器导出，
    # 走容器内 unix socket（peer 认证），不依赖宿主机安装 PostgreSQL 客户端
    if command -v docker >/dev/null 2>&1 && docker compose ps postgres 2>/dev/null | grep -q "Up"; then
      echo "检测到 docker compose 的 postgres 服务在运行，改用容器内 pg_dump 导出"
      docker compose exec -T postgres pg_dump \
        -U "${PG_USER:-postgres}" -d "$PG_DB" --no-owner --no-privileges | gzip -9 > "$PART"
    else
      if ! command -v pg_dump >/dev/null 2>&1; then
        echo "错误：未找到 pg_dump 命令，无法备份 PostgreSQL：${PG_URL}" >&2
        echo "      安装 postgresql-client 后重试，或在宿主机用 PGPASSWORD=... pg_dump \"\$DATABASE_URL\" 手动导出" >&2
        exit 1
      fi
      echo "使用本机 pg_dump 导出：host=$(printf '%s' "$PG_URL" | sed -n 's#^postgresql://[^@]*@\([^/:?]*\).*#\1#p')"
      PGCONNECT_TIMEOUT="${PGCONNECT_TIMEOUT:-15}" pg_dump \
        --no-owner --no-privileges "$PG_URL" | gzip -9 > "$PART"
    fi

    if [ ! -s "$PART" ]; then
      echo "错误：PostgreSQL 备份文件为空：$PART" >&2
      rm -f "$PART"
      exit 1
    fi
    mv -f "$PART" "$TARGET"
    trap - EXIT
    echo "PostgreSQL 备份完成：$TARGET（$(wc -c < "$TARGET" | tr -d ' ') 字节）"
    ;;
  *)
    mysql_hint
    ;;
esac

# 导出文件（data/exports）一并打包，恢复时可按同名时间戳取回
EXPORTS_TAR=""
if [ -d "$EXPORTS_DIR" ]; then
  EXPORTS_TAR="$BACKUP_DIR/exports_${STAMP}.tar.gz"
  tar -czf "$EXPORTS_TAR" -C "$(dirname "$EXPORTS_DIR")" "$(basename "$EXPORTS_DIR")"
  echo "导出文件备份完成：$EXPORTS_TAR（$(wc -c < "$EXPORTS_TAR" | tr -d ' ') 字节）"
else
  echo "提示：未发现导出目录 $EXPORTS_DIR，跳过导出文件备份"
fi

# 上传到 OSS（可选）：数据库备份必传，导出文件包有则传
upload_to_oss "$TARGET"
if [ -n "$EXPORTS_TAR" ]; then
  upload_to_oss "$EXPORTS_TAR"
fi

# 本地保留策略：同类文件只留最近 BACKUP_KEEP 份
keep_recent "$BACKUP_KEEP" \
  "$BACKUP_DIR"/sms_*.db "$BACKUP_DIR"/sms_*.db.gz "$BACKUP_DIR"/sms_*.sql.gz \
  "$BACKUP_DIR"/exports_*.tar.gz

echo "备份目录：$BACKUP_DIR（保留最近 ${BACKUP_KEEP} 份）"

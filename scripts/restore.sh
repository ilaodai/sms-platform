#!/usr/bin/env bash
# =============================================================================
# 数据恢复脚本（多租户短信平台 / SQLite）
#
# 流程（顺序即安全边界）：
#   1. 解析目标库（DATABASE_URL 或 SQLITE_PATH），确认备份文件存在且能被 SQLite 打开；
#   2. 恢复前先把“当前库”再备份一份到 <BACKUP_DIR>/pre-restore_<时间戳>.db，误操作可回退；
#   3. 要求手工输入 yes 二次确认（--dry-run 时跳过确认，只打印计划）；
#   4. 用 sqlite3 .backup 先把备份写入临时文件，校验通过后再整体替换目标库，
#      并清掉旧的 -wal/-shm，避免恢复后残留旧 WAL 造成数据回滚。
#
# 用法：
#   scripts/restore.sh                                  # 取 BACKUP_DIR 下最新的 sms_*.db(.gz)
#   scripts/restore.sh backup/sms_20261229_101500.db    # 指定备份文件（.db.gz 同样支持）
#   scripts/restore.sh --dry-run backup/sms_xxx.db      # 只校验并打印计划，不改动任何文件
#   SQLITE_PATH=/tmp/t/sms.db scripts/restore.sh backup/sms_xxx.db   # 恢复到其它路径（演练用）
#
# 重要：恢复前先停服务，否则运行中的实例仍持有旧句柄、继续写旧 WAL：
#   docker compose stop api      或   kill <后端进程>
# MySQL 场景请用 mysql 客户端导入 mysqldump 产物（脚本末尾有提示）。
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

BACKUP_DIR="${BACKUP_DIR:-backup}"
EXPORTS_DIR="${EXPORTS_DIR:-backend/data/exports}"
DB_URL="${DATABASE_URL:-sqlite:///backend/data/sms.db}"
DRY_RUN=0
BACKUP_FILE=""

usage() {
  sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
  case "$1" in
    -n|--dry-run) DRY_RUN=1 ;;
    -h|--help) usage; exit 0 ;;
    -*) echo "未知参数：$1（可用 --dry-run / --help）" >&2; exit 2 ;;
    *) BACKUP_FILE="$1" ;;
  esac
  shift
done

resolve_sqlite_path() {
  local url="$1" path
  path="${url#sqlite:///}"
  path="${path#sqlite://}"
  path="${path%%\?*}"
  if [ ! -f "$path" ] && [ "${path#/app/}" != "$path" ]; then
    # /app/backend/data/sms.db -> backend/data/sms.db（仓库根目录相对路径）
    local host_path="${path#/app/}"
    if [ -f "$host_path" ]; then
      path="$host_path"
    fi
  fi
  printf '%s' "$path"
}

if [[ "$DB_URL" != sqlite* ]] && [ -z "${SQLITE_PATH:-}" ]; then
  cat >&2 <<EOF
当前 DATABASE_URL 不是 SQLite：${DB_URL}
本脚本只处理 SQLite。MySQL 恢复请用 mysql 客户端导入 mysqldump 产物，例如：
  gunzip -c ${BACKUP_DIR}/sms_YYYYmmdd_HHMMSS.sql.gz | mysql -h127.0.0.1 -P3306 -usms -p sms
EOF
  exit 1
fi

TARGET_DB="${SQLITE_PATH:-$(resolve_sqlite_path "$DB_URL")}"

# 未指定备份文件时，取备份目录里最新的 sms_*.db 或 sms_*.db.gz
if [ -z "$BACKUP_FILE" ]; then
  BACKUP_FILE="$(ls -1t "$BACKUP_DIR"/sms_*.db "$BACKUP_DIR"/sms_*.db.gz 2>/dev/null | head -1 || true)"
  if [ -z "$BACKUP_FILE" ]; then
    echo "错误：未在 $BACKUP_DIR 找到 sms_*.db(.gz)，请显式传入备份文件路径" >&2
    exit 1
  fi
  echo "未指定备份文件，自动选用最新：$BACKUP_FILE"
fi

if [ ! -f "$BACKUP_FILE" ]; then
  echo "错误：备份文件不存在：$BACKUP_FILE" >&2
  exit 1
fi
if [ "$(wc -c < "$BACKUP_FILE" | tr -d ' ')" -le 0 ]; then
  echo "错误：备份文件为空：$BACKUP_FILE" >&2
  exit 1
fi
if ! command -v sqlite3 >/dev/null 2>&1; then
  echo "错误：未找到 sqlite3 命令，无法校验/恢复" >&2
  exit 1
fi

# 备份原始文件名（.db.gz 解压后 BACKUP_FILE 会指向临时文件，展示与取时间戳都用它）
RAW_BACKUP_FILE="$BACKUP_FILE"
TMP_RESTORE=""
# 新版 scripts/backup.sh 产出 .db.gz，这里解压到临时文件后走同一套校验/恢复流程
case "$BACKUP_FILE" in
  *.gz)
    if ! command -v gunzip >/dev/null 2>&1; then
      echo "错误：备份文件是 gzip 压缩包，但未找到 gunzip 命令" >&2
      exit 1
    fi
    TMP_RESTORE_BACKUP="$(mktemp "${TMPDIR:-/tmp}/sms-restore-XXXXXX.db")"
    gunzip -c "$RAW_BACKUP_FILE" > "$TMP_RESTORE_BACKUP"
    BACKUP_FILE="$TMP_RESTORE_BACKUP"
    echo "已解压压缩备份：$RAW_BACKUP_FILE"
    ;;
esac

cleanup_tmp() {
  [ -n "${TMP_RESTORE_BACKUP:-}" ] && rm -f "$TMP_RESTORE_BACKUP"
  [ -n "${TMP_RESTORE:-}" ] && rm -f "$TMP_RESTORE"
  return 0
}
trap cleanup_tmp EXIT

CHECK="$(sqlite3 "$BACKUP_FILE" "pragma quick_check;" 2>/dev/null | head -1 || true)"
if [ "$CHECK" != "ok" ]; then
  echo "错误：备份文件无法通过 SQLite 完整性校验（quick_check=${CHECK:-打不开}）：$BACKUP_FILE" >&2
  exit 1
fi

TABLES="$(sqlite3 "$BACKUP_FILE" "select count(*) from sqlite_master where type='table';")"
echo "备份文件校验通过：$BACKUP_FILE（quick_check=ok，表数量=${TABLES}）"
echo "恢复目标库：$TARGET_DB"
[ -f "$TARGET_DB" ] && echo "目标库当前大小：$(wc -c < "$TARGET_DB" | tr -d ' ') 字节" || echo "目标库不存在，将新建"

# 同名时间戳的导出文件包（backup.sh 生成），存在则一并恢复。
# 优先在备份文件所在目录找，其次再找 BACKUP_DIR（支持跨目录指定备份文件）。
STAMP_OF_BACKUP="$(basename "$RAW_BACKUP_FILE" | sed -n -e 's/^sms_\(.*\)\.db\.gz$/\1/p' -e 's/^sms_\(.*\)\.db$/\1/p')"
EXPORTS_TAR=""
for cand in "$(dirname "$RAW_BACKUP_FILE")/exports_${STAMP_OF_BACKUP}.tar.gz" "$BACKUP_DIR/exports_${STAMP_OF_BACKUP}.tar.gz"; do
  if [ -n "$STAMP_OF_BACKUP" ] && [ -f "$cand" ]; then
    EXPORTS_TAR="$cand"
    break
  fi
done

if [ "$DRY_RUN" -eq 1 ]; then
  cat <<EOF

[dry-run] 计划如下，未改动任何文件：
  1) 预备份当前库 -> ${BACKUP_DIR}/pre-restore_<时间戳>.db（若目标库存在）
  2) 用 ${RAW_BACKUP_FILE} 覆盖 ${TARGET_DB}
  3) 清理 ${TARGET_DB}-wal / ${TARGET_DB}-shm
  4) 导出文件：${EXPORTS_TAR:-无（同一时间戳的 exports_*.tar.gz 不存在，将跳过）}
EOF
  exit 0
fi

echo
echo "即将用备份覆盖目标库，此操作不可逆。"
echo "  备份文件：$RAW_BACKUP_FILE"
echo "  目标库  ：$TARGET_DB"
printf "确认请输入 yes 回车（其它任何输入都会取消）："
read -r ANSWER
if [ "$ANSWER" != "yes" ]; then
  echo "已取消，未做任何改动。"
  exit 1
fi

# 恢复前自动备份当前库，保证误恢复可回退
if [ -f "$TARGET_DB" ]; then
  mkdir -p "$BACKUP_DIR"
  PRE="$BACKUP_DIR/pre-restore_$(date +%Y%m%d_%H%M%S).db"
  sqlite3 "$TARGET_DB" ".backup '$PRE'"
  echo "已预备份当前库：$PRE（$(wc -c < "$PRE" | tr -d ' ') 字节）"
fi

# 先恢复到临时文件，校验通过后再整体替换，避免中途失败留下半个库
mkdir -p "$(dirname "$TARGET_DB")"
TMP_RESTORE="${TARGET_DB}.restore.$$"
sqlite3 "$BACKUP_FILE" ".backup '$TMP_RESTORE'"
RESTORED_CHECK="$(sqlite3 "$TMP_RESTORE" "pragma quick_check;" | head -1)"
if [ "$RESTORED_CHECK" != "ok" ]; then
  echo "错误：临时恢复库校验失败（${RESTORED_CHECK}），目标库保持不变" >&2
  exit 1
fi
mv -f "$TMP_RESTORE" "$TARGET_DB"
TMP_RESTORE=""
# 解压出来的临时备份文件用完即删，随后取消退出清理钩子
rm -f "${TMP_RESTORE_BACKUP:-}"
TMP_RESTORE_BACKUP=""
trap - EXIT
# 旧 WAL/SHM 属于被替换掉的旧库，必须删除，否则可能被回放到新库
rm -f "${TARGET_DB}-wal" "${TARGET_DB}-shm"
echo "数据库恢复完成：$TARGET_DB（表数量=$(sqlite3 "$TARGET_DB" "select count(*) from sqlite_master where type='table';")）"

# 恢复导出文件（若有同时间戳的包）
if [ -n "$EXPORTS_TAR" ]; then
  mkdir -p "$(dirname "$EXPORTS_DIR")"
  tar -xzf "$EXPORTS_TAR" -C "$(dirname "$EXPORTS_DIR")"
  echo "导出文件已恢复：$EXPORTS_TAR -> $EXPORTS_DIR"
fi

echo "完成。请重新启动服务：docker compose up -d api（或 ./start.sh）"

"""数据库备份、校验与灾备演练。

- SQLite：使用 sqlite3 的 backup API 生成在线一致性快照，WAL 中已提交的数据一并写入；
- PostgreSQL：调用 pg_dump 导出 SQL，未安装 pg_dump 时返回明确的失败原因；
- 校验与恢复演练都在独立连接 / 临时目录中进行，绝不触碰生产库；
- 任何失败都会以 critical 级别写平台告警（send_alert）。
"""

import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy import text

from ..config import BASE_DIR, DATABASE_URL
from ..db import SessionLocal, is_postgresql, is_sqlite, now
from .alerts import send_alert

logger = logging.getLogger("sms.backup")

BACKUP_DIR = Path(
    os.getenv("BACKUP_DIR", "").strip() or (BASE_DIR / "data" / "backups")
)
# 保留最近 14 个备份文件（按修改时间倒序）
KEEP_DEFAULT = 14
# 备份中统计行数的核心表
CORE_TABLES = (
    "users",
    "enterprises",
    "members",
    "campaigns",
    "sms_messages",
    "transactions",
    "operation_logs",
)
# 备份文件名严格白名单：sms_<日期>_<时间>_<原因>.(db|sql)，拒绝一切路径分隔符与 ..
NAME_RE = re.compile(r"^sms_\d{8}_\d{6}_[a-z0-9_-]{1,32}\.(db|sql)$")
REASON_RE = re.compile(r"^sms_\d{8}_\d{6}_([a-z0-9_-]{1,32})\.(?:db|sql)$")
# 校验结果以同名 .verify.json 旁挂文件保存，重启后仍能标注「已校验」
VERIFY_SUFFIX = ".verify.json"


def sqlite_path() -> Path | None:
    """从 DATABASE_URL 解析 SQLite 库文件路径，非 SQLite 时返回 None。"""
    if not is_sqlite:
        return None
    raw = DATABASE_URL.split("///", 1)[-1].split("?")[0]
    if not raw:
        return None
    path = Path(raw)
    return path if path.is_absolute() else BASE_DIR / path


def database_kind() -> str:
    if is_postgresql:
        return "postgresql"
    return "sqlite" if is_sqlite else "unknown"


def valid_name(name: str) -> bool:
    """备份文件名是否合法（防路径穿越：只允许白名单字符且不含路径分隔符）。"""
    return bool(name) and bool(NAME_RE.match(name))


def _safe_reason(reason: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_-]", "", (reason or "").lower())[:32]
    return cleaned or "manual"


def _reason_of(name: str) -> str:
    matched = REASON_RE.match(name)
    return matched.group(1) if matched else ""


def _verify_file(name: str) -> Path:
    return BACKUP_DIR / f"{name}{VERIFY_SUFFIX}"


def _remove_companions(name: str) -> None:
    """备份文件旁的校验记录与 WAL 残留一并清理，避免目录里堆积孤儿文件。"""
    for suffix in (VERIFY_SUFFIX, "-wal", "-shm"):
        (BACKUP_DIR / f"{name}{suffix}").unlink(missing_ok=True)


def _mark_verified(path: Path, payload: dict) -> None:
    """在备份文件旁写入校验结果，失败只记日志，不影响校验本身。"""
    try:
        (path.parent / f"{path.name}{VERIFY_SUFFIX}").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
    except OSError:
        logger.warning("备份校验结果写入失败：%s", path.name)


def _read_verified(name: str) -> dict:
    try:
        return json.loads(_verify_file(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _alert(title: str, content: str) -> None:
    """失败告警：用独立会话落库并提交，异常不外抛。"""
    try:
        with SessionLocal() as db:
            send_alert(db, "critical", title, content, source="system")
            db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("备份告警写入失败")


def _quick_check(conn: sqlite3.Connection) -> str:
    row = conn.execute("PRAGMA quick_check").fetchone()
    return str(row[0]) if row else "unknown"


def _count_rows(conn: sqlite3.Connection) -> dict:
    """统计核心表行数；表中不存在时记 0，不影响其它表。"""
    existing = {
        row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    counts: dict[str, int] = {}
    for table in CORE_TABLES:
        if table not in existing:
            counts[table] = 0
            continue
        try:
            counts[table] = int(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
        except sqlite3.DatabaseError:
            counts[table] = 0
    return counts


def _count_pg_rows() -> dict:
    """PostgreSQL 备份为 SQL 文本，无法直接统计行数，改查生产库当前行数。"""
    counts: dict[str, int] = {}
    try:
        with SessionLocal() as db:
            for table in CORE_TABLES:
                try:
                    counts[table] = int(db.execute(text(f"SELECT count(*) FROM {table}")).scalar() or 0)
                except Exception:  # noqa: BLE001  表不存在时记 0
                    db.rollback()
                    counts[table] = 0
    except Exception:  # noqa: BLE001
        logger.warning("PostgreSQL 行数统计失败", exc_info=True)
    return counts


def _result(
    ok: bool,
    reason: str,
    *,
    name: str = "",
    path: Path | None = None,
    tables: dict | None = None,
    integrity: str = "",
    error: str = "",
    duration_ms: int = 0,
) -> dict:
    tables = tables or {}
    return {
        "ok": ok,
        "name": name,
        "path": str(path) if path else "",
        "reason": reason,
        "size": path.stat().st_size if path and path.is_file() else 0,
        "tables": tables,
        "rows": sum(tables.values()),
        "integrity": integrity,
        "error": error,
        "database": database_kind(),
        "created_at": now().strftime("%Y-%m-%d %H:%M:%S"),
        "duration_ms": duration_ms,
    }


def _create_sqlite_backup(stamp: str, reason: str) -> dict:
    source = sqlite_path()
    if not source or not source.is_file():
        return _result(False, reason, error=f"SQLite 数据库文件不存在：{source}")
    target = BACKUP_DIR / f"sms_{stamp}_{reason}.db"
    src = dst = None
    try:
        src = sqlite3.connect(str(source), timeout=30)
        dst = sqlite3.connect(str(target))
        src.backup(dst)
        # 备份库从 WAL 源继承了 WAL 标志，切回单文件模式，避免留下 -wal/-shm 影响拷贝与恢复
        dst.execute("PRAGMA journal_mode=DELETE").fetchone()
        dst.commit()
        integrity = _quick_check(dst)
        tables = _count_rows(dst)
        if target.stat().st_size <= 0:
            raise RuntimeError("备份文件为空")
    except Exception as exc:  # noqa: BLE001
        target.unlink(missing_ok=True)
        return _result(False, reason, error=f"{type(exc).__name__}: {exc}")
    finally:
        for conn in (dst, src):
            if conn is not None:
                conn.close()
    result = _result(
        True, reason, name=target.name, path=target, tables=tables, integrity=integrity
    )
    if integrity != "ok":
        _alert(
            "数据库备份完整性异常",
            f"备份文件 {target.name} 的 quick_check 返回「{integrity}」，请人工确认。",
        )
    _mark_verified(
        target,
        {
            "ok": integrity == "ok",
            "integrity": integrity,
            "tables": tables,
            "rows": result["rows"],
            "checked_at": result["created_at"],
        },
    )
    logger.info(
        "SQLite 备份完成：%s（%s 字节，quick_check=%s，核心表 %s 行）",
        target.name,
        result["size"],
        integrity,
        result["rows"],
    )
    return result


def _create_pg_backup(stamp: str, reason: str) -> dict:
    dump = shutil.which("pg_dump")
    if not dump:
        return _result(
            False, reason, error="未找到 pg_dump 命令，请先安装 PostgreSQL 客户端工具"
        )
    url = re.sub(r"^postgresql\+\w+://", "postgresql://", DATABASE_URL)
    target = BACKUP_DIR / f"sms_{stamp}_{reason}.sql"
    try:
        proc = subprocess.run(
            [dump, "--no-owner", "--no-privileges", "--file", str(target), url],
            capture_output=True,
            text=True,
            timeout=600,
        )
    except Exception as exc:  # noqa: BLE001
        target.unlink(missing_ok=True)
        return _result(False, reason, error=f"{type(exc).__name__}: {exc}")
    if proc.returncode != 0:
        target.unlink(missing_ok=True)
        detail = (proc.stderr or proc.stdout or "").strip()[:300]
        return _result(False, reason, error=f"pg_dump 退出码 {proc.returncode}：{detail}")
    tables = _count_pg_rows()
    result = _result(True, reason, name=target.name, path=target, tables=tables, integrity="pg_dump")
    _mark_verified(
        target,
        {
            "ok": True,
            "integrity": "pg_dump",
            "tables": tables,
            "rows": result["rows"],
            "checked_at": result["created_at"],
        },
    )
    logger.info("PostgreSQL 备份完成：%s（%s 字节）", target.name, result["size"])
    return result


def create_backup(reason: str = "manual") -> dict:
    """生成一次备份，返回文件信息与核心表行数；失败时告警并返回 ok=False。"""
    started = time.perf_counter()
    reason = _safe_reason(reason)
    try:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = now().strftime("%Y%m%d_%H%M%S")
        result = (
            _create_sqlite_backup(stamp, reason)
            if is_sqlite
            else _create_pg_backup(stamp, reason)
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("数据库备份失败")
        result = _result(False, reason, error=f"{type(exc).__name__}: {exc}")
    result["duration_ms"] = int((time.perf_counter() - started) * 1000)
    if not result["ok"]:
        _alert("数据库备份失败", f"原因：{reason}\n错误：{result['error']}")
        logger.error("数据库备份失败（原因=%s）：%s", reason, result["error"])
    return result


def verify_backup(path: str | Path) -> dict:
    """打开备份库执行 quick_check 并统计行数，返回 {ok, integrity, tables, rows, duration_ms}。"""
    started = time.perf_counter()
    target = Path(path)
    if not target.is_file():
        result = {
            "ok": False,
            "integrity": "",
            "tables": {},
            "rows": 0,
            "error": f"备份文件不存在：{target.name}",
            "duration_ms": 0,
        }
        _alert("备份校验失败", result["error"])
        return result
    if target.suffix != ".db":
        return {
            "ok": False,
            "integrity": "",
            "tables": {},
            "rows": 0,
            "error": "仅支持校验 SQLite 备份文件（.db）",
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }
    integrity, tables, error = "", {}, ""
    try:
        conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True, timeout=10)
        try:
            integrity = _quick_check(conn)
            tables = _count_rows(conn)
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    ok = integrity == "ok" and not error
    result = {
        "ok": ok,
        "integrity": integrity,
        "tables": tables,
        "rows": sum(tables.values()),
        "error": error,
        "duration_ms": int((time.perf_counter() - started) * 1000),
    }
    _mark_verified(
        target,
        {
            "ok": ok,
            "integrity": integrity,
            "tables": tables,
            "rows": result["rows"],
            "checked_at": now().strftime("%Y-%m-%d %H:%M:%S"),
        },
    )
    if not ok:
        _alert(
            "备份校验失败",
            f"备份文件 {target.name} 校验失败（quick_check={integrity or '无法执行'}）：{error}",
        )
    logger.info(
        "备份校验完成：%s（quick_check=%s，核心表 %s 行，耗时 %sms）",
        target.name,
        integrity or "无法执行",
        result["rows"],
        result["duration_ms"],
    )
    return result


def _mask_phone(phone: str) -> str:
    value = (phone or "").strip()
    if len(value) < 8:
        return value
    return f"{value[:3]}****{value[-4:]}"


def _sample_queries(conn: sqlite3.Connection) -> dict:
    """恢复演练抽样：会员数与最近一条短信，验证备份数据可用。"""
    samples: dict = {}
    try:
        samples["members"] = int(conn.execute("SELECT count(*) FROM members").fetchone()[0])
    except sqlite3.DatabaseError:
        samples["members"] = 0
    try:
        row = conn.execute(
            "SELECT id, phone, status, sent_at, created_at FROM sms_messages "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        samples["last_message"] = (
            {
                "id": row[0],
                "phone": _mask_phone(row[1]),
                "status": row[2],
                "sent_at": str(row[3] or ""),
                "created_at": str(row[4] or ""),
            }
            if row
            else None
        )
    except sqlite3.DatabaseError:
        samples["last_message"] = None
    return samples


def restore_drill(path: str | Path) -> dict:
    """恢复演练：把备份复制到临时目录，在临时库上校验并抽样，完成后删除临时库。"""
    started = time.perf_counter()
    target = Path(path)
    if not target.is_file():
        error = f"备份文件不存在：{target.name}"
        _alert("恢复演练失败", error)
        return {"ok": False, "name": target.name, "error": error, "duration_ms": 0}
    if not is_sqlite:
        return {
            "ok": False,
            "name": target.name,
            "error": "恢复演练仅支持 SQLite 备份",
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }
    if target.suffix != ".db":
        return {
            "ok": False,
            "name": target.name,
            "error": "恢复演练仅支持 SQLite 备份文件（.db）",
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }
    tmpdir = Path(tempfile.mkdtemp(prefix="sms-drill-"))
    temp_db = tmpdir / "sms.db"
    verify: dict = {}
    samples: dict = {}
    error = ""
    try:
        src = sqlite3.connect(f"file:{target}?mode=ro", uri=True, timeout=10)
        dst = sqlite3.connect(str(temp_db))
        try:
            with dst:
                src.backup(dst)
        finally:
            dst.close()
            src.close()
        verify = verify_backup(temp_db)
        conn = sqlite3.connect(f"file:{temp_db}?mode=ro", uri=True, timeout=10)
        try:
            samples = _sample_queries(conn)
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        # 临时库只用于演练，无论成功与否都删除，生产库始终保持不变
        shutil.rmtree(tmpdir, ignore_errors=True)
    ok = bool(verify.get("ok")) and not error
    result = {
        "ok": ok,
        "name": target.name,
        "integrity": verify.get("integrity", ""),
        "tables": verify.get("tables", {}),
        "rows": verify.get("rows", 0),
        "samples": samples,
        "error": error or verify.get("error", ""),
        "duration_ms": int((time.perf_counter() - started) * 1000),
    }
    if not ok:
        _alert(
            "恢复演练失败",
            f"备份文件 {target.name} 恢复演练失败：{result['error'] or '校验未通过'}",
        )
    logger.info(
        "恢复演练完成：%s（quick_check=%s，会员 %s，耗时 %sms）",
        target.name,
        result["integrity"] or "无法执行",
        samples.get("members", 0),
        result["duration_ms"],
    )
    return result


def list_backups() -> list[dict]:
    """列出备份目录中的文件（按修改时间倒序），并带上校验结果与行数摘要。"""
    if not BACKUP_DIR.is_dir():
        return []
    files = [
        path
        for path in BACKUP_DIR.iterdir()
        if path.is_file() and NAME_RE.match(path.name)
    ]
    files.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    items = []
    for path in files:
        stat = path.stat()
        meta = _read_verified(path.name)
        items.append(
            {
                "name": path.name,
                "size": stat.st_size,
                "reason": _reason_of(path.name),
                "created_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "rows": meta.get("rows", 0),
                "tables": meta.get("tables", {}),
                "verified": bool(meta.get("ok")),
                "integrity": meta.get("integrity", ""),
                "checked_at": meta.get("checked_at", ""),
            }
        )
    return items


def overview() -> dict:
    """管理端列表所需的总览信息：文件清单、保留策略与最近备份时间。"""
    items = list_backups()
    return {
        "items": items,
        "retention": KEEP_DEFAULT,
        "backup_dir": str(BACKUP_DIR),
        "database": database_kind(),
        "last_backup_at": items[0]["created_at"] if items else "",
    }


def delete_backup(name: str) -> dict:
    """删除指定备份文件与其校验记录；文件名必须通过白名单校验。"""
    if not valid_name(name):
        raise ValueError("备份文件名不合法")
    path = BACKUP_DIR / name
    if not path.is_file():
        raise FileNotFoundError(name)
    size = path.stat().st_size
    path.unlink()
    _remove_companions(name)
    logger.info("备份文件已删除：%s（%s 字节）", name, size)
    return {"name": name, "size": size}


def cleanup_keep(keep: int = KEEP_DEFAULT) -> dict:
    """只保留最近 keep 个备份文件（含校验旁挂文件），返回删除清单。"""
    keep = max(int(keep or KEEP_DEFAULT), 1)
    if not BACKUP_DIR.is_dir():
        return {"keep": keep, "removed": [], "count": 0}
    files = [
        path
        for path in BACKUP_DIR.iterdir()
        if path.is_file() and NAME_RE.match(path.name)
    ]
    files.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    removed: list[str] = []
    for path in files[keep:]:
        try:
            path.unlink()
            _remove_companions(path.name)
            removed.append(path.name)
        except OSError:
            logger.warning("清理备份文件失败：%s", path.name)
    if removed:
        logger.info("备份清理完成：删除 %s 个历史文件（保留最近 %s 个）", len(removed), keep)
    return {"keep": keep, "removed": removed, "count": len(removed)}

"""操作日志防篡改：哈希链（HMAC-SHA256）实现。

链的组织方式：
1. 全局单链：operation_logs 全表按 id 升序串成一条链，每行保存
   prev_hash（上一条的 entry_hash，首条为空串）与 entry_hash（本行内容的 HMAC-SHA256）；
2. 企业日志是全局链的一部分（enterprise_id 只是行上的一个普通字段），因此企业端校验
   同样需要沿全局链顺序重算，但只对外返回「本企业」的断链情况，不泄露其它租户的日志内容；
3. 直接改库（detail/action/... 任一字段）→ 本行重算结果与 entry_hash 不一致，判定篡改；
   删除中间某行 → 后一行的 prev_hash 与上一条 entry_hash 对不上，判定链断裂；
4. 密钥取 config.SECRET_KEY，日志内容本身不含密钥，改库方无法自行重算哈希。
"""

import hashlib
import hmac
import logging
import re
import time
from collections import deque
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..config import SECRET_KEY
from ..db import now
from ..models import OperationLog

logger = logging.getLogger("sms.audit")

# 时间统一到秒，保证写入与校验两侧格式完全一致
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
# 字段分隔符：使用单元分隔符，避免 detail/target 中出现普通分隔符导致拼接歧义
FIELD_SEP = "\x1f"
# 并发写入冲突时的重试次数（SQLite 写串行，重试一次基本足够）
MAX_RETRY = 3
# 重试的指数退避基数（秒）：0.05 / 0.10 / 0.20
BACKOFF_BASE = 0.05
# SQLite 写冲突错误码：SQLITE_BUSY(5) 与 SQLITE_BUSY_SNAPSHOT(517)，两者都表现为 database is locked
SQLITE_BUSY_CODES = (5, 517)
# 断链时返回的上下文行数
CONTEXT_SIZE = 5
# 11 位手机号：前后不能紧邻其它数字，避免误伤订单号、编号等更长数字串
PHONE_PATTERN = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")


def mask_phone(text: str) -> str:
    """把文本里的手机号按 138****1234 形式打码（保留前 3 位与后 4 位）。

    在入库前调用：哈希基于脱敏后的内容计算，因此不影响哈希链校验。
    """
    if not text:
        return text
    return PHONE_PATTERN.sub(lambda match: f"{match.group(0)[:3]}****{match.group(0)[7:]}", text)


def _time_text(value) -> str:
    """时间统一格式化为 YYYY-MM-DD HH:MM:SS，空值返回空串。"""
    if not value:
        return ""
    if isinstance(value, datetime):
        return value.strftime(TIME_FORMAT)
    return str(value)


def entry_payload(entry, prev_hash: str) -> str:
    """参与哈希的规范字符串：字段顺序固定、分隔符固定、时间统一到秒。

    当前 operation_logs 未单独存储 user_id，统一取 0（字段占位，保证序列稳定）；
    username 取 actor 字段。后续若新增列，不改动已有顺序，只在末尾追加。
    """
    enterprise_id = entry.enterprise_id
    user_id = getattr(entry, "user_id", None)
    return FIELD_SEP.join(
        [
            "" if entry.id is None else str(entry.id),
            "" if enterprise_id is None else str(enterprise_id),
            "0" if user_id is None else str(user_id),
            entry.actor or "",
            entry.action or "",
            entry.target or "",
            entry.detail or "",
            entry.ip or "",
            _time_text(entry.created_at),
            prev_hash or "",
        ]
    )


def compute_hash(secret: str, entry, prev_hash: str) -> str:
    """计算单条日志的 HMAC-SHA256（hex），key 为 SECRET_KEY。"""
    message = entry_payload(entry, prev_hash).encode("utf-8")
    return hmac.new((secret or "").encode("utf-8"), message, hashlib.sha256).hexdigest()


def _last_hash(db: Session) -> str:
    """当前链尾的 entry_hash（表为空时返回空串）。"""
    return db.scalar(select(OperationLog.entry_hash).order_by(OperationLog.id.desc()).limit(1)) or ""


def _is_sqlite_busy(exc: SQLAlchemyError) -> bool:
    """判断异常是否为 SQLite 写锁冲突（database is locked）。"""
    orig = getattr(exc, "orig", None)
    if getattr(orig, "sqlite_errorcode", None) in SQLITE_BUSY_CODES:
        return True
    return "database is locked" in str(orig or exc).lower()


def _session_clean(db: Session) -> bool:
    """会话里没有待写入的业务改动，回滚只会丢弃只读快照，不会丢业务数据。"""
    return not (db.new or db.dirty or db.deleted)


def append(
    db: Session,
    *,
    action: str,
    actor: str = "system",
    role: str = "system",
    enterprise_id: int | None = None,
    target: str = "",
    detail: str = "",
    ip: str = "",
    created_at: datetime | None = None,
) -> OperationLog:
    """新增一条操作日志并接入哈希链（与调用方共用同一事务，不在此提交）。

    取链尾 entry_hash 作为 prev_hash，插入取得主键后重算 entry_hash 回写；
    并发写冲突时用 SAVEPOINT 重试，失败不污染调用方事务中的其它改动。

    SQLite 特有处理：延迟事务（先 SELECT 后 INSERT）在拿到读快照后，
    若另一连接已提交，本次事务就无法再升级为写锁（SQLITE_BUSY / BUSY_SNAPSHOT，
    也就是日志里的 database is locked）。此时会话里若没有未提交的业务改动，
    直接回滚丢掉旧快照再重试，避免把偶发的写锁争用放大成接口 500。

    detail 里的手机号在入库前先脱敏，因此参与哈希的就是脱敏后的内容，链校验不受影响。
    """
    created_at = created_at or now()
    for attempt in range(1, MAX_RETRY + 1):
        try:
            with db.begin_nested():
                prev_hash = _last_hash(db)
                entry = OperationLog(
                    actor=actor or "",
                    role=role or "",
                    enterprise_id=enterprise_id,
                    action=action or "",
                    target=target or "",
                    detail=mask_phone(detail or ""),
                    ip=ip or "",
                    prev_hash=prev_hash,
                    created_at=created_at,
                )
                db.add(entry)
                db.flush()  # 先取得自增 id，id 参与哈希
                entry.entry_hash = compute_hash(SECRET_KEY, entry, prev_hash)
                db.flush()
            return entry
        except SQLAlchemyError as exc:
            if attempt >= MAX_RETRY:
                raise
            delay = BACKOFF_BASE * (2 ** (attempt - 1))
            if _is_sqlite_busy(exc) and _session_clean(db):
                logger.warning("操作日志入链遇到 SQLite 写锁冲突，回滚快照后重试（第 %s 次）", attempt)
                db.rollback()
            else:
                logger.warning("操作日志入链失败，%.0fms 后重试（第 %s 次）", delay * 1000, attempt, exc_info=True)
                db.expire_all()
            time.sleep(delay)
    raise RuntimeError("操作日志入链失败")  # pragma: no cover  理论上不可达


def backfill(db: Session, dry_run: bool = False) -> dict:
    """对 entry_hash 为空的历史日志按 id 升序补齐链，可重复执行。

    - 已有 entry_hash 的行保持原样（不改动历史哈希，避免掩盖篡改痕迹），只作为链的输入；
    - dry_run 为 True 时只统计不写库，由调用方决定是否提交。
    """
    rows = db.scalars(select(OperationLog).order_by(OperationLog.id.asc())).all()
    prev_hash = ""
    filled = 0
    skipped_mismatch = 0
    for row in rows:
        if row.entry_hash:
            if row.prev_hash != prev_hash:
                skipped_mismatch += 1
            prev_hash = row.entry_hash
            continue
        expected = compute_hash(SECRET_KEY, row, prev_hash)
        if dry_run:
            prev_hash = expected
            filled += 1
            continue
        row.prev_hash = prev_hash
        row.entry_hash = expected
        prev_hash = expected
        filled += 1
    if not dry_run:
        db.flush()
    return {
        "checked": len(rows),
        "filled": filled,
        "skipped_mismatch": skipped_mismatch,
        "dry_run": dry_run,
    }


def _context_row(row: OperationLog, broken: bool = False) -> dict:
    return {
        "id": row.id,
        "enterprise_id": row.enterprise_id,
        "actor": row.actor,
        "role": row.role,
        "action": row.action,
        "target": row.target,
        "detail": row.detail,
        "ip": row.ip,
        "created_at": _time_text(row.created_at),
        "prev_hash": row.prev_hash,
        "entry_hash": row.entry_hash,
        "broken": broken,
    }


def _walk(db: Session, limit: int | None = None, stop_on_break: bool = True):
    """按 id 升序逐条重算哈希链，返回 (校验条数, 断点列表)。"""
    stmt = select(OperationLog).order_by(OperationLog.id.asc())
    if limit and limit > 0:
        stmt = stmt.limit(limit)
    rows = db.execute(stmt).scalars().yield_per(500)

    prev_hash = ""
    checked = 0
    broken: list[dict] = []
    context: deque[dict] = deque(maxlen=CONTEXT_SIZE)
    for row in rows:
        checked += 1
        expected = compute_hash(SECRET_KEY, row, prev_hash)
        reason = ""
        if not row.entry_hash:
            reason = "缺少记录哈希，该日志未入链"
        elif row.prev_hash != prev_hash:
            reason = "前序哈希与上一条记录不一致，链已断裂（可能有记录被删除或改动）"
        elif row.entry_hash != expected:
            reason = "记录内容与哈希不一致，疑似被篡改"
        if reason:
            broken.append(
                {
                    "id": row.id,
                    "enterprise_id": row.enterprise_id,
                    "reason": reason,
                    "expected": expected,
                    "actual": row.entry_hash,
                    "prev_expected": prev_hash,
                    "prev_actual": row.prev_hash,
                    "context": list(context) + [_context_row(row, broken=True)],
                }
            )
            if stop_on_break:
                break
        # 断点后继续校验时以本行为新基准，保证后续行仍能单独判断自身是否被改动
        prev_hash = row.entry_hash or expected
        context.append(_context_row(row))
    return checked, broken


def verify(db: Session, limit: int | None = None) -> dict:
    """全量校验全局哈希链：发现断链立即停止，返回首个断点与上下文 5 条。

    返回 {checked, broken, ok}：checked 为已校验条数（链路完整时等于日志总条数）。
    """
    checked, broken = _walk(db, limit=limit, stop_on_break=True)
    return {"checked": checked, "broken": broken, "ok": not broken}


def verify_enterprise(db: Session, enterprise_id: int, limit: int | None = None) -> dict:
    """企业端校验：沿全局链逐条重算，但只返回本企业的断链情况。

    返回 {checked, broken, ok, chain_note}：checked 为本企业日志条数；
    其它租户日志处出现的异常只在 chain_note 中提示，不返回其 id 与内容。
    """
    _, broken = _walk(db, limit=limit, stop_on_break=False)
    own = [item for item in broken if item["enterprise_id"] == enterprise_id]
    others = len(broken) - len(own)
    for item in own:
        # 上下文只保留本企业日志，避免把其它租户的日志内容返回给企业账号
        item["context"] = [
            row for row in item["context"] if row["enterprise_id"] == enterprise_id
        ]

    checked = db.scalar(
        select(func.count(OperationLog.id)).where(OperationLog.enterprise_id == enterprise_id)
    ) or 0

    chain_note = ""
    if others:
        chain_note = "全局链在其它租户的日志处存在异常，本企业日志已按行单独校验"
    return {
        "checked": int(checked),
        "broken": own[:1],
        "ok": not own,
        "chain_note": chain_note,
    }

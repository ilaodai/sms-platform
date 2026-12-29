"""前端错误监控：公开上报接口 + 平台管理端查询与处理接口。

上报接口无需登录，因此做了两层保护：
1. 同 IP 每分钟最多 30 条，超出直接返回 204（静默丢弃，前端不感知）；
2. 相同 error fingerprint 在 5 分钟内新增达到 10 次时生成一次 warning 告警（每个窗口仅一次）。
"""

import hashlib
import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import admin_role_of, client_ip, get_admin, log
from ..models import ClientError, User
from ..services.alerts import send_alert
from ..utils import paginate

# 上报限流窗口与阈值
REPORT_WINDOW_SECONDS = 60
REPORT_MAX_PER_MINUTE = 30
# 同一错误的突增判定窗口与阈值
BURST_WINDOW_SECONDS = 300
BURST_ALERT_THRESHOLD = 10
# 上报内容长度上限：与模型字段长度保持一致，避免超长内容写库报错
STACK_MAX_LENGTH = 8000

_rate_lock = threading.Lock()
_report_hits: dict[str, deque[float]] = defaultdict(deque)
_burst_hits: dict[str, deque[float]] = defaultdict(deque)

report_router = APIRouter(tags=["前端错误上报"])
router = APIRouter(prefix="/api/admin/client-errors", tags=["管理后台-前端错误"])


class ClientErrorIn(BaseModel):
    """前端上报入参：字段均可空，避免脏数据导致 422 被浏览器重试。"""

    message: str = ""
    stack: str = ""
    page: str = ""
    version: str = ""
    browser: str = ""


def _fingerprint(message: str, page: str, stack: str) -> str:
    """错误指纹：message + page + stack 前 500 字符的 sha256，用于聚合同一错误。"""
    raw = f"{message}{page}{stack[:500]}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _rate_limited(ip: str) -> bool:
    """滑动窗口限流：同 IP 每分钟最多 30 条上报，返回 True 表示应丢弃。"""
    if not ip:
        return False
    current = time.monotonic()
    with _rate_lock:
        # 顺带清理窗口已空的 IP，避免内存随访问来源持续增长
        for key in [k for k, v in _report_hits.items() if not v]:
            del _report_hits[key]
        window = _report_hits[ip]
        while window and current - window[0] > REPORT_WINDOW_SECONDS:
            window.popleft()
        if len(window) >= REPORT_MAX_PER_MINUTE:
            return True
        window.append(current)
        return False


def _burst_count(fingerprint: str) -> int:
    """记录一次上报并返回该 fingerprint 近 5 分钟内的新增次数。"""
    current = time.monotonic()
    with _rate_lock:
        # 超过窗口未再出现的 fingerprint 直接丢弃记录
        for key in [
            k for k, v in _burst_hits.items() if not v or current - v[-1] > BURST_WINDOW_SECONDS
        ]:
            del _burst_hits[key]
        window = _burst_hits[fingerprint]
        window.append(current)
        return len(window)


@report_router.post("/api/client-errors", status_code=204)
def report_client_error(
    payload: ClientErrorIn,
    request: Request,
    db: Session = Depends(get_db),
):
    """前端错误上报：无需登录，按 fingerprint 聚合；限流或内容为空一律静默返回 204。"""
    if _rate_limited(client_ip(request)):
        return Response(status_code=204)
    message = (payload.message or "").strip()[:300]
    if not message:
        return Response(status_code=204)
    page = (payload.page or "").strip()[:200]
    stack = (payload.stack or "").strip()[:STACK_MAX_LENGTH]
    version = (payload.version or "").strip()[:40]
    browser = (payload.browser or "").strip()[:120]
    fingerprint = _fingerprint(message, page, stack)

    item = db.scalar(select(ClientError).where(ClientError.fingerprint == fingerprint))
    if item:
        item.count = (item.count or 0) + 1
        item.last_at = now()
    else:
        db.add(
            ClientError(
                fingerprint=fingerprint,
                message=message,
                stack=stack,
                page=page,
                version=version,
                browser=browser,
                count=1,
                first_at=now(),
                last_at=now(),
                status="open",
            )
        )
    # 首次达到阈值时告警：窗口内后续上报不再重复触发
    hits = _burst_count(fingerprint)
    if hits == BURST_ALERT_THRESHOLD:
        send_alert(
            db,
            "warning",
            "前端错误突增",
            (
                f"错误：{message[:150]}\n"
                f"页面：{page or '-'}　版本：{version or '-'}\n"
                f"近 5 分钟新增 {hits} 次，请前往「前端错误」页面查看堆栈"
            )[:400],
            source="system",
        )
    db.commit()
    return Response(status_code=204)


def _row(item: ClientError) -> dict:
    return {
        "id": item.id,
        "fingerprint": item.fingerprint,
        "message": item.message,
        "page": item.page,
        "version": item.version,
        "browser": item.browser,
        "user_role": item.user_role,
        "count": item.count,
        "first_at": item.first_at.strftime("%Y-%m-%d %H:%M:%S") if item.first_at else "",
        "last_at": item.last_at.strftime("%Y-%m-%d %H:%M:%S") if item.last_at else "",
        "status": item.status,
    }


def _get_or_404(db: Session, error_id: int) -> ClientError:
    item = db.get(ClientError, error_id)
    if not item:
        raise HTTPException(status_code=404, detail="前端错误记录不存在")
    return item


@router.get("")
def list_client_errors(
    status: str = "",
    keyword: str = "",
    page: int = 1,
    size: int = 20,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """前端错误列表：按最近出现时间倒序，支持状态与关键字（错误信息 / 页面）筛选。"""
    query = select(ClientError)
    if status in ("open", "ignored"):
        query = query.where(ClientError.status == status)
    text = (keyword or "").strip()
    if text:
        like = f"%{text}%"
        query = query.where(or_(ClientError.message.like(like), ClientError.page.like(like)))
    items, total, page, size = paginate(
        query.order_by(ClientError.last_at.desc(), ClientError.id.desc()), page, size, db
    )
    return {"items": [_row(i) for i in items], "total": total, "page": page, "size": size}


@router.get("/{error_id}")
def get_client_error(
    error_id: int,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """错误详情：附带完整堆栈。"""
    item = _get_or_404(db, error_id)
    return {**_row(item), "stack": item.stack}


@router.post("/{error_id}/ignore")
def ignore_client_error(
    error_id: int,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    item = _get_or_404(db, error_id)
    item.status = "ignored"
    log(db, admin, "忽略前端错误", target=item.message[:100], detail=item.page)
    db.commit()
    return _row(item)


@router.post("/{error_id}/reopen")
def reopen_client_error(
    error_id: int,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    item = _get_or_404(db, error_id)
    item.status = "open"
    log(db, admin, "恢复前端错误", target=item.message[:100], detail=item.page)
    db.commit()
    return _row(item)


@router.delete("/{error_id}")
def delete_client_error(
    error_id: int,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """删除错误记录：仅超级管理员，用于清理测试或已彻底修复的历史错误。"""
    if admin_role_of(admin) != "owner":
        raise HTTPException(status_code=403, detail="仅超级管理员可删除前端错误记录")
    item = _get_or_404(db, error_id)
    db.delete(item)
    log(db, admin, "删除前端错误", target=item.message[:100], detail=item.page)
    db.commit()
    return {"message": "已删除", "id": error_id}

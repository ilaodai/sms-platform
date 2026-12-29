import io
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_enterprise_context, log, team_role
from ..models import ApiCallLog, Enterprise, Notification, OperationLog, User
from ..serializers import api_call_log_dict, notification_dict
from ..services import audit
from ..services.alerts import send_alert
from ..utils import paginate

router = APIRouter(prefix="/api/console", tags=["企业-消息与日志"])


@router.get("/notifications")
def list_notifications(
    page: int = 1,
    size: int = 20,
    status: str = "all",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(Notification).where(Notification.enterprise_id == enterprise.id)
    if status == "unread":
        query = query.where(Notification.is_read.is_(False))
    items, total, page, size = paginate(query.order_by(Notification.id.desc()), page, size, db)
    unread = db.scalar(
        select(func.count(Notification.id)).where(
            Notification.enterprise_id == enterprise.id, Notification.is_read.is_(False)
        )
    ) or 0
    return {
        "items": [notification_dict(i) for i in items],
        "total": total,
        "page": page,
        "size": size,
        "unread": unread,
    }


@router.get("/notifications/unread")
def unread_count(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    count = db.scalar(
        select(func.count(Notification.id)).where(
            Notification.enterprise_id == enterprise.id, Notification.is_read.is_(False)
        )
    ) or 0
    return {"count": count}


@router.post("/notifications/{notification_id}/read")
def mark_read(
    notification_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    item = db.get(Notification, notification_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="消息不存在")
    item.is_read = True
    db.commit()
    return notification_dict(item)


@router.post("/notifications/read-all")
def mark_all_read(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    items = db.scalars(
        select(Notification).where(
            Notification.enterprise_id == enterprise.id, Notification.is_read.is_(False)
        )
    ).all()
    for item in items:
        item.is_read = True
    db.commit()
    return {"message": "已全部标记为已读", "count": len(items)}


def _parse_day(text: str) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.strptime(text.strip(), "%Y-%m-%d")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD") from exc


def _enterprise_log_query(enterprise_id: int, keyword: str, start: str, end: str):
    query = select(OperationLog).where(OperationLog.enterprise_id == enterprise_id)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.where(
            or_(
                OperationLog.actor.like(like),
                OperationLog.action.like(like),
                OperationLog.target.like(like),
            )
        )
    start_at = _parse_day(start)
    end_at = _parse_day(end)
    if start_at:
        query = query.where(OperationLog.created_at >= start_at)
    if end_at:
        query = query.where(OperationLog.created_at < end_at + timedelta(days=1))
    return query


@router.get("/logs")
def list_enterprise_logs(
    page: int = 1,
    size: int = 20,
    keyword: str = "",
    start: str = "",
    end: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = _enterprise_log_query(enterprise.id, keyword, start, end)
    items, total, page, size = paginate(query.order_by(OperationLog.id.desc()), page, size, db)
    rows = [
        {
            "id": item.id,
            "actor": item.actor,
            "role": item.role,
            "action": item.action,
            "target": item.target,
            "detail": item.detail,
            "ip": item.ip,
            "created_at": item.created_at.strftime("%Y-%m-%d %H:%M:%S") if item.created_at else None,
        }
        for item in items
    ]
    return {"items": rows, "total": total, "page": page, "size": size}


@router.get("/logs/verify")
def verify_enterprise_logs(
    limit: int = 0,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """本企业操作日志完整性校验（企业主账号）。

    平台使用一条全局哈希链，本接口沿全局链逐条重算，但只返回本企业的断链情况，
    结果以「本企业日志均校验通过 / 本企业日志存在异常」表述；异常时生成 critical 告警。
    """
    user, enterprise = ctx
    if team_role(user) != "owner":
        raise HTTPException(status_code=403, detail="仅企业主账号可校验操作日志完整性")
    # 先记录本次校验操作（自动入链），再执行校验，保证 checked 与本企业日志条数一致
    log(db, user, "校验操作日志完整性", detail="手动触发本企业哈希链校验")
    result = audit.verify_enterprise(db, enterprise.id, limit=limit or None)
    summary = "本企业日志均校验通过" if result["ok"] else "本企业日志存在异常"
    if result["ok"]:
        message = f"{summary}（共校验 {result['checked']} 条）"
    else:
        first = result["broken"][0]
        message = f"{summary}：id={first['id']} {first['reason']}"
        send_alert(
            db,
            "critical",
            "企业操作日志完整性校验失败",
            f"{enterprise.name}（#{enterprise.id}）{message}"[:400],
            source="system",
        )
    db.commit()
    result["message"] = message
    return result


@router.get("/logs/export")
def export_enterprise_logs(
    keyword: str = "",
    start: str = "",
    end: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """导出本企业操作日志，最多 2 万条。"""
    _, enterprise = ctx
    items = db.scalars(
        _enterprise_log_query(enterprise.id, keyword, start, end)
        .order_by(OperationLog.id.desc())
        .limit(20000)
    ).all()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "操作日志"
    sheet.append(["时间", "操作人", "角色", "操作", "操作对象", "详情", "IP"])
    fill = PatternFill("solid", fgColor="EAF3FF")
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.fill = fill
    role_labels = {
        "owner": "企业主账号",
        "operator": "运营",
        "finance": "财务",
        "viewer": "只读",
        "admin": "平台管理员",
        "system": "系统",
    }
    for item in items:
        sheet.append(
            [
                item.created_at.strftime("%Y-%m-%d %H:%M:%S") if item.created_at else "",
                item.actor,
                role_labels.get(item.role, item.role),
                item.action,
                item.target,
                item.detail,
                item.ip,
            ]
        )
    for index, width in enumerate([20, 16, 14, 20, 24, 40, 16], start=1):
        sheet.column_dimensions[chr(64 + index)].width = width
    stream = io.BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=operation_logs.xlsx"},
    )


@router.get("/api-logs")
def list_api_logs(
    page: int = 1,
    size: int = 20,
    status_code: int | None = None,
    keyword: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(ApiCallLog).where(ApiCallLog.enterprise_id == enterprise.id)
    if status_code:
        query = query.where(ApiCallLog.status_code == status_code)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.where(or_(ApiCallLog.path.like(like), ApiCallLog.ip.like(like)))
    items, total, page, size = paginate(query.order_by(ApiCallLog.id.desc()), page, size, db)
    return {
        "items": [api_call_log_dict(i) for i in items],
        "total": total,
        "page": page,
        "size": size,
    }

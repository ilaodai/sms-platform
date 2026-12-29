"""平台端工单处理：客服查看、回复工单并流转状态。"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import get_admin, log
from ..models import Enterprise, Ticket, TicketReply, User
from ..schemas import TicketReplyIn, TicketStatusIn
from ..serializers import fmt, ticket_dict, ticket_reply_dict
from ..services.mailer import queue_email
from ..services.notifications import notify
from ..services.notify_templates import render_scene
from ..services.settings import sla_hours
from ..services.sla import remaining_minutes as sla_remaining_minutes
from ..services.sla import sync as sync_sla
from ..utils import paginate

router = APIRouter(prefix="/api/admin", tags=["管理后台-工单处理"])

CATEGORIES = {"send": "发送问题", "billing": "计费充值", "technical": "接口技术", "other": "其他"}
PRIORITIES = {"low": "低", "normal": "普通", "high": "紧急"}
STATUSES = {"processing": "处理中", "resolved": "已解决", "closed": "已关闭"}


def _get_ticket(db: Session, ticket_id: int) -> Ticket:
    item = db.get(Ticket, ticket_id)
    if not item:
        raise HTTPException(status_code=404, detail="工单不存在")
    return item


def _detail(db: Session, item: Ticket) -> dict:
    replies = db.scalars(
        select(TicketReply).where(TicketReply.ticket_id == item.id).order_by(TicketReply.id)
    ).all()
    enterprise = db.get(Enterprise, item.enterprise_id)
    data = ticket_dict(item, len(replies), enterprise.name if enterprise else "")
    data["replies"] = [ticket_reply_dict(r) for r in replies]
    data["sla"] = _sla_summary(db, item)
    return data


def _sla_summary(db: Session, item: Ticket) -> dict:
    """管理端 SLA 摘要：响应/解决时限、是否达标与剩余时间。"""
    first_hours, resolve_hours = sla_hours(db, item.priority)
    current = now()
    # 响应是否及时：已响应按首次响应时间比较，未响应按当前时间比较；
    # 解决是否按期：已关闭按关闭时间比较（关闭后不再计算），否则按当前时间比较
    responded_at = item.first_response_at or current
    finished_at = item.closed_at if item.status == "closed" and item.closed_at else current
    response_ok = item.sla_response_due is None or responded_at <= item.sla_response_due
    resolve_ok = item.sla_resolve_due is None or finished_at <= item.sla_resolve_due
    return {
        "state": item.sla_state or "ok",
        "first_response_at": fmt(item.first_response_at),
        "response_due": fmt(item.sla_response_due),
        "resolve_due": fmt(item.sla_resolve_due),
        "response_hours": first_hours,
        "resolve_hours": resolve_hours,
        # 是否响应及时 / 是否按期解决 / 整体是否达标
        "response_ok": response_ok,
        "resolve_ok": resolve_ok,
        "met": response_ok and resolve_ok,
        "closed": item.status == "closed",
        "remaining_minutes": sla_remaining_minutes(item, current),
    }


@router.get("/tickets")
def list_tickets(
    status: str = "",
    priority: str = "",
    sla: str = "",
    keyword: str = "",
    page: int = 1,
    size: int = 20,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    query = select(Ticket).join(Enterprise, Enterprise.id == Ticket.enterprise_id)
    if status:
        query = query.where(Ticket.status == status)
    if priority:
        query = query.where(Ticket.priority == priority)
    # SLA 状态筛选：overdue 已超时 / warning 即将超时 / ok 正常
    if sla:
        query = query.where(Ticket.sla_state == sla)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.where(
            or_(Ticket.no.like(like), Ticket.title.like(like), Enterprise.name.like(like))
        )
    query = query.order_by(Ticket.updated_at.desc(), Ticket.id.desc())
    items, total, page, size = paginate(query, page, size, db)
    ids = [item.id for item in items]
    names = {
        enterprise.id: enterprise.name
        for enterprise in db.scalars(
            select(Enterprise).where(Enterprise.id.in_({item.enterprise_id for item in items} or {0}))
        )
    }
    counts: dict[int, int] = {}
    if ids:
        rows = db.execute(
            select(TicketReply.ticket_id, func.count(TicketReply.id))
            .where(TicketReply.ticket_id.in_(ids))
            .group_by(TicketReply.ticket_id)
        ).all()
        counts = {ticket_id: count for ticket_id, count in rows}
    return {
        "items": [
            ticket_dict(item, counts.get(item.id, 0), names.get(item.enterprise_id, "")) for item in items
        ],
        "total": total,
        "page": page,
        "size": size,
    }


@router.get("/tickets/{ticket_id}")
def get_ticket(
    ticket_id: int,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    return _detail(db, _get_ticket(db, ticket_id))


@router.post("/tickets/{ticket_id}/reply")
def reply_ticket(
    ticket_id: int,
    payload: TicketReplyIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    item = _get_ticket(db, ticket_id)
    content = (payload.content or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="请输入回复内容")
    if item.status == "closed":
        raise HTTPException(status_code=400, detail="工单已关闭，无法继续回复")

    current = now()
    operator = admin.name or admin.username
    db.add(
        TicketReply(
            ticket_id=item.id,
            sender_type="admin",
            sender=operator,
            content=content,
            created_at=current,
        )
    )
    # 首次回复把待处理工单转为处理中，并记录当前跟进人
    if item.status == "open":
        item.status = "processing"
    # 首次回复写入 SLA 首次响应时间，之后只考核解决时限
    if not item.first_response_at:
        item.first_response_at = current
    item.assignee = operator
    item.updated_at = current
    sync_sla(db, item, current)
    notify(
        db,
        item.enterprise_id,
        "system",
        f"工单回复：{item.no}",
        content[:200],
        "/console/tickets",
    )
    # 企业填写了联系邮箱时，同步发送一封回复提醒邮件（按 ticket 场景模板渲染）
    enterprise = db.get(Enterprise, item.enterprise_id)
    contact_email = ((enterprise.email if enterprise else "") or "").strip()
    if contact_email:
        subject, body = render_scene(
            db,
            "ticket",
            "email",
            {
                "title": f"{item.no} {item.title}",
                "content": content,
                "time": current.strftime("%Y-%m-%d %H:%M:%S"),
                "enterprise": enterprise.name if enterprise else "",
            },
            f"工单回复提醒：{item.no} {item.title}",
            f"您好，平台客服已回复工单「{item.title}」（{item.no}）：\n\n{content}\n\n"
            f"处理人：{operator}\n请登录控制台工单中心查看完整对话。",
        )
        queue_email(contact_email, subject, body)
    log(db, admin, "回复企业工单", target=item.no, detail=content[:100])
    db.commit()
    return _detail(db, item)


@router.post("/tickets/{ticket_id}/status")
def update_status(
    ticket_id: int,
    payload: TicketStatusIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    item = _get_ticket(db, ticket_id)
    if payload.status not in STATUSES:
        raise HTTPException(status_code=400, detail="工单状态不正确")

    current = now()
    item.status = payload.status
    item.updated_at = current
    item.closed_at = current if payload.status == "closed" else None
    if payload.status == "processing":
        item.assignee = admin.name or admin.username
    # 关闭后不再计算 SLA；其余状态按当前时间刷新
    sync_sla(db, item, current)
    notify(
        db,
        item.enterprise_id,
        "system",
        f"工单状态变更：{item.no}",
        f"工单「{item.title}」已更新为「{STATUSES[payload.status]}」"
        + (f"，备注：{payload.remark.strip()}" if payload.remark.strip() else ""),
        "/console/tickets",
    )
    log(
        db,
        admin,
        "变更工单状态",
        target=item.no,
        detail=STATUSES[payload.status] + (f"：{payload.remark.strip()}" if payload.remark.strip() else ""),
    )
    db.commit()
    return _detail(db, item)

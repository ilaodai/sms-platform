"""企业工单：企业提交问题、补充说明与关闭工单。"""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import client_ip, get_enterprise_context, log
from ..models import Enterprise, Ticket, TicketReply, User
from ..schemas import TicketIn, TicketReplyIn
from ..serializers import ticket_dict, ticket_reply_dict
from ..services.alerts import send_alert
from ..services.sla import apply_due, sync as sync_sla
from ..utils import paginate

router = APIRouter(prefix="/api/console", tags=["企业-工单支持"])

CATEGORIES = {"send": "发送问题", "billing": "计费充值", "technical": "接口技术", "other": "其他"}
PRIORITIES = {"low": "低", "normal": "普通", "high": "紧急"}


def _next_no(db: Session) -> str:
    """生成工单编号：T + 年月日 + 4 位当日序号。"""
    prefix = "T" + now().strftime("%Y%m%d")
    seq = db.scalar(select(func.count(Ticket.id)).where(Ticket.no.like(f"{prefix}%"))) or 0
    for _ in range(200):
        seq += 1
        no = f"{prefix}{seq:04d}"
        if not db.scalar(select(Ticket.id).where(Ticket.no == no)):
            return no
    return f"{prefix}{seq:04d}"


def _reply_counts(db: Session, ids: list[int]) -> dict[int, int]:
    """批量统计工单回复数，避免逐条查询。"""
    if not ids:
        return {}
    rows = db.execute(
        select(TicketReply.ticket_id, func.count(TicketReply.id))
        .where(TicketReply.ticket_id.in_(ids))
        .group_by(TicketReply.ticket_id)
    ).all()
    return {ticket_id: count for ticket_id, count in rows}


def _own_ticket(db: Session, ticket_id: int, enterprise_id: int) -> Ticket:
    item = db.get(Ticket, ticket_id)
    if not item or item.enterprise_id != enterprise_id:
        raise HTTPException(status_code=404, detail="工单不存在")
    return item


def _detail(db: Session, item: Ticket) -> dict:
    replies = db.scalars(
        select(TicketReply).where(TicketReply.ticket_id == item.id).order_by(TicketReply.id)
    ).all()
    data = ticket_dict(item, len(replies))
    data["replies"] = [ticket_reply_dict(r) for r in replies]
    return data


@router.get("/tickets")
def list_tickets(
    status: str = "",
    page: int = 1,
    size: int = 20,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(Ticket).where(Ticket.enterprise_id == enterprise.id)
    if status:
        query = query.where(Ticket.status == status)
    items, total, page, size = paginate(query.order_by(Ticket.updated_at.desc(), Ticket.id.desc()), page, size, db)
    counts = _reply_counts(db, [item.id for item in items])
    return {
        "items": [ticket_dict(item, counts.get(item.id, 0)) for item in items],
        "total": total,
        "page": page,
        "size": size,
    }


@router.post("/tickets")
def create_ticket(
    payload: TicketIn,
    request: Request,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    title = (payload.title or "").strip()
    content = (payload.content or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="请填写工单标题")
    if not content:
        raise HTTPException(status_code=400, detail="请描述遇到的问题")
    if payload.category not in CATEGORIES:
        raise HTTPException(status_code=400, detail="工单分类不正确")
    if payload.priority not in PRIORITIES:
        raise HTTPException(status_code=400, detail="优先级不正确")

    current = now()
    item = Ticket(
        enterprise_id=enterprise.id,
        no=_next_no(db),
        title=title[:100],
        category=payload.category,
        priority=payload.priority,
        status="open",
        creator=user.name or user.username,
        created_at=current,
        updated_at=current,
    )
    db.add(item)
    db.flush()
    # 按优先级计算首次响应时限与解决时限（SLA 规则可在系统设置中调整）
    apply_due(db, item, current)
    db.add(
        TicketReply(
            ticket_id=item.id,
            sender_type="enterprise",
            sender=item.creator,
            content=content,
            created_at=current,
        )
    )
    log(
        db,
        user,
        "提交工单",
        target=item.no,
        detail=f"{CATEGORIES[item.category]} / {PRIORITIES[item.priority]}：{item.title}",
        ip=client_ip(request),
        enterprise_id=enterprise.id,
    )
    # 同步生成一条平台告警，便于客服在告警中心感知新工单
    send_alert(
        db,
        "info",
        f"新工单：{item.title}",
        f"企业「{enterprise.name}」提交工单 {item.no}，分类 {CATEGORIES[item.category]}，"
        f"优先级 {PRIORITIES[item.priority]}。\n{content[:300]}",
        source="ticket",
    )
    db.commit()
    return _detail(db, item)


@router.get("/tickets/{ticket_id}")
def get_ticket(
    ticket_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    return _detail(db, _own_ticket(db, ticket_id, enterprise.id))


@router.post("/tickets/{ticket_id}/reply")
def reply_ticket(
    ticket_id: int,
    payload: TicketReplyIn,
    request: Request,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = _own_ticket(db, ticket_id, enterprise.id)
    content = (payload.content or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="请输入补充说明")
    if item.status == "closed":
        raise HTTPException(status_code=400, detail="工单已关闭，如需继续咨询请新建工单")

    current = now()
    db.add(
        TicketReply(
            ticket_id=item.id,
            sender_type="enterprise",
            sender=user.name or user.username,
            content=content,
            created_at=current,
        )
    )
    # 已解决的工单在客户补充说明后重新打开
    if item.status == "resolved":
        item.status = "open"
    item.updated_at = current
    # 重新打开的工单继续参与 SLA 计算（关闭的工单不再刷新）
    sync_sla(db, item, current)
    log(
        db,
        user,
        "补充工单说明",
        target=item.no,
        detail=content[:100],
        ip=client_ip(request),
        enterprise_id=enterprise.id,
    )
    db.commit()
    return _detail(db, item)


@router.post("/tickets/{ticket_id}/close")
def close_ticket(
    ticket_id: int,
    request: Request,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = _own_ticket(db, ticket_id, enterprise.id)
    if item.status == "closed":
        return {"message": "工单已关闭", "ticket": ticket_dict(item)}
    current = now()
    item.status = "closed"
    item.closed_at = current
    item.updated_at = current
    log(
        db,
        user,
        "关闭工单",
        target=item.no,
        detail=item.title,
        ip=client_ip(request),
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {"message": "工单已关闭", "ticket": ticket_dict(item)}

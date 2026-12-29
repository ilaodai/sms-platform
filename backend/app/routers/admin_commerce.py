from fastapi import APIRouter, Depends
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import get_admin
from ..models import ApiCallLog, ApiKey, Enterprise, InboundMessage, PaymentOrder, User
from ..serializers import api_call_log_dict, api_key_dict, inbound_dict, payment_order_dict
from ..utils import paginate, yuan

router = APIRouter(prefix="/api/admin", tags=["管理后台-开放接口与支付"])


@router.get("/api-logs")
def list_api_logs(
    page: int = 1,
    size: int = 20,
    keyword: str = "",
    enterprise_id: int | None = None,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    query = select(ApiCallLog)
    if enterprise_id:
        query = query.where(ApiCallLog.enterprise_id == enterprise_id)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.where(or_(ApiCallLog.path.like(like), ApiCallLog.ip.like(like)))
    items, total, page, size = paginate(query.order_by(ApiCallLog.id.desc()), page, size, db)
    names = {e.id: e.name for e in db.scalars(select(Enterprise))}
    return {
        "items": [api_call_log_dict(i, names.get(i.enterprise_id, "")) for i in items],
        "total": total,
        "page": page,
        "size": size,
    }


@router.get("/api-keys")
def list_all_api_keys(
    page: int = 1,
    size: int = 20,
    enterprise_id: int | None = None,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    query = select(ApiKey, Enterprise.name).join(Enterprise, Enterprise.id == ApiKey.enterprise_id)
    if enterprise_id:
        query = query.where(ApiKey.enterprise_id == enterprise_id)
    items, total, page, size = paginate(query.order_by(ApiKey.id.desc()), page, size, db)
    rows = []
    for key, enterprise_name in items:
        row = api_key_dict(key)
        row["enterprise_name"] = enterprise_name
        rows.append(row)
    return {"items": rows, "total": total, "page": page, "size": size}


@router.get("/payment-orders")
def list_payment_orders(
    page: int = 1,
    size: int = 20,
    status: str = "",
    enterprise_id: int | None = None,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    query = select(PaymentOrder)
    if status:
        query = query.where(PaymentOrder.status == status)
    if enterprise_id:
        query = query.where(PaymentOrder.enterprise_id == enterprise_id)
    items, total, page, size = paginate(query.order_by(PaymentOrder.id.desc()), page, size, db)
    names = {e.id: e.name for e in db.scalars(select(Enterprise))}

    paid_total = db.scalar(
        select(func.coalesce(func.sum(PaymentOrder.amount_cent), 0)).where(
            PaymentOrder.status == "paid"
        )
    )
    pending_count = db.scalar(
        select(func.count(PaymentOrder.id)).where(PaymentOrder.status == "pending")
    )
    return {
        "items": [payment_order_dict(i, names.get(i.enterprise_id, "")) for i in items],
        "total": total,
        "page": page,
        "size": size,
        "summary": {
            "paid_total": yuan(int(paid_total or 0)),
            "pending_count": pending_count or 0,
        },
    }


@router.get("/inbound")
def list_inbound(
    page: int = 1,
    size: int = 20,
    keyword: str = "",
    action: str = "",
    enterprise_id: int | None = None,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    query = select(InboundMessage)
    if enterprise_id:
        query = query.where(InboundMessage.enterprise_id == enterprise_id)
    if keyword:
        query = query.where(InboundMessage.phone.like(f"%{keyword.strip()}%"))
    if action:
        query = query.where(InboundMessage.action == action)
    items, total, page, size = paginate(query.order_by(InboundMessage.id.desc()), page, size, db)
    names = {e.id: e.name for e in db.scalars(select(Enterprise))}

    total_all = db.scalar(select(func.count(InboundMessage.id))) or 0
    opt_out = db.scalar(
        select(func.count(InboundMessage.id)).where(InboundMessage.action == "opt_out")
    ) or 0
    today_start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    today = db.scalar(
        select(func.count(InboundMessage.id)).where(InboundMessage.created_at >= today_start)
    ) or 0
    return {
        "items": [inbound_dict(i, names.get(i.enterprise_id, "")) for i in items],
        "total": total,
        "page": page,
        "size": size,
        "summary": {"total": total_all, "opt_out": opt_out, "today": today},
    }

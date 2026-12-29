from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_enterprise_context, log
from ..models import Enterprise, InvoiceRequest, User
from ..schemas import InvoiceIn
from ..serializers import invoice_dict
from ..services.invoice import invoiceable_cent, total_recharge_cent, used_invoice_cent
from ..utils import paginate, to_cent, yuan

router = APIRouter(prefix="/api/console", tags=["企业-发票"])


def _summary(db: Session, enterprise_id: int) -> dict:
    total_recharge = total_recharge_cent(db, enterprise_id)
    used = used_invoice_cent(db, enterprise_id)
    approved = int(
        db.scalar(
            select(func.coalesce(func.sum(InvoiceRequest.amount_cent), 0)).where(
                InvoiceRequest.enterprise_id == enterprise_id,
                InvoiceRequest.status == "approved",
            )
        )
        or 0
    )
    pending = int(
        db.scalar(
            select(func.coalesce(func.sum(InvoiceRequest.amount_cent), 0)).where(
                InvoiceRequest.enterprise_id == enterprise_id,
                InvoiceRequest.status == "pending",
            )
        )
        or 0
    )
    pending_count = db.scalar(
        select(func.count(InvoiceRequest.id)).where(
            InvoiceRequest.enterprise_id == enterprise_id, InvoiceRequest.status == "pending"
        )
    ) or 0
    return {
        "total_recharge": yuan(total_recharge),
        "invoiced": yuan(approved),
        "pending": yuan(pending),
        "pending_count": pending_count,
        "invoiceable": yuan(max(0, total_recharge - used)),
    }


@router.get("/invoices/summary")
def invoice_summary(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    return _summary(db, enterprise.id)


@router.get("/invoices")
def list_invoices(
    page: int = 1,
    size: int = 20,
    status: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(InvoiceRequest).where(InvoiceRequest.enterprise_id == enterprise.id)
    if status:
        query = query.where(InvoiceRequest.status == status)
    items, total, page, size = paginate(query.order_by(InvoiceRequest.id.desc()), page, size, db)
    return {
        "items": [invoice_dict(i) for i in items],
        "total": total,
        "page": page,
        "size": size,
        "summary": _summary(db, enterprise.id),
    }


@router.post("/invoices")
def create_invoice(
    payload: InvoiceIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="请填写发票抬头")
    if payload.title_type not in ("company", "personal"):
        raise HTTPException(status_code=400, detail="抬头类型不正确")
    tax_no = payload.tax_no.strip().upper()
    if payload.title_type == "company" and not tax_no:
        raise HTTPException(status_code=400, detail="企业抬头请填写纳税人识别号")
    amount_cent = to_cent(payload.amount)
    if amount_cent <= 0:
        raise HTTPException(status_code=400, detail="开票金额必须大于 0")
    available = invoiceable_cent(db, enterprise.id)
    if amount_cent > available:
        raise HTTPException(
            status_code=400,
            detail=f"申请金额超过可开票金额，当前可开票 {yuan(available)} 元",
        )
    item = InvoiceRequest(
        enterprise_id=enterprise.id,
        title_type=payload.title_type,
        title=title[:100],
        tax_no=tax_no[:30],
        invoice_type=payload.invoice_type[:20],
        amount_cent=amount_cent,
        email=payload.email.strip()[:100],
        remark=payload.remark.strip()[:200],
        status="pending",
    )
    db.add(item)
    log(
        db,
        user,
        "提交开票申请",
        target=title,
        detail=f"{yuan(amount_cent)} 元，{payload.invoice_type}",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return invoice_dict(item)


@router.post("/invoices/{invoice_id}/cancel")
def cancel_invoice(
    invoice_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = db.get(InvoiceRequest, invoice_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="开票申请不存在")
    if item.status != "pending":
        raise HTTPException(status_code=400, detail="只有待开票申请可以取消")
    item.status = "canceled"
    log(db, user, "取消开票申请", target=item.title, enterprise_id=enterprise.id)
    db.commit()
    return invoice_dict(item)

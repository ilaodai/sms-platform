from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import InvoiceRequest, Transaction

INVOICEABLE_STATUSES = ("pending", "approved")


def total_recharge_cent(db: Session, enterprise_id: int) -> int:
    return int(
        db.scalar(
            select(func.coalesce(func.sum(Transaction.amount_cent), 0)).where(
                Transaction.enterprise_id == enterprise_id,
                Transaction.type == "recharge",
                Transaction.amount_cent > 0,
            )
        )
        or 0
    )


def used_invoice_cent(db: Session, enterprise_id: int | None = None) -> int:
    query = select(func.coalesce(func.sum(InvoiceRequest.amount_cent), 0)).where(
        InvoiceRequest.status.in_(INVOICEABLE_STATUSES)
    )
    if enterprise_id:
        query = query.where(InvoiceRequest.enterprise_id == enterprise_id)
    return int(db.scalar(query) or 0)


def invoiceable_cent(db: Session, enterprise_id: int) -> int:
    return max(0, total_recharge_cent(db, enterprise_id) - used_invoice_cent(db, enterprise_id))

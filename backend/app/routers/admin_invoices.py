import io
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import get_admin, log
from ..models import Enterprise, InvoiceRequest, User
from ..schemas import InvoiceReviewIn
from ..serializers import fmt, invoice_dict
from ..services.notifications import notify
from ..utils import paginate, yuan

router = APIRouter(prefix="/api/admin", tags=["管理后台-发票"])

STATUS_NAMES = {
    "pending": "待开票",
    "approved": "已开票",
    "rejected": "已驳回",
    "canceled": "已取消",
}


def _base_query(status: str = "", enterprise_id: int | None = None, keyword: str = ""):
    query = select(InvoiceRequest, Enterprise.name).join(
        Enterprise, Enterprise.id == InvoiceRequest.enterprise_id
    )
    if status:
        query = query.where(InvoiceRequest.status == status)
    if enterprise_id:
        query = query.where(InvoiceRequest.enterprise_id == enterprise_id)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.where(
            or_(
                InvoiceRequest.title.like(like),
                InvoiceRequest.tax_no.like(like),
                InvoiceRequest.invoice_no.like(like),
            )
        )
    return query


@router.get("/invoices")
def list_invoices(
    page: int = 1,
    size: int = 20,
    status: str = "",
    keyword: str = "",
    enterprise_id: int | None = None,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    query = _base_query(status, enterprise_id, keyword)
    items, total, page, size = paginate(query.order_by(InvoiceRequest.id.desc()), page, size, db)

    pending_count = db.scalar(
        select(func.count(InvoiceRequest.id)).where(InvoiceRequest.status == "pending")
    ) or 0
    pending_amount = db.scalar(
        select(func.coalesce(func.sum(InvoiceRequest.amount_cent), 0)).where(
            InvoiceRequest.status == "pending"
        )
    ) or 0
    approved_amount = db.scalar(
        select(func.coalesce(func.sum(InvoiceRequest.amount_cent), 0)).where(
            InvoiceRequest.status == "approved"
        )
    ) or 0
    return {
        "items": [invoice_dict(item, name) for item, name in items],
        "total": total,
        "page": page,
        "size": size,
        "summary": {
            "pending_count": pending_count,
            "pending_amount": yuan(int(pending_amount)),
            "approved_amount": yuan(int(approved_amount)),
        },
    }


@router.post("/invoices/{invoice_id}/review")
def review_invoice(
    invoice_id: int,
    payload: InvoiceReviewIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    item = db.get(InvoiceRequest, invoice_id)
    if not item:
        raise HTTPException(status_code=404, detail="开票申请不存在")
    if item.status != "pending":
        raise HTTPException(status_code=400, detail="该申请已处理，不能重复操作")
    if payload.approve:
        item.status = "approved"
        item.invoice_no = payload.invoice_no.strip()[:40] or f"INV{now():%Y%m%d}{item.id:06d}"
        item.issued_at = now()
        item.reject_reason = ""
    else:
        item.status = "rejected"
        item.reject_reason = payload.reason.strip()[:200] or "开票信息不完整，请修改后重新申请"
    item.reviewed_at = now()
    item.operator = admin.username
    notify(
        db,
        item.enterprise_id,
        "invoice",
        f"开票申请{'已开具' if payload.approve else '被驳回'}",
        f"发票号：{item.invoice_no}，金额 {item.amount_cent / 100:.2f} 元。"
        if payload.approve
        else f"驳回原因：{item.reject_reason}",
        "/console/invoices",
    )
    log(
        db,
        admin,
        "开票申请审核",
        target=item.title,
        detail=f"{'通过' if payload.approve else '驳回'}，{yuan(item.amount_cent)} 元",
    )
    db.commit()
    return invoice_dict(item)


@router.get("/invoices/export")
def export_invoices(
    status: str = "",
    enterprise_id: int | None = None,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        _base_query(status, enterprise_id).order_by(InvoiceRequest.id.desc()).limit(50000)
    ).all()

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "开票记录"
    headers = [
        "申请编号",
        "企业",
        "金额(元)",
        "抬头类型",
        "发票抬头",
        "纳税人识别号",
        "发票类型",
        "状态",
        "发票号",
        "申请时间",
        "开票时间",
        "备注/驳回原因",
    ]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="EAF3FF")
    for item, enterprise_name in rows:
        sheet.append(
            [
                item.id,
                enterprise_name,
                round(item.amount_cent / 100, 2),
                "企业" if item.title_type == "company" else "个人",
                item.title,
                item.tax_no,
                item.invoice_type,
                STATUS_NAMES.get(item.status, item.status),
                item.invoice_no,
                fmt(item.created_at),
                fmt(item.issued_at),
                item.reject_reason or item.remark,
            ]
        )
    widths = [10, 26, 12, 10, 30, 24, 18, 10, 24, 20, 20, 30]
    for index, width in enumerate(widths):
        sheet.column_dimensions[chr(65 + index)].width = width

    stream = io.BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename=invoices_{datetime.now():%Y%m%d%H%M}.xlsx"
        },
    )

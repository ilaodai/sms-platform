from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import get_admin, log
from ..models import Campaign, Enterprise, RechargeRequest, Signature, SmsTemplate, User
from ..schemas import BatchReviewIn, ReviewIn
from ..serializers import campaign_dict, enterprise_dict, recharge_dict, signature_dict, template_dict
from ..services.billing import add_transaction
from ..services.notifications import notify
from ..services.settings import audit_levels
from ..utils import paginate

router = APIRouter(prefix="/api/admin", tags=["管理后台-审核"])

TYPES = ("enterprise", "signature", "template", "campaign", "recharge")
# 群发任务可审核的状态：待初审 / 待终审
CAMPAIGN_AUDITING = ("pending_review", "pending_final")


def _append_audit_history(item: Campaign, level: int, reviewer: str, action: str, reason: str) -> None:
    """追加一条审核意见记录，保留完整历史便于企业与平台追溯。"""
    history = list(item.audit_history or [])
    history.append(
        {
            "level": level,
            "reviewer": reviewer,
            "action": action,
            "reason": reason,
            "at": now().strftime("%Y-%m-%d %H:%M:%S"),
        }
    )
    item.audit_history = history


def _check_campaign_ready(db: Session, item: Campaign) -> None:
    """最后一级审核通过前的校验：企业状态、余额与签名（与单级审核口径一致）。"""
    enterprise = db.get(Enterprise, item.enterprise_id)
    if not enterprise or enterprise.status != "active":
        raise HTTPException(status_code=400, detail="企业账号状态异常，无法通过审核")
    if item.total_cost_cent > enterprise.balance_cent:
        raise HTTPException(status_code=400, detail="企业余额不足，请先通知企业充值")
    signature = db.get(Signature, item.signature_id) if item.signature_id else None
    if not signature or signature.status != "approved":
        raise HTTPException(status_code=400, detail="短信签名未通过审核，无法发送")


def _review_campaign(db: Session, admin: User, item: Campaign, approve: bool, reason: str) -> Campaign:
    """群发任务审核：按审核层级推进状态，写入审核意见历史、操作日志与站内消息。"""
    if item.status not in CAMPAIGN_AUDITING:
        raise HTTPException(status_code=400, detail="该任务不在待审核状态")
    levels = audit_levels(db)
    level = (item.audit_level or 0) + 1
    item.reviewed_at = now()

    if not approve:
        item.status = "rejected"
        item.audit_reason = reason
        _append_audit_history(item, level, admin.username, "reject", reason)
        notify(
            db,
            item.enterprise_id,
            "audit",
            f"群发任务「{item.title}」审核未通过",
            f"驳回原因：{reason}",
            f"/console/campaigns/{item.id}",
        )
        log(
            db,
            admin,
            "驳回群发任务",
            target=item.title,
            detail=f"第 {level} 级驳回：{reason}",
            enterprise_id=item.enterprise_id,
        )
        return item

    if level < levels:
        # 还有下一级审核，流转到待终审
        item.audit_level = level
        item.status = "pending_final"
        _append_audit_history(item, level, admin.username, "approve", reason)
        notify(
            db,
            item.enterprise_id,
            "audit",
            f"群发任务「{item.title}」初审通过",
            f"已完成第 {level} 级审核，等待终审。",
            f"/console/campaigns/{item.id}",
        )
        log(
            db,
            admin,
            "初审群发任务",
            target=item.title,
            detail=f"第 {level} 级通过，等待终审",
            enterprise_id=item.enterprise_id,
        )
        return item

    _check_campaign_ready(db, item)
    item.audit_level = level
    item.status = "queued"
    _append_audit_history(item, level, admin.username, "approve", reason)
    notify(
        db,
        item.enterprise_id,
        "audit",
        f"群发任务「{item.title}」审核通过",
        "任务已进入发送队列。",
        f"/console/campaigns/{item.id}",
    )
    log(
        db,
        admin,
        "审核群发任务",
        target=item.title,
        detail=f"第 {level} 级通过" if levels > 1 else "通过",
        enterprise_id=item.enterprise_id,
    )
    return item


@router.get("/audits/summary")
def audit_summary(_: User = Depends(get_admin), db: Session = Depends(get_db)):
    return {
        "enterprise": db.scalar(select(func.count(Enterprise.id)).where(Enterprise.status == "pending")),
        "signature": db.scalar(select(func.count(Signature.id)).where(Signature.status == "pending")),
        "template": db.scalar(select(func.count(SmsTemplate.id)).where(SmsTemplate.status == "pending")),
        "campaign": db.scalar(
            select(func.count(Campaign.id)).where(Campaign.status.in_(CAMPAIGN_AUDITING))
        ),
        "recharge": db.scalar(select(func.count(RechargeRequest.id)).where(RechargeRequest.status == "pending")),
    }


@router.get("/audits/{audit_type}")
def list_audits(
    audit_type: str,
    page: int = 1,
    size: int = 20,
    status: str = "pending",
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    if audit_type not in TYPES:
        raise HTTPException(status_code=400, detail="审核类型不合法")

    if audit_type == "enterprise":
        query = select(Enterprise)
        if status != "all":
            query = query.where(Enterprise.status == status)
        items, total, page, size = paginate(query.order_by(Enterprise.id.desc()), page, size, db)
        rows = [enterprise_dict(i) for i in items]
        for row in rows:
            row["enterprise_name"] = row["name"]
        return {"items": rows, "total": total, "page": page, "size": size}

    if audit_type == "signature":
        query = select(Signature, Enterprise.name).join(Enterprise, Enterprise.id == Signature.enterprise_id)
        if status != "all":
            query = query.where(Signature.status == status)
        items, total, page, size = paginate(query.order_by(Signature.id.desc()), page, size, db)
        rows = []
        for item, name in items:
            row = signature_dict(item)
            row["enterprise_name"] = name
            rows.append(row)
        return {"items": rows, "total": total, "page": page, "size": size}

    if audit_type == "template":
        query = select(SmsTemplate, Enterprise.name).join(Enterprise, Enterprise.id == SmsTemplate.enterprise_id)
        if status != "all":
            query = query.where(SmsTemplate.status == status)
        items, total, page, size = paginate(query.order_by(SmsTemplate.id.desc()), page, size, db)
        rows = []
        for item, name in items:
            row = template_dict(item)
            row["enterprise_name"] = name
            rows.append(row)
        return {"items": rows, "total": total, "page": page, "size": size}

    if audit_type == "campaign":
        query = select(Campaign, Enterprise.name).join(Enterprise, Enterprise.id == Campaign.enterprise_id)
        # pending 兼容旧参数（待初审）；approved 表示已通过并进入发送流程
        if status == "approved":
            query = query.where(Campaign.status.in_(["queued", "sending", "finished"]))
        elif status != "all":
            query = query.where(Campaign.status == ("pending_review" if status == "pending" else status))
        items, total, page, size = paginate(query.order_by(Campaign.id.desc()), page, size, db)
        return {
            "items": [campaign_dict(item, name) for item, name in items],
            "total": total,
            "page": page,
            "size": size,
        }

    query = select(RechargeRequest, Enterprise.name).join(
        Enterprise, Enterprise.id == RechargeRequest.enterprise_id
    )
    if status != "all":
        query = query.where(RechargeRequest.status == status)
    items, total, page, size = paginate(query.order_by(RechargeRequest.id.desc()), page, size, db)
    rows = []
    for item, name in items:
        row = recharge_dict(item)
        row["enterprise_name"] = name
        rows.append(row)
    return {"items": rows, "total": total, "page": page, "size": size}


@router.post("/audits/batch")
def batch_review(
    payload: BatchReviewIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """批量审核群发任务：逐条处理，单条失败不影响其他条目。"""
    if payload.audit_type != "campaign":
        raise HTTPException(status_code=400, detail="批量审核暂仅支持群发任务")
    action = payload.action.strip().lower()
    if action not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="审核动作不合法")
    reason = payload.reason.strip()
    if action == "reject" and not reason:
        raise HTTPException(status_code=400, detail="驳回时必须填写原因")
    if not payload.ids:
        raise HTTPException(status_code=400, detail="请选择需要审核的任务")

    approve = action == "approve"
    success = 0
    failed = 0
    details = []
    for item_id in dict.fromkeys(payload.ids):
        item = db.get(Campaign, item_id)
        if not item:
            failed += 1
            details.append({"id": item_id, "success": False, "message": "任务不存在"})
            continue
        try:
            _review_campaign(db, admin, item, approve, reason)
            db.commit()
        except HTTPException as exc:
            db.rollback()
            failed += 1
            details.append({"id": item_id, "success": False, "message": exc.detail})
        else:
            success += 1
            details.append(
                {
                    "id": item_id,
                    "title": item.title,
                    "success": True,
                    "status": item.status,
                    "audit_level": item.audit_level,
                }
            )
    return {"success": success, "failed": failed, "details": details}


@router.post("/audits/{audit_type}/{item_id}")
def review(
    audit_type: str,
    item_id: int,
    payload: ReviewIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    if audit_type not in TYPES:
        raise HTTPException(status_code=400, detail="审核类型不合法")
    reason = payload.reason.strip()
    if not payload.approve and not reason:
        raise HTTPException(status_code=400, detail="驳回时必须填写原因")

    if audit_type == "enterprise":
        item = db.get(Enterprise, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="企业不存在")
        if item.status != "pending":
            raise HTTPException(status_code=400, detail="该企业已审核")
        item.status = "active" if payload.approve else "rejected"
        item.audit_note = reason
        if payload.approve:
            item.activated_at = now()
        notify(
            db,
            item.id,
            "audit",
            "企业入驻审核通过" if payload.approve else "企业入驻申请未通过",
            "企业资料已审核通过，现在可以使用短信群发功能。" if payload.approve else f"驳回原因：{reason}",
            "/console/settings",
        )
        log(db, admin, "审核企业入驻", target=item.name, detail="通过" if payload.approve else f"驳回：{reason}")
        db.commit()
        return {"message": "审核完成"}

    if audit_type == "signature":
        item = db.get(Signature, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="签名不存在")
        if item.status != "pending":
            raise HTTPException(status_code=400, detail="该签名已审核")
        item.status = "approved" if payload.approve else "rejected"
        item.reject_reason = reason
        item.reviewed_at = now()
        item.reviewer_id = admin.id
        notify(
            db,
            item.enterprise_id,
            "audit",
            f"短信签名【{item.content}】审核{'通过' if payload.approve else '未通过'}",
            "审核通过后可在群发任务中选择该签名。" if payload.approve else f"驳回原因：{reason}",
            "/console/signatures",
        )
        log(db, admin, "审核短信签名", target=item.content, detail="通过" if payload.approve else f"驳回：{reason}")
        db.commit()
        return {"message": "审核完成"}

    if audit_type == "template":
        item = db.get(SmsTemplate, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="模板不存在")
        if item.status != "pending":
            raise HTTPException(status_code=400, detail="该模板已审核")
        item.status = "approved" if payload.approve else "rejected"
        item.reject_reason = reason
        item.reviewed_at = now()
        notify(
            db,
            item.enterprise_id,
            "audit",
            f"短信模板「{item.title}」审核{'通过' if payload.approve else '未通过'}",
            "审核通过后可在群发任务中直接复用。" if payload.approve else f"驳回原因：{reason}",
            "/console/templates",
        )
        log(db, admin, "审核短信模板", target=item.title, detail="通过" if payload.approve else f"驳回：{reason}")
        db.commit()
        return {"message": "审核完成"}

    if audit_type == "campaign":
        item = db.get(Campaign, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="任务不存在")
        _review_campaign(db, admin, item, payload.approve, reason)
        db.commit()
        return campaign_dict(item)

    item = db.get(RechargeRequest, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="充值申请不存在")
    if item.status != "pending":
        raise HTTPException(status_code=400, detail="该申请已处理")
    item.operator = admin.username
    item.reviewed_at = now()
    if payload.approve:
        enterprise = db.get(Enterprise, item.enterprise_id)
        add_transaction(
            db,
            enterprise,
            "recharge",
            item.amount_cent,
            f"充值审核通过（{item.method}）" + (f"：{item.remark}" if item.remark else ""),
            operator=admin.username,
        )
        item.status = "approved"
    else:
        item.status = "rejected"
        item.reject_reason = reason
    notify(
        db,
        item.enterprise_id,
        "billing",
        f"充值申请{'已到账' if payload.approve else '被驳回'}",
        f"充值金额 {item.amount_cent / 100:.2f} 元。" if payload.approve else f"驳回原因：{reason}",
        "/console/billing",
    )
    log(db, admin, "审核充值申请", target=f"#{item.id}", detail="通过" if payload.approve else f"驳回：{reason}")
    db.commit()
    return recharge_dict(item)

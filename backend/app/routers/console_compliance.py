from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import get_enterprise_context, log
from ..models import Enterprise, InboundMessage, OptOut, SensitiveWord, SmsTemplate, User
from ..schemas import BlacklistIn, InboundSimulateIn
from ..serializers import fmt, inbound_dict, opt_out_dict
from ..services.compliance import add_opt_outs, remove_opt_out
from ..services.content_check import LEVEL_BLOCK, LEVEL_WARN, advice_of, check_content
from ..services.inbound import handle_inbound, inbound_phone_valid
from ..utils import paginate

router = APIRouter(prefix="/api/console", tags=["企业-合规"])


class ComplianceCheckIn(BaseModel):
    """内容检测入参：content 为空时返回未命中。"""

    content: str = ""


@router.get("/blacklist")
def list_blacklist(
    page: int = 1,
    size: int = 20,
    keyword: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(OptOut).where(OptOut.enterprise_id == enterprise.id)
    if keyword:
        query = query.where(OptOut.phone.like(f"%{keyword.strip()}%"))
    items, total, page, size = paginate(query.order_by(OptOut.id.desc()), page, size, db)
    return {"items": [opt_out_dict(i) for i in items], "total": total, "page": page, "size": size}


@router.post("/blacklist")
def create_blacklist(
    payload: BlacklistIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    phones = [p.strip() for p in payload.phones if p.strip()]
    if not phones:
        raise HTTPException(status_code=400, detail="请填写需要退订/拉黑的手机号")
    created = add_opt_outs(db, enterprise.id, phones, payload.reason, source="manual")
    if not created:
        raise HTTPException(status_code=400, detail="这些号码已在黑名单中或格式不正确")
    log(db, user, "新增黑名单号码", detail=f"共 {created} 个", enterprise_id=enterprise.id)
    db.commit()
    return {"created": created}


@router.delete("/blacklist/{item_id}")
def delete_blacklist(
    item_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = db.get(OptOut, item_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="黑名单记录不存在")
    phone = item.phone
    remove_opt_out(db, enterprise.id, phone)
    log(db, user, "移除黑名单号码", target=phone, enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已移出黑名单"}


@router.get("/inbound")
def list_inbound(
    page: int = 1,
    size: int = 20,
    keyword: str = "",
    action: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(InboundMessage).where(InboundMessage.enterprise_id == enterprise.id)
    if keyword:
        query = query.where(InboundMessage.phone.like(f"%{keyword.strip()}%"))
    if action:
        query = query.where(InboundMessage.action == action)
    items, total, page, size = paginate(query.order_by(InboundMessage.id.desc()), page, size, db)

    base = select(func.count(InboundMessage.id)).where(
        InboundMessage.enterprise_id == enterprise.id
    )
    total_all = db.scalar(base) or 0
    opt_out = db.scalar(
        base.where(InboundMessage.action == "opt_out")
    ) or 0
    today_start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    today = db.scalar(base.where(InboundMessage.created_at >= today_start)) or 0
    return {
        "items": [inbound_dict(i) for i in items],
        "total": total,
        "page": page,
        "size": size,
        "summary": {"total": total_all, "opt_out": opt_out, "today": today},
    }


@router.post("/inbound/simulate")
def simulate_inbound(
    payload: InboundSimulateIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """模拟通道上行回调，便于未接入真实通道前演示退订流程。"""
    user, enterprise = ctx
    if not inbound_phone_valid(payload.phone):
        raise HTTPException(status_code=400, detail="手机号格式不正确")
    if not payload.content.strip():
        raise HTTPException(status_code=400, detail="请填写会员回复内容")
    item = handle_inbound(
        db,
        phone=payload.phone,
        content=payload.content,
        enterprise_id=enterprise.id,
    )
    log(
        db,
        user,
        "模拟上行短信",
        target=item.phone,
        detail="自动加入黑名单" if item.action == "opt_out" else "普通回复",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return inbound_dict(item)


# ---------------- 内容合规助手 ----------------
@router.post("/compliance/check")
def check_compliance(
    payload: ComplianceCheckIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """内容检测：按敏感词级别返回命中结果与处理建议（不落库、不阻断）。"""
    _, enterprise = ctx
    result = check_content(db, payload.content)
    return {
        "ok": result["ok"],
        "blocked": result["blocked"],
        "warned": result["warned"],
        "hits": result["hits"],
        "blocked_words": [item["word"] for item in result["blocked"]],
        "warned_words": [item["word"] for item in result["warned"]],
        "suggestion": advice_of(result),
        "enterprise_id": enterprise.id,
    }


@router.get("/compliance/overview")
def compliance_overview(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """本企业模板报备清单：模板状态、最近检查时间与当前内容的拦截/提醒命中数量。

    只做平台内的自查清单，不对接运营商真实报备。
    """
    _, enterprise = ctx
    templates = db.scalars(
        select(SmsTemplate)
        .where(SmsTemplate.enterprise_id == enterprise.id, SmsTemplate.deleted_at.is_(None))
        .order_by(SmsTemplate.id.desc())
    ).all()
    items = []
    risk_templates = 0
    for template in templates:
        result = check_content(db, template.content)
        block_count = len(result["blocked"])
        warn_count = len(result["warned"])
        if block_count or warn_count:
            risk_templates += 1
        items.append(
            {
                "id": template.id,
                "title": template.title,
                "category": template.category,
                "status": template.status,
                "checked_at": fmt(template.checked_at or template.created_at),
                "block_count": block_count,
                "warn_count": warn_count,
                "blocked_words": [item["word"] for item in result["blocked"]],
                "warned_words": [item["word"] for item in result["warned"]],
                "risk": LEVEL_BLOCK if block_count else (LEVEL_WARN if warn_count else ""),
            }
        )
    block_words = db.scalar(
        select(func.count(SensitiveWord.id)).where(
            SensitiveWord.enabled.is_(True), SensitiveWord.level == LEVEL_BLOCK
        )
    ) or 0
    warn_words = db.scalar(
        select(func.count(SensitiveWord.id)).where(
            SensitiveWord.enabled.is_(True), SensitiveWord.level == LEVEL_WARN
        )
    ) or 0
    return {
        "items": items,
        "total": len(items),
        "stats": {
            "template_total": len(templates),
            "risk_templates": risk_templates,
            "block_words": block_words,
            "warn_words": warn_words,
        },
    }

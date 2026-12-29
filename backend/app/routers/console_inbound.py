from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import client_ip, get_enterprise_context, log
from ..models import AutoReplyRule, Campaign, Enterprise, InboundMessage, Signature, User
from ..schemas import AutoReplyIn, InboundPhoneIn, InboundReplyIn
from ..serializers import auto_reply_dict, inbound_thread_dict
from ..services.scope import inbound_scope_clause, phone_visible
from ..services.settings import is_audit_required
from ..utils import is_valid_phone, normalize_phone, paginate, sms_parts, strip_signature_prefix

router = APIRouter(prefix="/api/console", tags=["企业-上行会话"])


def _first_signature(db: Session, enterprise_id: int) -> Signature | None:
    """取本企业第一条审核通过的签名，没有则不带头签名。"""
    return db.scalars(
        select(Signature)
        .where(Signature.enterprise_id == enterprise_id, Signature.status == "approved")
        .order_by(Signature.id)
        .limit(1)
    ).first()


def _unread_messages(db: Session, enterprise_id: int, phone: str) -> list[InboundMessage]:
    return list(
        db.scalars(
            select(InboundMessage).where(
                InboundMessage.enterprise_id == enterprise_id,
                InboundMessage.phone == phone,
                InboundMessage.handled.is_(False),
            )
        ).all()
    )


@router.get("/inbound/conversations")
def list_conversations(
    page: int = 1,
    size: int = 20,
    keyword: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """按手机号聚合上行会话，按最近回复时间倒序。"""
    user, enterprise = ctx
    # 子账号数据范围：只展示可见会员号码的会话
    scope_clause = inbound_scope_clause(user, enterprise.id)
    latest_query = select(
        InboundMessage.phone.label("phone"),
        func.max(InboundMessage.id).label("last_id"),
        func.count(InboundMessage.id).label("total"),
        func.sum(case((InboundMessage.handled.is_(False), 1), else_=0)).label("unread"),
    ).where(InboundMessage.enterprise_id == enterprise.id)
    if scope_clause is not None:
        latest_query = latest_query.where(scope_clause)
    latest = latest_query.group_by(InboundMessage.phone).subquery()
    query = (
        select(InboundMessage, latest.c.total, latest.c.unread)
        .join(latest, InboundMessage.id == latest.c.last_id)
        .order_by(InboundMessage.id.desc())
    )
    if keyword:
        query = query.where(InboundMessage.phone.like(f"%{keyword.strip()}%"))
    items, total, page, size = paginate(query, page, size, db)
    rows = []
    for message, count, unread in items:
        data = inbound_thread_dict(message)
        data.update({"total": count, "unread": unread or 0})
        rows.append(data)
    unread_query = select(func.count(InboundMessage.id)).where(
        InboundMessage.enterprise_id == enterprise.id, InboundMessage.handled.is_(False)
    )
    if scope_clause is not None:
        unread_query = unread_query.where(scope_clause)
    unread_total = db.scalar(unread_query) or 0
    return {"items": rows, "total": total, "page": page, "size": size, "unread": unread_total}


@router.get("/inbound/conversations/{phone}")
def conversation_detail(
    phone: str,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """查看某个号码的会话消息（最多 200 条），并把未读标记为已读。"""
    user, enterprise = ctx
    phone = normalize_phone(phone)
    # 子账号数据范围：范围外号码与不存在号码返回一致，不泄露会话存在性
    if not phone_visible(db, enterprise.id, user, phone):
        raise HTTPException(status_code=404, detail="会话不存在")
    messages = db.scalars(
        select(InboundMessage)
        .where(InboundMessage.enterprise_id == enterprise.id, InboundMessage.phone == phone)
        .order_by(InboundMessage.id.desc())
        .limit(200)
    ).all()
    unread = [item for item in messages if not item.handled]
    for item in unread:
        item.handled = True
    if unread:
        db.commit()
    return {
        "phone": phone,
        "items": [inbound_thread_dict(item) for item in messages],
        "total": len(messages),
        "read": len(unread),
    }


@router.post("/inbound/reply")
def reply_inbound(
    payload: InboundReplyIn,
    request: Request,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """客服回复：生成一条发往该号码的短信任务，并记录回复内容。"""
    user, enterprise = ctx
    phone = normalize_phone(payload.phone)
    if not is_valid_phone(phone):
        raise HTTPException(status_code=400, detail="手机号格式不正确")
    signature = _first_signature(db, enterprise.id)
    signature_text = signature.content if signature else ""
    content = strip_signature_prefix(payload.content, signature_text)
    if not content:
        raise HTTPException(status_code=400, detail="请填写回复内容")
    if len(content) > 500:
        raise HTTPException(status_code=400, detail="回复内容不能超过 500 字")
    if enterprise.balance_cent < enterprise.price_cent:
        raise HTTPException(status_code=400, detail="账户余额不足，请先充值后再回复")

    full = f"【{signature_text}】{content}" if signature_text else content
    campaign = Campaign(
        enterprise_id=enterprise.id,
        user_id=user.id,
        title=f"客服回复 {phone}"[:80],
        signature_id=signature.id if signature else None,
        signature_text=signature_text,
        content=content,
        recipient={"phones": [phone]},
        send_type="now",
        status="pending_review" if is_audit_required(db) else "queued",
        total_count=1,
        unit_price_cent=enterprise.price_cent,
        total_cost_cent=sms_parts(full) * enterprise.price_cent,
    )
    db.add(campaign)

    # 未读消息统一标记已读并写入回复内容；没有未读时把回复记到最近一条消息上
    targets = _unread_messages(db, enterprise.id, phone)
    if not targets:
        latest = db.scalars(
            select(InboundMessage)
            .where(InboundMessage.enterprise_id == enterprise.id, InboundMessage.phone == phone)
            .order_by(InboundMessage.id.desc())
            .limit(1)
        ).first()
        targets = [latest] if latest else []
    for item in targets:
        item.handled = True
        item.reply_content = content
        item.reply_at = now()
        item.reply_by = user.name or user.username

    log(
        db,
        user,
        "客服回复上行短信",
        target=phone,
        detail=f"回复内容 {content[:60]}，任务状态 {campaign.status}",
        ip=client_ip(request),
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {
        "message": "回复已提交",
        "campaign_id": campaign.id,
        "status": campaign.status,
        "audited": campaign.status == "pending_review",
    }


@router.post("/inbound/read")
def read_conversation(
    payload: InboundPhoneIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """把某个号码的上行消息全部标记为已读。"""
    _, enterprise = ctx
    phone = normalize_phone(payload.phone)
    items = _unread_messages(db, enterprise.id, phone)
    for item in items:
        item.handled = True
    if items:
        db.commit()
    return {"message": "已标记为已读", "count": len(items)}


@router.get("/auto-replies")
def list_auto_replies(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    items = db.scalars(
        select(AutoReplyRule)
        .where(AutoReplyRule.enterprise_id == enterprise.id)
        .order_by(AutoReplyRule.id.desc())
    ).all()
    return {"items": [auto_reply_dict(i) for i in items], "total": len(items)}


def _rule_fields(payload: AutoReplyIn) -> tuple[str, str]:
    keyword = payload.keyword.strip()
    content = payload.content.strip()
    if not keyword:
        raise HTTPException(status_code=400, detail="请填写触发关键词")
    if len(keyword) > 50:
        raise HTTPException(status_code=400, detail="关键词不能超过 50 个字")
    if not content:
        raise HTTPException(status_code=400, detail="请填写自动回复内容")
    if len(content) > 500:
        raise HTTPException(status_code=400, detail="自动回复内容不能超过 500 字")
    return keyword, content


@router.post("/auto-replies")
def create_auto_reply(
    payload: AutoReplyIn,
    request: Request,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    keyword, content = _rule_fields(payload)
    rule = AutoReplyRule(
        enterprise_id=enterprise.id,
        keyword=keyword,
        content=content,
        enabled=True if payload.enabled is None else payload.enabled,
    )
    db.add(rule)
    log(
        db,
        user,
        "新增自动回复规则",
        target=keyword,
        ip=client_ip(request),
        enterprise_id=enterprise.id,
    )
    db.commit()
    return auto_reply_dict(rule)


@router.put("/auto-replies/{rule_id}")
def update_auto_reply(
    rule_id: int,
    payload: AutoReplyIn,
    request: Request,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """编辑规则内容，或仅传 enabled 实现启用/停用。"""
    user, enterprise = ctx
    rule = db.get(AutoReplyRule, rule_id)
    if not rule or rule.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="自动回复规则不存在")
    if "keyword" in payload.model_fields_set or "content" in payload.model_fields_set:
        rule.keyword, rule.content = _rule_fields(payload)
    if payload.enabled is not None:
        rule.enabled = payload.enabled
    log(
        db,
        user,
        "修改自动回复规则",
        target=rule.keyword,
        detail=f"状态 {'启用' if rule.enabled else '停用'}",
        ip=client_ip(request),
        enterprise_id=enterprise.id,
    )
    db.commit()
    return auto_reply_dict(rule)


@router.delete("/auto-replies/{rule_id}")
def delete_auto_reply(
    rule_id: int,
    request: Request,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    rule = db.get(AutoReplyRule, rule_id)
    if not rule or rule.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="自动回复规则不存在")
    keyword = rule.keyword
    db.delete(rule)
    log(
        db,
        user,
        "删除自动回复规则",
        target=keyword,
        ip=client_ip(request),
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {"message": "已删除"}

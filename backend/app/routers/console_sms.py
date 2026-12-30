from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import get_enterprise_context, log
from ..models import Campaign, Channel, Enterprise, Signature, SmsMessage, SmsTemplate, User
from ..providers import get_provider
from ..schemas import CampaignIn, EstimateIn, SignatureIn, TemplateIn, TemplatePreviewIn, TemplateTestIn
from ..serializers import campaign_dict, message_dict, signature_dict, template_dict
from ..services.compliance import blacklist_phones, freq_limit_hours
from ..services.content_check import check_content, warned_items
from ..services.recipients import build_content, estimate, resolve_recipients
from ..services.secrets import decrypt_config
from ..services.sensitive import check_text
from ..services.settings import audit_levels, is_audit_required
from ..utils import (
    extract_variables,
    is_valid_phone,
    normalize_phone,
    paginate,
    render_content,
    render_preview,
    sms_parts,
    strip_signature_prefix,
    yuan,
)

router = APIRouter(prefix="/api/console", tags=["企业-短信"])


def _require_signature(db: Session, enterprise_id: int, signature_id: int) -> Signature:
    signature = db.get(Signature, signature_id)
    if not signature or signature.enterprise_id != enterprise_id:
        raise HTTPException(status_code=400, detail="短信签名不存在")
    if signature.status != "approved":
        raise HTTPException(status_code=400, detail="短信签名尚未通过审核")
    return signature


@router.get("/signatures")
def list_signatures(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    items = db.scalars(
        select(Signature).where(Signature.enterprise_id == enterprise.id).order_by(Signature.id.desc())
    ).all()
    return [signature_dict(item) for item in items]


@router.post("/signatures")
def create_signature(
    payload: SignatureIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    content = payload.content.strip().strip("【】")
    if not content:
        raise HTTPException(status_code=400, detail="签名内容不能为空")
    if len(content) > 16:
        raise HTTPException(status_code=400, detail="签名内容不能超过 16 个字")
    blocked, _ = check_text(db, content)
    if blocked:
        raise HTTPException(status_code=400, detail=f"签名包含违规词：{'、'.join(blocked)}")
    if db.scalar(
        select(Signature).where(
            Signature.enterprise_id == enterprise.id,
            Signature.content == content,
            Signature.status.in_(["pending", "approved"]),
        )
    ):
        raise HTTPException(status_code=400, detail="该签名已存在或正在审核中")
    signature = Signature(enterprise_id=enterprise.id, content=content, status="pending")
    db.add(signature)
    log(db, user, "提交短信签名", target=content, enterprise_id=enterprise.id)
    db.commit()
    return signature_dict(signature)


@router.delete("/signatures/{signature_id}")
def delete_signature(
    signature_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    signature = db.get(Signature, signature_id)
    if not signature or signature.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="签名不存在")
    if signature.status == "approved":
        raise HTTPException(status_code=400, detail="已审核通过的签名不能删除")
    db.delete(signature)
    log(db, user, "删除短信签名", target=signature.content, enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}


@router.get("/templates")
def list_templates(
    page: int = 1,
    size: int = 50,
    status: str = "",
    keyword: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(SmsTemplate).where(
        SmsTemplate.enterprise_id == enterprise.id, SmsTemplate.deleted_at.is_(None)
    )
    if status:
        query = query.where(SmsTemplate.status == status)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.where(SmsTemplate.title.like(like) | SmsTemplate.content.like(like))
    items, total, page, size = paginate(query.order_by(SmsTemplate.id.desc()), page, size, db)
    return {"items": [template_dict(i) for i in items], "total": total, "page": page, "size": size}


def _check_template(db: Session, content: str) -> tuple[list[str], list[str]]:
    """内容合规校验：仅 block 级拦截（400 并列出命中词），warn 级只返回提醒词。"""
    if not content.strip():
        raise HTTPException(status_code=400, detail="短信内容不能为空")
    if len(content) > 500:
        raise HTTPException(status_code=400, detail="短信内容不能超过 500 字")
    result = check_content(db, content)
    blocked = [item["word"] for item in result["blocked"]]
    if blocked:
        raise HTTPException(status_code=400, detail=f"短信内容包含违规词：{'、'.join(blocked)}")
    return blocked, [item["word"] for item in result["warned"]]


def _warnings_of(db: Session, *contents: str) -> list[dict]:
    """汇总多段内容（A/B 版）的提醒级命中词，用于响应中的 warnings 字段。"""
    seen: dict[str, dict] = {}
    for content in contents:
        if not content:
            continue
        for item in warned_items(check_content(db, content)):
            seen.setdefault(item["word"], item)
    return list(seen.values())


def _check_template_variables(content: str, declared: list[str] | None) -> list[str]:
    """校验模板变量：内容中的 {变量} 与声明列表必须一一对应，返回最终变量列表。"""
    detected = extract_variables(content)
    if declared is None:
        return detected
    names = [str(name or "").strip() for name in declared]
    if any(not name for name in names):
        raise HTTPException(status_code=400, detail="变量名不能为空，请删除空白变量")
    repeated = []
    for name in names:
        if names.count(name) > 1 and name not in repeated:
            repeated.append(name)
    if repeated:
        raise HTTPException(status_code=400, detail=f"变量名重复：{'、'.join(repeated)}")
    missing = [name for name in detected if name not in names]
    if missing:
        raise HTTPException(
            status_code=400, detail=f"内容中的变量未声明：{'、'.join(f'{{{name}}}' for name in missing)}"
        )
    unused = [name for name in names if name not in detected]
    if unused:
        raise HTTPException(
            status_code=400, detail=f"以下变量在内容中未使用：{'、'.join(f'{{{name}}}' for name in unused)}"
        )
    return names


@router.post("/templates")
def create_template(
    payload: TemplateIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    _check_template(db, payload.content)
    variables = _check_template_variables(payload.content, payload.variables)
    template = SmsTemplate(
        enterprise_id=enterprise.id,
        title=payload.title.strip()[:60],
        content=payload.content.strip(),
        variables=variables,
        category=payload.category,
        status="pending" if payload.submit else "draft",
        checked_at=now(),
    )
    db.add(template)
    log(db, user, "新建短信模板", target=template.title, enterprise_id=enterprise.id)
    db.commit()
    return {**template_dict(template), "warnings": _warnings_of(db, payload.content)}


@router.put("/templates/{template_id}")
def update_template(
    template_id: int,
    payload: TemplateIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    template = db.get(SmsTemplate, template_id)
    if not template or template.enterprise_id != enterprise.id or template.deleted_at:
        raise HTTPException(status_code=404, detail="模板不存在")
    _check_template(db, payload.content)
    variables = _check_template_variables(payload.content, payload.variables)
    template.title = payload.title.strip()[:60]
    template.content = payload.content.strip()
    template.variables = variables
    template.category = payload.category
    template.status = "pending" if payload.submit else "draft"
    template.reject_reason = ""
    template.checked_at = now()
    log(db, user, "修改短信模板", target=template.title, enterprise_id=enterprise.id)
    db.commit()
    return {**template_dict(template), "warnings": _warnings_of(db, payload.content)}


@router.delete("/templates/{template_id}")
def delete_template(
    template_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    template = db.get(SmsTemplate, template_id)
    if not template or template.enterprise_id != enterprise.id or template.deleted_at:
        raise HTTPException(status_code=404, detail="模板不存在")
    # 软删除：移入回收站，历史发送明细保留
    template.deleted_at = now()
    log(db, user, "删除短信模板", target=template.title, detail="已移入回收站", enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}


@router.post("/templates/{template_id}/submit")
def submit_template(
    template_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    template = db.get(SmsTemplate, template_id)
    if not template or template.enterprise_id != enterprise.id or template.deleted_at:
        raise HTTPException(status_code=404, detail="模板不存在")
    if template.status == "approved":
        raise HTTPException(status_code=400, detail="模板已审核通过")
    _check_template(db, template.content)
    template.status = "pending"
    template.reject_reason = ""
    template.checked_at = now()
    log(db, user, "提交模板审核", target=template.title, enterprise_id=enterprise.id)
    db.commit()
    return {**template_dict(template), "warnings": _warnings_of(db, template.content)}


def _first_signature(db: Session, enterprise_id: int) -> Signature | None:
    return db.scalars(
        select(Signature)
        .where(Signature.enterprise_id == enterprise_id, Signature.status == "approved")
        .order_by(Signature.id)
        .limit(1)
    ).first()


def _render_preview(enterprise: Enterprise, content: str, values: dict) -> dict:
    """按示例值渲染内容（未提供的变量保留 {name}），计算字数、分段与预估费用。"""
    values = values or {}
    rendered = render_preview(content, values)
    parts = sms_parts(rendered)
    missing = [name for name in extract_variables(content) if not str(values.get(name) or "").strip()]
    return {
        "rendered": rendered,
        "length": len(rendered),
        "parts": parts,
        "unit_price": yuan(enterprise.price_cent),
        "cost": yuan(parts * enterprise.price_cent),
        "missing": missing,
    }


@router.post("/templates/preview")
def preview_template(
    payload: TemplatePreviewIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    content = payload.content.strip()
    _check_template(db, content)
    values = {**(payload.variable_values or {}), **(payload.variables or {})}
    return {**_render_preview(enterprise, content, values), "warnings": _warnings_of(db, content)}


@router.post("/templates/{template_id}/test-send")
async def test_send_template(
    template_id: int,
    payload: TemplateTestIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    template = db.get(SmsTemplate, template_id)
    if not template or template.enterprise_id != enterprise.id or template.deleted_at:
        raise HTTPException(status_code=404, detail="模板不存在")
    if template.status != "approved":
        raise HTTPException(status_code=400, detail="仅审核通过的模板可测试发送")
    phone = normalize_phone(payload.phone)
    if not is_valid_phone(phone):
        raise HTTPException(status_code=400, detail="请输入正确的手机号")
    signature = _first_signature(db, enterprise.id)
    if not signature:
        raise HTTPException(status_code=400, detail="请先申请并审核通过短信签名")
    channel = db.scalars(
        select(Channel)
        .where(
            Channel.status == "enabled",
            # 只用本企业通道或平台级通道，避免串到别的企业的通道
            or_(Channel.enterprise_id == enterprise.id, Channel.enterprise_id.is_(None)),
        )
        .order_by(Channel.is_default.desc(), Channel.id)
        .limit(1)
    ).first()
    if not channel:
        raise HTTPException(status_code=400, detail="平台暂无可用短信通道")

    body = render_content(template.content, defaults=payload.variable_values)
    content = f"【{signature.content}】{body}"
    provider = get_provider(channel.provider)
    # 通道密钥加密落库，发送前解密
    result = await provider.send(phone, content, decrypt_config(channel.config))
    message = SmsMessage(
        campaign_id=None,
        enterprise_id=enterprise.id,
        phone=phone,
        content=content,
        parts=sms_parts(content),
        status="success" if result.success else "failed",
        provider=channel.provider,
        provider_msg_id=result.provider_msg_id,
        error_code=result.error_code,
        error_msg=result.error_msg,
        cost_cent=0,
        sent_at=now(),
    )
    db.add(message)
    log(
        db,
        user,
        "测试发送短信模板",
        target=template.title,
        detail=f"{phone} · {'成功' if result.success else '失败'}（测试不计费）",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {
        "success": result.success,
        "content": content,
        "parts": message.parts,
        "message": message_dict(message),
    }


@router.post("/estimate")
def estimate_campaign(
    payload: EstimateIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    signature_text = ""
    if payload.signature_id:
        signature = _require_signature(db, enterprise.id, payload.signature_id)
        signature_text = signature.content
    draft = Campaign(
        content=strip_signature_prefix(payload.content, signature_text),
        signature_text=signature_text,
        variable_values=payload.variable_values or {},
    )
    freq_hours = freq_limit_hours(db)
    members, stats = resolve_recipients(
        db, enterprise.id, payload.recipient.model_dump(), freq_hours=freq_hours, user=user
    )
    parts, cost = estimate(members, draft, enterprise.price_cent)
    blocked, warned = check_text(db, payload.content)
    sample = build_content(draft, members[0]) if members else payload.content
    return {
        "count": len(members),
        "parts": parts,
        "cost": round(cost / 100, 2),
        "unit_price": round(enterprise.price_cent / 100, 2),
        "blocked_words": blocked,
        "warned_words": warned,
        "warnings": _warnings_of(db, payload.content),
        "sample": sample,
        "excluded_blacklist": stats["blacklist"],
        "excluded_freq": stats["freq"],
        "freq_limit_hours": freq_hours,
    }


def _prepare_campaign(db: Session, enterprise: Enterprise, payload: CampaignIn, user: User | None = None) -> dict:
    """校验签名/模板/内容/收件人，返回可直接写入任务的字段与预估。"""
    signature = _require_signature(db, enterprise.id, payload.signature_id)
    content = payload.content
    template = None
    if payload.template_id:
        template = db.get(SmsTemplate, payload.template_id)
        if not template or template.enterprise_id != enterprise.id or template.deleted_at:
            raise HTTPException(status_code=400, detail="短信模板不存在")
        if template.status != "approved":
            raise HTTPException(status_code=400, detail="短信模板尚未通过审核")
        content = template.content
    if not content.strip():
        raise HTTPException(status_code=400, detail="请填写短信内容或选择模板")

    content = strip_signature_prefix(content, signature.content)
    _, warned = _check_template(db, content)

    # A/B 测试：B 版内容必填，A 版占比限制在 1-99
    ab_enabled = bool(payload.ab_enabled)
    content_b = ""
    ab_split = payload.ab_split
    if ab_enabled:
        content_b = strip_signature_prefix(payload.content_b or "", signature.content).strip()
        if not content_b:
            raise HTTPException(status_code=400, detail="开启 A/B 测试时请填写 B 版短信内容")
        if not 1 <= ab_split <= 99:
            raise HTTPException(status_code=400, detail="A 版占比需在 1-99 之间")
        _check_template(db, content_b)

    if payload.send_type == "schedule":
        if not payload.scheduled_at:
            raise HTTPException(status_code=400, detail="请选择定时发送时间")
        if payload.scheduled_at <= now():
            raise HTTPException(status_code=400, detail="定时发送时间必须晚于当前时间")

    freq_hours = freq_limit_hours(db)
    members, stats = resolve_recipients(
        db, enterprise.id, payload.recipient.model_dump(), freq_hours=freq_hours, user=user
    )
    if not members:
        if stats["blacklist"] or stats["freq"]:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"没有可发送的收件人：黑名单/退订排除 {stats['blacklist']} 个，"
                    f"{freq_hours} 小时内已发送排除 {stats['freq']} 个"
                ),
            )
        raise HTTPException(status_code=400, detail="没有解析到任何有效收件人")

    draft = Campaign(content=content, signature_text=signature.content, variable_values=payload.variable_values or {})
    _, cost = estimate(members, draft, enterprise.price_cent)
    return {
        "signature": signature,
        "template": template,
        "content": content.strip(),
        "ab_enabled": ab_enabled,
        "content_b": content_b,
        "ab_split": ab_split,
        "warned": warned,
        # 提醒级命中词明细：[{word, category}]，随任务创建/更新响应返回（不阻断）
        "warnings": _warnings_of(db, content, content_b),
        "members": members,
        "stats": stats,
        "cost": cost,
    }


@router.post("/campaigns")
def create_campaign(
    payload: CampaignIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    data = _prepare_campaign(db, enterprise, payload, user=user)
    cost = data["cost"]
    if payload.submit and cost > enterprise.balance_cent:
        raise HTTPException(
            status_code=400,
            detail=f"账户余额不足，本次预计消费 {round(cost / 100, 2)} 元，当前余额 {round(enterprise.balance_cent / 100, 2)} 元",
        )

    status = "draft"
    if payload.submit:
        status = "pending_review" if is_audit_required(db) else "queued"

    campaign = Campaign(
        enterprise_id=enterprise.id,
        user_id=user.id,
        title=payload.title.strip()[:80] or f"短信任务{datetime.now():%m%d%H%M}",
        signature_id=data["signature"].id,
        signature_text=data["signature"].content,
        template_id=payload.template_id,
        content=data["content"],
        ab_enabled=data["ab_enabled"],
        content_b=data["content_b"],
        ab_split=data["ab_split"],
        variable_values=payload.variable_values or {},
        recipient=payload.recipient.model_dump(),
        send_type=payload.send_type,
        scheduled_at=payload.scheduled_at if payload.send_type == "schedule" else None,
        status=status,
        sensitive_hits=data["warned"],
        channel_id=payload.channel_id,
        blacklist_count=data["stats"]["blacklist"],
        freq_count=data["stats"]["freq"],
        total_count=len(data["members"]),
        unit_price_cent=enterprise.price_cent,
        total_cost_cent=cost,
    )
    db.add(campaign)
    if data["template"]:
        data["template"].use_count += 1
    log(
        db,
        user,
        "创建短信任务" if not payload.submit else "提交短信任务审核",
        target=campaign.title,
        detail=f"{len(data['members'])} 个收件人，预计 {round(cost / 100, 2)} 元",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {**campaign_dict(campaign), "warnings": data["warnings"]}


@router.put("/campaigns/{campaign_id}")
def update_campaign(
    campaign_id: int,
    payload: CampaignIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """编辑草稿或被驳回的任务，重新计算收件人与费用。"""
    user, enterprise = ctx
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.enterprise_id != enterprise.id or campaign.deleted_at:
        raise HTTPException(status_code=404, detail="任务不存在")
    if campaign.status not in ("draft", "rejected"):
        raise HTTPException(status_code=400, detail="只有草稿或被驳回的任务可以编辑")
    if db.scalar(select(func.count(SmsMessage.id)).where(SmsMessage.campaign_id == campaign.id)):
        raise HTTPException(status_code=400, detail="任务已开始发送，不能编辑")

    data = _prepare_campaign(db, enterprise, payload, user=user)
    if payload.submit and data["cost"] > enterprise.balance_cent:
        raise HTTPException(status_code=400, detail="账户余额不足，请先充值")

    campaign.title = payload.title.strip()[:80] or campaign.title
    campaign.signature_id = data["signature"].id
    campaign.signature_text = data["signature"].content
    campaign.template_id = payload.template_id
    campaign.content = data["content"]
    campaign.ab_enabled = data["ab_enabled"]
    campaign.content_b = data["content_b"]
    campaign.ab_split = data["ab_split"]
    campaign.variable_values = payload.variable_values or {}
    campaign.recipient = payload.recipient.model_dump()
    campaign.send_type = payload.send_type
    campaign.scheduled_at = payload.scheduled_at if payload.send_type == "schedule" else None
    campaign.status = (
        ("pending_review" if is_audit_required(db) else "queued") if payload.submit else "draft"
    )
    campaign.audit_reason = ""
    # 重新提交后审核从头开始
    campaign.audit_level = 0
    campaign.audit_history = []
    campaign.sensitive_hits = data["warned"]
    campaign.channel_id = payload.channel_id
    campaign.blacklist_count = data["stats"]["blacklist"]
    campaign.freq_count = data["stats"]["freq"]
    campaign.total_count = len(data["members"])
    campaign.unit_price_cent = enterprise.price_cent
    campaign.total_cost_cent = data["cost"]
    log(
        db,
        user,
        "编辑短信任务" if not payload.submit else "编辑并提交短信任务",
        target=campaign.title,
        detail=f"{len(data['members'])} 个收件人，预计 {round(data['cost'] / 100, 2)} 元",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {**campaign_dict(campaign), "warnings": data["warnings"]}


@router.post("/campaigns/{campaign_id}/copy")
def copy_campaign(
    campaign_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """复制历史任务为新的草稿，便于再次群发。"""
    user, enterprise = ctx
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.enterprise_id != enterprise.id or campaign.deleted_at:
        raise HTTPException(status_code=404, detail="任务不存在")
    signature = db.get(Signature, campaign.signature_id) if campaign.signature_id else None
    if not signature or signature.status != "approved":
        raise HTTPException(status_code=400, detail="原任务签名已不可用，请新建任务")

    recipient = campaign.recipient or {}
    members, stats = resolve_recipients(
        db, enterprise.id, recipient, freq_hours=freq_limit_hours(db), user=user
    )
    draft = Campaign(
        content=campaign.content,
        signature_text=signature.content,
        variable_values=campaign.variable_values or {},
    )
    parts, cost = estimate(members, draft, enterprise.price_cent) if members else (0, 0)
    scheduled_at = (
        campaign.scheduled_at
        if campaign.send_type == "schedule" and campaign.scheduled_at and campaign.scheduled_at > now()
        else None
    )

    item = Campaign(
        enterprise_id=enterprise.id,
        user_id=user.id,
        title=f"{campaign.title[:72]} 副本",
        signature_id=signature.id,
        signature_text=signature.content,
        template_id=None,
        content=campaign.content,
        ab_enabled=campaign.ab_enabled,
        content_b=campaign.content_b,
        ab_split=campaign.ab_split,
        variable_values=campaign.variable_values or {},
        recipient=recipient,
        send_type="schedule" if scheduled_at else "now",
        scheduled_at=scheduled_at,
        status="draft",
        sensitive_hits=campaign.sensitive_hits or [],
        channel_id=campaign.channel_id,
        blacklist_count=stats["blacklist"],
        freq_count=stats["freq"],
        total_count=len(members),
        unit_price_cent=enterprise.price_cent,
        total_cost_cent=cost,
    )
    db.add(item)
    log(
        db,
        user,
        "复制短信任务",
        target=item.title,
        detail=f"来源任务 #{campaign.id}，{len(members)} 个收件人",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return campaign_dict(item)


@router.get("/campaigns")
def list_campaigns(
    page: int = 1,
    size: int = 20,
    status: str = "",
    keyword: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(Campaign).where(
        Campaign.enterprise_id == enterprise.id, Campaign.deleted_at.is_(None)
    )
    if status:
        query = query.where(Campaign.status == status)
    if keyword:
        query = query.where(Campaign.title.like(f"%{keyword.strip()}%"))
    items, total, page, size = paginate(query.order_by(Campaign.id.desc()), page, size, db)
    return {"items": [campaign_dict(i) for i in items], "total": total, "page": page, "size": size}


def _ab_group(total: int, success: int, fail: int) -> dict:
    """A/B 分组统计：成功率为百分比，保留一位小数。"""
    return {
        "total": total,
        "success": success,
        "fail": fail,
        "rate": round(success / total * 100, 1) if total else 0,
    }


@router.get("/campaigns/{campaign_id}")
def campaign_detail(
    campaign_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.enterprise_id != enterprise.id or campaign.deleted_at:
        raise HTTPException(status_code=404, detail="任务不存在")
    pending = db.scalar(
        select(func.count(SmsMessage.id)).where(
            SmsMessage.campaign_id == campaign.id, SmsMessage.status == "pending"
        )
    )
    data = campaign_dict(campaign)
    # 审核配置：企业端据此展示「初审 / 终审」进度
    data["audit_levels"] = audit_levels(db)
    data["pending_count"] = pending or 0
    data["messages_total"] = db.scalar(
        select(func.count(SmsMessage.id)).where(SmsMessage.campaign_id == campaign.id)
    )
    # A/B 对比：按明细 variant 聚合两组发送量与成功率
    if campaign.ab_enabled:
        rows = db.execute(
            select(
                SmsMessage.variant,
                func.count(SmsMessage.id),
                func.sum(case((SmsMessage.status.in_(["success", "delivered"]), 1), else_=0)),
                func.sum(case((SmsMessage.status == "failed", 1), else_=0)),
            )
            .where(SmsMessage.campaign_id == campaign.id)
            .group_by(SmsMessage.variant)
        ).all()
        data["ab_stats"] = {"a": _ab_group(0, 0, 0), "b": _ab_group(0, 0, 0)}
        for variant, ab_total, ab_success, ab_fail in rows:
            key = "a" if variant == "A" else "b" if variant == "B" else ""
            if key:
                data["ab_stats"][key] = _ab_group(
                    int(ab_total or 0), int(ab_success or 0), int(ab_fail or 0)
                )
    return data


@router.get("/campaigns/{campaign_id}/messages")
def campaign_messages(
    campaign_id: int,
    page: int = 1,
    size: int = 20,
    status: str = "",
    keyword: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.enterprise_id != enterprise.id or campaign.deleted_at:
        raise HTTPException(status_code=404, detail="任务不存在")
    query = select(SmsMessage).where(SmsMessage.campaign_id == campaign.id)
    if status:
        query = query.where(SmsMessage.status == status)
    if keyword:
        query = query.where(SmsMessage.phone.like(f"%{keyword.strip()}%"))
    items, total, page, size = paginate(query.order_by(SmsMessage.id), page, size, db)
    return {"items": [message_dict(i) for i in items], "total": total, "page": page, "size": size}


@router.post("/campaigns/{campaign_id}/submit")
def submit_campaign(
    campaign_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.enterprise_id != enterprise.id or campaign.deleted_at:
        raise HTTPException(status_code=404, detail="任务不存在")
    if campaign.status not in ("draft", "rejected"):
        raise HTTPException(status_code=400, detail="当前状态不能提交")
    if campaign.total_cost_cent > enterprise.balance_cent:
        raise HTTPException(status_code=400, detail="账户余额不足，请先充值")
    # 提交前再校验一次内容：草稿保存后词库可能新增了拦截词
    _check_template(db, campaign.content)
    if campaign.ab_enabled and campaign.content_b:
        _check_template(db, campaign.content_b)
    campaign.status = "pending_review" if is_audit_required(db) else "queued"
    campaign.audit_reason = ""
    # 重新提交后审核从头开始
    campaign.audit_level = 0
    campaign.audit_history = []
    log(db, user, "提交短信任务", target=campaign.title, enterprise_id=enterprise.id)
    db.commit()
    return {
        **campaign_dict(campaign),
        "warnings": _warnings_of(db, campaign.content, campaign.content_b or ""),
    }


@router.post("/campaigns/{campaign_id}/cancel")
def cancel_campaign(
    campaign_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.enterprise_id != enterprise.id or campaign.deleted_at:
        raise HTTPException(status_code=404, detail="任务不存在")
    if campaign.status not in ("pending_review", "pending_final", "queued", "sending", "paused", "draft"):
        raise HTTPException(status_code=400, detail="当前状态不能取消")
    campaign.status = "canceled"
    db.query(SmsMessage).filter(
        SmsMessage.campaign_id == campaign.id, SmsMessage.status == "pending"
    ).update({SmsMessage.status: "failed", SmsMessage.error_msg: "任务已取消"})
    log(db, user, "取消短信任务", target=campaign.title, enterprise_id=enterprise.id)
    db.commit()
    return campaign_dict(campaign)


@router.post("/campaigns/{campaign_id}/resume")
def resume_campaign(
    campaign_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.enterprise_id != enterprise.id or campaign.deleted_at:
        raise HTTPException(status_code=404, detail="任务不存在")
    if campaign.status != "paused":
        raise HTTPException(status_code=400, detail="只有暂停中的任务可以继续")
    pending = db.scalar(
        select(func.count(SmsMessage.id)).where(
            SmsMessage.campaign_id == campaign.id, SmsMessage.status == "pending"
        )
    )
    if not pending:
        campaign.status = "finished"
    else:
        if enterprise.balance_cent < campaign.unit_price_cent:
            raise HTTPException(status_code=400, detail="账户余额不足，请先充值")
        campaign.status = "queued"
        campaign.pause_reason = ""
    log(db, user, "继续发送短信任务", target=campaign.title, enterprise_id=enterprise.id)
    db.commit()
    return campaign_dict(campaign)


@router.post("/campaigns/{campaign_id}/retry")
def retry_campaign(
    campaign_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """失败重发：把失败明细重置为待发送并重新入队，已成功部分不重复计费。"""
    user, enterprise = ctx
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.enterprise_id != enterprise.id or campaign.deleted_at:
        raise HTTPException(status_code=404, detail="任务不存在")
    if campaign.status in ("pending_review", "pending_final", "queued", "sending"):
        raise HTTPException(status_code=400, detail="任务正在处理中，暂不能重发")

    failed = db.scalars(
        select(SmsMessage).where(
            SmsMessage.campaign_id == campaign.id, SmsMessage.status == "failed"
        )
    ).all()
    if not failed:
        raise HTTPException(status_code=400, detail="没有发送失败的号码可重发")

    blocked = blacklist_phones(db, enterprise.id)
    retryable = []
    for message in failed:
        if message.phone in blocked:
            message.error_msg = "号码已退订或加入黑名单，不再重发"
            continue
        retryable.append(message)
    if not retryable:
        db.commit()
        raise HTTPException(status_code=400, detail="失败号码均已退订或加入黑名单，无需重发")

    estimated = sum(message.parts * campaign.unit_price_cent for message in retryable)
    if estimated > enterprise.balance_cent:
        raise HTTPException(
            status_code=400,
            detail=(
                f"账户余额不足，重发预计需要 {round(estimated / 100, 2)} 元，"
                f"当前余额 {round(enterprise.balance_cent / 100, 2)} 元"
            ),
        )

    for message in retryable:
        message.status = "pending"
        message.error_code = ""
        message.error_msg = ""
        message.sent_at = None
        message.delivered_at = None
        message.retry_count += 1
    db.flush()

    campaign.status = "queued"
    campaign.pause_reason = ""
    campaign.audit_reason = ""
    campaign.finished_at = None
    campaign.started_at = None
    campaign.total_count = db.scalar(
        select(func.count(SmsMessage.id)).where(SmsMessage.campaign_id == campaign.id)
    ) or 0
    campaign.success_count = db.scalar(
        select(func.count(SmsMessage.id)).where(
            SmsMessage.campaign_id == campaign.id, SmsMessage.status.in_(["success", "delivered"])
        )
    ) or 0
    campaign.deliver_count = db.scalar(
        select(func.count(SmsMessage.id)).where(
            SmsMessage.campaign_id == campaign.id, SmsMessage.status == "delivered"
        )
    ) or 0
    campaign.fail_count = db.scalar(
        select(func.count(SmsMessage.id)).where(
            SmsMessage.campaign_id == campaign.id, SmsMessage.status == "failed"
        )
    ) or 0
    campaign.total_cost_cent = db.scalar(
        select(func.coalesce(func.sum(SmsMessage.cost_cent), 0)).where(
            SmsMessage.campaign_id == campaign.id
        )
    ) or 0

    log(
        db,
        user,
        "重发失败短信",
        target=campaign.title,
        detail=f"重发 {len(retryable)} 条，预计 {round(estimated / 100, 2)} 元",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return campaign_dict(campaign)


@router.delete("/campaigns/{campaign_id}")
def delete_campaign(
    campaign_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.enterprise_id != enterprise.id or campaign.deleted_at:
        raise HTTPException(status_code=404, detail="任务不存在")
    # 排队中的任务尚未下发，允许直接移入回收站（发送中的任务不允许）
    if campaign.status not in ("draft", "canceled", "rejected", "finished", "queued", "pending_final"):
        raise HTTPException(status_code=400, detail="任务正在发送中，不能删除")
    # 软删除：移入回收站，已发送明细与消费记录保留
    campaign.deleted_at = now()
    log(db, user, "删除短信任务", target=campaign.title, detail="已移入回收站", enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}

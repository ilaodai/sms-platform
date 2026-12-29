import re
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import now
from ..models import AutoReplyRule, Campaign, Enterprise, InboundMessage, Signature, SmsMessage
from ..utils import is_valid_phone, normalize_phone, sms_parts, strip_signature_prefix
from .compliance import add_opt_outs

# 常见退订关键词
UNSUBSCRIBE_WORDS = {"td", "t", "n", "stop", "unsubscribe", "退订", "取消"}


def is_unsubscribe(content: str) -> bool:
    text = re.sub(r"[\s,，。.!！?？、;；]+", "", content or "").lower()
    if not text:
        return False
    return text in UNSUBSCRIBE_WORDS or "退订" in text or text.startswith("td")


def _infer_source(db: Session, phone: str) -> tuple[int | None, int | None]:
    """按最近一次成功发送记录推断所属企业与任务。"""
    message = db.scalars(
        select(SmsMessage)
        .where(
            SmsMessage.phone == phone,
            SmsMessage.status.in_(["success", "delivered"]),
            SmsMessage.sent_at.is_not(None),
            SmsMessage.sent_at >= now() - timedelta(days=30),
        )
        .order_by(SmsMessage.id.desc())
        .limit(1)
    ).first()
    if not message:
        return None, None
    return message.enterprise_id, message.campaign_id


def match_auto_reply_rule(db: Session, enterprise_id: int, content: str) -> AutoReplyRule | None:
    """按关键词匹配本企业启用中的自动回复规则，取第一条命中。"""
    text = (content or "").lower()
    if not text:
        return None
    rules = db.scalars(
        select(AutoReplyRule)
        .where(AutoReplyRule.enterprise_id == enterprise_id, AutoReplyRule.enabled.is_(True))
        .order_by(AutoReplyRule.id)
    ).all()
    for rule in rules:
        keyword = (rule.keyword or "").strip().lower()
        if keyword and keyword in text:
            return rule
    return None


def apply_auto_reply(db: Session, item: InboundMessage) -> Campaign | None:
    """命中自动回复规则时生成一条回复任务；未命中、退订上行或余额不足均不回复。"""
    if not item.enterprise_id or item.action == "opt_out":
        return None
    enterprise = db.get(Enterprise, item.enterprise_id)
    if not enterprise:
        return None
    rule = match_auto_reply_rule(db, item.enterprise_id, item.content)
    if not rule:
        return None
    # 余额不足时只记录上行，不消耗额度发送自动回复
    if enterprise.balance_cent < enterprise.price_cent:
        return None

    signature = db.scalars(
        select(Signature)
        .where(Signature.enterprise_id == enterprise.id, Signature.status == "approved")
        .order_by(Signature.id)
        .limit(1)
    ).first()
    signature_text = signature.content if signature else ""
    body = strip_signature_prefix(rule.content, signature_text)[:500]
    full = f"【{signature_text}】{body}" if signature_text else body

    campaign = Campaign(
        enterprise_id=enterprise.id,
        title=f"自动回复 {item.phone}"[:80],
        signature_id=signature.id if signature else None,
        signature_text=signature_text,
        content=body,
        recipient={"phones": [item.phone]},
        send_type="now",
        status="queued",
        total_count=1,
        unit_price_cent=enterprise.price_cent,
        total_cost_cent=sms_parts(full) * enterprise.price_cent,
    )
    db.add(campaign)
    rule.hit_count += 1
    item.auto_reply = True
    db.flush()
    return campaign


def handle_inbound(
    db: Session,
    *,
    phone: str,
    content: str = "",
    enterprise_id: int | None = None,
    channel_id: int | None = None,
    provider_msg_id: str = "",
) -> InboundMessage:
    """记录上行短信；命中退订关键词时自动加入企业黑名单。"""
    phone = normalize_phone(phone)
    if provider_msg_id:
        existing = db.scalar(
            select(InboundMessage).where(InboundMessage.provider_msg_id == provider_msg_id)
        )
        if existing:
            return existing

    campaign_id = None
    if not enterprise_id:
        enterprise_id, campaign_id = _infer_source(db, phone)
    else:
        _, campaign_id = _infer_source(db, phone)

    opt_out = bool(enterprise_id) and is_unsubscribe(content)
    item = InboundMessage(
        enterprise_id=enterprise_id,
        channel_id=channel_id,
        campaign_id=campaign_id,
        phone=phone,
        content=(content or "").strip()[:500],
        keyword=(content or "").strip()[:20],
        action="opt_out" if opt_out else "none",
        provider_msg_id=provider_msg_id[:80],
    )
    db.add(item)
    if opt_out:
        add_opt_outs(
            db,
            enterprise_id,
            [phone],
            reason=f"上行短信退订：{(content or '').strip()[:60]}",
            source="campaign",
        )
    db.flush()
    apply_auto_reply(db, item)
    return item


def inbound_phone_valid(phone: str) -> bool:
    return is_valid_phone(normalize_phone(phone))

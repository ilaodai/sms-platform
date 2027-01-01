from .models import (
    AlertLog,
    ApiKey,
    ApiCallLog,
    AutoReplyRule,
    Campaign,
    Channel,
    Enterprise,
    EnterprisePackage,
    InboundMessage,
    InvoiceRequest,
    Member,
    MemberGroup,
    Notification,
    OptOut,
    PaymentOrder,
    RechargeRequest,
    SensitiveWord,
    Signature,
    SmsMessage,
    SmsPackage,
    SmsTemplate,
    Ticket,
    TicketReply,
    Transaction,
    User,
)
from .deps import ADMIN_ROLE_LABELS, ROLE_LABELS, admin_role_of, team_role
from .services.scope import scope_summary
from .services.secrets import mask_config
from .services.sla import remaining_minutes as sla_remaining_minutes
from .utils import yuan


def fmt(dt) -> str | None:
    return dt.strftime("%Y-%m-%d %H:%M:%S") if dt else None


def user_dict(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "name": user.name,
        "phone": user.phone,
        "role": user.role,
        "sub_role": user.sub_role,
        "team_role": team_role(user),
        "role_label": ROLE_LABELS.get(team_role(user), "企业子账号"),
        "admin_role": admin_role_of(user) if user.role == "admin" else "",
        "admin_role_label": ADMIN_ROLE_LABELS.get(admin_role_of(user), "") if user.role == "admin" else "",
        "enterprise_id": user.enterprise_id,
        "status": user.status,
        "scope_group_ids": user.scope_group_ids or [],
        "scope_tags": user.scope_tags or [],
        "scope_summary": scope_summary(user),
        "last_login_at": fmt(user.last_login_at),
        "locked_until": fmt(user.locked_until),
        "created_at": fmt(user.created_at),
    }


def alert_dict(item: AlertLog) -> dict:
    return {
        "id": item.id,
        "level": item.level,
        "source": item.source,
        "title": item.title,
        "content": item.content,
        "status": item.status,
        "response": item.response,
        "created_at": fmt(item.created_at),
    }


def enterprise_dict(item: Enterprise) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "code": item.code,
        "contact_name": item.contact_name,
        "contact_phone": item.contact_phone,
        "email": item.email,
        "industry": item.industry,
        "status": item.status,
        "balance": yuan(item.balance_cent),
        "balance_cent": item.balance_cent,
        "price": yuan(item.price_cent),
        "price_cent": item.price_cent,
        "cost_price_cent": item.cost_price_cent,
        "daily_limit": item.daily_limit,
        "minute_limit": item.minute_limit,
        "auto_recharge_enabled": bool(item.auto_recharge_enabled),
        "auto_recharge_threshold_cent": item.auto_recharge_threshold_cent or 0,
        "auto_recharge_amount_cent": item.auto_recharge_amount_cent or 0,
        "auto_recharge_threshold": yuan(item.auto_recharge_threshold_cent or 0),
        "auto_recharge_amount": yuan(item.auto_recharge_amount_cent or 0),
        "audit_note": item.audit_note,
        "remark": item.remark,
        "created_at": fmt(item.created_at),
        "activated_at": fmt(item.activated_at),
    }


def member_dict(item: Member) -> dict:
    return {
        "id": item.id,
        "group_id": item.group_id,
        "name": item.name,
        "phone": item.phone,
        "gender": item.gender,
        "birthday": item.birthday,
        "tags": item.tags or [],
        "remark": item.remark,
        "extra": item.extra or {},
        "level": item.level or "普通会员",
        "source": item.source,
        "status": item.status,
        "created_at": fmt(item.created_at),
    }


def group_dict(item: MemberGroup, count: int = 0) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "remark": item.remark,
        "member_count": count,
        "created_at": fmt(item.created_at),
    }


def signature_dict(item: Signature) -> dict:
    return {
        "id": item.id,
        "enterprise_id": item.enterprise_id,
        "content": item.content,
        "status": item.status,
        "reject_reason": item.reject_reason,
        "created_at": fmt(item.created_at),
        "reviewed_at": fmt(item.reviewed_at),
    }


def template_dict(item: SmsTemplate) -> dict:
    return {
        "id": item.id,
        "enterprise_id": item.enterprise_id,
        "title": item.title,
        "content": item.content,
        "variables": item.variables or [],
        "category": item.category,
        "status": item.status,
        "reject_reason": item.reject_reason,
        "use_count": item.use_count,
        "created_at": fmt(item.created_at),
        "reviewed_at": fmt(item.reviewed_at),
        "checked_at": fmt(item.checked_at),
    }


def campaign_dict(item: Campaign, enterprise_name: str = "") -> dict:
    return {
        "id": item.id,
        "enterprise_id": item.enterprise_id,
        "enterprise_name": enterprise_name,
        "title": item.title,
        "signature_id": item.signature_id,
        "signature_text": item.signature_text,
        "template_id": item.template_id,
        "content": item.content,
        "ab_enabled": bool(item.ab_enabled),
        "content_b": item.content_b or "",
        "ab_split": item.ab_split,
        "variable_values": item.variable_values or {},
        "recipient": item.recipient or {},
        "send_type": item.send_type,
        "scheduled_at": fmt(item.scheduled_at),
        "status": item.status,
        "audit_reason": item.audit_reason,
        "audit_level": item.audit_level or 0,
        "audit_history": item.audit_history or [],
        "pause_reason": item.pause_reason,
        "sensitive_hits": item.sensitive_hits or [],
        "channel_id": item.channel_id,
        "blacklist_count": item.blacklist_count,
        "freq_count": item.freq_count,
        "total_count": item.total_count,
        "success_count": item.success_count,
        "fail_count": item.fail_count,
        "deliver_count": item.deliver_count,
        "unit_price": yuan(item.unit_price_cent),
        "total_cost": yuan(item.total_cost_cent),
        "created_at": fmt(item.created_at),
        "reviewed_at": fmt(item.reviewed_at),
        "started_at": fmt(item.started_at),
        "finished_at": fmt(item.finished_at),
    }


def message_dict(item: SmsMessage) -> dict:
    return {
        "id": item.id,
        "campaign_id": item.campaign_id,
        "phone": item.phone,
        "content": item.content,
        "variant": item.variant or "",
        "parts": item.parts,
        "status": item.status,
        "provider": item.provider,
        "provider_msg_id": item.provider_msg_id,
        "error_code": item.error_code,
        "error_msg": item.error_msg,
        "retry_count": item.retry_count or 0,
        "next_retry_at": fmt(item.next_retry_at),
        "cost": yuan(item.cost_cent),
        "package_used": bool(item.package_used),
        "sent_at": fmt(item.sent_at),
        "delivered_at": fmt(item.delivered_at),
        "created_at": fmt(item.created_at),
    }


def channel_dict(item: Channel) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "provider": item.provider,
        # NULL 表示平台级通道，非空为企业专属通道
        "enterprise_id": item.enterprise_id,
        # 密钥类配置只返回掩码，明文不出网关
        "config": mask_config(item.config),
        "status": item.status,
        "is_default": item.is_default,
        "fail_streak": item.fail_streak or 0,
        "disabled_reason": item.disabled_reason or "",
        "remark": item.remark,
        "created_at": fmt(item.created_at),
    }


def transaction_dict(item: Transaction) -> dict:
    return {
        "id": item.id,
        "enterprise_id": item.enterprise_id,
        "type": item.type,
        "amount": yuan(item.amount_cent),
        "amount_cent": item.amount_cent,
        "balance_after": yuan(item.balance_after),
        "remark": item.remark,
        "operator": item.operator,
        "campaign_id": item.campaign_id,
        "created_at": fmt(item.created_at),
    }


def recharge_dict(item: RechargeRequest) -> dict:
    return {
        "id": item.id,
        "enterprise_id": item.enterprise_id,
        "amount": yuan(item.amount_cent),
        "method": item.method,
        "remark": item.remark,
        "status": item.status,
        "reject_reason": item.reject_reason,
        "operator": item.operator,
        "created_at": fmt(item.created_at),
        "reviewed_at": fmt(item.reviewed_at),
    }


def word_dict(item: SensitiveWord) -> dict:
    return {
        "id": item.id,
        "word": item.word,
        "level": item.level,
        "category": item.category or "",
        "enabled": item.enabled,
        "created_at": fmt(item.created_at),
    }


def opt_out_dict(item: OptOut) -> dict:
    return {
        "id": item.id,
        "phone": item.phone,
        "reason": item.reason,
        "source": item.source,
        "created_at": fmt(item.created_at),
    }


def api_key_dict(
    item: ApiKey, include_secret: bool = False, plain_access_key: str | None = None
) -> dict:
    """密钥序列化。

    明文密钥只在创建 / 重置时由调用方通过 plain_access_key 传入一次，其余场景只回
    「前缀 + 已隐藏」，库里也只有 sha256 摘要；secret 默认脱敏，避免列表接口泄露明文。
    """
    secret = item.secret_key or ""
    secret_masked = f"{secret[:3]}****{secret[-4:]}" if len(secret) > 7 else "****"
    prefix = item.key_prefix or ""
    masked_access = f"{prefix}****（已隐藏）" if prefix else "****（已隐藏）"
    return {
        "id": item.id,
        "name": item.name,
        "access_key": plain_access_key or masked_access,
        "access_key_masked": masked_access,
        "key_prefix": prefix,
        "secret_key": secret if include_secret else secret_masked,
        "secret_masked": secret_masked,
        "ip_whitelist": item.ip_whitelist,
        "webhook_url": item.webhook_url,
        "daily_quota": item.daily_quota or 0,
        "status": item.status,
        "remark": item.remark,
        "last_used_at": fmt(item.last_used_at),
        "created_at": fmt(item.created_at),
    }


def api_call_log_dict(item: ApiCallLog, enterprise_name: str = "") -> dict:
    return {
        "id": item.id,
        "enterprise_id": item.enterprise_id,
        "enterprise_name": enterprise_name,
        "api_key_id": item.api_key_id,
        "path": item.path,
        "method": item.method,
        "ip": item.ip,
        "status_code": item.status_code,
        "created_at": fmt(item.created_at),
    }


def payment_order_dict(item: PaymentOrder, enterprise_name: str = "") -> dict:
    return {
        "id": item.id,
        "enterprise_id": item.enterprise_id,
        "enterprise_name": enterprise_name,
        "order_no": item.order_no,
        "amount": yuan(item.amount_cent),
        "amount_cent": item.amount_cent,
        "method": item.method,
        "status": item.status,
        "remark": item.remark,
        "paid_at": fmt(item.paid_at),
        "created_at": fmt(item.created_at),
    }


def notification_dict(item: Notification) -> dict:
    return {
        "id": item.id,
        "category": item.category,
        "title": item.title,
        "content": item.content,
        "link": item.link,
        "is_read": item.is_read,
        "created_at": fmt(item.created_at),
    }


def package_dict(item: SmsPackage) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "sms_count": item.sms_count,
        "price": yuan(item.price_cent),
        "price_cent": item.price_cent,
        "valid_days": item.valid_days,
        "description": item.description,
        "enabled": bool(item.enabled),
        "created_at": fmt(item.created_at),
    }


def enterprise_package_dict(item: EnterprisePackage) -> dict:
    """企业已购套餐：附带剩余条数与使用进度，便于前端展示进度条。"""
    total = item.total or 0
    used = item.used or 0
    return {
        "id": item.id,
        "package_id": item.package_id,
        "package_name": item.package_name,
        "total": total,
        "used": used,
        "remaining": max(total - used, 0),
        "price": yuan(item.price_cent or 0),
        "price_cent": item.price_cent or 0,
        "status": item.status,
        "status_label": {"active": "使用中", "used_up": "已用尽", "expired": "已过期"}.get(
            item.status, item.status
        ),
        "progress": round(used / total * 100, 1) if total else 0,
        "purchased_at": fmt(item.purchased_at),
        "expire_at": fmt(item.expire_at),
    }


def inbound_dict(item: InboundMessage, enterprise_name: str = "") -> dict:
    return {
        "id": item.id,
        "enterprise_id": item.enterprise_id,
        "enterprise_name": enterprise_name,
        "channel_id": item.channel_id,
        "campaign_id": item.campaign_id,
        "phone": item.phone,
        "content": item.content,
        "keyword": item.keyword,
        "action": item.action,
        "provider_msg_id": item.provider_msg_id,
        "created_at": fmt(item.created_at),
    }


def inbound_thread_dict(item: InboundMessage) -> dict:
    """会话详情中的单条消息：含已读、客服回复与自动回复标记。"""
    return {
        "id": item.id,
        "phone": item.phone,
        "content": item.content,
        "keyword": item.keyword,
        "action": item.action,
        "handled": item.handled,
        "auto_reply": item.auto_reply,
        "reply_content": item.reply_content or "",
        "reply_at": fmt(item.reply_at),
        "reply_by": item.reply_by or "",
        "created_at": fmt(item.created_at),
    }


def auto_reply_dict(item: AutoReplyRule) -> dict:
    return {
        "id": item.id,
        "keyword": item.keyword,
        "content": item.content,
        "enabled": item.enabled,
        "hit_count": item.hit_count,
        "created_at": fmt(item.created_at),
    }


def invoice_dict(item: InvoiceRequest, enterprise_name: str = "") -> dict:
    return {
        "id": item.id,
        "enterprise_id": item.enterprise_id,
        "enterprise_name": enterprise_name,
        "title_type": item.title_type,
        "title": item.title,
        "tax_no": item.tax_no,
        "invoice_type": item.invoice_type,
        "content": item.content,
        "amount": yuan(item.amount_cent),
        "amount_cent": item.amount_cent,
        "email": item.email,
        "status": item.status,
        "invoice_no": item.invoice_no,
        "remark": item.remark,
        "reject_reason": item.reject_reason,
        "operator": item.operator,
        "created_at": fmt(item.created_at),
        "reviewed_at": fmt(item.reviewed_at),
        "issued_at": fmt(item.issued_at),
    }


def ticket_dict(item: Ticket, reply_count: int = 0, enterprise_name: str = "") -> dict:
    return {
        "id": item.id,
        "enterprise_id": item.enterprise_id,
        "enterprise_name": enterprise_name,
        "no": item.no,
        "title": item.title,
        "category": item.category,
        "priority": item.priority,
        "status": item.status,
        "creator": item.creator,
        "assignee": item.assignee or "",
        "reply_count": reply_count,
        # SLA：首次响应时间、响应/解决时限、状态与剩余分钟数（超时为负数，已关闭为 None）
        "first_response_at": fmt(item.first_response_at),
        "sla_response_due": fmt(item.sla_response_due),
        "sla_resolve_due": fmt(item.sla_resolve_due),
        "sla_state": item.sla_state or "ok",
        "remaining_minutes": sla_remaining_minutes(item),
        "created_at": fmt(item.created_at),
        "updated_at": fmt(item.updated_at),
        "closed_at": fmt(item.closed_at),
    }


def ticket_reply_dict(item: TicketReply) -> dict:
    return {
        "id": item.id,
        "ticket_id": item.ticket_id,
        "sender_type": item.sender_type,
        "sender": item.sender,
        "content": item.content,
        "created_at": fmt(item.created_at),
    }

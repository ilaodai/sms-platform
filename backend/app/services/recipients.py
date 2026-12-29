from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Member
from ..utils import render_content, sms_parts
from .compliance import blacklist_phones, recently_sent_phones
from .members import ACTIVITY_LABELS, activity_of, last_active_map
from .scope import visible_phone_set


def _collect_candidates(
    db: Session, enterprise_id: int, recipient: dict, user=None
) -> dict[str, Member]:
    recipient = recipient or {}
    members: dict[str, Member] = {}

    group_ids = [int(g) for g in recipient.get("group_ids") or [] if str(g).isdigit()]
    tags = [t for t in recipient.get("tags") or [] if t]
    member_ids = [int(m) for m in recipient.get("member_ids") or [] if str(m).isdigit()]
    # 会员分层：等级直接过滤 Member.level，活跃度按最近互动时间在内存中过滤
    levels = [str(level) for level in recipient.get("levels") or [] if str(level)]
    activities = [a for a in recipient.get("activity") or [] if a in ACTIVITY_LABELS]

    if group_ids or tags or member_ids or levels or activities:
        query = select(Member).where(
            Member.enterprise_id == enterprise_id, Member.deleted_at.is_(None)
        )
        if group_ids:
            query = query.where(Member.group_id.in_(group_ids))
        if member_ids:
            query = query.where(Member.id.in_(member_ids))
        if levels:
            query = query.where(Member.level.in_(levels))
        candidates = db.scalars(query).all()
        active_map = (
            last_active_map(db, enterprise_id, [member.phone for member in candidates])
            if activities
            else {}
        )
        for member in candidates:
            if tags and not set(tags) & set(member.tags or []):
                continue
            if activities and activity_of(active_map.get(member.phone)) not in activities:
                continue
            members.setdefault(member.phone, member)

    for phone in recipient.get("phones") or []:
        phone = str(phone).strip()
        if len(phone) != 11 or not phone.isdigit():
            continue
        if phone not in members:
            members[phone] = Member(phone=phone, name="", tags=[], extra={}, enterprise_id=enterprise_id)

    # 子账号数据范围：与原条件取交集，保证范围外的号码（含手输号码）不会进入收件人
    if user is not None:
        visible = visible_phone_set(db, enterprise_id, user)
        if visible is not None:
            members = {phone: member for phone, member in members.items() if phone in visible}
    return members


def resolve_recipients(
    db: Session, enterprise_id: int, recipient: dict, freq_hours: int = 0, user=None
) -> tuple[list[Member], dict]:
    """解析收件人：按手机号去重，排除黑名单退订号码与频控窗口内已发送号码。

    user 为企业子账号时，候选收件人会再与其数据范围取交集（见 services/scope.py）。
    """
    candidates = _collect_candidates(db, enterprise_id, recipient, user=user)
    blocked = blacklist_phones(db, enterprise_id)
    freq = recently_sent_phones(db, enterprise_id, freq_hours) if freq_hours > 0 else set()

    kept: list[Member] = []
    stats = {"blacklist": 0, "freq": 0}
    for phone, member in candidates.items():
        if phone in blocked:
            stats["blacklist"] += 1
            continue
        if phone in freq:
            stats["freq"] += 1
            continue
        kept.append(member)
    return kept, stats


def resolve_members(db: Session, enterprise_id: int, recipient: dict) -> list[Member]:
    """按分组/标签/手输号码解析收件人，按手机号去重并排除黑名单。"""
    return resolve_recipients(db, enterprise_id, recipient)[0]


def build_content(campaign, member: Member | None, content: str | None = None) -> str:
    """生成最终短信内容：签名拼接逻辑统一，A/B 测试时由 content 传入对应版本文案。"""
    template = campaign.content if content is None else content
    body = render_content(template, member, campaign.variable_values or {})
    signature = campaign.signature_text or ""
    return f"【{signature}】{body}" if signature else body


def estimate(members: list[Member], campaign, unit_price_cent: int) -> tuple[int, int]:
    total_parts = 0
    for member in members:
        total_parts += sms_parts(build_content(campaign, member))
    return total_parts, total_parts * unit_price_cent

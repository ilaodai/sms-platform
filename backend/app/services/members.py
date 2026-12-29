"""会员分层与生命周期：等级常量与活跃度派生规则。

活跃度为派生值（不落库）：取该会员最近一次下发短信 sent_at 与上行回复 created_at 的较大值，
近 30 天有互动为 active（活跃），31-90 天为 silent（沉睡），超过 90 天或从未互动为 lost（流失）。
"""

from datetime import datetime, timedelta

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from ..db import now
from ..models import InboundMessage, Member, SmsMessage

# 会员等级（下拉与展示顺序固定）
MEMBER_LEVELS = ["普通会员", "银卡会员", "金卡会员", "铂金会员"]

ACTIVITY_LABELS = {"active": "活跃", "silent": "沉睡", "lost": "流失"}


def activity_cutoffs() -> tuple[datetime, datetime]:
    """返回（活跃线 30 天前，沉睡线 90 天前）。"""
    current = now()
    return current - timedelta(days=30), current - timedelta(days=90)


def activity_of(last_active_at: datetime | None) -> str:
    if not last_active_at:
        return "lost"
    active_line, silent_line = activity_cutoffs()
    if last_active_at >= active_line:
        return "active"
    if last_active_at >= silent_line:
        return "silent"
    return "lost"


def activity_label(activity: str) -> str:
    return ACTIVITY_LABELS.get(activity, "流失")


def activity_dict(last_active_at: datetime | None) -> dict:
    activity = activity_of(last_active_at)
    return {
        "last_active_at": last_active_at.strftime("%Y-%m-%d %H:%M:%S") if last_active_at else None,
        "activity": activity,
        "activity_label": activity_label(activity),
    }


def _last_active_subquery(enterprise_id: int):
    """按手机号汇总最近互动时间：下发与上行的最大值。"""
    sent = select(SmsMessage.phone.label("phone"), SmsMessage.sent_at.label("ts")).where(
        SmsMessage.enterprise_id == enterprise_id, SmsMessage.sent_at.is_not(None)
    )
    inbound = select(InboundMessage.phone.label("phone"), InboundMessage.created_at.label("ts")).where(
        InboundMessage.enterprise_id == enterprise_id
    )
    events = sent.union_all(inbound).subquery()
    return (
        select(events.c.phone.label("phone"), func.max(events.c.ts).label("last_active_at"))
        .group_by(events.c.phone)
        .subquery()
    )


def last_active_map(db: Session, enterprise_id: int, phones: list[str] | None = None) -> dict[str, datetime]:
    """手机号 → 最近互动时间；phones 为 None 时统计全部会员相关号码。"""
    if phones is not None and not phones:
        return {}
    last = _last_active_subquery(enterprise_id)
    query = select(last.c.phone, last.c.last_active_at)
    if phones is not None:
        query = query.where(last.c.phone.in_(phones))
    return {phone: ts for phone, ts in db.execute(query).all() if ts}


def apply_activity_filter(query, enterprise_id: int, activities: list[str]):
    """在会员查询上追加活跃度过滤（左连接最近互动时间，保证从未互动的会员可被 lost 命中）。"""
    activities = [a for a in activities if a in ACTIVITY_LABELS]
    if not activities:
        return query
    active_line, silent_line = activity_cutoffs()
    last = _last_active_subquery(enterprise_id)
    query = query.outerjoin(last, last.c.phone == Member.phone)
    conditions = []
    if "active" in activities:
        conditions.append(last.c.last_active_at >= active_line)
    if "silent" in activities:
        conditions.append(
            and_(last.c.last_active_at >= silent_line, last.c.last_active_at < active_line)
        )
    if "lost" in activities:
        conditions.append(
            or_(last.c.last_active_at.is_(None), last.c.last_active_at < silent_line)
        )
    return query.where(or_(*conditions))


def member_segments(db: Session, enterprise_id: int, scope=None) -> dict:
    """会员分层概览：各等级人数、各活跃度人数、近 30 天新增与流失总数。

    scope 为子账号数据范围条件（见 services/scope.py），None 表示不限制。
    """
    level_query = select(Member.level, func.count(Member.id)).where(
        Member.enterprise_id == enterprise_id, Member.deleted_at.is_(None)
    )
    if scope is not None:
        level_query = level_query.where(scope)
    level_rows = db.execute(level_query.group_by(Member.level)).all()
    level_counter = {level or "普通会员": count for level, count in level_rows}
    levels = [{"name": level, "count": level_counter.get(level, 0)} for level in MEMBER_LEVELS]
    for level, count in level_counter.items():
        if level not in MEMBER_LEVELS:
            levels.append({"name": level, "count": count})

    active_line, silent_line = activity_cutoffs()
    last = _last_active_subquery(enterprise_id)
    segment_query = (
        select(
            func.count(Member.id),
            func.sum(case((last.c.last_active_at >= active_line, 1), else_=0)),
            func.sum(case((last.c.last_active_at >= silent_line, 1), else_=0)),
        )
        .select_from(Member)
        .outerjoin(last, last.c.phone == Member.phone)
        .where(Member.enterprise_id == enterprise_id, Member.deleted_at.is_(None))
    )
    if scope is not None:
        segment_query = segment_query.where(scope)
    total, active_count, reachable_count = db.execute(segment_query).one()
    total = int(total or 0)
    active_count = int(active_count or 0)
    reachable_count = int(reachable_count or 0)
    silent_count = reachable_count - active_count

    new_since = now() - timedelta(days=30)
    new_query = select(func.count(Member.id)).where(
        Member.enterprise_id == enterprise_id,
        Member.created_at >= new_since,
        Member.deleted_at.is_(None),
    )
    if scope is not None:
        new_query = new_query.where(scope)
    new_30d = db.scalar(new_query) or 0
    return {
        "total": total,
        "levels": levels,
        "activities": [
            {"name": "活跃", "value": "active", "count": active_count},
            {"name": "沉睡", "value": "silent", "count": silent_count},
            {"name": "流失", "value": "lost", "count": total - reachable_count},
        ],
        "new_30d": int(new_30d),
        "lost_total": total - reachable_count,
    }

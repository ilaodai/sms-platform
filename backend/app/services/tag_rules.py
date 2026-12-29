"""会员自动标签规则：按活跃度、等级、近 30 天发送量与消费、上行回复圈选会员并追加标签。

标签只增不删：规则命中后给会员追加标签，不自动移除，避免误删人工维护的标签。
"""

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import now
from ..models import InboundMessage, Member, SmsMessage, TagRule
from .members import ACTIVITY_LABELS, MEMBER_LEVELS, apply_activity_filter

# 统计窗口：近 30 天
WINDOW_DAYS = 30
# 系统保留标签：与会员等级或退订状态重名会造成圈选歧义，规则标签不允许使用
RESERVED_TAGS = set(MEMBER_LEVELS) | {"黑名单", "退订"}


def window_start():
    return now() - timedelta(days=WINDOW_DAYS)


def normalize_conditions(raw: dict | None) -> dict:
    """把规则条件整理成固定结构，忽略非法值，便于筛选与前端回显。"""
    raw = raw or {}
    activities = [a for a in raw.get("activity") or [] if a in ACTIVITY_LABELS]
    levels = [str(item).strip() for item in raw.get("levels") or [] if str(item).strip()]
    min_sent = raw.get("min_sent") or 0
    min_cost = raw.get("min_cost") or 0
    try:
        min_sent = max(int(min_sent), 0)
    except (TypeError, ValueError):
        min_sent = 0
    try:
        min_cost = max(int(min_cost), 0)
    except (TypeError, ValueError):
        min_cost = 0
    has_inbound = raw.get("has_inbound")
    if not isinstance(has_inbound, bool):
        has_inbound = None
    return {
        "activity": activities,
        "levels": levels,
        "min_sent": min_sent,
        "min_cost": min_cost,
        "has_inbound": has_inbound,
    }


def has_condition(conditions: dict) -> bool:
    """至少选择一个筛选条件，避免规则命中全部会员。"""
    return bool(
        conditions["activity"]
        or conditions["levels"]
        or conditions["min_sent"]
        or conditions["min_cost"]
        or conditions["has_inbound"] is not None
    )


def evaluate(db: Session, rule: TagRule) -> list[Member]:
    """按规则条件筛选会员（只统计未删除会员）。"""
    cond = normalize_conditions(rule.conditions)
    begin = window_start()
    query = select(Member).where(
        Member.enterprise_id == rule.enterprise_id, Member.deleted_at.is_(None)
    )
    if cond["activity"]:
        # 复用会员模块的活跃度口径：近 30 天活跃、31-90 天沉睡、超过 90 天或从未互动为流失
        query = apply_activity_filter(query, rule.enterprise_id, cond["activity"])
    if cond["levels"]:
        query = query.where(Member.level.in_(cond["levels"]))
    if cond["min_sent"] or cond["min_cost"]:
        stats = (
            select(
                SmsMessage.phone.label("phone"),
                func.count(SmsMessage.id).label("sent_count"),
                func.coalesce(func.sum(SmsMessage.cost_cent), 0).label("cost_cent"),
            )
            .where(SmsMessage.enterprise_id == rule.enterprise_id, SmsMessage.sent_at >= begin)
            .group_by(SmsMessage.phone)
            .subquery()
        )
        query = query.outerjoin(stats, stats.c.phone == Member.phone)
        if cond["min_sent"]:
            query = query.where(func.coalesce(stats.c.sent_count, 0) >= cond["min_sent"])
        if cond["min_cost"]:
            query = query.where(func.coalesce(stats.c.cost_cent, 0) >= cond["min_cost"])
    if cond["has_inbound"] is not None:
        inbound = select(InboundMessage.phone).where(
            InboundMessage.enterprise_id == rule.enterprise_id,
            InboundMessage.created_at >= begin,
        )
        query = query.where(
            Member.phone.in_(inbound) if cond["has_inbound"] else Member.phone.not_in(inbound)
        )
    return list(db.scalars(query.order_by(Member.id)).all())


def apply_rule(db: Session, rule: TagRule) -> dict:
    """执行规则：给命中会员追加标签（去重，保留原有标签），返回命中与新增标签人数。"""
    members = evaluate(db, rule)
    tagged = 0
    for member in members:
        tags = list(member.tags or [])
        if rule.tag in tags:
            continue
        tags.append(rule.tag)
        member.tags = tags
        tagged += 1
    rule.matched_count = len(members)
    rule.last_run_at = now()
    db.flush()
    return {"matched": len(members), "tagged": tagged}

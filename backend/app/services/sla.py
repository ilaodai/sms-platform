"""工单 SLA：时限计算、状态刷新与超时告警。

规则：
- 创建工单时按优先级计算首次响应时限 sla_response_due 与解决时限 sla_resolve_due；
- 管理端首次回复写入 first_response_at，之后只考核解决时限；
- 状态：已超解决时限、或未响应且超过响应时限 → overdue；剩余时限不足 20% → warning；否则 ok；
- 超时且 sla_alert_at 为空或距今超过 24 小时时，写站内消息并生成 warning 级告警，
  避免同一工单反复告警；
- 工单关闭后不再参与计算。

调用方负责提交事务（refresh 只做 flush）。
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import now
from ..models import Ticket
from .alerts import send_alert
from .notifications import notify
from .settings import sla_hours

logger = logging.getLogger("sms.sla")

STATE_OK = "ok"
STATE_WARNING = "warning"
STATE_OVERDUE = "overdue"
# 剩余时限占整体时限不足 20% 视为即将超时
WARNING_RATIO = 0.2
# 同一工单的告警冷却时间（小时）
ALERT_COOLDOWN_HOURS = 24
# 已关闭状态：不再计算 SLA
CLOSED_STATUS = "closed"
# 工单分类文案：用于告警内容中的类型说明
CATEGORY_NAMES = {
    "send": "发送问题",
    "billing": "计费充值",
    "technical": "接口技术",
    "other": "其他",
}


def apply_due(db: Session, ticket: Ticket, base: datetime | None = None) -> None:
    """按优先级写入响应/解决时限与初始状态（创建工单时调用）。"""
    start = base or ticket.created_at or now()
    first_hours, resolve_hours = sla_hours(db, ticket.priority)
    ticket.sla_response_due = start + timedelta(hours=first_hours)
    ticket.sla_resolve_due = start + timedelta(hours=resolve_hours)
    ticket.sla_state = STATE_OK


def _deadline(ticket: Ticket) -> tuple[datetime | None, datetime | None]:
    """当前考核的时限与起算时间：未响应看响应时限，已响应看解决时限。"""
    if ticket.first_response_at is None and ticket.sla_response_due:
        return ticket.sla_response_due, ticket.created_at
    if ticket.sla_resolve_due:
        return ticket.sla_resolve_due, ticket.created_at
    return None, None


def remaining_minutes(ticket: Ticket, current: datetime | None = None) -> int | None:
    """剩余分钟数：超时为负数，已关闭或未设置时限时返回 None。"""
    if ticket.status == CLOSED_STATUS:
        return None
    due, _ = _deadline(ticket)
    if not due:
        return None
    moment = current or now()
    return int((due - moment).total_seconds() // 60)


def evaluate(ticket: Ticket, current: datetime | None = None) -> str:
    """按当前时间计算 SLA 状态：overdue / warning / ok。"""
    if ticket.status == CLOSED_STATUS:
        return ticket.sla_state or STATE_OK
    due, start = _deadline(ticket)
    if not due:
        return STATE_OK
    moment = current or now()
    remain = (due - moment).total_seconds()
    if remain <= 0:
        return STATE_OVERDUE
    total = (due - start).total_seconds() if start else 0
    if total > 0 and remain / total < WARNING_RATIO:
        return STATE_WARNING
    return STATE_OK


def sync(db: Session, ticket: Ticket, current: datetime | None = None) -> str:
    """刷新单条工单的 SLA 状态（不告警），由调用方提交事务。"""
    if ticket.status == CLOSED_STATUS:
        return ticket.sla_state or STATE_OK
    if ticket.sla_response_due is None or ticket.sla_resolve_due is None:
        # 存量工单缺少时限：按当前配置补算，避免历史工单永远不参与 SLA
        apply_due(db, ticket, ticket.created_at)
    ticket.sla_state = evaluate(ticket, current)
    return ticket.sla_state


def _overdue_reason(ticket: Ticket, current: datetime) -> str:
    if (
        ticket.first_response_at is None
        and ticket.sla_response_due
        and current > ticket.sla_response_due
    ):
        return "首次响应超时"
    return "解决超时"


def _alert_due(ticket: Ticket, current: datetime) -> bool:
    """同一工单 24 小时内只告警一次。"""
    return not ticket.sla_alert_at or ticket.sla_alert_at <= current - timedelta(
        hours=ALERT_COOLDOWN_HOURS
    )


def _notify_text(ticket: Ticket, reason: str) -> str:
    assignee = (ticket.assignee or "").strip()
    owner = f"跟进人 {assignee}" if assignee else "暂无跟进人，已通知全体平台超管"
    return (
        f"工单「{ticket.title}」（{ticket.no}）{reason}，{owner}。"
        f"响应时限 {ticket.sla_response_due:%Y-%m-%d %H:%M}，"
        f"解决时限 {ticket.sla_resolve_due:%Y-%m-%d %H:%M}。"
    )


def _alert(db: Session, ticket: Ticket, current: datetime) -> None:
    """超时告警：写站内消息 + warning 级平台告警，并记录告警时间去重。

    站内消息表按企业隔离（平台管理员不隶属任何企业），因此消息写入工单所属企业，
    在标题与正文中标注跟进人；未指定跟进人时注明已通知全体平台超管。
    """
    reason = _overdue_reason(ticket, current)
    ticket.sla_alert_at = current
    notify(
        db,
        ticket.enterprise_id,
        "ticket",
        f"工单 SLA 超时：{ticket.no}",
        _notify_text(ticket, reason),
        "/console/tickets",
    )
    send_alert(
        db,
        "warning",
        "工单 SLA 超时",
        f"{ticket.no} {ticket.title}（{CATEGORY_NAMES.get(ticket.category, '其他')}）"
        f"{reason}：响应时限 {ticket.sla_response_due:%Y-%m-%d %H:%M}，"
        f"解决时限 {ticket.sla_resolve_due:%Y-%m-%d %H:%M}，"
        f"跟进人 {(ticket.assignee or '').strip() or '未分配'}。",
        source="ticket",
    )


def refresh(db: Session, current: datetime | None = None) -> dict:
    """遍历未关闭工单刷新 SLA 状态，并对超时工单写站内消息与告警。"""
    moment = current or now()
    items = db.scalars(select(Ticket).where(Ticket.status != CLOSED_STATUS)).all()
    stats = {"total": len(items), "changed": 0, "alerted": 0}
    for item in items:
        before = item.sla_state or STATE_OK
        state = sync(db, item, moment)
        if state != before:
            stats["changed"] += 1
        if state == STATE_OVERDUE and _alert_due(item, moment):
            _alert(db, item, moment)
            stats["alerted"] += 1
    db.flush()
    if stats["changed"] or stats["alerted"]:
        logger.info(
            "工单 SLA 刷新：检查 %s 条，状态变化 %s 条，告警 %s 条",
            stats["total"],
            stats["changed"],
            stats["alerted"],
        )
    return stats

import random
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import now
from ..models import Enterprise, Notification, PaymentOrder, Transaction
from .alerts import send_alert
from .billing import add_transaction
from .settings import balance_alert_cent

# 自动充值识别标记：写入订单备注与充值流水备注前缀
AUTO_RECHARGE_MARK = "自动充值"
# 同一企业自动充值的冷却时间，避免余额抖动时连续扣款
AUTO_RECHARGE_HOURS = 24


def notify(
    db: Session,
    enterprise_id: int | None,
    category: str,
    title: str,
    content: str = "",
    link: str = "",
) -> Notification | None:
    """写入一条企业站内消息，由调用方统一提交事务。"""
    if not enterprise_id:
        return None
    item = Notification(
        enterprise_id=enterprise_id,
        category=category,
        title=title[:100],
        content=content[:1000],
        link=link[:200],
    )
    db.add(item)
    return item


def notify_all(
    db: Session,
    category: str,
    title: str,
    content: str = "",
    link: str = "",
) -> int:
    """向所有正常合作中的企业推送消息，返回推送数量。"""
    ids = db.scalars(select(Enterprise.id).where(Enterprise.status == "active")).all()
    for enterprise_id in ids:
        notify(db, enterprise_id, category, title, content, link)
    return len(ids)


def maybe_low_balance(db: Session, enterprise: Enterprise) -> None:
    """余额低于预警线时提醒，同一企业 24 小时内不重复提醒。"""
    threshold = balance_alert_cent(db)
    if threshold <= 0 or enterprise.balance_cent >= threshold:
        return
    recent = db.scalar(
        select(Notification.id)
        .where(
            Notification.enterprise_id == enterprise.id,
            Notification.category == "balance",
            Notification.created_at >= now() - timedelta(hours=24),
        )
        .limit(1)
    )
    if recent:
        return
    notify(
        db,
        enterprise.id,
        "balance",
        "账户余额不足提醒",
        f"当前余额 {enterprise.balance_cent / 100:.2f} 元，已低于预警线 {threshold / 100:.2f} 元，请及时充值，避免群发任务暂停。",
        "/console/billing",
    )
    send_alert(
        db,
        "warning",
        f"企业余额低于预警线：{enterprise.name}",
        f"企业「{enterprise.name}」当前余额 {enterprise.balance_cent / 100:.2f} 元，"
        f"已低于预警线 {threshold / 100:.2f} 元，请提醒客户及时充值。",
        source="balance",
    )


def _auto_order_no() -> str:
    return f"AR{datetime.now():%Y%m%d%H%M%S}{random.randint(1000, 9999)}"


def maybe_auto_recharge(db: Session, enterprise: Enterprise) -> PaymentOrder | None:
    """余额低于自动充值阈值时创建已支付订单并入账。

    条件：企业开启自动充值、阈值与金额均大于 0、当前余额低于阈值；
    24 小时内已有自动充值流水时不再重复充值。
    """
    if not enterprise.auto_recharge_enabled:
        return None
    threshold = enterprise.auto_recharge_threshold_cent or 0
    amount = enterprise.auto_recharge_amount_cent or 0
    if threshold <= 0 or amount <= 0 or enterprise.balance_cent >= threshold:
        return None
    recent = db.scalar(
        select(Transaction.id)
        .where(
            Transaction.enterprise_id == enterprise.id,
            Transaction.type == "recharge",
            Transaction.operator == "system",
            Transaction.remark.like(f"{AUTO_RECHARGE_MARK}%"),
            Transaction.created_at >= now() - timedelta(hours=AUTO_RECHARGE_HOURS),
        )
        .limit(1)
    )
    if recent:
        return None
    order = PaymentOrder(
        enterprise_id=enterprise.id,
        order_no=_auto_order_no(),
        amount_cent=amount,
        method="auto",
        status="paid",
        remark=f"{AUTO_RECHARGE_MARK}：余额低于 {threshold / 100:.2f} 元",
        paid_at=now(),
    )
    db.add(order)
    db.flush()
    add_transaction(
        db,
        enterprise,
        "recharge",
        amount,
        remark=f"{AUTO_RECHARGE_MARK}（余额低于 {threshold / 100:.2f} 元）订单号 {order.order_no}",
        operator="system",
    )
    notify(
        db,
        enterprise.id,
        "billing",
        "自动充值已到账",
        f"账户余额低于 {threshold / 100:.2f} 元，系统已自动充值 {amount / 100:.2f} 元，"
        f"当前余额 {enterprise.balance_cent / 100:.2f} 元。",
        "/console/billing",
    )
    send_alert(
        db,
        "info",
        f"企业自动充值：{enterprise.name}",
        f"企业「{enterprise.name}」余额低于自动充值阈值 {threshold / 100:.2f} 元，"
        f"已自动充值 {amount / 100:.2f} 元（订单号 {order.order_no}），"
        f"当前余额 {enterprise.balance_cent / 100:.2f} 元。",
        source="balance",
    )
    return order

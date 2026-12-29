"""套餐/余额到期提醒：检查套餐即将到期、套餐余量不足与企业余额偏低。

去重策略（ReminderLog 统一记录）：
- 套餐到期 / 余量不足：同一套餐当天只提醒一次（按 kind + ref_id + 当天）；
- 余额偏低：同一企业 24 小时内只提醒一次。

提醒按 settings 中的 reminder_channels 下发：站内消息必写，其余渠道
（邮件、企业微信、钉钉）在此基础上追加；同时写一条 info 级 AlertLog 便于运维查看。
"""

import logging
import threading
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import now
from ..models import AlertLog, Enterprise, EnterprisePackage, ReminderLog
from ..utils import yuan
from .mailer import queue_email
from .notifications import notify
from .notify_channels import send_dingtalk, send_wecom
from .notify_templates import render_scene
from .settings import balance_alert_cent, get_setting

logger = logging.getLogger("sms.reminders")

# 提醒类型
KIND_EXPIRE = "package_expire"
KIND_BALANCE = "balance"
KIND_LOW_QUOTA = "low_quota"
# 套餐余量不足：剩余低于总数的 10%
LOW_QUOTA_RATE = 0.1
DEFAULT_DAYS = 7
MAX_DAYS = 30
# 可选提醒渠道
REMINDER_CHANNELS = {
    "station": "站内消息",
    "email": "邮件",
    "wecom": "企业微信",
    "dingtalk": "钉钉",
}
# 余额提醒的冷却时间
BALANCE_COOLDOWN_HOURS = 24


def reminder_days(db: Session) -> int:
    """提前提醒天数：非法或越界时回落默认 7 天。"""
    try:
        days = int(get_setting(db, "reminder_days", str(DEFAULT_DAYS)))
    except ValueError:
        return DEFAULT_DAYS
    return days if 1 <= days <= MAX_DAYS else DEFAULT_DAYS


def reminder_channels(db: Session) -> list[str]:
    """解析提醒渠道，未配置或全部非法时回落站内消息。"""
    raw = get_setting(db, "reminder_channels", "station") or "station"
    items = [c.strip() for c in raw.split(",") if c.strip() in REMINDER_CHANNELS]
    return list(dict.fromkeys(items)) or ["station"]


def _day_start() -> datetime:
    return now().replace(hour=0, minute=0, second=0, microsecond=0)


def _days_left(expire_at: datetime) -> int:
    return max((expire_at.date() - now().date()).days, 0)


def _package_row(item: EnterprisePackage) -> dict:
    total = item.total or 0
    remaining = max(total - (item.used or 0), 0)
    return {
        "id": item.id,
        "package_name": item.package_name or "",
        "total": total,
        "remaining": remaining,
        "expire_at": item.expire_at.strftime("%Y-%m-%d") if item.expire_at else "",
        "days_left": _days_left(item.expire_at) if item.expire_at else 0,
        # 余量低于总数 10% 视为不足
        "low_quota": total > 0 and remaining < total * LOW_QUOTA_RATE,
    }


def expiring_packages(db: Session, enterprise_id: int, days: int) -> list[EnterprisePackage]:
    """有效期内且将在 days 天内（含今天）到期的套餐。"""
    start = _day_start()
    finish = start + timedelta(days=days + 1)
    return list(
        db.scalars(
            select(EnterprisePackage)
            .where(
                EnterprisePackage.enterprise_id == enterprise_id,
                EnterprisePackage.status == "active",
                EnterprisePackage.expire_at >= start,
                EnterprisePackage.expire_at < finish,
            )
            .order_by(EnterprisePackage.expire_at)
        ).all()
    )


def low_quota_packages(db: Session, enterprise_id: int) -> list[EnterprisePackage]:
    """有效期内且剩余条数不足总数 10% 的套餐。"""
    items = db.scalars(
        select(EnterprisePackage).where(
            EnterprisePackage.enterprise_id == enterprise_id,
            EnterprisePackage.status == "active",
        )
    ).all()
    return [item for item in items if (item.total or 0) > 0 and _package_row(item)["low_quota"]]


def build_reminder_summary(db: Session, enterprise: Enterprise) -> dict:
    """企业端提醒摘要：即将到期/余量不足的套餐、余额与预警线，无风险时 has_risk 为 False。"""
    days = reminder_days(db)
    channels = reminder_channels(db)
    expiring = [_package_row(item) for item in expiring_packages(db, enterprise.id, days)]
    low_quota = [_package_row(item) for item in low_quota_packages(db, enterprise.id)]
    threshold = balance_alert_cent(db)
    balance_low = threshold > 0 and enterprise.balance_cent < threshold

    tips: list[str] = []
    for item in expiring:
        tips.append(
            f"套餐「{item['package_name']}」剩余 {item['remaining']} 条，"
            f"{item['expire_at']} 到期（还剩 {item['days_left']} 天），到期后未用完额度失效"
        )
    for item in low_quota:
        tips.append(
            f"套餐「{item['package_name']}」剩余 {item['remaining']} 条，"
            f"不足总数 {item['total']} 条的 10%，用尽后将按余额计费"
        )
    if balance_low:
        tips.append(
            f"账户余额 {yuan(enterprise.balance_cent)} 元，"
            f"已低于预警线 {yuan(threshold)} 元，请及时充值以免群发任务暂停"
        )
    return {
        "days": days,
        "channels": channels,
        "expiring": expiring,
        "low_quota": low_quota,
        "balance": {
            "alert_cent": threshold,
            "balance_cent": enterprise.balance_cent,
            "balance": yuan(enterprise.balance_cent),
            "threshold": yuan(threshold),
            "low": balance_low,
        },
        "tips": tips,
        "has_risk": bool(tips),
    }


def _recent(
    db: Session, enterprise_id: int, kind: str, ref_id: int, since: datetime
) -> bool:
    """该企业在 since 之后是否已产生同类提醒。"""
    return (
        db.scalar(
            select(ReminderLog.id)
            .where(
                ReminderLog.enterprise_id == enterprise_id,
                ReminderLog.kind == kind,
                ReminderLog.ref_id == ref_id,
                ReminderLog.sent_at >= since,
            )
            .limit(1)
        )
        is not None
    )


def _record(
    db: Session, enterprise_id: int, kind: str, ref_id: int, channels: list[str]
) -> None:
    db.add(
        ReminderLog(
            enterprise_id=enterprise_id,
            kind=kind,
            ref_id=ref_id or 0,
            channel=",".join(channels),
            sent_at=now(),
        )
    )


def _push_im(url: str, secret: str, name: str, subject: str, body: str) -> None:
    """后台线程推送企业微信 / 钉钉机器人，失败仅记录日志。"""
    try:
        if name == "wecom":
            ok, detail = send_wecom(url, subject, body)
        else:
            ok, detail = send_dingtalk(url, secret, subject, body)
        logger.info("到期提醒 %s 推送%s：%s", name, "成功" if ok else "失败", detail)
    except Exception:  # noqa: BLE001
        logger.exception("到期提醒 %s 推送异常", name)


def _deliver(
    db: Session,
    enterprise: Enterprise,
    channels: list[str],
    title: str,
    content: str,
    link: str,
) -> None:
    """按配置渠道下发提醒：站内消息同步落库，邮件与机器人转后台线程。"""
    if "station" in channels:
        notify(db, enterprise.id, "system", title, content, link)
    context = {
        "title": title,
        "content": content,
        "time": now().strftime("%Y-%m-%d %H:%M:%S"),
        "enterprise": enterprise.name,
    }
    email = (enterprise.email or "").strip()
    if "email" in channels:
        if not email:
            logger.info("到期提醒 邮件 skipped：企业 %s 未填写邮箱", enterprise.id)
        else:
            subject, body = render_scene(db, "alert", "email", context, title, content)
            queue_email(email, subject, body)
    if "wecom" in channels:
        webhook = (get_setting(db, "wecom_webhook_url", "") or "").strip()
        if not webhook:
            logger.info("到期提醒 企业微信 skipped：未配置机器人地址")
        else:
            subject, body = render_scene(db, "alert", "wecom", context, title, content)
            threading.Thread(
                target=_push_im, args=(webhook, "", "wecom", subject, body), daemon=True
            ).start()
    if "dingtalk" in channels:
        webhook = (get_setting(db, "dingtalk_webhook_url", "") or "").strip()
        if not webhook:
            logger.info("到期提醒 钉钉 skipped：未配置机器人地址")
        else:
            secret = get_setting(db, "dingtalk_secret", "") or ""
            subject, body = render_scene(db, "alert", "dingtalk", context, title, content)
            threading.Thread(
                target=_push_im,
                args=(webhook, secret, "dingtalk", subject, body),
                daemon=True,
            ).start()
    # 运维可追溯：同步写一条 info 级告警记录（不再重复推送到机器人）
    db.add(
        AlertLog(
            level="info",
            source="system",
            title=title[:100],
            content=content,
        )
    )


def check_expiring(db: Session) -> dict:
    """每日检查：对正常合作中的企业发出套餐到期、余量不足与余额偏低提醒。

    返回各类提醒的实际条数，调用方负责提交事务（站内消息、ReminderLog 与 AlertLog 一并落库）。
    """
    days = reminder_days(db)
    channels = reminder_channels(db)
    result = {"days": days, "channels": channels, "expire": 0, "low_quota": 0, "balance": 0}
    today = _day_start()
    balance_since = now() - timedelta(hours=BALANCE_COOLDOWN_HOURS)
    threshold = balance_alert_cent(db)

    enterprises = db.scalars(select(Enterprise).where(Enterprise.status == "active")).all()
    for enterprise in enterprises:
        for item in expiring_packages(db, enterprise.id, days):
            if _recent(db, enterprise.id, KIND_EXPIRE, item.id, today):
                continue
            row = _package_row(item)
            title = f"套餐即将到期：{row['package_name']}"
            content = (
                f"套餐「{row['package_name']}」剩余 {row['remaining']} 条，"
                f"{row['expire_at']} 到期（还剩 {row['days_left']} 天），"
                f"到期后未用完的额度将失效，请及时续费。"
            )
            _deliver(db, enterprise, channels, title, content, "/console/packages")
            _record(db, enterprise.id, KIND_EXPIRE, item.id, channels)
            result["expire"] += 1

        for item in low_quota_packages(db, enterprise.id):
            if _recent(db, enterprise.id, KIND_LOW_QUOTA, item.id, today):
                continue
            row = _package_row(item)
            title = f"套餐余量不足：{row['package_name']}"
            content = (
                f"套餐「{row['package_name']}」剩余 {row['remaining']} 条，"
                f"不足总数 {row['total']} 条的 10%，用尽后将按账户余额计费，"
                f"建议及时购买新套餐。"
            )
            _deliver(db, enterprise, channels, title, content, "/console/packages")
            _record(db, enterprise.id, KIND_LOW_QUOTA, item.id, channels)
            result["low_quota"] += 1

        if threshold > 0 and enterprise.balance_cent < threshold:
            if not _recent(db, enterprise.id, KIND_BALANCE, 0, balance_since):
                title = "账户余额低于预警线"
                content = (
                    f"当前余额 {yuan(enterprise.balance_cent)} 元，"
                    f"已低于预警线 {yuan(threshold)} 元，请及时充值，避免群发任务暂停。"
                )
                _deliver(db, enterprise, channels, title, content, "/console/billing")
                _record(db, enterprise.id, KIND_BALANCE, 0, channels)
                result["balance"] += 1

    db.flush()
    logger.info(
        "到期提醒检查完成：套餐到期 %s 条、余量不足 %s 条、余额偏低 %s 家（提前 %s 天，渠道：%s）",
        result["expire"],
        result["low_quota"],
        result["balance"],
        days,
        "+".join(REMINDER_CHANNELS[c] for c in channels),
    )
    return result

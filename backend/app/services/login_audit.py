"""登录审计与异常登录提醒。

1. record：每次登录尝试（成功 / 各类失败）落一行 login_audits，用独立会话提交，
   并吞掉所有异常——审计写入失败绝不能影响登录本身；
2. maybe_alert_new_ip：登录成功后，若该账号最近 30 天从未在该 IP 登录过且不是首次登录，
   给账号所属企业发一条站内消息提醒；同一 IP 24 小时内只提醒一次。
"""

import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import SessionLocal, now
from ..models import LoginAudit, Notification, User
from .notifications import notify

logger = logging.getLogger("sms.login_audit")

# 新登录地点判定窗口：最近 30 天没有该 IP 的成功登录记录才算「新地点」
NEW_IP_DAYS = 30
# 同一 IP 的提醒冷却时间
REMIND_HOURS = 24
# 站内消息分类：登录安全提醒
CATEGORY = "security"
# 提醒落点（前端安全中心）
NOTIFY_LINK = "/console/security"


def record(
    *,
    username: str,
    user_id: int | None = None,
    enterprise_id: int | None = None,
    ip: str = "",
    user_agent: str = "",
    success: bool = False,
    reason: str = "",
) -> None:
    """写入一条登录审计，独立会话 + 异常吞掉，调用方无需关心结果。"""
    try:
        with SessionLocal() as db:
            db.add(
                LoginAudit(
                    user_id=user_id,
                    username=(username or "")[:50],
                    enterprise_id=enterprise_id,
                    ip=(ip or "")[:64],
                    # UA 超长截断到 255，避免个别客户端把整段信息塞进请求头
                    user_agent=(user_agent or "")[:255],
                    success=bool(success),
                    reason=(reason or "")[:100],
                    created_at=now(),
                )
            )
            db.commit()
    except Exception:  # noqa: BLE001  审计失败只记日志，绝不影响登录
        logger.warning("登录审计写入失败（已忽略，不影响登录）", exc_info=True)


def is_new_ip(db: Session, user: User, ip: str) -> bool:
    """最近 NEW_IP_DAYS 天是否有该账号在该 IP 的成功登录记录。"""
    if not ip:
        return False
    found = db.scalar(
        select(LoginAudit.id)
        .where(
            LoginAudit.user_id == user.id,
            LoginAudit.ip == ip,
            LoginAudit.success.is_(True),
            LoginAudit.created_at >= now() - timedelta(days=NEW_IP_DAYS),
        )
        .limit(1)
    )
    return found is None


def maybe_alert_new_ip(db: Session, user: User, ip: str, *, first_login: bool) -> None:
    """新 IP 登录提醒：写入站内消息（由调用方提交事务），任何异常只记日志。

    必须在本次成功审计写入之前调用，否则本次记录会被当成「该 IP 已有历史登录」。
    站内消息是企业维度共享的（notice 模型如此设计），因此同一 IP 24 小时内对企业只提醒一次。
    """
    try:
        if first_login or not user.enterprise_id or not is_new_ip(db, user, ip):
            return
        reminded = db.scalar(
            select(Notification.id)
            .where(
                Notification.enterprise_id == user.enterprise_id,
                Notification.category == CATEGORY,
                Notification.content.like(f"%{ip}%"),
                Notification.created_at >= now() - timedelta(hours=REMIND_HOURS),
            )
            .limit(1)
        )
        if reminded:
            return
        notify(
            db,
            user.enterprise_id,
            CATEGORY,
            "登录安全提醒：检测到新的登录地点",
            f"检测到新的登录地点/IP：{ip}，时间 {now():%Y-%m-%d %H:%M:%S}，"
            f"账号 {user.username}。如非本人操作请立即修改密码。",
            NOTIFY_LINK,
        )
    except Exception:  # noqa: BLE001  提醒失败只记日志，绝不影响登录
        logger.warning("异常登录提醒写入失败（已忽略）", exc_info=True)

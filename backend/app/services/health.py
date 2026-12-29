"""企业健康度评分与每日快照。

评分口径（满分 100，工单为扣分项）：
- 发送活跃 30 分：近 30 天成功发送量 0 条 0 分、1-99 条 10 分、100-999 条 20 分、≥1000 条 30 分；
- 发送质量 20 分：近 30 天成功率 ≥98% 20 分、≥95% 15 分、≥90% 10 分，其余按比例（10 × 成功率）；
- 登录活跃 15 分：企业用户最近一次登录距今 ≤7 天 15 分、≤14 天 10 分、≤30 天 5 分，否则 0 分；
  登录来源取 users.last_login_at 与 operation_logs 中 action 含「登录」的日志，两者取较晚者；
- 余额健康 15 分：余额 ≥ 预警线 3 倍 15 分、≥1 倍 10 分、>0 5 分、0 分记 0 分；
- 套餐/续费 10 分：近 90 天有充值流水或购买套餐 10 分，否则 0 分；
- 工单扣分 -10 分：近 30 天未关闭（status != closed）工单 ≥3 条扣 10 分，1-2 条扣 5 分。

总分限制在 0-100：≥80 为 healthy，60-79 为 watch，<60 为 risk。
每日快照按 enterprise_id + date 幂等写入；昨日 healthy/watch 且今日转为 risk 时生成一次
warning 告警，同一企业 7 天内最多告警一次（按 AlertLog 内容前缀去重）。
"""

import logging
from datetime import timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ..db import now
from ..models import (
    AlertLog,
    Enterprise,
    EnterprisePackage,
    HealthSnapshot,
    OperationLog,
    SmsMessage,
    Ticket,
    Transaction,
    User,
)
from .alerts import send_alert
from .settings import balance_alert_cent

logger = logging.getLogger("sms.health")

# 等级与文案
LEVELS = {"healthy": "健康", "watch": "关注", "risk": "风险"}
# 评分窗口（天）
SEND_WINDOW_DAYS = 30
LOGIN_WINDOW_DAYS = 30
RENEWAL_WINDOW_DAYS = 90
TICKET_WINDOW_DAYS = 30
# 同企业告警冷却期（天）与告警标题
ALERT_COOLDOWN_DAYS = 7
ALERT_TITLE = "企业健康度预警"


def level_of(score: int) -> str:
    """分数转等级：≥80 healthy、60-79 watch、<60 risk。"""
    if score >= 80:
        return "healthy"
    if score >= 60:
        return "watch"
    return "risk"


def _send_activity(success_count: int) -> tuple[int, str]:
    """发送活跃：按近 30 天成功发送量分档。"""
    if success_count <= 0:
        return 0, "近 30 天无成功发送"
    if success_count < 100:
        return 10, f"近 30 天成功发送 {success_count} 条"
    if success_count < 1000:
        return 20, f"近 30 天成功发送 {success_count} 条"
    return 30, f"近 30 天成功发送 {success_count} 条"


def _send_quality(success: int, total: int) -> tuple[int, str]:
    """发送质量：按近 30 天成功率分档，低于 90% 时按比例折算（最高 9 分）。"""
    if total <= 0:
        return 0, "近 30 天无发送"
    rate = success / total
    text = f"近 30 天成功率 {rate * 100:.1f}%（{success}/{total}）"
    if rate >= 0.98:
        return 20, text
    if rate >= 0.95:
        return 15, text
    if rate >= 0.90:
        return 10, text
    return int(round(rate * 10)), text


def _last_login_at(db: Session, enterprise_id: int):
    """企业用户最近一次登录时间：取 last_login_at 与登录类操作日志的较晚者。"""
    candidates = [
        db.scalar(
            select(func.max(User.last_login_at)).where(
                User.enterprise_id == enterprise_id, User.role == "enterprise"
            )
        ),
        db.scalar(
            select(func.max(OperationLog.created_at)).where(
                OperationLog.enterprise_id == enterprise_id,
                OperationLog.action.like("%登录%"),
            )
        ),
    ]
    values = [item for item in candidates if item]
    return max(values) if values else None


def _login_active(last_login_at, current) -> tuple[int, str]:
    """登录活跃：按最近一次登录距今时长分档。"""
    if not last_login_at:
        return 0, "近 30 天无企业用户登录"
    days = max((current - last_login_at).days, 0)
    text = f"最近登录距今 {days} 天"
    if days <= 7:
        return 15, text
    if days <= 14:
        return 10, text
    if days <= LOGIN_WINDOW_DAYS:
        return 5, text
    return 0, "近 30 天无企业用户登录"


def _balance_health(balance_cent: int, alert_cent: int) -> tuple[int, str]:
    """余额健康：按余额相对预警线的倍数分档。"""
    text = f"余额 {balance_cent / 100:.2f} 元（预警线 {alert_cent / 100:.2f} 元）"
    if alert_cent <= 0:
        # 未配置预警线时只区分是否有余额
        return (15 if balance_cent > 0 else 0), text
    if balance_cent >= alert_cent * 3:
        return 15, text
    if balance_cent >= alert_cent:
        return 10, text
    if balance_cent > 0:
        return 5, text
    return 0, text


def score_enterprise(db: Session, enterprise: Enterprise) -> dict:
    """计算单个企业的健康度，返回 {score, level, level_label, factors}。"""
    current = now()
    send_since = current - timedelta(days=SEND_WINDOW_DAYS)
    renewal_since = current - timedelta(days=RENEWAL_WINDOW_DAYS)

    total, success = db.execute(
        select(
            func.count(SmsMessage.id),
            func.coalesce(
                func.sum(case((SmsMessage.status.in_(["success", "delivered"]), 1), else_=0)), 0
            ),
        ).where(
            SmsMessage.enterprise_id == enterprise.id,
            SmsMessage.sent_at >= send_since,
        )
    ).one()
    total = int(total or 0)
    success = int(success or 0)

    activity_score, activity_text = _send_activity(success)
    quality_score, quality_text = _send_quality(success, total)
    login_score, login_text = _login_active(_last_login_at(db, enterprise.id), current)
    balance_score, balance_text = _balance_health(
        enterprise.balance_cent or 0, balance_alert_cent(db)
    )

    recharge_count = (
        db.scalar(
            select(func.count(Transaction.id)).where(
                Transaction.enterprise_id == enterprise.id,
                Transaction.type == "recharge",
                Transaction.created_at >= renewal_since,
            )
        )
        or 0
    )
    package_count = (
        db.scalar(
            select(func.count(EnterprisePackage.id)).where(
                EnterprisePackage.enterprise_id == enterprise.id,
                EnterprisePackage.purchased_at >= renewal_since,
            )
        )
        or 0
    )
    if recharge_count or package_count:
        renewal_score = 10
        renewal_text = f"近 90 天充值 {recharge_count} 笔、购买套餐 {package_count} 个"
    else:
        renewal_score = 0
        renewal_text = "近 90 天无充值或套餐购买"

    open_tickets = (
        db.scalar(
            select(func.count(Ticket.id)).where(
                Ticket.enterprise_id == enterprise.id,
                Ticket.created_at >= send_since,
                Ticket.status != "closed",
            )
        )
        or 0
    )
    if open_tickets >= 3:
        ticket_score, ticket_text = -10, f"近 30 天未关闭工单 {open_tickets} 条"
    elif open_tickets > 0:
        ticket_score, ticket_text = -5, f"近 30 天未关闭工单 {open_tickets} 条"
    else:
        ticket_score, ticket_text = 0, "近 30 天无未关闭工单"

    factors = [
        {
            "key": "send_activity",
            "label": "发送活跃",
            "score": activity_score,
            "max": 30,
            "value": activity_text,
        },
        {
            "key": "send_quality",
            "label": "发送质量",
            "score": quality_score,
            "max": 20,
            "value": quality_text,
        },
        {
            "key": "login_active",
            "label": "登录活跃",
            "score": login_score,
            "max": 15,
            "value": login_text,
        },
        {
            "key": "balance",
            "label": "余额健康",
            "score": balance_score,
            "max": 15,
            "value": balance_text,
        },
        {
            "key": "renewal",
            "label": "套餐/续费",
            "score": renewal_score,
            "max": 10,
            "value": renewal_text,
        },
        {
            "key": "tickets",
            "label": "工单扣分",
            "score": ticket_score,
            # 扣分项上限为 0，分数为负
            "max": 0,
            "value": ticket_text,
        },
    ]
    score = min(max(sum(item["score"] for item in factors), 0), 100)
    level = level_of(score)
    return {"score": score, "level": level, "level_label": LEVELS[level], "factors": factors}


def main_reasons(factors: list, limit: int = 2) -> str:
    """主要扣分项：按各维度失分从多到少取前 limit 项，拼接为「标签（原始值）」。"""
    gaps = []
    for item in factors or []:
        gap = int(item.get("max") or 0) - int(item.get("score") or 0)
        if gap > 0:
            gaps.append((gap, item))
    gaps.sort(key=lambda pair: pair[0], reverse=True)
    return "；".join(f"{item.get('label')}（{item.get('value')}）" for _, item in gaps[:limit])


def _alert_recent(db: Session, enterprise: Enterprise) -> bool:
    """同一企业冷却期内是否已发过健康度告警：按告警内容前缀（「企业名」）匹配。"""
    since = now() - timedelta(days=ALERT_COOLDOWN_DAYS)
    return (
        db.scalar(
            select(AlertLog.id)
            .where(
                AlertLog.title == ALERT_TITLE,
                AlertLog.content.like(f"「{enterprise.name}」%"),
                AlertLog.created_at >= since,
            )
            .limit(1)
        )
        is not None
    )


def snapshot_all(db: Session) -> dict:
    """为所有正常合作企业计算当天快照（幂等更新），并对新转为风险的企业告警。

    返回 {date, total, created, updated, alerted, healthy, watch, risk}。
    事务由调用方提交（手动重算接口与调度器各自提交）。
    """
    today = now().date()
    yesterday = today - timedelta(days=1)
    previous = {
        row.enterprise_id: row.level
        for row in db.scalars(select(HealthSnapshot).where(HealthSnapshot.date == yesterday)).all()
    }
    stats = {
        "date": today.isoformat(),
        "total": 0,
        "created": 0,
        "updated": 0,
        "alerted": 0,
        "healthy": 0,
        "watch": 0,
        "risk": 0,
    }
    enterprises = db.scalars(
        select(Enterprise).where(Enterprise.status == "active").order_by(Enterprise.id)
    ).all()
    for enterprise in enterprises:
        result = score_enterprise(db, enterprise)
        row = db.scalar(
            select(HealthSnapshot).where(
                HealthSnapshot.enterprise_id == enterprise.id, HealthSnapshot.date == today
            )
        )
        if row:
            row.score = result["score"]
            row.level = result["level"]
            row.factors = result["factors"]
            stats["updated"] += 1
        else:
            db.add(
                HealthSnapshot(
                    enterprise_id=enterprise.id,
                    date=today,
                    score=result["score"],
                    level=result["level"],
                    factors=result["factors"],
                )
            )
            stats["created"] += 1
        stats["total"] += 1
        stats[result["level"]] += 1

        # 昨日健康/关注的企业今日跌入风险，且 7 天内未告警过时生成一次 warning 告警
        if result["level"] == "risk" and previous.get(enterprise.id) in ("healthy", "watch"):
            if not _alert_recent(db, enterprise):
                reasons = main_reasons(result["factors"]) or "综合评分低于 60 分"
                send_alert(
                    db,
                    "warning",
                    ALERT_TITLE,
                    f"「{enterprise.name}」健康度 {result['score']} 分（风险），主要原因：{reasons}",
                )
                stats["alerted"] += 1

    db.flush()
    logger.info(
        "企业健康度快照完成：%s 家企业，新增 %s 条、更新 %s 条，健康 %s / 关注 %s / 风险 %s，告警 %s 条",
        stats["total"],
        stats["created"],
        stats["updated"],
        stats["healthy"],
        stats["watch"],
        stats["risk"],
        stats["alerted"],
    )
    return stats

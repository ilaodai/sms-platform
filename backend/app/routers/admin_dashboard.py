from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import get_admin
from ..models import (
    Campaign,
    Enterprise,
    RechargeRequest,
    Signature,
    SmsMessage,
    SmsTemplate,
    Transaction,
    User,
)
from ..serializers import campaign_dict
from ..services.cache import report_cache
from ..utils import yuan

router = APIRouter(prefix="/api/admin", tags=["管理后台-概览"])

# 概览看板聚合较重：10 秒内复用同一份结果
DASHBOARD_CACHE_KEY = "admin:dashboard"
DASHBOARD_CACHE_TTL = 10


@router.get("/dashboard")
def dashboard(_: User = Depends(get_admin), db: Session = Depends(get_db)):
    """平台概览看板（结果缓存 10 秒）。"""
    cached = report_cache.get(DASHBOARD_CACHE_KEY)
    if cached is not None:
        return cached
    result = _build_dashboard(db)
    report_cache.set(DASHBOARD_CACHE_KEY, result, ttl=DASHBOARD_CACHE_TTL)
    return result


def _build_dashboard(db: Session) -> dict:
    today_start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = today_start.replace(day=1)

    def msg_count(start, *conditions):
        query = select(func.count(SmsMessage.id)).where(SmsMessage.sent_at >= start, *conditions)
        return db.scalar(query) or 0

    today_messages = msg_count(today_start)
    today_success = msg_count(today_start, SmsMessage.status.in_(["success", "delivered"]))
    today_fail = msg_count(today_start, SmsMessage.status == "failed")

    revenue = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount_cent), 0)).where(
            Transaction.type == "consume", Transaction.created_at >= month_start
        )
    )
    today_revenue = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount_cent), 0)).where(
            Transaction.type == "consume", Transaction.created_at >= today_start
        )
    )

    trend = []
    for offset in range(6, -1, -1):
        day_start = (now() - timedelta(days=offset)).replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        total = db.scalar(
            select(func.count(SmsMessage.id)).where(
                SmsMessage.sent_at >= day_start, SmsMessage.sent_at < day_end
            )
        ) or 0
        failed = db.scalar(
            select(func.count(SmsMessage.id)).where(
                SmsMessage.sent_at >= day_start,
                SmsMessage.sent_at < day_end,
                SmsMessage.status == "failed",
            )
        ) or 0
        trend.append({"date": day_start.strftime("%m-%d"), "total": total, "fail": failed})

    top_rows = db.execute(
        select(Enterprise.name, func.count(SmsMessage.id))
        .join(SmsMessage, SmsMessage.enterprise_id == Enterprise.id)
        .where(SmsMessage.sent_at >= month_start)
        .group_by(Enterprise.id)
        .order_by(func.count(SmsMessage.id).desc())
        .limit(5)
    ).all()

    recent = db.execute(
        select(Campaign, Enterprise.name)
        .join(Enterprise, Enterprise.id == Campaign.enterprise_id)
        .order_by(Campaign.id.desc())
        .limit(6)
    ).all()

    return {
        "enterprises": {
            "total": db.scalar(select(func.count(Enterprise.id))),
            "active": db.scalar(select(func.count(Enterprise.id)).where(Enterprise.status == "active")),
            "pending": db.scalar(select(func.count(Enterprise.id)).where(Enterprise.status == "pending")),
            "disabled": db.scalar(select(func.count(Enterprise.id)).where(Enterprise.status == "disabled")),
        },
        "today": {
            "messages": today_messages,
            "success": today_success,
            "fail": today_fail,
            "rate": round(today_success / today_messages * 100, 1) if today_messages else 0,
            "revenue": yuan(abs(int(today_revenue or 0))),
            "new_enterprises": db.scalar(
                select(func.count(Enterprise.id)).where(Enterprise.created_at >= today_start)
            ),
        },
        "totals": {
            "messages": db.scalar(select(func.count(SmsMessage.id))),
            "campaigns": db.scalar(select(func.count(Campaign.id))),
            "revenue": yuan(abs(int(revenue or 0))),
            "balance": yuan(
                int(db.scalar(select(func.coalesce(func.sum(Enterprise.balance_cent), 0))) or 0)
            ),
        },
        "pending": {
            "enterprises": db.scalar(select(func.count(Enterprise.id)).where(Enterprise.status == "pending")),
            "signatures": db.scalar(select(func.count(Signature.id)).where(Signature.status == "pending")),
            "templates": db.scalar(select(func.count(SmsTemplate.id)).where(SmsTemplate.status == "pending")),
            "campaigns": db.scalar(
                select(func.count(Campaign.id)).where(
                    Campaign.status.in_(["pending_review", "pending_final"])
                )
            ),
            "recharges": db.scalar(
                select(func.count(RechargeRequest.id)).where(RechargeRequest.status == "pending")
            ),
        },
        "trend": trend,
        "top_enterprises": [{"name": name, "count": count} for name, count in top_rows],
        "recent_campaigns": [campaign_dict(item, name) for item, name in recent],
    }


@router.get("/channels/providers")
def provider_meta(_: User = Depends(get_admin)):
    from ..providers import list_providers

    return list_providers()

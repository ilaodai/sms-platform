"""企业健康度预警：查看最新快照、历史分数趋势，并支持手动重算。"""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import get_admin, log
from ..models import Enterprise, HealthSnapshot, User
from ..services.health import LEVELS, main_reasons, snapshot_all

router = APIRouter(prefix="/api/admin", tags=["管理后台-企业健康度"])

# 支持排序的字段：score 分数 / name 企业名 / date 快照日期
SORT_KEYS = {"score", "name", "date"}


def _snapshot_row(snapshot: HealthSnapshot, enterprise: Enterprise) -> dict:
    return {
        "enterprise_id": snapshot.enterprise_id,
        "name": enterprise.name,
        "code": enterprise.code,
        "score": snapshot.score,
        "level": snapshot.level,
        "level_label": LEVELS.get(snapshot.level, snapshot.level),
        "date": snapshot.date.isoformat() if snapshot.date else "",
        "reasons": main_reasons(snapshot.factors),
        "updated_at": snapshot.created_at.strftime("%Y-%m-%d %H:%M") if snapshot.created_at else "",
    }


@router.get("/health")
def list_health(
    level: str = "",
    sort: str = "score",
    order: str = "asc",
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """各企业最新一次健康度快照，支持按等级筛选与分数/企业名/日期排序。"""
    latest = (
        select(
            HealthSnapshot.enterprise_id.label("enterprise_id"),
            func.max(HealthSnapshot.date).label("date"),
        )
        .group_by(HealthSnapshot.enterprise_id)
        .subquery()
    )
    rows = db.execute(
        select(HealthSnapshot, Enterprise)
        .join(
            latest,
            (HealthSnapshot.enterprise_id == latest.c.enterprise_id)
            & (HealthSnapshot.date == latest.c.date),
        )
        .join(Enterprise, Enterprise.id == HealthSnapshot.enterprise_id)
    ).all()
    items = [_snapshot_row(snapshot, enterprise) for snapshot, enterprise in rows]

    # 汇总卡片按全部企业统计，等级筛选只影响列表
    summary = {"total": len(items), "healthy": 0, "watch": 0, "risk": 0}
    for item in items:
        if item["level"] in summary:
            summary[item["level"]] += 1
    snapshot_date = max((item["date"] for item in items), default="")
    if level in LEVELS:
        items = [item for item in items if item["level"] == level]

    key = sort if sort in SORT_KEYS else "score"
    items.sort(key=lambda item: item[key], reverse=order == "desc")
    return {"date": snapshot_date, "summary": summary, "items": items}


@router.get("/health/{enterprise_id}/trend")
def health_trend(
    enterprise_id: int,
    days: int = 30,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """单家企业最近 N 天的健康分序列（按日期升序，供折线图使用）。"""
    enterprise = db.get(Enterprise, enterprise_id)
    if not enterprise:
        raise HTTPException(status_code=404, detail="企业不存在")
    days = min(max(days, 1), 90)
    since = now().date() - timedelta(days=days - 1)
    snapshots = db.scalars(
        select(HealthSnapshot)
        .where(
            HealthSnapshot.enterprise_id == enterprise_id,
            HealthSnapshot.date >= since,
        )
        .order_by(HealthSnapshot.date)
    ).all()
    return {
        "enterprise_id": enterprise.id,
        "name": enterprise.name,
        "days": days,
        "items": [
            {
                "date": item.date.isoformat(),
                "score": item.score,
                "level": item.level,
                "level_label": LEVELS.get(item.level, item.level),
            }
            for item in snapshots
        ],
    }


@router.post("/health/run")
def run_health(admin: User = Depends(get_admin), db: Session = Depends(get_db)):
    """立即重算全部正常合作企业的当天健康度快照，并返回统计。"""
    stats = snapshot_all(db)
    log(
        db,
        admin,
        "手动重算企业健康度",
        detail=(
            f"共 {stats['total']} 家企业：健康 {stats['healthy']}、关注 {stats['watch']}、"
            f"风险 {stats['risk']}；新增 {stats['created']} 条、更新 {stats['updated']} 条，"
            f"告警 {stats['alerted']} 条"
        ),
    )
    db.commit()
    return stats

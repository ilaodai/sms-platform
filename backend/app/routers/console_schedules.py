from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import get_enterprise_context, log
from ..models import CampaignSchedule, Enterprise, Signature, User
from ..schemas import ScheduleIn
from ..services.scheduler import compute_next, run_schedule

router = APIRouter(prefix="/api/console", tags=["企业-周期任务"])

CYCLE_LABELS = {"daily": "每天", "weekly": "每周", "monthly": "每月", "birthday": "会员生日"}


def schedule_dict(item: CampaignSchedule) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "title": item.title,
        "cycle": item.cycle,
        "cycle_label": CYCLE_LABELS.get(item.cycle, item.cycle),
        "run_time": item.run_time,
        "weekday": item.weekday,
        "month_day": item.month_day,
        "signature_id": item.signature_id,
        "template_id": item.template_id,
        "content": item.content,
        "recipient": item.recipient or {},
        "enabled": item.enabled,
        "next_run_at": item.next_run_at.strftime("%Y-%m-%d %H:%M") if item.next_run_at else None,
        "last_run_at": item.last_run_at.strftime("%Y-%m-%d %H:%M") if item.last_run_at else None,
        "run_count": item.run_count,
        "last_campaign_id": item.last_campaign_id,
        "creator": item.creator,
        "created_at": item.created_at.strftime("%Y-%m-%d %H:%M") if item.created_at else None,
    }


def _validate(db: Session, enterprise: Enterprise, payload: ScheduleIn) -> None:
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="请填写计划名称")
    if payload.cycle not in CYCLE_LABELS:
        raise HTTPException(status_code=400, detail="周期类型不正确")
    if not payload.content.strip():
        raise HTTPException(status_code=400, detail="请填写短信内容")
    if payload.signature_id:
        signature = db.get(Signature, payload.signature_id)
        if not signature or signature.enterprise_id != enterprise.id:
            raise HTTPException(status_code=400, detail="签名不存在")


@router.get("/schedules")
def list_schedules(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    items = db.scalars(
        select(CampaignSchedule)
        .where(CampaignSchedule.enterprise_id == enterprise.id)
        .order_by(CampaignSchedule.id.desc())
    ).all()
    return {"items": [schedule_dict(i) for i in items]}


@router.post("/schedules")
def create_schedule(
    payload: ScheduleIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    _validate(db, enterprise, payload)
    item = CampaignSchedule(
        enterprise_id=enterprise.id,
        name=payload.name.strip()[:60],
        title=(payload.title or payload.name).strip()[:80],
        cycle=payload.cycle,
        run_time=payload.run_time,
        weekday=payload.weekday,
        month_day=payload.month_day,
        signature_id=payload.signature_id,
        template_id=payload.template_id,
        content=payload.content,
        recipient=payload.recipient or {},
        enabled=payload.enabled,
        creator=user.name or user.username,
    )
    item.next_run_at = compute_next(item, now()) if item.enabled else None
    db.add(item)
    log(db, user, "新建周期任务", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    return schedule_dict(item)


@router.put("/schedules/{schedule_id}")
def update_schedule(
    schedule_id: int,
    payload: ScheduleIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = db.get(CampaignSchedule, schedule_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="周期计划不存在")
    _validate(db, enterprise, payload)
    item.name = payload.name.strip()[:60]
    item.title = (payload.title or payload.name).strip()[:80]
    item.cycle = payload.cycle
    item.run_time = payload.run_time
    item.weekday = payload.weekday
    item.month_day = payload.month_day
    item.signature_id = payload.signature_id
    item.template_id = payload.template_id
    item.content = payload.content
    item.recipient = payload.recipient or {}
    item.enabled = payload.enabled
    item.next_run_at = compute_next(item, now()) if item.enabled else None
    log(db, user, "修改周期任务", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    return schedule_dict(item)


@router.post("/schedules/{schedule_id}/toggle")
def toggle_schedule(
    schedule_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = db.get(CampaignSchedule, schedule_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="周期计划不存在")
    item.enabled = not item.enabled
    item.next_run_at = compute_next(item, now()) if item.enabled else None
    log(db, user, "启用周期任务" if item.enabled else "停用周期任务", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    return schedule_dict(item)


@router.post("/schedules/{schedule_id}/run")
def run_now(
    schedule_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = db.get(CampaignSchedule, schedule_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="周期计划不存在")
    campaign = run_schedule(db, item, manual=True)
    log(db, user, "手动执行周期任务", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    if not campaign:
        raise HTTPException(status_code=400, detail="今日没有可发送的会员，未创建任务")
    return {"campaign_id": campaign.id, "message": "已创建群发任务"}


@router.delete("/schedules/{schedule_id}")
def delete_schedule(
    schedule_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = db.get(CampaignSchedule, schedule_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="周期计划不存在")
    db.delete(item)
    log(db, user, "删除周期任务", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}

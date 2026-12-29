import json
import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import get_enterprise_context, log
from ..models import Enterprise, ReportSubscription, User
from ..schemas import ReportSubscriptionIn
from ..services.scheduler import (
    REPORT_CHANNELS,
    REPORT_DIR,
    compute_next_report,
    report_enterprise_of,
    run_subscription,
    subscription_channels,
)

router = APIRouter(prefix="/api/console", tags=["企业-报表订阅"])

FREQUENCY_LABELS = {"daily": "每天", "weekly": "每周", "monthly": "每月"}
TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MEDIA_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _push_type(item: ReportSubscription) -> str:
    """推送方式：按订阅选择的通道展示，如「站内消息 + 企业微信」。"""
    return " + ".join(REPORT_CHANNELS[c] for c in subscription_channels(item))


def _channel_json(payload: ReportSubscriptionIn) -> str:
    """把选择的通道去重后存为 JSON 数组，未选择时留空（推送时按旧数据推导）。"""
    chosen = [c for c in payload.channels or [] if c in REPORT_CHANNELS]
    return json.dumps(list(dict.fromkeys(chosen)), ensure_ascii=False) if chosen else ""


def subscription_dict(item: ReportSubscription) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "frequency": item.frequency,
        "frequency_label": FREQUENCY_LABELS.get(item.frequency, item.frequency),
        "run_time": item.run_time,
        "weekday": item.weekday,
        "month_day": item.month_day,
        "webhook_url": item.webhook_url,
        "email": item.email or "",
        "channels": subscription_channels(item),
        "push_type": _push_type(item),
        "attach_excel": bool(item.attach_excel),
        "enabled": item.enabled,
        "last_run_at": item.last_run_at.strftime("%Y-%m-%d %H:%M") if item.last_run_at else None,
        "next_run_at": item.next_run_at.strftime("%Y-%m-%d %H:%M") if item.next_run_at else None,
        "created_at": item.created_at.strftime("%Y-%m-%d %H:%M") if item.created_at else None,
    }


def _validate(payload: ReportSubscriptionIn) -> None:
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="请填写订阅名称")
    if payload.frequency not in FREQUENCY_LABELS:
        raise HTTPException(status_code=400, detail="订阅周期不正确")
    if not TIME_PATTERN.match((payload.run_time or "").strip()):
        raise HTTPException(status_code=400, detail="执行时间格式应为 HH:MM")
    if not 1 <= payload.weekday <= 7:
        raise HTTPException(status_code=400, detail="每周执行日应在 1-7 之间")
    if not 1 <= payload.month_day <= 28:
        raise HTTPException(status_code=400, detail="每月执行日应在 1-28 之间")
    webhook_url = (payload.webhook_url or "").strip()
    if webhook_url and not webhook_url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Webhook 地址需以 http:// 或 https:// 开头")
    email = (payload.email or "").strip()
    if email and ("@" not in email or email.startswith("@") or email.endswith("@")):
        raise HTTPException(status_code=400, detail="邮箱格式不正确")
    channels = [c for c in payload.channels or [] if c in REPORT_CHANNELS]
    if "email" in channels and not email:
        raise HTTPException(status_code=400, detail="选择邮件推送时请填写收件邮箱")
    if "webhook" in channels and not webhook_url:
        raise HTTPException(status_code=400, detail="选择 Webhook 推送时请填写推送地址")


def _get_subscription(db: Session, enterprise: Enterprise, sub_id: int) -> ReportSubscription:
    item = db.get(ReportSubscription, sub_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="报表订阅不存在")
    return item


@router.get("/subscriptions")
def list_subscriptions(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    items = db.scalars(
        select(ReportSubscription)
        .where(ReportSubscription.enterprise_id == enterprise.id)
        .order_by(ReportSubscription.id.desc())
    ).all()
    return {"items": [subscription_dict(i) for i in items]}


@router.post("/subscriptions")
def create_subscription(
    payload: ReportSubscriptionIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    _validate(payload)
    item = ReportSubscription(
        enterprise_id=enterprise.id,
        name=payload.name.strip()[:60],
        frequency=payload.frequency,
        run_time=payload.run_time.strip(),
        weekday=payload.weekday,
        month_day=payload.month_day,
        webhook_url=(payload.webhook_url or "").strip()[:300],
        email=(payload.email or "").strip()[:100],
        channels=_channel_json(payload),
        attach_excel=payload.attach_excel,
        enabled=payload.enabled,
    )
    item.next_run_at = compute_next_report(item, now()) if item.enabled else None
    db.add(item)
    log(db, user, "新建报表订阅", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    return subscription_dict(item)


@router.put("/subscriptions/{sub_id}")
def update_subscription(
    sub_id: int,
    payload: ReportSubscriptionIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = _get_subscription(db, enterprise, sub_id)
    _validate(payload)
    item.name = payload.name.strip()[:60]
    item.frequency = payload.frequency
    item.run_time = payload.run_time.strip()
    item.weekday = payload.weekday
    item.month_day = payload.month_day
    item.webhook_url = (payload.webhook_url or "").strip()[:300]
    item.email = (payload.email or "").strip()[:100]
    item.channels = _channel_json(payload)
    item.attach_excel = payload.attach_excel
    item.enabled = payload.enabled
    item.next_run_at = compute_next_report(item, now()) if item.enabled else None
    log(db, user, "修改报表订阅", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    return subscription_dict(item)


@router.post("/subscriptions/{sub_id}/toggle")
def toggle_subscription(
    sub_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = _get_subscription(db, enterprise, sub_id)
    item.enabled = not item.enabled
    item.next_run_at = compute_next_report(item, now()) if item.enabled else None
    log(
        db,
        user,
        "启用报表订阅" if item.enabled else "停用报表订阅",
        target=item.name,
        enterprise_id=enterprise.id,
    )
    db.commit()
    return subscription_dict(item)


@router.post("/subscriptions/{sub_id}/test")
def test_subscription(
    sub_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """立即生成一次摘要并推送，不改变调度时间。"""
    user, enterprise = ctx
    item = _get_subscription(db, enterprise, sub_id)
    summary = run_subscription(db, item, manual=True)
    log(db, user, "手动推送报表订阅", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    return summary


@router.delete("/subscriptions/{sub_id}")
def delete_subscription(
    sub_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = _get_subscription(db, enterprise, sub_id)
    db.delete(item)
    log(db, user, "删除报表订阅", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}


@router.get("/reports/subscription-files/{filename}")
def download_subscription_file(
    filename: str,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
):
    """下载报表订阅生成的 Excel 附件。

    文件名内含企业 id（report_{企业 id}_{yyyyMMddHHmm}.xlsx），归属与当前企业不一致
    或不符合命名规则时统一返回 404，避免通过改文件名越权下载其他企业报表。
    """
    _, enterprise = ctx
    if report_enterprise_of(filename) != enterprise.id:
        raise HTTPException(status_code=404, detail="报表文件不存在或已过期")
    path = REPORT_DIR / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="报表文件不存在或已过期")
    return FileResponse(path, media_type=MEDIA_XLSX, filename=filename)

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import log
from ..models import Campaign, SmsMessage
from ..schemas import InboundIn
from ..services.inbound import handle_inbound, inbound_phone_valid
from ..services.settings import get_setting
from ..services.webhook import dispatch

router = APIRouter(prefix="/api/public", tags=["公共接口"])


class ReceiptIn(BaseModel):
    provider_msg_id: str
    status: str = "delivered"


@router.get("/meta")
def meta(db: Session = Depends(get_db)):
    return {
        "platform_name": get_setting(db, "platform_name"),
        "register_enabled": get_setting(db, "register_enabled") == "1",
        "notice": get_setting(db, "notice"),
        "service_phone": get_setting(db, "service_phone"),
    }


@router.post("/receipts")
def receive_receipt(payload: ReceiptIn, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """运营商状态回执回调：按通道消息ID更新送达状态。"""
    message = db.scalar(select(SmsMessage).where(SmsMessage.provider_msg_id == payload.provider_msg_id))
    if not message:
        return {"updated": 0}
    data = {
        "message_id": message.id,
        "campaign_id": message.campaign_id,
        "phone": message.phone,
        "provider_msg_id": message.provider_msg_id,
    }
    if payload.status in ("delivered", "success") and message.status == "success":
        message.status = "delivered"
        message.delivered_at = now()
        campaign = db.get(Campaign, message.campaign_id) if message.campaign_id else None
        if campaign:
            campaign.deliver_count += 1
        db.commit()
        dispatch(background_tasks, db, message.enterprise_id, "message.delivered", {**data, "status": "delivered"})
        return {"updated": 1}
    if payload.status in ("failed", "undelivered") and message.status in ("success", "delivered"):
        message.status = "failed"
        message.error_msg = "运营商回执：发送失败"
        db.commit()
        dispatch(
            background_tasks,
            db,
            message.enterprise_id,
            "message.failed",
            {**data, "status": "failed", "error": message.error_msg},
        )
        return {"updated": 1}
    return {"updated": 0}


@router.post("/inbound")
def receive_inbound(
    payload: InboundIn,
    background_tasks: BackgroundTasks,
    x_inbound_token: str | None = Header(default=None, alias="X-Inbound-Token"),
    db: Session = Depends(get_db),
):
    """通道上行短信回调：记录用户回复，命中退订关键词自动拉黑。"""
    token = get_setting(db, "inbound_token")
    if token and x_inbound_token != token:
        raise HTTPException(status_code=401, detail="上行回调令牌不正确")
    if not inbound_phone_valid(payload.phone):
        raise HTTPException(status_code=400, detail="手机号格式不正确")
    item = handle_inbound(
        db,
        phone=payload.phone,
        content=payload.content,
        enterprise_id=payload.enterprise_id,
        channel_id=payload.channel_id,
        provider_msg_id=payload.provider_msg_id,
    )
    log(
        db,
        None,
        "接收上行短信",
        target=item.phone,
        detail=f"关键词 {item.keyword or '-'}，处理结果 {item.action}",
        enterprise_id=item.enterprise_id,
    )
    if item.enterprise_id:
        dispatch(
            background_tasks,
            db,
            item.enterprise_id,
            "inbound.received",
            {
                "inbound_id": item.id,
                "phone": item.phone,
                "content": item.content,
                "keyword": item.keyword,
                "action": item.action,
            },
        )
    db.commit()
    return {
        "code": 0,
        "id": item.id,
        "action": item.action,
        "enterprise_id": item.enterprise_id,
    }

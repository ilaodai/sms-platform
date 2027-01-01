from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import log
from ..models import ApiCallLog, ApiKey, Campaign, Enterprise, Signature, SmsMessage
from ..security import api_key_prefix, hash_api_key
from ..serializers import fmt
from ..services.compliance import freq_limit_hours
from ..services.recipients import estimate, resolve_recipients
from ..services.sensitive import check_text
from ..services.settings import is_audit_required
from ..utils import strip_signature_prefix, yuan

router = APIRouter(prefix="/api/open/v1", tags=["企业开放接口"])


class OpenSendIn(BaseModel):
    title: str = ""
    content: str
    signature_id: int | None = None
    phones: list[str] = Field(default_factory=list)
    group_ids: list[int] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    send_type: str = "now"
    scheduled_at: datetime | None = None


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def api_auth(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-Api-Key"),
    db: Session = Depends(get_db),
) -> tuple[ApiKey, Enterprise]:
    if not x_api_key:
        raise HTTPException(status_code=401, detail="缺少 X-Api-Key 请求头")
    raw = x_api_key.strip()
    digest = hash_api_key(raw)
    # 按哈希查询鉴权；同时带上明文值以兼容尚未迁移的历史记录（命中后就地转成哈希存储）
    key = db.scalar(select(ApiKey).where(ApiKey.key_hash.in_([digest, raw])))
    if not key or key.status != "enabled":
        raise HTTPException(status_code=401, detail="API Key 无效或已停用")
    if key.key_hash != digest:
        # 历史明文记录：首次凭明文鉴权成功后立即改存哈希，明文随后不再落库
        key.key_hash = digest
        key.key_prefix = api_key_prefix(raw)
        db.commit()
    enterprise = db.get(Enterprise, key.enterprise_id)
    if not enterprise:
        raise HTTPException(status_code=403, detail="企业信息不存在")
    if enterprise.status != "active":
        raise HTTPException(status_code=403, detail="企业账号不可用，请联系平台")
    whitelist = [
        ip.strip()
        for ip in (key.ip_whitelist or "").replace("，", ",").split(",")
        if ip.strip()
    ]
    if whitelist and _client_ip(request) not in whitelist:
        raise HTTPException(status_code=403, detail="调用 IP 不在白名单内")
    quota = key.daily_quota or 0
    if quota > 0:
        day_start = now().replace(hour=0, minute=0, second=0, microsecond=0)
        used = db.scalar(
            select(func.count(ApiCallLog.id)).where(
                ApiCallLog.api_key_id == key.id,
                ApiCallLog.created_at >= day_start,
            )
        ) or 0
        if used >= quota:
            raise HTTPException(
                status_code=429,
                detail=f"已超出该密钥的每日调用配额（{quota} 次），请明日再试或联系企业管理员调整",
            )
    return key, enterprise


def _pick_signature(db: Session, enterprise_id: int, signature_id: int | None) -> Signature:
    if signature_id:
        signature = db.get(Signature, signature_id)
        if not signature or signature.enterprise_id != enterprise_id:
            raise HTTPException(status_code=400, detail="短信签名不存在")
    else:
        signature = db.scalars(
            select(Signature)
            .where(Signature.enterprise_id == enterprise_id, Signature.status == "approved")
            .order_by(Signature.id)
            .limit(1)
        ).first()
        if not signature:
            raise HTTPException(status_code=400, detail="请先在控制台申请并审核通过短信签名")
    if signature.status != "approved":
        raise HTTPException(status_code=400, detail="短信签名尚未通过审核")
    return signature


@router.get("/balance")
def open_balance(
    auth: tuple[ApiKey, Enterprise] = Depends(api_auth),
    db: Session = Depends(get_db),
):
    key, enterprise = auth
    key.last_used_at = now()
    db.commit()
    return {
        "code": 0,
        "data": {
            "enterprise": enterprise.name,
            "balance": yuan(enterprise.balance_cent),
            "price": yuan(enterprise.price_cent),
            "daily_limit": enterprise.daily_limit,
            "minute_limit": enterprise.minute_limit,
        },
    }


@router.get("/signatures")
def open_signatures(auth: tuple[ApiKey, Enterprise] = Depends(api_auth), db: Session = Depends(get_db)):
    _, enterprise = auth
    items = db.scalars(
        select(Signature).where(Signature.enterprise_id == enterprise.id, Signature.status == "approved")
    ).all()
    return {"code": 0, "data": [{"id": i.id, "content": i.content} for i in items]}


@router.post("/send")
def open_send(
    payload: OpenSendIn,
    request: Request,
    auth: tuple[ApiKey, Enterprise] = Depends(api_auth),
    db: Session = Depends(get_db),
):
    key, enterprise = auth
    content = payload.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="短信内容不能为空")
    if len(content) > 500:
        raise HTTPException(status_code=400, detail="短信内容不能超过 500 字")
    blocked, warned = check_text(db, content)
    if blocked:
        raise HTTPException(status_code=400, detail=f"短信内容包含违规词：{'、'.join(blocked)}")

    signature = _pick_signature(db, enterprise.id, payload.signature_id)
    body = strip_signature_prefix(content, signature.content)
    draft = Campaign(content=body, signature_text=signature.content, variable_values={})

    recipient = {
        "phones": payload.phones,
        "group_ids": payload.group_ids,
        "tags": payload.tags,
        "member_ids": [],
    }
    members, stats = resolve_recipients(
        db, enterprise.id, recipient, freq_hours=freq_limit_hours(db)
    )
    if not members:
        raise HTTPException(
            status_code=400,
            detail=(
                f"没有可发送的收件人（黑名单排除 {stats['blacklist']} 个，频控排除 {stats['freq']} 个）"
            ),
        )
    parts, cost = estimate(members, draft, enterprise.price_cent)
    if cost > enterprise.balance_cent:
        raise HTTPException(
            status_code=400,
            detail=f"账户余额不足，预计消费 {yuan(cost)} 元，当前余额 {yuan(enterprise.balance_cent)} 元",
        )
    if payload.send_type == "schedule":
        if not payload.scheduled_at:
            raise HTTPException(status_code=400, detail="定时发送必须提供 scheduled_at")
        if payload.scheduled_at <= now():
            raise HTTPException(status_code=400, detail="定时发送时间必须晚于当前时间")

    status = "pending_review" if is_audit_required(db) else "queued"
    campaign = Campaign(
        enterprise_id=enterprise.id,
        user_id=None,
        title=(payload.title.strip() or f"API 任务 {datetime.now():%m%d%H%M%S}")[:80],
        signature_id=signature.id,
        signature_text=signature.content,
        content=body,
        variable_values={},
        recipient=recipient,
        send_type=payload.send_type,
        scheduled_at=payload.scheduled_at if payload.send_type == "schedule" else None,
        status=status,
        sensitive_hits=warned,
        blacklist_count=stats["blacklist"],
        freq_count=stats["freq"],
        total_count=len(members),
        unit_price_cent=enterprise.price_cent,
        total_cost_cent=cost,
    )
    db.add(campaign)
    db.flush()
    key.last_used_at = now()
    log(
        db,
        None,
        "API 创建短信任务",
        target=campaign.title,
        detail=f"{len(members)} 个收件人，KEY {key.name}，IP {_client_ip(request)}",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {
        "code": 0,
        "message": "success",
        "data": {
            "campaign_id": campaign.id,
            "status": campaign.status,
            "total_count": campaign.total_count,
            "parts": parts,
            "cost": yuan(cost),
            "excluded_blacklist": stats["blacklist"],
            "excluded_freq": stats["freq"],
        },
    }


@router.get("/status/{campaign_id}")
def open_status(
    campaign_id: int,
    auth: tuple[ApiKey, Enterprise] = Depends(api_auth),
    db: Session = Depends(get_db),
):
    _, enterprise = auth
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="任务不存在")
    status_counts = db.execute(
        select(SmsMessage.status, func.count(SmsMessage.id))
        .where(SmsMessage.campaign_id == campaign.id)
        .group_by(SmsMessage.status)
    ).all()
    return {
        "code": 0,
        "data": {
            "campaign_id": campaign.id,
            "title": campaign.title,
            "status": campaign.status,
            "total_count": campaign.total_count,
            "success_count": campaign.success_count,
            "fail_count": campaign.fail_count,
            "deliver_count": campaign.deliver_count,
            "cost": yuan(campaign.total_cost_cent),
            "created_at": fmt(campaign.created_at),
            "finished_at": fmt(campaign.finished_at),
            "detail": {status: count for status, count in status_counts},
        },
    }

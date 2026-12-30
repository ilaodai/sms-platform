import secrets
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import day_expr, get_db, now
from ..deps import admin_role_of, client_ip, get_admin, log
from ..models import Campaign, Enterprise, ImpersonationTicket, Member, SmsMessage, Transaction, User
from ..schemas import AdjustIn, EnterpriseIn, EnterpriseUpdateIn
from ..security import (
    IMPERSONATION_TICKET_SECONDS,
    create_impersonation_ticket,
    hash_password,
    validate_password,
)
from ..serializers import campaign_dict, enterprise_dict, transaction_dict, user_dict
from ..services import login_audit
from ..services.billing import add_transaction
from ..utils import paginate, to_cent, yuan

router = APIRouter(prefix="/api/admin", tags=["管理后台-企业"])

# 计入营收的发送成功状态
SUCCESS_STATUSES = ("success", "delivered")


class StatusIn(BaseModel):
    status: str
    note: str = ""


class ResetPasswordIn(BaseModel):
    password: str = ""


class ImpersonateIn(BaseModel):
    # 可选：指定企业下的目标账号；不传则默认该企业的主账号
    user_id: int | None = None


@router.get("/enterprises")
def list_enterprises(
    page: int = 1,
    size: int = 20,
    keyword: str = "",
    status: str = "",
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    query = select(Enterprise)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.where(
            or_(Enterprise.name.like(like), Enterprise.code.like(like), Enterprise.contact_phone.like(like))
        )
    if status:
        query = query.where(Enterprise.status == status)
    items, total, page, size = paginate(query.order_by(Enterprise.id.desc()), page, size, db)

    counts = dict(
        db.execute(
            select(Member.enterprise_id, func.count(Member.id))
            .where(Member.enterprise_id.in_([i.id for i in items] or [0]))
            .group_by(Member.enterprise_id)
        ).all()
    )
    data = []
    for item in items:
        row = enterprise_dict(item)
        row["member_count"] = counts.get(item.id, 0)
        row["owner"] = db.scalar(
            select(User.username).where(User.enterprise_id == item.id, User.sub_role == "owner")
        )
        data.append(row)
    return {"items": data, "total": total, "page": page, "size": size}


@router.post("/enterprises")
def create_enterprise(
    payload: EnterpriseIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="企业名称不能为空")
    if payload.password:
        error = validate_password(payload.password)
        if error:
            raise HTTPException(status_code=400, detail=error)
    if payload.username and db.scalar(select(User).where(User.username == payload.username.strip())):
        raise HTTPException(status_code=400, detail="登录账号已存在")
    enterprise = Enterprise(
        name=payload.name.strip(),
        code=f"E{uuid.uuid4().hex[:8].upper()}",
        contact_name=payload.contact_name,
        contact_phone=payload.contact_phone,
        email=payload.email,
        industry=payload.industry,
        status="active",
        balance_cent=to_cent(payload.balance),
        price_cent=to_cent(payload.price) or 5,
        cost_price_cent=payload.cost_price_cent,
        daily_limit=payload.daily_limit,
        minute_limit=max(payload.minute_limit, 0),
        remark=payload.remark,
        activated_at=now(),
    )
    db.add(enterprise)
    db.flush()
    if payload.username:
        db.add(
            User(
                username=payload.username.strip(),
                password_hash=hash_password(payload.password or "123456"),
                name=payload.contact_name or payload.name,
                phone=payload.contact_phone,
                role="enterprise",
                sub_role="owner",
                enterprise_id=enterprise.id,
            )
        )
    if enterprise.balance_cent:
        db.add(
            Transaction(
                enterprise_id=enterprise.id,
                type="recharge",
                amount_cent=enterprise.balance_cent,
                balance_after=enterprise.balance_cent,
                remark="开户初始余额",
                operator=admin.username,
            )
        )
    log(db, admin, "创建企业账户", target=enterprise.name)
    db.commit()
    return enterprise_dict(enterprise)


@router.get("/enterprises/{enterprise_id}")
def enterprise_detail(
    enterprise_id: int,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    enterprise = db.get(Enterprise, enterprise_id)
    if not enterprise:
        raise HTTPException(status_code=404, detail="企业不存在")
    data = enterprise_dict(enterprise)
    data["stats"] = {
        "members": db.scalar(select(func.count(Member.id)).where(Member.enterprise_id == enterprise.id)),
        "campaigns": db.scalar(select(func.count(Campaign.id)).where(Campaign.enterprise_id == enterprise.id)),
        "messages": db.scalar(
            select(func.count(SmsMessage.id)).where(SmsMessage.enterprise_id == enterprise.id)
        ),
        "month_messages": db.scalar(
            select(func.count(SmsMessage.id)).where(
                SmsMessage.enterprise_id == enterprise.id,
                SmsMessage.sent_at >= now().replace(day=1, hour=0, minute=0, second=0, microsecond=0),
            )
        ),
    }
    data["users"] = [
        user_dict(i) for i in db.scalars(select(User).where(User.enterprise_id == enterprise.id)).all()
    ]
    data["campaigns"] = [
        campaign_dict(i)
        for i in db.scalars(
            select(Campaign).where(Campaign.enterprise_id == enterprise.id).order_by(Campaign.id.desc()).limit(10)
        ).all()
    ]
    data["transactions"] = [
        transaction_dict(i)
        for i in db.scalars(
            select(Transaction).where(Transaction.enterprise_id == enterprise.id).order_by(Transaction.id.desc()).limit(10)
        ).all()
    ]
    return data


@router.put("/enterprises/{enterprise_id}")
def update_enterprise(
    enterprise_id: int,
    payload: EnterpriseUpdateIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    enterprise = db.get(Enterprise, enterprise_id)
    if not enterprise:
        raise HTTPException(status_code=404, detail="企业不存在")
    for field_name in ("name", "contact_name", "contact_phone", "email", "industry", "remark"):
        value = getattr(payload, field_name)
        if value is not None:
            setattr(enterprise, field_name, value)
    if payload.price is not None:
        enterprise.price_cent = to_cent(payload.price)
    if payload.cost_price_cent is not None:
        enterprise.cost_price_cent = payload.cost_price_cent
    if payload.daily_limit is not None:
        enterprise.daily_limit = payload.daily_limit
    if payload.minute_limit is not None:
        if payload.minute_limit < 0:
            raise HTTPException(status_code=400, detail="每分钟上限不能为负数")
        enterprise.minute_limit = payload.minute_limit
    log(db, admin, "修改企业资料", target=enterprise.name)
    db.commit()
    return enterprise_dict(enterprise)


@router.post("/enterprises/{enterprise_id}/status")
def update_status(
    enterprise_id: int,
    payload: StatusIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    enterprise = db.get(Enterprise, enterprise_id)
    if not enterprise:
        raise HTTPException(status_code=404, detail="企业不存在")
    if payload.status not in ("active", "disabled", "pending", "rejected"):
        raise HTTPException(status_code=400, detail="状态不合法")
    enterprise.status = payload.status
    enterprise.audit_note = payload.note
    if payload.status == "active" and not enterprise.activated_at:
        enterprise.activated_at = now()
    log(db, admin, "调整企业状态", target=enterprise.name, detail=f"-> {payload.status} {payload.note}")
    db.commit()
    return enterprise_dict(enterprise)


@router.post("/enterprises/{enterprise_id}/recharge")
def recharge(
    enterprise_id: int,
    payload: AdjustIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    enterprise = db.get(Enterprise, enterprise_id)
    if not enterprise:
        raise HTTPException(status_code=404, detail="企业不存在")
    amount_cent = to_cent(payload.amount)
    if amount_cent == 0:
        raise HTTPException(status_code=400, detail="金额不能为 0")
    type_ = "recharge" if amount_cent > 0 else "adjust"
    add_transaction(
        db,
        enterprise,
        type_,
        amount_cent,
        payload.remark or ("管理员充值" if amount_cent > 0 else "管理员调账扣减"),
        operator=admin.username,
    )
    log(db, admin, "企业余额调整", target=enterprise.name, detail=f"{yuan(amount_cent)} 元")
    db.commit()
    return {"balance": yuan(enterprise.balance_cent)}


@router.post("/enterprises/{enterprise_id}/reset-password")
def reset_password(
    enterprise_id: int,
    payload: ResetPasswordIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    enterprise = db.get(Enterprise, enterprise_id)
    if not enterprise:
        raise HTTPException(status_code=404, detail="企业不存在")
    owner = db.scalar(
        select(User).where(User.enterprise_id == enterprise.id, User.sub_role == "owner")
    )
    if not owner:
        raise HTTPException(status_code=404, detail="企业主账号不存在")
    if payload.password:
        error = validate_password(payload.password)
        if error:
            raise HTTPException(status_code=400, detail=error)
    new_password = payload.password or "Sms123456"
    owner.password_hash = hash_password(new_password)
    owner.token_version = (owner.token_version or 0) + 1
    owner.login_fail_count = 0
    owner.locked_until = None
    log(db, admin, "重置企业密码", target=owner.username)
    db.commit()
    return {"username": owner.username, "password": new_password}


@router.post("/enterprises/{enterprise_id}/impersonate")
def impersonate_enterprise_user(
    enterprise_id: int,
    request: Request,
    payload: ImpersonateIn | None = None,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """平台超管代企业账号登录（客服代登录）：签发 60 秒一次性票据。

    请求体可选 {"user_id"}：指定目标账号时必须属于该企业且状态正常，不传则取企业主账号。
    响应：{"ticket", "expires_in": 60, "target": {user_id, username, name, enterprise_id, enterprise_name}}。
    代登录令牌不在此接口下发，需前端新开标签页用票据调用 POST /api/auth/impersonate 兑换。
    """
    if admin_role_of(admin) != "owner":
        raise HTTPException(status_code=403, detail="仅平台超级管理员可发起代登录")
    enterprise = db.get(Enterprise, enterprise_id)
    if not enterprise:
        raise HTTPException(status_code=404, detail="企业不存在")
    if enterprise.status != "active":
        raise HTTPException(status_code=400, detail="企业已停用或未通过审核，无法代登录")

    if payload and payload.user_id:
        target = db.get(User, payload.user_id)
        if not target or target.role != "enterprise" or target.enterprise_id != enterprise.id:
            raise HTTPException(status_code=400, detail="目标账号不属于该企业")
        if target.status != "active":
            raise HTTPException(status_code=400, detail="目标账号已被停用，无法代登录")
    else:
        target = db.scalar(
            select(User)
            .where(User.enterprise_id == enterprise.id, User.sub_role == "owner")
            .order_by(User.id)
        )
        if not target:
            raise HTTPException(status_code=400, detail="该企业暂无主账号，无法代登录")
        if target.status != "active":
            raise HTTPException(status_code=400, detail="该企业主账号已被停用，无法代登录")

    ip = client_ip(request)
    user_agent = (request.headers.get("user-agent") or "")[:255]
    nonce = secrets.token_hex(16)
    ticket = create_impersonation_ticket(
        admin.id, target.id, enterprise.id, target.token_version or 0, nonce
    )
    db.add(
        ImpersonationTicket(
            nonce=nonce,
            admin_id=admin.id,
            target_user_id=target.id,
            enterprise_id=enterprise.id,
            expires_at=now() + timedelta(seconds=IMPERSONATION_TICKET_SECONDS),
        )
    )
    log(
        db,
        admin,
        "管理员代登录",
        target=f"{enterprise.name} / {target.username}",
        detail=f"来源 IP {ip}，UA {user_agent[:120]}",
        ip=ip,
        enterprise_id=enterprise.id,
    )
    db.commit()
    # 登录审计留痕：方便企业在登录记录里看到「管理员代登录」而非本人登录
    login_audit.record(
        username=target.username,
        user_id=target.id,
        enterprise_id=enterprise.id,
        ip=ip,
        user_agent=user_agent,
        success=True,
        reason="管理员代登录",
    )
    return {
        "ticket": ticket,
        "expires_in": IMPERSONATION_TICKET_SECONDS,
        "target": {
            "user_id": target.id,
            "username": target.username,
            "name": target.name,
            "enterprise_id": enterprise.id,
            "enterprise_name": enterprise.name,
        },
    }


@router.get("/finance/margin")
def margin_report(
    start: str = "",
    end: str = "",
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """平台毛利分析：收入按短信实收，成本按成功条数的字符条数 × 企业通道成本价。"""
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    if start or end:
        try:
            begin = datetime.strptime(start, "%Y-%m-%d") if start else today - timedelta(days=29)
            finish = datetime.strptime(end, "%Y-%m-%d") + timedelta(days=1) if end else today + timedelta(days=1)
        except ValueError:
            raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD") from None
        if begin >= finish:
            raise HTTPException(status_code=400, detail="开始日期不能晚于结束日期")
    else:
        begin = today - timedelta(days=29)
        finish = today + timedelta(days=1)

    span_days = (finish - begin).days
    if span_days > 180:
        raise HTTPException(status_code=400, detail="统计区间不能超过 180 天")

    # 按企业 + 日期聚合：条数、实收收入、计费条数（parts 之和）
    # day_expr 按方言生成日期截断表达式（SQLite 用 date()，PostgreSQL 用 CAST AS DATE）
    rows = db.execute(
        select(
            SmsMessage.enterprise_id,
            day_expr(SmsMessage.sent_at),
            func.count(SmsMessage.id),
            func.coalesce(func.sum(SmsMessage.cost_cent), 0),
            func.coalesce(func.sum(SmsMessage.parts), 0),
        )
        .where(
            SmsMessage.sent_at >= begin,
            SmsMessage.sent_at < finish,
            SmsMessage.status.in_(SUCCESS_STATUSES),
        )
        .group_by(SmsMessage.enterprise_id, day_expr(SmsMessage.sent_at))
    ).all()

    enterprises = {
        item.id: item for item in db.scalars(select(Enterprise).where(Enterprise.id.in_({r[0] for r in rows} or {0})))
    }

    by_enterprise: dict[int, list[int]] = {}
    by_day: dict[str, list[int]] = {}
    for enterprise_id, day, count, revenue_cent, parts in rows:
        enterprise = enterprises.get(enterprise_id)
        if not enterprise:
            continue
        cost_cent = int(parts or 0) * (enterprise.cost_price_cent or 0)
        bucket = by_enterprise.setdefault(enterprise_id, [0, 0, 0])
        bucket[0] += int(count or 0)
        bucket[1] += int(revenue_cent or 0)
        bucket[2] += cost_cent
        if day:
            day_bucket = by_day.setdefault(str(day), [0, 0])
            day_bucket[0] += int(revenue_cent or 0)
            day_bucket[1] += cost_cent

    items = []
    total_count = 0
    total_revenue = 0
    total_cost = 0
    for enterprise_id, (count, revenue_cent, cost_cent) in by_enterprise.items():
        profit_cent = revenue_cent - cost_cent
        total_count += count
        total_revenue += revenue_cent
        total_cost += cost_cent
        items.append(
            {
                "enterprise_id": enterprise_id,
                "enterprise_name": enterprises[enterprise_id].name,
                "count": count,
                "revenue": yuan(revenue_cent),
                "cost": yuan(cost_cent),
                "profit": yuan(profit_cent),
                "margin": round(profit_cent / revenue_cent * 100, 1) if revenue_cent else 0,
            }
        )
    items.sort(key=lambda i: i["profit"], reverse=True)

    total_profit = total_revenue - total_cost

    # 区间较短按天展示，超过 62 天按月度聚合，避免图表过于密集
    trend = []
    if span_days > 62:
        cursor = begin.replace(day=1)
        while cursor < finish:
            key = cursor.strftime("%Y-%m")
            if cursor.month == 12:
                next_cursor = cursor.replace(year=cursor.year + 1, month=1)
            else:
                next_cursor = cursor.replace(month=cursor.month + 1)
            revenue_cent = cost_cent = 0
            day_cursor = cursor
            while day_cursor < min(next_cursor, finish):
                bucket = by_day.get(day_cursor.strftime("%Y-%m-%d"))
                if bucket:
                    revenue_cent += bucket[0]
                    cost_cent += bucket[1]
                day_cursor += timedelta(days=1)
            trend.append(
                {
                    "date": key,
                    "revenue": yuan(revenue_cent),
                    "cost": yuan(cost_cent),
                    "profit": yuan(revenue_cent - cost_cent),
                }
            )
            cursor = next_cursor
    else:
        cursor = begin
        while cursor < finish:
            bucket = by_day.get(cursor.strftime("%Y-%m-%d")) or [0, 0]
            trend.append(
                {
                    "date": cursor.strftime("%m-%d"),
                    "revenue": yuan(bucket[0]),
                    "cost": yuan(bucket[1]),
                    "profit": yuan(bucket[0] - bucket[1]),
                }
            )
            cursor += timedelta(days=1)

    return {
        "start": begin.strftime("%Y-%m-%d"),
        "end": (finish - timedelta(days=1)).strftime("%Y-%m-%d"),
        "items": items,
        "summary": {
            "count": total_count,
            "revenue": yuan(total_revenue),
            "cost": yuan(total_cost),
            "profit": yuan(total_profit),
            "margin": round(total_profit / total_revenue * 100, 1) if total_revenue else 0,
        },
        "trend": trend,
    }

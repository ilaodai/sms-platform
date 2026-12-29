import io
import random
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ..db import day_expr, get_db, now
from ..deps import get_enterprise_context, log
from ..models import (
    Campaign,
    Channel,
    Enterprise,
    EnterprisePackage,
    Member,
    MemberGroup,
    PaymentOrder,
    RechargeRequest,
    ReportView,
    Signature,
    SmsMessage,
    SmsPackage,
    SmsTemplate,
    Transaction,
    User,
)
from ..schemas import AutoRechargeIn, PaymentOrderIn, PivotIn, RechargeIn, ReportViewIn
from ..services.scope import apply_message_scope
from ..serializers import (
    campaign_dict,
    enterprise_package_dict,
    fmt,
    message_dict,
    package_dict,
    payment_order_dict,
    recharge_dict,
    transaction_dict,
)
from ..services.billing import add_transaction
from ..services.cache import report_cache
from ..services.notifications import notify
from ..services.reminders import build_reminder_summary
from ..services.settings import balance_alert_cent, get_setting
from ..utils import paginate, to_cent, yuan

router = APIRouter(prefix="/api/console", tags=["企业-计费与报表"])

@router.get("/dashboard")
def dashboard(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    dash_key = f"dashboard:{enterprise.id}"
    cached_dash = report_cache.get(dash_key)
    if cached_dash is not None:
        return cached_dash
    today_start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = today_start.replace(day=1)

    def count_messages(start, extra=None):
        query = select(func.count(SmsMessage.id)).where(
            SmsMessage.enterprise_id == enterprise.id, SmsMessage.sent_at >= start
        )
        if extra is not None:
            query = query.where(extra)
        return db.scalar(query) or 0

    today_sent = count_messages(today_start)
    today_success = count_messages(today_start, SmsMessage.status.in_(["success", "delivered"]))
    today_fail = count_messages(today_start, SmsMessage.status == "failed")
    month_cost = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount_cent), 0)).where(
            Transaction.enterprise_id == enterprise.id,
            Transaction.type == "consume",
            Transaction.created_at >= month_start,
        )
    )

    trend = []
    for offset in range(6, -1, -1):
        day_start = (now() - timedelta(days=offset)).replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        total = db.scalar(
            select(func.count(SmsMessage.id)).where(
                SmsMessage.enterprise_id == enterprise.id,
                SmsMessage.sent_at >= day_start,
                SmsMessage.sent_at < day_end,
            )
        ) or 0
        success = db.scalar(
            select(func.count(SmsMessage.id)).where(
                SmsMessage.enterprise_id == enterprise.id,
                SmsMessage.sent_at >= day_start,
                SmsMessage.sent_at < day_end,
                SmsMessage.status.in_(["success", "delivered"]),
            )
        ) or 0
        trend.append({"date": day_start.strftime("%m-%d"), "total": total, "success": success})

    recent = db.scalars(
        select(Campaign)
        .where(Campaign.enterprise_id == enterprise.id, Campaign.deleted_at.is_(None))
        .order_by(Campaign.id.desc())
        .limit(5)
    ).all()

    alert_cent = balance_alert_cent(db)
    result = {
        "balance": yuan(enterprise.balance_cent),
        "price": yuan(enterprise.price_cent),
        "daily_limit": enterprise.daily_limit,
        "low_balance": {
            "enabled": alert_cent > 0,
            "triggered": alert_cent > 0 and enterprise.balance_cent < alert_cent,
            "threshold": yuan(alert_cent),
            "balance": yuan(enterprise.balance_cent),
        },
        "member_total": db.scalar(
            select(func.count(Member.id)).where(
                Member.enterprise_id == enterprise.id, Member.deleted_at.is_(None)
            )
        )
        or 0,
        "campaign_total": db.scalar(
            select(func.count(Campaign.id)).where(
                Campaign.enterprise_id == enterprise.id, Campaign.deleted_at.is_(None)
            )
        )
        or 0,
        "pending_campaigns": db.scalar(
            select(func.count(Campaign.id)).where(
                Campaign.enterprise_id == enterprise.id,
                Campaign.status.in_(["pending_review", "pending_final"]),
                Campaign.deleted_at.is_(None),
            )
        )
        or 0,
        "today": {
            "sent": today_sent,
            "success": today_success,
            "fail": today_fail,
            "rate": round(today_success / today_sent * 100, 1) if today_sent else 0,
        },
        "month_cost": yuan(int(month_cost or 0) * -1),
        "trend": trend,
        "recent_campaigns": [campaign_dict(i) for i in recent],
    }
    report_cache.set(dash_key, result)
    return result


# 已提交过的群发任务状态（草稿/已取消/已驳回不算）
ONBOARDING_CAMPAIGN_STATUSES = ("pending_review", "pending_final", "queued", "sending", "finished")


@router.get("/onboarding")
def onboarding(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """企业开通引导向导：按企业真实数据计算各步骤完成情况，供前端展示进度。"""
    _, enterprise = ctx

    def count_of(model, *conditions) -> int:
        return int(db.scalar(select(func.count(model.id)).where(*conditions)) or 0)

    approved_signature = count_of(
        Signature, Signature.enterprise_id == enterprise.id, Signature.status == "approved"
    )
    approved_template = count_of(
        SmsTemplate,
        SmsTemplate.enterprise_id == enterprise.id,
        SmsTemplate.status == "approved",
        SmsTemplate.deleted_at.is_(None),
    )
    member_total = count_of(Member, Member.enterprise_id == enterprise.id, Member.deleted_at.is_(None))
    recharge_total = count_of(
        Transaction,
        Transaction.enterprise_id == enterprise.id,
        Transaction.type == "recharge",
        Transaction.amount_cent > 0,
    ) + count_of(EnterprisePackage, EnterprisePackage.enterprise_id == enterprise.id)
    campaign_total = count_of(
        Campaign,
        Campaign.enterprise_id == enterprise.id,
        Campaign.status.in_(ONBOARDING_CAMPAIGN_STATUSES),
        Campaign.deleted_at.is_(None),
    )
    profile_fields = (enterprise.contact_name, enterprise.contact_phone, enterprise.email, enterprise.industry)
    profile_done = any((value or "").strip() for value in profile_fields)

    steps = [
        {
            "key": "profile",
            "title": "完善企业资料",
            "description": "补充联系人、联系电话或邮箱，便于平台审核与业务通知",
            "done": profile_done,
            "link": "/console/settings",
        },
        {
            "key": "signature",
            "title": "申请短信签名",
            "description": "签名审核通过后才能作为短信发送主体",
            "done": approved_signature > 0,
            "count": approved_signature,
            "link": "/console/signatures",
        },
        {
            "key": "template",
            "title": "创建短信模板",
            "description": "审核通过的模板可直接复用于群发任务",
            "done": approved_template > 0,
            "count": approved_template,
            "link": "/console/templates",
        },
        {
            "key": "member",
            "title": "导入会员",
            "description": "导入会员手机号，群发时可直接按分组或标签选取",
            "done": member_total > 0,
            "count": member_total,
            "link": "/console/members",
        },
        {
            "key": "recharge",
            "title": "充值或购买套餐",
            "description": "账户有充值记录或已购套餐，群发任务才可扣费发送",
            "done": recharge_total > 0,
            "count": recharge_total,
            "link": "/console/billing",
        },
        {
            "key": "campaign",
            "title": "创建首个群发任务",
            "description": "提交群发任务，平台审核通过后开始发送",
            "done": campaign_total > 0,
            "count": campaign_total,
            "link": "/console/campaigns/create",
        },
    ]
    completed = sum(1 for item in steps if item["done"])
    return {
        "steps": steps,
        "completed": completed,
        "total": len(steps),
        "all_done": completed == len(steps),
    }


@router.get("/reminders")
def list_reminders(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """到期与余额提醒：即将到期/余量不足的套餐、余额与预警线，供前端顶部提示条展示。"""
    _, enterprise = ctx
    return build_reminder_summary(db, enterprise)


@router.get("/billing/summary")
def billing_summary(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    total_recharge = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount_cent), 0)).where(
            Transaction.enterprise_id == enterprise.id, Transaction.amount_cent > 0
        )
    )
    total_consume = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount_cent), 0)).where(
            Transaction.enterprise_id == enterprise.id, Transaction.type == "consume"
        )
    )
    pending_recharge = db.scalar(
        select(func.count(RechargeRequest.id)).where(
            RechargeRequest.enterprise_id == enterprise.id, RechargeRequest.status == "pending"
        )
    )
    return {
        "balance": yuan(enterprise.balance_cent),
        "price": yuan(enterprise.price_cent),
        "total_recharge": yuan(int(total_recharge or 0)),
        "total_consume": yuan(abs(int(total_consume or 0))),
        "pending_recharge": pending_recharge or 0,
    }


@router.get("/billing/transactions")
def list_transactions(
    page: int = 1,
    size: int = 20,
    type: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(Transaction).where(Transaction.enterprise_id == enterprise.id)
    if type:
        query = query.where(Transaction.type == type)
    items, total, page, size = paginate(query.order_by(Transaction.id.desc()), page, size, db)
    return {"items": [transaction_dict(i) for i in items], "total": total, "page": page, "size": size}


@router.get("/billing/recharge-requests")
def list_recharges(
    page: int = 1,
    size: int = 20,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(RechargeRequest).where(RechargeRequest.enterprise_id == enterprise.id)
    items, total, page, size = paginate(query.order_by(RechargeRequest.id.desc()), page, size, db)
    return {"items": [recharge_dict(i) for i in items], "total": total, "page": page, "size": size}


@router.post("/billing/recharge-requests")
def create_recharge(
    payload: RechargeIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    amount_cent = to_cent(payload.amount)
    if amount_cent <= 0:
        raise HTTPException(status_code=400, detail="充值金额必须大于 0")
    if amount_cent > 10_000_000:
        raise HTTPException(status_code=400, detail="单笔充值金额过大，请联系客户经理")
    request = RechargeRequest(
        enterprise_id=enterprise.id,
        amount_cent=amount_cent,
        method=payload.method,
        remark=payload.remark,
        status="pending",
    )
    db.add(request)
    log(db, user, "提交充值申请", detail=f"{yuan(amount_cent)} 元", enterprise_id=enterprise.id)
    db.commit()
    return recharge_dict(request)


# ---------------- 短信套餐 ----------------
@router.get("/packages")
def list_packages(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """套餐中心：平台可购买套餐与当前企业已购套餐（含剩余条数与到期时间）。"""
    _, enterprise = ctx
    # 懒过期：有效期内未用尽但已过期的套餐统一置为 expired
    expired = db.scalars(
        select(EnterprisePackage).where(
            EnterprisePackage.enterprise_id == enterprise.id,
            EnterprisePackage.status == "active",
            EnterprisePackage.expire_at <= now(),
        )
    ).all()
    for item in expired:
        item.status = "expired"
    if expired:
        db.commit()
    available = db.scalars(
        select(SmsPackage).where(SmsPackage.enabled.is_(True)).order_by(SmsPackage.price_cent, SmsPackage.id)
    ).all()
    mine = db.scalars(
        select(EnterprisePackage)
        .where(EnterprisePackage.enterprise_id == enterprise.id)
        .order_by(EnterprisePackage.id.desc())
    ).all()
    return {
        "items": [package_dict(i) for i in available],
        "mine": [enterprise_package_dict(i) for i in mine],
    }


@router.post("/packages/{package_id}/purchase")
def purchase_package(
    package_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """模拟支付购买套餐：生成已支付订单与套餐记录，不扣减账户余额。"""
    user, enterprise = ctx
    package = db.get(SmsPackage, package_id)
    if not package or not package.enabled:
        raise HTTPException(status_code=404, detail="套餐不存在或已下架")
    if package.sms_count <= 0 or package.price_cent <= 0:
        raise HTTPException(status_code=400, detail="套餐配置异常，请联系平台客服")

    order = PaymentOrder(
        enterprise_id=enterprise.id,
        order_no=_order_no(),
        amount_cent=package.price_cent,
        method="package",
        status="paid",
        remark=f"购买短信套餐：{package.name}",
        paid_at=now(),
    )
    db.add(order)
    item = EnterprisePackage(
        enterprise_id=enterprise.id,
        package_id=package.id,
        package_name=package.name,
        total=package.sms_count,
        used=0,
        price_cent=package.price_cent,
        status="active",
        purchased_at=now(),
        expire_at=now() + timedelta(days=package.valid_days or 365),
    )
    db.add(item)
    notify(
        db,
        enterprise.id,
        "billing",
        "套餐购买成功",
        f"已购买「{package.name}」套餐，共 {package.sms_count} 条，有效期 {item.expire_at:%Y-%m-%d}，"
        f"发送短信时优先消耗套餐额度。",
        "/console/packages",
    )
    log(
        db,
        user,
        "购买短信套餐",
        target=package.name,
        detail=f"{package.sms_count} 条 / {yuan(package.price_cent)} 元（模拟支付）",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return enterprise_package_dict(item)


@router.get("/messages")
def list_messages(
    page: int = 1,
    size: int = 20,
    status: str = "",
    keyword: str = "",
    campaign_id: int | None = None,
    start: str = "",
    end: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    query = select(SmsMessage).where(SmsMessage.enterprise_id == enterprise.id)
    # 子账号数据范围：按会员关联（无 member_id 的按手机号匹配）过滤发送记录
    query = apply_message_scope(query, user, enterprise.id)
    if status:
        query = query.where(SmsMessage.status == status)
    if campaign_id:
        query = query.where(SmsMessage.campaign_id == campaign_id)
    if keyword:
        query = query.where(SmsMessage.phone.like(f"%{keyword.strip()}%"))
    try:
        if start:
            query = query.where(SmsMessage.sent_at >= datetime.strptime(start, "%Y-%m-%d"))
        if end:
            query = query.where(SmsMessage.sent_at < datetime.strptime(end, "%Y-%m-%d") + timedelta(days=1))
    except ValueError:
        raise HTTPException(status_code=400, detail="日期格式不正确") from None
    items, total, page, size = paginate(query.order_by(SmsMessage.id.desc()), page, size, db)
    titles = {
        c.id: c.title
        for c in db.scalars(
            select(Campaign).where(Campaign.id.in_({i.campaign_id for i in items if i.campaign_id} or {0}))
        )
    }
    rows = []
    for item in items:
        row = message_dict(item)
        row["campaign_title"] = titles.get(item.campaign_id, "")
        rows.append(row)
    return {"items": rows, "total": total, "page": page, "size": size}


@router.get("/reports/overview")
def reports_overview(
    days: int = 30,
    start: str = "",
    end: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    if start or end:
        try:
            begin = datetime.strptime(start, "%Y-%m-%d") if start else today - timedelta(days=max(days, 1) - 1)
            finish = datetime.strptime(end, "%Y-%m-%d") + timedelta(days=1) if end else today + timedelta(days=1)
        except ValueError:
            raise HTTPException(status_code=400, detail="日期格式不正确") from None
        if begin >= finish:
            raise HTTPException(status_code=400, detail="开始日期不能晚于结束日期")
    else:
        days = min(max(days, 1), 180)
        begin = today - timedelta(days=days - 1)
        finish = today + timedelta(days=1)

    span_days = max((finish - begin).days, 1)
    if span_days > 180:
        raise HTTPException(status_code=400, detail="统计区间不能超过 180 天")

    # 聚合结果短时缓存，避免看板/报表频繁刷新重复计算
    cache_key = f"report:{enterprise.id}:{begin:%Y%m%d}:{finish:%Y%m%d}"
    cached = report_cache.get(cache_key)
    if cached is not None:
        return cached

    # 单次按天聚合，避免按区间逐日重复统计（day_expr 按方言生成日期截断表达式）
    day_rows = db.execute(
        select(
            day_expr(SmsMessage.sent_at),
            func.count(SmsMessage.id),
            func.sum(case((SmsMessage.status.in_(["success", "delivered"]), 1), else_=0)),
        )
        .where(
            SmsMessage.enterprise_id == enterprise.id,
            SmsMessage.sent_at >= begin,
            SmsMessage.sent_at < finish,
        )
        .group_by(day_expr(SmsMessage.sent_at))
    ).all()
    day_map = {str(day): (int(total or 0), int(succ or 0)) for day, total, succ in day_rows if day}

    series = []
    cursor = begin
    while cursor < finish:
        total, success = day_map.get(cursor.strftime("%Y-%m-%d"), (0, 0))
        series.append(
            {"date": cursor.strftime("%m-%d"), "total": total, "success": success, "fail": total - success}
        )
        cursor += timedelta(days=1)

    total = sum(item["total"] for item in series)
    success = sum(item["success"] for item in series)
    rate = round(success / total * 100, 1) if total else 0

    # 发送时段分布：按 sent_at 的小时（0-23）聚合，用于建议最佳发送时段
    hour_rows = db.execute(
        select(
            func.extract("hour", SmsMessage.sent_at),
            func.count(SmsMessage.id),
            func.sum(case((SmsMessage.status.in_(["success", "delivered"]), 1), else_=0)),
        )
        .where(
            SmsMessage.enterprise_id == enterprise.id,
            SmsMessage.sent_at >= begin,
            SmsMessage.sent_at < finish,
        )
        .group_by(func.extract("hour", SmsMessage.sent_at))
    ).all()
    hour_map = {
        int(hour): (int(row_total or 0), int(row_success or 0))
        for hour, row_total, row_success in hour_rows
        if hour is not None
    }
    by_hour = []
    for hour in range(24):
        row_total, row_success = hour_map.get(hour, (0, 0))
        by_hour.append(
            {
                "hour": hour,
                "label": f"{hour:02d}:00",
                "total": row_total,
                "success": row_success,
                "fail": row_total - row_success,
            }
        )

    def consume_cent(start_time, end_time) -> int:
        value = db.scalar(
            select(func.coalesce(func.sum(Transaction.amount_cent), 0)).where(
                Transaction.enterprise_id == enterprise.id,
                Transaction.type == "consume",
                Transaction.created_at >= start_time,
                Transaction.created_at < end_time,
            )
        )
        return abs(int(value or 0))

    cost_cent = consume_cent(begin, finish)

    # 维度聚合：模板 / 签名 / 通道
    template_titles = {
        item.id: item.title
        for item in db.scalars(select(SmsTemplate).where(SmsTemplate.enterprise_id == enterprise.id))
    }
    channel_names = {item.id: item.name for item in db.scalars(select(Channel))}

    def aggregate(column, labels: dict, empty_label: str) -> list[dict]:
        rows = db.execute(
            select(
                column,
                func.count(SmsMessage.id),
                func.sum(case((SmsMessage.status.in_(["success", "delivered"]), 1), else_=0)),
                func.coalesce(func.sum(SmsMessage.cost_cent), 0),
            )
            .join(Campaign, SmsMessage.campaign_id == Campaign.id)
            .where(
                SmsMessage.enterprise_id == enterprise.id,
                SmsMessage.sent_at >= begin,
                SmsMessage.sent_at < finish,
            )
            .group_by(column)
        ).all()
        data = []
        for key, row_total, row_success, row_cost in rows:
            row_total = int(row_total or 0)
            row_success = int(row_success or 0)
            name = labels.get(key) if key is not None else None
            data.append(
                {
                    "name": name or empty_label,
                    "total": row_total,
                    "success": row_success,
                    "fail": row_total - row_success,
                    "rate": round(row_success / row_total * 100, 1) if row_total else 0,
                    "cost": yuan(int(row_cost or 0)),
                }
            )
        data.sort(key=lambda item: -item["total"])
        return data

    def group_stats() -> list[dict]:
        """按会员分组维度聚合，会员已删除或非会员号码归入「未分组」。"""
        rows = db.execute(
            select(
                MemberGroup.name,
                func.count(SmsMessage.id),
                func.sum(case((SmsMessage.status.in_(["success", "delivered"]), 1), else_=0)),
                func.coalesce(func.sum(SmsMessage.cost_cent), 0),
            )
            .select_from(SmsMessage)
            .outerjoin(Member, Member.id == SmsMessage.member_id)
            .outerjoin(MemberGroup, MemberGroup.id == Member.group_id)
            .where(
                SmsMessage.enterprise_id == enterprise.id,
                SmsMessage.sent_at >= begin,
                SmsMessage.sent_at < finish,
            )
            .group_by(MemberGroup.name)
        ).all()
        data = []
        for name, row_total, row_success, row_cost in rows:
            row_total = int(row_total or 0)
            row_success = int(row_success or 0)
            data.append(
                {
                    "name": name or "未分组",
                    "total": row_total,
                    "success": row_success,
                    "fail": row_total - row_success,
                    "rate": round(row_success / row_total * 100, 1) if row_total else 0,
                    "cost": yuan(int(row_cost or 0)),
                }
            )
        data.sort(key=lambda item: -item["total"])
        return data

    # 环比：与等长的上一周期对比
    prev_begin = begin - timedelta(days=span_days)
    prev_total = db.scalar(
        select(func.count(SmsMessage.id)).where(
            SmsMessage.enterprise_id == enterprise.id,
            SmsMessage.sent_at >= prev_begin,
            SmsMessage.sent_at < begin,
        )
    ) or 0
    prev_success = db.scalar(
        select(func.count(SmsMessage.id)).where(
            SmsMessage.enterprise_id == enterprise.id,
            SmsMessage.sent_at >= prev_begin,
            SmsMessage.sent_at < begin,
            SmsMessage.status.in_(["success", "delivered"]),
        )
    ) or 0
    prev_rate = round(prev_success / prev_total * 100, 1) if prev_total else 0
    prev_cost_cent = consume_cent(prev_begin, begin)

    def change(current: int, previous: int):
        if previous == 0:
            return None if current == 0 else 100.0
        return round((current - previous) / previous * 100, 1)

    campaigns = db.scalars(
        select(Campaign)
        .where(
            Campaign.enterprise_id == enterprise.id,
            Campaign.deleted_at.is_(None),
            Campaign.created_at >= begin,
            Campaign.created_at < finish,
        )
        .order_by(Campaign.id.desc())
        .limit(10)
    ).all()
    fail_reasons = db.execute(
        select(SmsMessage.error_msg, func.count(SmsMessage.id))
        .where(
            SmsMessage.enterprise_id == enterprise.id,
            SmsMessage.status == "failed",
            SmsMessage.sent_at >= begin,
            SmsMessage.sent_at < finish,
        )
        .group_by(SmsMessage.error_msg)
        .order_by(func.count(SmsMessage.id).desc())
        .limit(6)
    ).all()
    result = {
        "range": {
            "start": begin.strftime("%Y-%m-%d"),
            "end": (finish - timedelta(days=1)).strftime("%Y-%m-%d"),
            "days": span_days,
        },
        "total": total,
        "success": success,
        "fail": total - success,
        "rate": rate,
        "cost": yuan(cost_cent),
        "comparison": {
            "prev_total": prev_total,
            "prev_success": prev_success,
            "prev_rate": prev_rate,
            "prev_cost": yuan(prev_cost_cent),
            "total_change": change(total, prev_total),
            "success_change": change(success, prev_success),
            "cost_change": change(cost_cent, prev_cost_cent),
            "rate_change": round(rate - prev_rate, 1),
        },
        "series": series,
        "by_hour": by_hour,
        "by_template": aggregate(Campaign.template_id, template_titles, "未使用模板"),
        "by_signature": aggregate(Campaign.signature_text, {}, "未应用签名"),
        "by_channel": aggregate(Campaign.channel_id, channel_names, "平台默认通道"),
        "by_group": group_stats(),
        "campaigns": [campaign_dict(i) for i in campaigns],
        "fail_reasons": [{"reason": reason or "未知原因", "count": count} for reason, count in fail_reasons],
    }
    report_cache.set(cache_key, result)
    return result


@router.get("/reports/export")
def export_report(
    campaign_id: int | None = None,
    days: int = 30,
    status: str = "",
    keyword: str = "",
    start: str = "",
    end: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(SmsMessage).where(SmsMessage.enterprise_id == enterprise.id)
    title = "短信发送明细"
    if campaign_id:
        campaign = db.get(Campaign, campaign_id)
        if not campaign or campaign.enterprise_id != enterprise.id:
            raise HTTPException(status_code=404, detail="任务不存在")
        query = query.where(SmsMessage.campaign_id == campaign_id)
        title = f"短信发送明细-{campaign.title}"
    else:
        try:
            if start or end:
                if start:
                    query = query.where(SmsMessage.sent_at >= datetime.strptime(start, "%Y-%m-%d"))
                if end:
                    query = query.where(
                        SmsMessage.sent_at < datetime.strptime(end, "%Y-%m-%d") + timedelta(days=1)
                    )
            else:
                since = (now() - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
                query = query.where(SmsMessage.sent_at >= since)
        except ValueError:
            raise HTTPException(status_code=400, detail="日期格式不正确") from None
    if status:
        query = query.where(SmsMessage.status == status)
    if keyword:
        query = query.where(SmsMessage.phone.like(f"%{keyword.strip()}%"))
    items = db.scalars(query.order_by(SmsMessage.id.desc()).limit(50000)).all()

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "发送明细"
    headers = ["手机号", "短信内容", "状态", "条数", "费用(元)", "通道", "通道回执ID", "失败原因", "发送时间", "送达时间"]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="EAF3FF")
    status_map = {
        "pending": "待发送",
        "sending": "发送中",
        "success": "发送成功",
        "delivered": "已送达",
        "failed": "发送失败",
    }
    for item in items:
        sheet.append(
            [
                item.phone,
                item.content,
                status_map.get(item.status, item.status),
                item.parts,
                round(item.cost_cent / 100, 2),
                item.provider,
                item.provider_msg_id,
                item.error_msg,
                fmt(item.sent_at) or "",
                fmt(item.delivered_at) or "",
            ]
        )
    widths = [14, 50, 12, 8, 10, 10, 26, 24, 20, 20]
    for index, width in enumerate(widths):
        sheet.column_dimensions[chr(65 + index)].width = width
    stream = io.BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=report_{datetime.now():%Y%m%d%H%M}.xlsx"},
    )


# ---------------- 报表自助分析 ----------------
# 可选维度：key -> (列名, 空值占位文案)；与 overview 的 by_template/by_signature/by_channel/by_group 口径一致
PIVOT_DIMENSIONS = {
    "template": ("模板", "未使用模板"),
    "signature": ("签名", "未应用签名"),
    "channel": ("通道", "平台默认通道"),
    "group": ("会员分组", "未分组"),
    "level": ("会员等级", "未知等级"),
    "day": ("日期", ""),
    "hour": ("时段", ""),
    "campaign": ("任务", "未知任务"),
}
# 可选指标：key -> 列名（rate 为百分比保留 1 位，cost 单位为元）
PIVOT_METRICS = {
    "total": "发送量",
    "success": "成功",
    "fail": "失败",
    "rate": "成功率(%)",
    "cost": "消费(元)",
}
PIVOT_SUCCESS_STATUSES = ("success", "delivered")


def _pivot_range(start: str, end: str) -> tuple[datetime, datetime]:
    """解析分析区间（含首尾两天），未传时默认近 30 天。"""
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        begin = datetime.strptime(start, "%Y-%m-%d") if start else today - timedelta(days=29)
        finish = (
            datetime.strptime(end, "%Y-%m-%d") + timedelta(days=1) if end else today + timedelta(days=1)
        )
    except ValueError:
        raise HTTPException(status_code=400, detail="日期格式不正确") from None
    if begin >= finish:
        raise HTTPException(status_code=400, detail="开始日期不能晚于结束日期")
    return begin, finish


def _pivot_columns(dimensions: list[str], metrics: list[str]) -> list[str]:
    return [PIVOT_DIMENSIONS[dim][0] for dim in dimensions] + [PIVOT_METRICS[m] for m in metrics]


@router.post("/reports/pivot")
def reports_pivot(
    payload: PivotIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """自助分析：按 1~2 个维度聚合发送量/成功/失败/成功率/消费，按发送量降序返回前 limit 组。"""
    _, enterprise = ctx
    dimensions = list(dict.fromkeys(payload.dimensions or []))
    if not dimensions:
        raise HTTPException(status_code=400, detail="请至少选择一个维度")
    if len(dimensions) > 2:
        raise HTTPException(status_code=400, detail="最多支持选择 2 个维度")
    unknown = [dim for dim in dimensions if dim not in PIVOT_DIMENSIONS]
    if unknown:
        raise HTTPException(status_code=400, detail=f"不支持的维度：{'、'.join(unknown)}")
    metrics = list(dict.fromkeys(payload.metrics or []))
    if not metrics:
        raise HTTPException(status_code=400, detail="请至少选择一个指标")
    unknown = [metric for metric in metrics if metric not in PIVOT_METRICS]
    if unknown:
        raise HTTPException(status_code=400, detail=f"不支持的指标：{'、'.join(unknown)}")
    limit = min(max(int(payload.limit or 20), 1), 100)
    begin, finish = _pivot_range(payload.start, payload.end)

    # 维度表达式与所需关联：模板/签名/通道/任务来自 Campaign（与 overview 一样用内连接），
    # 分组/等级来自 Member / MemberGroup（会员已删除或非会员号码归入占位文案）
    group_exprs = []
    join_campaign = join_member = join_group = False
    for dim in dimensions:
        if dim == "template":
            group_exprs.append(Campaign.template_id)
            join_campaign = True
        elif dim == "signature":
            group_exprs.append(Campaign.signature_text)
            join_campaign = True
        elif dim == "channel":
            group_exprs.append(Campaign.channel_id)
            join_campaign = True
        elif dim == "campaign":
            group_exprs.append(Campaign.id)
            join_campaign = True
        elif dim == "group":
            group_exprs.append(MemberGroup.name)
            join_member = join_group = True
        elif dim == "level":
            group_exprs.append(Member.level)
            join_member = True
        elif dim == "day":
            group_exprs.append(day_expr(SmsMessage.sent_at))
        else:  # hour
            group_exprs.append(func.extract("hour", SmsMessage.sent_at))

    total_expr = func.count(SmsMessage.id)
    success_expr = func.coalesce(
        func.sum(case((SmsMessage.status.in_(PIVOT_SUCCESS_STATUSES), 1), else_=0)), 0
    )
    cost_expr = func.coalesce(func.sum(SmsMessage.cost_cent), 0)

    def base_query(*columns):
        query = select(*columns).select_from(SmsMessage)
        if join_campaign:
            query = query.join(Campaign, SmsMessage.campaign_id == Campaign.id)
        if join_member:
            query = query.outerjoin(Member, Member.id == SmsMessage.member_id)
        if join_group:
            query = query.outerjoin(MemberGroup, MemberGroup.id == Member.group_id)
        return query.where(
            SmsMessage.enterprise_id == enterprise.id,
            SmsMessage.sent_at >= begin,
            SmsMessage.sent_at < finish,
        )

    rows = db.execute(
        base_query(*group_exprs, total_expr, success_expr, cost_expr)
        .group_by(*group_exprs)
        .order_by(total_expr.desc())
        .limit(limit)
    ).all()
    # 聚合组数（截断前），便于前端提示「共 N 组，展示前 M 组」
    total_rows = int(
        db.scalar(select(func.count()).select_from(base_query(*group_exprs).group_by(*group_exprs).subquery()))
        or 0
    )

    # 维度值 -> 中文名称：模板/通道/任务按主键映射，分组/等级/签名直接用原值
    labels: dict[str, dict] = {}
    if "template" in dimensions:
        labels["template"] = {
            item.id: item.title
            for item in db.scalars(select(SmsTemplate).where(SmsTemplate.enterprise_id == enterprise.id))
        }
    if "channel" in dimensions:
        labels["channel"] = {item.id: item.name for item in db.scalars(select(Channel))}
    if "campaign" in dimensions:
        labels["campaign"] = {
            item.id: item.title
            for item in db.scalars(select(Campaign).where(Campaign.enterprise_id == enterprise.id))
        }

    def dim_text(dim: str, raw) -> str:
        if dim == "day":
            return str(raw) if raw else ""
        if dim == "hour":
            return f"{int(raw):02d}:00" if raw is not None else ""
        if dim in ("signature", "group", "level"):
            return raw or PIVOT_DIMENSIONS[dim][1]
        name = labels.get(dim, {}).get(raw) if raw is not None else None
        return name or PIVOT_DIMENSIONS[dim][1]

    data = []
    for row in rows:
        values = [dim_text(dim, row[index]) for index, dim in enumerate(dimensions)]
        row_total = int(row[len(dimensions)] or 0)
        row_success = int(row[len(dimensions) + 1] or 0)
        row_cost = int(row[len(dimensions) + 2] or 0)
        for metric in metrics:
            if metric == "total":
                values.append(row_total)
            elif metric == "success":
                values.append(row_success)
            elif metric == "fail":
                values.append(row_total - row_success)
            elif metric == "rate":
                values.append(round(row_success / row_total * 100, 1) if row_total else 0)
            else:
                values.append(yuan(row_cost))
        data.append(values)

    return {
        "range": {
            "start": begin.strftime("%Y-%m-%d"),
            "end": (finish - timedelta(days=1)).strftime("%Y-%m-%d"),
        },
        "dimensions": dimensions,
        "metrics": metrics,
        "columns": _pivot_columns(dimensions, metrics),
        "rows": data,
        "total_rows": total_rows,
        "limit": limit,
    }


def _report_view_dict(item: ReportView) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "config": item.config or {},
        "created_by": item.created_by,
        "created_at": item.created_at.strftime("%Y-%m-%d %H:%M") if item.created_at else None,
    }


@router.get("/reports/views")
def list_report_views(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    items = db.scalars(
        select(ReportView)
        .where(ReportView.enterprise_id == enterprise.id)
        .order_by(ReportView.id.desc())
    ).all()
    return {"items": [_report_view_dict(item) for item in items]}


@router.post("/reports/views")
def create_report_view(
    payload: ReportViewIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    name = (payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="请填写视图名称")
    if len(name) > 60:
        raise HTTPException(status_code=400, detail="视图名称不能超过 60 个字符")
    item = ReportView(
        enterprise_id=enterprise.id,
        name=name,
        config=payload.config or {},
        created_by=user.username,
    )
    db.add(item)
    log(db, user, "保存报表分析视图", target=name, enterprise_id=enterprise.id)
    db.commit()
    return _report_view_dict(item)


@router.delete("/reports/views/{view_id}")
def delete_report_view(
    view_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = db.get(ReportView, view_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="分析视图不存在")
    name = item.name
    db.delete(item)
    log(db, user, "删除报表分析视图", target=name, enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}


def _auto_recharge_dict(enterprise: Enterprise) -> dict:
    return {
        "enabled": bool(enterprise.auto_recharge_enabled),
        "threshold": yuan(enterprise.auto_recharge_threshold_cent or 0),
        "amount": yuan(enterprise.auto_recharge_amount_cent or 0),
        "threshold_cent": enterprise.auto_recharge_threshold_cent or 0,
        "amount_cent": enterprise.auto_recharge_amount_cent or 0,
        "max_amount": 10000,
        "balance": yuan(enterprise.balance_cent),
    }


@router.get("/billing/auto-recharge")
def get_auto_recharge(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
):
    _, enterprise = ctx
    return _auto_recharge_dict(enterprise)


@router.put("/billing/auto-recharge")
def update_auto_recharge(
    payload: AutoRechargeIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """保存自动充值规则：单次充值金额 ≥ 触发阈值 ≥ 0，单次不超过 10000 元。"""
    user, enterprise = ctx
    threshold_cent = to_cent(payload.threshold)
    amount_cent = to_cent(payload.amount)
    if threshold_cent < 0 or amount_cent < 0:
        raise HTTPException(status_code=400, detail="阈值与充值金额不能为负数")
    if amount_cent < threshold_cent:
        raise HTTPException(status_code=400, detail="单次充值金额不能小于触发阈值")
    if amount_cent > 1_000_000:
        raise HTTPException(status_code=400, detail="单次自动充值金额不能超过 10000 元")
    if payload.enabled and amount_cent <= 0:
        raise HTTPException(status_code=400, detail="开启自动充值时需填写大于 0 的充值金额")
    enterprise.auto_recharge_enabled = payload.enabled
    enterprise.auto_recharge_threshold_cent = threshold_cent
    enterprise.auto_recharge_amount_cent = amount_cent
    log(
        db,
        user,
        "配置余额自动充值",
        detail=(
            f"{'开启' if payload.enabled else '关闭'}，余额低于 {yuan(threshold_cent)} 元时充值 "
            f"{yuan(amount_cent)} 元"
        ),
        enterprise_id=enterprise.id,
    )
    db.commit()
    return _auto_recharge_dict(enterprise)


# ---------------- 在线支付 ----------------
def _order_no() -> str:
    return f"PO{datetime.now():%Y%m%d%H%M%S}{random.randint(1000, 9999)}"


@router.get("/billing/payment-orders")
def list_payment_orders(
    page: int = 1,
    size: int = 20,
    status: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(PaymentOrder).where(PaymentOrder.enterprise_id == enterprise.id)
    if status:
        query = query.where(PaymentOrder.status == status)
    items, total, page, size = paginate(query.order_by(PaymentOrder.id.desc()), page, size, db)
    return {"items": [payment_order_dict(i) for i in items], "total": total, "page": page, "size": size}


@router.post("/billing/payment-orders")
def create_payment_order(
    payload: PaymentOrderIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    if get_setting(db, "payment_enabled") != "1":
        raise HTTPException(status_code=400, detail="平台暂未开放在线支付，请使用线下转账充值")
    amount_cent = to_cent(payload.amount)
    if amount_cent <= 0:
        raise HTTPException(status_code=400, detail="支付金额必须大于 0")
    if amount_cent > 10_000_000:
        raise HTTPException(status_code=400, detail="单笔支付金额过大，请联系客户经理")
    order = PaymentOrder(
        enterprise_id=enterprise.id,
        order_no=_order_no(),
        amount_cent=amount_cent,
        method=payload.method or "支付宝",
        status="pending",
    )
    db.add(order)
    log(db, user, "创建在线支付订单", detail=f"{yuan(amount_cent)} 元", enterprise_id=enterprise.id)
    db.commit()
    return payment_order_dict(order)


@router.post("/billing/payment-orders/{order_id}/pay")
def pay_payment_order(
    order_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """模拟支付网关回调：支付成功后自动入账并写充值流水。"""
    user, enterprise = ctx
    order = db.get(PaymentOrder, order_id)
    if not order or order.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="支付订单不存在")
    if order.status != "pending":
        raise HTTPException(status_code=400, detail="该订单已支付或已取消")
    add_transaction(
        db,
        enterprise,
        "recharge",
        order.amount_cent,
        remark=f"在线支付充值（{order.method}）订单号 {order.order_no}",
        operator="在线支付",
    )
    order.status = "paid"
    order.paid_at = now()
    log(
        db,
        user,
        "在线支付充值到账",
        target=order.order_no,
        detail=f"{yuan(order.amount_cent)} 元",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return payment_order_dict(order)


@router.post("/billing/payment-orders/{order_id}/cancel")
def cancel_payment_order(
    order_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    order = db.get(PaymentOrder, order_id)
    if not order or order.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="支付订单不存在")
    if order.status != "pending":
        raise HTTPException(status_code=400, detail="该订单已支付或已取消")
    order.status = "canceled"
    log(db, user, "取消在线支付订单", target=order.order_no, enterprise_id=enterprise.id)
    db.commit()
    return payment_order_dict(order)


@router.get("/billing/statement")
def export_statement(
    month: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """按月导出对账单（资金流水 + 充值/消费汇总）。"""
    _, enterprise = ctx
    try:
        start = datetime.strptime(month, "%Y-%m")
    except ValueError:
        start = now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    next_month = (start.replace(day=28) + timedelta(days=4)).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    items = db.scalars(
        select(Transaction)
        .where(
            Transaction.enterprise_id == enterprise.id,
            Transaction.created_at >= start,
            Transaction.created_at < next_month,
        )
        .order_by(Transaction.id)
    ).all()

    recharge = sum(i.amount_cent for i in items if i.amount_cent > 0)
    consume = abs(sum(i.amount_cent for i in items if i.type == "consume"))
    period = f"{start:%Y-%m}"

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "充值对账单"
    sheet.append([f"{enterprise.name} 短信充值对账单"])
    sheet["A1"].font = Font(bold=True, size=14)
    sheet.append([f"账期：{period}", f"生成时间：{now():%Y-%m-%d %H:%M}"])
    sheet.append([f"当期充值：{yuan(recharge)} 元", f"当期消费：{yuan(consume)} 元", f"当前余额：{yuan(enterprise.balance_cent)} 元"])
    sheet.append([])
    headers = ["流水号", "类型", "金额(元)", "变动后余额(元)", "说明", "操作人", "时间"]
    sheet.append(headers)
    for cell in sheet[5]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="EAF3FF")
    type_names = {"recharge": "充值", "consume": "消费", "adjust": "调账", "refund": "退款"}
    for item in items:
        sheet.append(
            [
                item.id,
                type_names.get(item.type, item.type),
                round(item.amount_cent / 100, 2),
                round(item.balance_after / 100, 2),
                item.remark,
                item.operator,
                fmt(item.created_at),
            ]
        )
    for index, width in enumerate([10, 10, 12, 16, 46, 12, 20]):
        sheet.column_dimensions[chr(65 + index)].width = width

    stream = io.BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename=statement_{period}.xlsx"
        },
    )

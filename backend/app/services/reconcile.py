"""数据对账：只读校验任务成本、消费流水、企业余额、充值订单与套餐的一致性。

约束：
1. 全部比较金额使用「分」（int），不引入浮点误差；
2. 只输出问题列表并落库报告，不修改任何业务数据（发现问题由人工核查处理）；
3. 余额校验依赖期初基线配置（settings 表 reconcile_balance_base_{企业ID}，单位：分），
   未配置的企业直接跳过并在结果中标注 skipped，避免历史库误报。
"""

import logging
import time
from datetime import timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..db import now
from ..models import (
    Campaign,
    Enterprise,
    EnterprisePackage,
    PaymentOrder,
    ReconcileReport,
    Setting,
    SmsMessage,
    Transaction,
)
from ..utils import yuan
from .alerts import send_alert
from .settings import set_setting

logger = logging.getLogger("sms.reconcile")

# 对账窗口：任务成本与消费流水只回溯最近 90 天，避免全表扫描拖慢每天的对账任务
WINDOW_DAYS = 90
# 期初余额基线配置项前缀，值为该企业某一时点的期初余额（分）
BALANCE_BASE_PREFIX = "reconcile_balance_base_"
# details 中「跳过校验」的类型标记，不计入问题数
SKIPPED = "skipped"
# 已支付订单中需要核对入账凭据的支付方式：auto 自动充值 / package 套餐购买
ORDER_METHODS = ("auto", "package")


def _issue(type_: str, entity: str, expected: int, actual: int, message: str) -> dict:
    """构造一条问题记录，diff = 实际值 - 期望值（单位：分，状态类问题为 0/1 标记）。"""
    return {
        "type": type_,
        "entity": entity,
        "expected": int(expected),
        "actual": int(actual),
        "diff": int(actual) - int(expected),
        "message": message,
    }


def check_campaign_cost(db: Session) -> tuple[int, list[dict]]:
    """任务成本：已结束任务的 total_cost_cent 与明细 cost_cent 合计应一致。"""
    since = now() - timedelta(days=WINDOW_DAYS)
    rows = db.execute(
        select(
            Campaign.id,
            Campaign.title,
            Campaign.total_cost_cent,
            func.coalesce(func.sum(SmsMessage.cost_cent), 0),
        )
        .join(SmsMessage, SmsMessage.campaign_id == Campaign.id, isouter=True)
        .where(
            Campaign.status == "finished",
            or_(
                Campaign.finished_at >= since,
                and_(Campaign.finished_at.is_(None), Campaign.created_at >= since),
            ),
        )
        .group_by(Campaign.id)
        .order_by(Campaign.id)
    ).all()
    checked = 0
    issues: list[dict] = []
    for campaign_id, title, total_cost, message_cost in rows:
        checked += 1
        expected = int(message_cost or 0)
        actual = int(total_cost or 0)
        if expected != actual:
            issues.append(
                _issue(
                    "campaign_cost",
                    f"任务#{campaign_id} {title}",
                    expected,
                    actual,
                    f"任务总成本与短信明细成本合计不一致，差额 {yuan(actual - expected)} 元",
                )
            )
    return checked, issues


def check_consume_flow(db: Session) -> tuple[int, list[dict]]:
    """消费流水：任务下成功短信的成本合计应与该任务的 consume 流水金额（绝对值）一致。

    只核对已结束任务：流水在任务完成时统一写入，未结束任务尚未结算，参与比较会误报。
    """
    since = now() - timedelta(days=WINDOW_DAYS)
    rows = db.execute(
        select(Campaign.id, Campaign.title, func.coalesce(func.sum(SmsMessage.cost_cent), 0))
        .join(SmsMessage, SmsMessage.campaign_id == Campaign.id)
        .where(
            Campaign.status == "finished",
            SmsMessage.status.in_(["success", "delivered"]),
            SmsMessage.sent_at >= since,
        )
        .group_by(Campaign.id)
        .order_by(Campaign.id)
    ).all()
    checked = 0
    issues: list[dict] = []
    for campaign_id, title, message_cost in rows:
        checked += 1
        expected = int(message_cost or 0)
        flow_cent = int(
            db.scalar(
                select(func.coalesce(func.sum(Transaction.amount_cent), 0)).where(
                    Transaction.campaign_id == campaign_id,
                    Transaction.type == "consume",
                )
            )
            or 0
        )
        actual = abs(flow_cent)
        if expected != actual:
            issues.append(
                _issue(
                    "consume_flow",
                    f"任务#{campaign_id} {title}",
                    expected,
                    actual,
                    f"短信明细成本与消费流水金额不一致，差额 {yuan(actual - expected)} 元",
                )
            )
    return checked, issues


def check_balance(db: Session) -> tuple[int, list[dict]]:
    """余额变动：企业余额应等于「全部流水合计 + 期初余额基线」。"""
    checked = 0
    issues: list[dict] = []
    enterprises = db.scalars(select(Enterprise).order_by(Enterprise.id)).all()
    for enterprise in enterprises:
        key = f"{BALANCE_BASE_PREFIX}{enterprise.id}"
        row = db.get(Setting, key)
        raw = (row.value if row else "").strip()
        if not raw or not raw.lstrip("-").isdigit():
            # 缺少期初基线无法推导应有余额，跳过该企业并标注，避免误报
            issues.append(
                _issue(
                    SKIPPED,
                    f"企业#{enterprise.id} {enterprise.name}",
                    0,
                    0,
                    f"未配置期初基线 {key}，已跳过余额校验",
                )
            )
            continue
        flow_cent = int(
            db.scalar(
                select(func.coalesce(func.sum(Transaction.amount_cent), 0)).where(
                    Transaction.enterprise_id == enterprise.id
                )
            )
            or 0
        )
        checked += 1
        expected = int(raw) + flow_cent
        actual = int(enterprise.balance_cent or 0)
        if expected != actual:
            issues.append(
                _issue(
                    "balance",
                    f"企业#{enterprise.id} {enterprise.name}",
                    expected,
                    actual,
                    f"余额与流水合计+期初基线不一致，差额 {yuan(actual - expected)} 元",
                )
            )
    return checked, issues


def balance_baselines(db: Session, enterprise_id: int | None = None) -> list[dict]:
    """计算各企业期初基线：基线 = 当前余额 − 该企业全部流水合计（单位：分）。

    基线代表「全部流水发生之前」的余额；写入后 check_balance 即可用
    「基线 + 流水合计 = 当前余额」判断余额是否被绕过流水直接改动。
    """
    query = select(Enterprise).order_by(Enterprise.id)
    if enterprise_id is not None:
        query = query.where(Enterprise.id == enterprise_id)
    rows: list[dict] = []
    for enterprise in db.scalars(query).all():
        key = f"{BALANCE_BASE_PREFIX}{enterprise.id}"
        setting = db.get(Setting, key)
        raw = (setting.value if setting else "").strip()
        stored = int(raw) if raw and raw.lstrip("-").isdigit() else None
        tx_sum = int(
            db.scalar(
                select(func.coalesce(func.sum(Transaction.amount_cent), 0)).where(
                    Transaction.enterprise_id == enterprise.id
                )
            )
            or 0
        )
        balance = int(enterprise.balance_cent or 0)
        rows.append(
            {
                "enterprise_id": enterprise.id,
                "name": enterprise.name,
                "balance": balance,
                "tx_sum": tx_sum,
                "baseline": balance - tx_sum,
                "stored": stored,
                "configured": stored is not None,
            }
        )
    return rows


def write_balance_baselines(db: Session, enterprise_id: int | None = None) -> list[dict]:
    """按「当前余额 − 流水合计」写入期初基线，返回逐企业结果（不提交事务，由调用方 commit）。"""
    rows = balance_baselines(db, enterprise_id)
    for row in rows:
        set_setting(db, f"{BALANCE_BASE_PREFIX}{row['enterprise_id']}", str(row["baseline"]))
        row["stored"] = row["baseline"]
        row["configured"] = True
    return rows


def check_orders(db: Session) -> tuple[int, list[dict]]:
    """订单：已支付的自动充值 / 套餐订单必须有对应的充值流水或套餐记录。"""
    orders = db.scalars(
        select(PaymentOrder)
        .where(PaymentOrder.status == "paid", PaymentOrder.method.in_(ORDER_METHODS))
        .order_by(PaymentOrder.id)
    ).all()
    checked = 0
    issues: list[dict] = []
    for order in orders:
        checked += 1
        entity = f"订单 {order.order_no}"
        if order.method == "auto":
            matched = (
                db.scalar(
                    select(func.count(Transaction.id)).where(
                        Transaction.enterprise_id == order.enterprise_id,
                        Transaction.type == "recharge",
                        Transaction.amount_cent == order.amount_cent,
                        Transaction.remark.like(f"%{order.order_no}%"),
                    )
                )
                or 0
            )
            if not matched:
                issues.append(
                    _issue(
                        "order",
                        entity,
                        order.amount_cent,
                        0,
                        f"自动充值订单缺少 {yuan(order.amount_cent)} 元的充值流水（备注应包含订单号）",
                    )
                )
            continue
        # 套餐订单的备注形如「购买短信套餐：套餐名」，按金额 + 套餐名匹配已购套餐记录
        name = (order.remark or "").split("：", 1)[-1].strip()
        query = select(func.count(EnterprisePackage.id)).where(
            EnterprisePackage.enterprise_id == order.enterprise_id,
            EnterprisePackage.price_cent == order.amount_cent,
        )
        if name:
            query = query.where(EnterprisePackage.package_name == name)
        if not (db.scalar(query) or 0):
            issues.append(
                _issue(
                    "order",
                    entity,
                    order.amount_cent,
                    0,
                    f"套餐订单缺少对应套餐记录（{yuan(order.amount_cent)} 元"
                    + (f"，套餐 {name}" if name else "")
                    + "）",
                )
            )
    return checked, issues


def check_packages(db: Session) -> tuple[int, list[dict]]:
    """套餐：已用条数不得超过总量；状态为 active 但已过期的套餐应标记为 expired。"""
    items = db.scalars(select(EnterprisePackage).order_by(EnterprisePackage.id)).all()
    current = now()
    checked = 0
    issues: list[dict] = []
    for item in items:
        checked += 1
        entity = f"套餐#{item.id} {item.package_name}"
        total = int(item.total or 0)
        used = int(item.used or 0)
        if used > total:
            issues.append(
                _issue(
                    "package_used",
                    entity,
                    total,
                    used,
                    f"已用条数超过套餐总量，超出 {used - total} 条",
                )
            )
        if item.status == "active" and item.expire_at and item.expire_at <= current:
            issues.append(
                _issue(
                    "package_expired",
                    entity,
                    0,
                    1,
                    f"套餐已于 {item.expire_at:%Y-%m-%d %H:%M} 过期，状态仍为 active，应标记为 expired",
                )
            )
    return checked, issues


def run_reconcile(db: Session) -> dict:
    """执行全部校验并返回统计与问题明细（只读，不修改业务数据）。"""
    started = time.perf_counter()
    checked = 0
    details: list[dict] = []
    for checker in (
        check_campaign_cost,
        check_consume_flow,
        check_balance,
        check_orders,
        check_packages,
    ):
        item_checked, item_issues = checker(db)
        checked += item_checked
        details.extend(item_issues)
    details.sort(key=lambda row: (row["type"], row["entity"]))
    skipped = sum(1 for row in details if row["type"] == SKIPPED)
    return {
        "checked": checked,
        "issues": len(details) - skipped,
        "skipped": skipped,
        "details": details,
        "duration_ms": int((time.perf_counter() - started) * 1000),
    }


def run_and_save(db: Session) -> ReconcileReport:
    """对账并落库报告；发现问题时生成一条 warning 告警，方便运维跟进。"""
    result = run_reconcile(db)
    report = ReconcileReport(
        checked=result["checked"],
        issues=result["issues"],
        details=result["details"],
        duration_ms=result["duration_ms"],
    )
    db.add(report)
    db.flush()
    if result["issues"] > 0:
        samples = "；".join(
            f"{row['type']} {row['entity']}"
            for row in result["details"]
            if row["type"] != SKIPPED
        )[:300]
        extra = f"，另有 {result['skipped']} 家企业因缺少期初基线跳过余额校验" if result["skipped"] else ""
        send_alert(
            db,
            "warning",
            "数据对账发现问题",
            f"本次对账校验 {result['checked']} 项，发现 {result['issues']} 个问题（耗时 "
            f"{result['duration_ms']}ms）：{samples}{extra}。请到「数据对账」页面查看明细。",
            source="system",
        )
    logger.info(
        "数据对账完成：校验 %s 项，问题 %s 个，跳过 %s 家企业，耗时 %sms",
        result["checked"],
        result["issues"],
        result["skipped"],
        result["duration_ms"],
    )
    return report


def report_dict(report: ReconcileReport) -> dict:
    """报告转为接口结构；skipped 为 details 中因缺基线被跳过的企业数。"""
    details = list(report.details or [])
    return {
        "id": report.id,
        "created_at": report.created_at.strftime("%Y-%m-%d %H:%M:%S") if report.created_at else "",
        "checked": report.checked or 0,
        "issues": report.issues or 0,
        "skipped": sum(1 for row in details if row.get("type") == SKIPPED),
        "duration_ms": report.duration_ms or 0,
        "details": details,
    }

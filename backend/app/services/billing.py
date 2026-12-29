from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import now
from ..models import Enterprise, EnterprisePackage, Transaction
from ..utils import yuan


def add_transaction(
    db: Session,
    enterprise: Enterprise,
    type_: str,
    amount_cent: int,
    remark: str,
    operator: str = "",
    campaign_id: int | None = None,
) -> Transaction:
    """写资金流水并同步企业余额，amount_cent 为负表示扣费。"""
    enterprise.balance_cent += amount_cent
    tx = Transaction(
        enterprise_id=enterprise.id,
        type=type_,
        amount_cent=amount_cent,
        balance_after=enterprise.balance_cent,
        remark=remark,
        operator=operator,
        campaign_id=campaign_id,
    )
    db.add(tx)
    db.flush()
    return tx


def describe(type_: str, amount_cent: int) -> str:
    names = {"recharge": "充值", "consume": "短信消费", "adjust": "调账", "refund": "退款"}
    return f"{names.get(type_, type_)} {yuan(abs(amount_cent))} 元"


def pick_active_package(db: Session, enterprise_id: int) -> EnterprisePackage | None:
    """取当前可消耗的套餐：有效期内且未用尽，快到期优先消耗。"""
    return db.scalar(
        select(EnterprisePackage)
        .where(
            EnterprisePackage.enterprise_id == enterprise_id,
            EnterprisePackage.status == "active",
            EnterprisePackage.used < EnterprisePackage.total,
            EnterprisePackage.expire_at > now(),
        )
        .order_by(EnterprisePackage.expire_at, EnterprisePackage.id)
        .limit(1)
    )

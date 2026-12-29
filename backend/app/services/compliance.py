from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Member, OptOut, SmsMessage
from ..utils import is_valid_phone, normalize_phone
from .settings import get_setting


def freq_limit_hours(db: Session) -> int:
    """同号码频控窗口（小时），0 表示关闭。"""
    try:
        return max(0, int(get_setting(db, "freq_limit_hours", "24")))
    except ValueError:
        return 24


def blacklist_phones(db: Session, enterprise_id: int) -> set[str]:
    phones = set(
        db.scalars(select(OptOut.phone).where(OptOut.enterprise_id == enterprise_id)).all()
    )
    phones.update(
        db.scalars(
            select(Member.phone).where(
                Member.enterprise_id == enterprise_id,
                Member.status == "blacklist",
                Member.deleted_at.is_(None),
            )
        ).all()
    )
    return phones


def add_opt_outs(
    db: Session,
    enterprise_id: int,
    phones: list[str],
    reason: str = "",
    source: str = "manual",
) -> int:
    existing = set(
        db.scalars(select(OptOut.phone).where(OptOut.enterprise_id == enterprise_id)).all()
    )
    created = 0
    for raw in phones:
        phone = normalize_phone(raw)
        if not is_valid_phone(phone) or phone in existing:
            continue
        db.add(
            OptOut(
                enterprise_id=enterprise_id,
                phone=phone,
                reason=reason[:100],
                source=source,
            )
        )
        existing.add(phone)
        created += 1
    if created:
        db.query(Member).filter(
            Member.enterprise_id == enterprise_id,
            Member.phone.in_(existing),
            Member.deleted_at.is_(None),
        ).update({Member.status: "blacklist"}, synchronize_session=False)
    return created


def remove_opt_out(db: Session, enterprise_id: int, phone: str) -> bool:
    row = db.scalar(
        select(OptOut).where(OptOut.enterprise_id == enterprise_id, OptOut.phone == phone)
    )
    if not row:
        return False
    db.delete(row)
    db.query(Member).filter(
        Member.enterprise_id == enterprise_id,
        Member.phone == phone,
        Member.status == "blacklist",
        Member.deleted_at.is_(None),
    ).update({Member.status: "normal"}, synchronize_session=False)
    return True


def recently_sent_phones(db: Session, enterprise_id: int, hours: int) -> set[str]:
    """指定时间窗口内已成功发送（含已送达）的号码。"""
    if hours <= 0:
        return set()
    since = datetime.now().replace(microsecond=0) - timedelta(hours=hours)
    return set(
        db.scalars(
            select(SmsMessage.phone).where(
                SmsMessage.enterprise_id == enterprise_id,
                SmsMessage.status.in_(["success", "delivered"]),
                SmsMessage.sent_at.is_not(None),
                SmsMessage.sent_at >= since,
            )
        ).all()
    )

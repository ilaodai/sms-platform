from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import ApiCallLog, OperationLog, SmsMessage
from .settings import int_setting

# 只清理已终态的短信明细，待发送/发送中的记录必须保留
FINISHED_STATUS = ("success", "delivered", "failed")


def retention_days(db: Session) -> dict:
    return {
        "message_days": int_setting(db, "message_retention_days", 180),
        "api_log_days": int_setting(db, "api_log_retention_days", 90),
        "operation_days": int_setting(db, "operation_log_retention_days", 180),
    }


def _cutoff(days: int) -> datetime:
    return datetime.now().replace(microsecond=0) - timedelta(days=max(days, 1))


def expired_counts(db: Session) -> dict:
    """统计按当前保留策略可清理的记录数，供管理端清理前确认。"""
    days = retention_days(db)
    messages = 0
    if days["message_days"] > 0:
        messages = db.scalar(
            select(func.count(SmsMessage.id)).where(
                SmsMessage.sent_at < _cutoff(days["message_days"]),
                SmsMessage.status.in_(FINISHED_STATUS),
            )
        ) or 0
    api_logs = 0
    if days["api_log_days"] > 0:
        api_logs = db.scalar(
            select(func.count(ApiCallLog.id)).where(
                ApiCallLog.created_at < _cutoff(days["api_log_days"])
            )
        ) or 0
    operation_logs = 0
    if days["operation_days"] > 0:
        operation_logs = db.scalar(
            select(func.count(OperationLog.id)).where(
                OperationLog.created_at < _cutoff(days["operation_days"])
            )
        ) or 0
    return {"messages": messages, "api_logs": api_logs, "operation_logs": operation_logs}


def total_counts(db: Session) -> dict:
    return {
        "messages": db.scalar(select(func.count(SmsMessage.id))) or 0,
        "api_logs": db.scalar(select(func.count(ApiCallLog.id))) or 0,
        "operation_logs": db.scalar(select(func.count(OperationLog.id))) or 0,
    }


def cleanup_history(db: Session) -> dict:
    """按保留天数删除历史数据，返回各表删除条数，由调用方统一 commit。"""
    days = retention_days(db)
    messages = 0
    if days["message_days"] > 0:
        messages = (
            db.query(SmsMessage)
            .filter(
                SmsMessage.sent_at < _cutoff(days["message_days"]),
                SmsMessage.status.in_(FINISHED_STATUS),
            )
            .delete(synchronize_session=False)
        )
    api_logs = 0
    if days["api_log_days"] > 0:
        api_logs = (
            db.query(ApiCallLog)
            .filter(ApiCallLog.created_at < _cutoff(days["api_log_days"]))
            .delete(synchronize_session=False)
        )
    operation_logs = 0
    if days["operation_days"] > 0:
        operation_logs = (
            db.query(OperationLog)
            .filter(OperationLog.created_at < _cutoff(days["operation_days"]))
            .delete(synchronize_session=False)
        )
    return {"messages": messages, "api_logs": api_logs, "operation_logs": operation_logs}

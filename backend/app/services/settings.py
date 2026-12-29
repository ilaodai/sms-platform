from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Setting

DEFAULTS = {
    "platform_name": "云信通短信平台",
    "audit_required": "1",
    # 群发任务审核层级：1 单级审核 / 2 两级审核（初审 + 终审）
    "audit_levels": "1",
    "register_enabled": "1",
    "default_price_cent": "5",
    "notice": "请规范使用短信服务，营销类短信仅可发送给已授权的会员。",
    "service_phone": "400-800-1234",
    "freq_limit_hours": "24",
    "balance_alert_cent": "10000",
    # 套餐/余额到期提醒：提前天数与提醒渠道（逗号分隔，station/email/wecom/dingtalk）
    "reminder_days": "7",
    "reminder_channels": "station",
    "payment_enabled": "1",
    "inbound_token": "change-me-inbound-token",
    # 发送可靠性
    "auto_retry_enabled": "1",
    "auto_retry_max": "3",
    "auto_retry_interval": "60",
    # 发送窗口（勿扰时段）
    "send_window_enabled": "0",
    "send_window_start": "08:00",
    "send_window_end": "21:00",
    "workdays_only": "0",
    # 数据维护（天数 0 表示永久保留）
    "message_retention_days": "180",
    "api_log_retention_days": "90",
    "operation_log_retention_days": "180",
    "auto_cleanup_enabled": "1",
    # 登录与访问安全
    "login_captcha_enabled": "1",
    "login_captcha_after": "3",
    "admin_ip_whitelist": "",
    # 平台告警与运维通知
    "alert_enabled": "1",
    "alert_webhook_url": "",
    # 邮件通知通道（SMTP）
    "email_enabled": "0",
    "smtp_host": "",
    "smtp_port": "465",
    "smtp_user": "",
    "smtp_password": "",
    "smtp_from": "",
    "smtp_ssl": "1",
    "alert_email": "",
    # 机器人通知通道（企业微信 / 钉钉）
    "wecom_webhook_url": "",
    "dingtalk_webhook_url": "",
    "dingtalk_secret": "",
    # 工单 SLA：各优先级（紧急 / 普通 / 低）的首次响应与解决时限（小时）
    "sla_first_hours_urgent": "1",
    "sla_first_hours_normal": "2",
    "sla_first_hours_low": "8",
    "sla_resolve_hours_urgent": "4",
    "sla_resolve_hours_normal": "24",
    "sla_resolve_hours_low": "48",
}

# 工单优先级（low/normal/high）到 SLA 设置项后缀（low/normal/urgent）的映射
SLA_PRIORITY_KEYS = {"high": "urgent", "normal": "normal", "low": "low"}
# 默认值：紧急 1/4、普通 2/24、低 8/48（响应 / 解决，单位小时）
SLA_DEFAULT_HOURS = {
    "urgent": (1, 4),
    "normal": (2, 24),
    "low": (8, 48),
}
# SLA 时限允许的范围（小时）
SLA_MIN_HOURS = 1
SLA_MAX_HOURS = 720


def get_setting(db: Session, key: str, default: str | None = None) -> str:
    row = db.get(Setting, key)
    if row:
        return row.value
    return default if default is not None else DEFAULTS.get(key, "")


def all_settings(db: Session) -> dict:
    data = dict(DEFAULTS)
    for row in db.scalars(select(Setting)).all():
        data[row.key] = row.value
    return data


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(Setting, key)
    if row:
        row.value = value
    else:
        db.add(Setting(key=key, value=value))


def is_audit_required(db: Session) -> bool:
    return get_setting(db, "audit_required") == "1"


def audit_levels(db: Session) -> int:
    """审核层级数：仅支持 1 级或 2 级，非法配置回落为 1 级。"""
    try:
        levels = int(get_setting(db, "audit_levels", "1"))
    except ValueError:
        return 1
    return levels if levels in (1, 2) else 1


def default_price_cent(db: Session) -> int:
    try:
        return int(get_setting(db, "default_price_cent", "5"))
    except ValueError:
        return 5


def balance_alert_cent(db: Session) -> int:
    try:
        return int(get_setting(db, "balance_alert_cent", "10000"))
    except ValueError:
        return 10000


def int_setting(db: Session, key: str, default: int) -> int:
    try:
        return int(get_setting(db, key, str(default)))
    except ValueError:
        return default


def sla_hours(db: Session, priority: str) -> tuple[int, int]:
    """按工单优先级返回 (首次响应小时数, 解决小时数)，配置非法时回落默认值。"""
    key = SLA_PRIORITY_KEYS.get(priority or "", "normal")
    first_default, resolve_default = SLA_DEFAULT_HOURS[key]

    def _clamp(value: str, default: int) -> int:
        try:
            hours = int(str(value).strip())
        except ValueError:
            return default
        return hours if SLA_MIN_HOURS <= hours <= SLA_MAX_HOURS else default

    first = _clamp(get_setting(db, f"sla_first_hours_{key}", str(first_default)), first_default)
    resolve = _clamp(
        get_setting(db, f"sla_resolve_hours_{key}", str(resolve_default)), resolve_default
    )
    return first, resolve


def _parse_hm(text: str, fallback: tuple[int, int]) -> tuple[int, int]:
    try:
        hour, minute = str(text).strip().split(":")
        hour, minute = int(hour), int(minute)
    except (ValueError, AttributeError):
        return fallback
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return fallback
    return hour, minute


def send_window_status(db: Session) -> tuple[bool, str]:
    """返回 (当前是否允许发送, 不允许时的原因)。未启用发送窗口时恒为允许。"""
    if get_setting(db, "send_window_enabled") != "1":
        return True, ""
    current = datetime.now()
    if get_setting(db, "workdays_only") == "1" and current.weekday() >= 5:
        return False, "仅工作日发送，当前处于周末免打扰时段"
    start = _parse_hm(get_setting(db, "send_window_start", "08:00"), (8, 0))
    end = _parse_hm(get_setting(db, "send_window_end", "21:00"), (21, 0))
    minutes = current.hour * 60 + current.minute
    start_minutes, end_minutes = start[0] * 60 + start[1], end[0] * 60 + end[1]
    if start_minutes <= end_minutes:
        allowed = start_minutes <= minutes <= end_minutes
    else:  # 跨零点时段，如 22:00-06:00
        allowed = minutes >= start_minutes or minutes <= end_minutes
    if allowed:
        return True, ""
    span = f"{start[0]:02d}:{start[1]:02d}-{end[0]:02d}:{end[1]:02d}"
    return False, f"当前不在允许发送时段（{span}），任务将自动等待"

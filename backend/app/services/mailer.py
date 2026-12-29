"""邮件通知通道：按系统设置中的 SMTP 配置发送纯文本邮件（可附带附件）。

send_email 同步投递并返回是否成功；耗时场景（告警、报表、工单）统一用
queue_email 放到后台线程发送，避免阻塞业务流程。
"""

import logging
import smtplib
import threading
from email import encoders
from email.header import Header
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

from ..db import SessionLocal
from .settings import get_setting

logger = logging.getLogger("sms.mailer")

SMTP_TIMEOUT = 10
# 附件元组：(文件名, 二进制内容)
Attachment = tuple[str, bytes]


def _smtp_config(db) -> dict:
    """读取当前 SMTP 配置，端口非法时回退 465。"""
    try:
        port = int(get_setting(db, "smtp_port", "465") or 465)
    except ValueError:
        port = 465
    return {
        "enabled": get_setting(db, "email_enabled") == "1",
        "host": (get_setting(db, "smtp_host", "") or "").strip(),
        "port": port,
        "user": (get_setting(db, "smtp_user", "") or "").strip(),
        "password": get_setting(db, "smtp_password", "") or "",
        "sender": (get_setting(db, "smtp_from", "") or "").strip(),
        "ssl": get_setting(db, "smtp_ssl", "1") == "1",
    }


def _build_message(subject: str, content: str, attachments: list[Attachment] | None) -> MIMEText | MIMEMultipart:
    """组装邮件：无附件时保持纯文本（与历史邮件结构一致），有附件时用 multipart/mixed。"""
    if not attachments:
        return MIMEText(content or "", "plain", "utf-8")
    message = MIMEMultipart()
    message.attach(MIMEText(content or "", "plain", "utf-8"))
    for filename, payload in attachments:
        subtype = "vnd.openxmlformats-officedocument.spreadsheetml.sheet" if filename.endswith(
            ".xlsx"
        ) else "octet-stream"
        part = MIMEBase("application", subtype)
        part.set_payload(payload)
        encoders.encode_base64(part)
        # 中文文件名按 RFC 2231 编码，避免客户端显示乱码
        part.add_header("Content-Disposition", "attachment", filename=("utf-8", "", filename))
        message.attach(part)
    return message


def send_email_result(
    to: str,
    subject: str,
    content: str,
    attachments: list[Attachment] | None = None,
) -> tuple[bool, str]:
    """真实投递邮件，返回 (是否成功, 结果说明)。

    attachments 为 [(文件名, 二进制内容)]，为空时发送纯文本邮件（保持原有调用兼容）。
    未启用邮件或未配置 SMTP 时直接返回失败，并记录 skipped 日志。
    """
    recipient = (to or "").strip()
    if not recipient:
        logger.info("邮件发送 skipped：收件人为空")
        return False, "收件人为空"
    with SessionLocal() as db:
        config = _smtp_config(db)
    if not config["enabled"]:
        logger.info("邮件发送 skipped：邮件通道未启用（收件人 %s）", recipient)
        return False, "邮件通道未启用"
    if not config["host"] or not (config["sender"] or config["user"]):
        logger.info("邮件发送 skipped：SMTP 主机或发件人未配置（收件人 %s）", recipient)
        return False, "SMTP 主机或发件人未配置"

    sender = config["sender"] or config["user"]
    message = _build_message(subject, content, attachments)
    message["Subject"] = Header(subject or "平台通知", "utf-8")
    message["From"] = formataddr((str(Header("云信通短信平台", "utf-8")), sender))
    message["To"] = recipient
    try:
        if config["ssl"]:
            client = smtplib.SMTP_SSL(config["host"], config["port"], timeout=SMTP_TIMEOUT)
        else:
            client = smtplib.SMTP(config["host"], config["port"], timeout=SMTP_TIMEOUT)
        try:
            if config["user"] and config["password"]:
                client.login(config["user"], config["password"])
            client.sendmail(sender, [recipient], message.as_string())
        finally:
            try:
                client.quit()
            except Exception:  # noqa: BLE001  连接已断开时忽略
                pass
    except Exception as exc:  # noqa: BLE001
        logger.warning("邮件发送失败 %s：%s", recipient, exc)
        return False, f"{type(exc).__name__}: {exc}"
    size = sum(len(payload) for _, payload in attachments or [])
    logger.info("邮件发送成功 %s：%s（附件 %s 个，%s 字节）", recipient, subject, len(attachments or []), size)
    return True, "发送成功"


def send_email(
    to: str,
    subject: str,
    content: str,
    attachments: list[Attachment] | None = None,
) -> bool:
    """发送邮件并返回是否成功（失败原因见日志）。"""
    return send_email_result(to, subject, content, attachments)[0]


def queue_email(
    to: str,
    subject: str,
    content: str,
    attachments: list[Attachment] | None = None,
) -> None:
    """后台线程发送邮件，失败只记录日志，不影响调用方事务。"""
    threading.Thread(
        target=send_email,
        args=(to, subject, content, attachments),
        daemon=True,
    ).start()

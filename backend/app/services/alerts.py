"""平台告警与运维通知。

两条互不影响的推送链路，都不会阻塞业务请求：
1. send_alert：告警落库（alert_logs）+ 系统设置里配置的 Webhook / 企业微信 / 钉钉；
2. push_alert：把告警推送到**环境变量配置的外部通道**（Webhook / SMTP 邮件），
   供运维在不在系统里时也能收到服务器与通道异常（上线自检见 /api/admin/alerts/channels-test）。
"""

import json
import logging
import os
import smtplib
import threading
import time
import urllib.error
import urllib.request
from email.message import EmailMessage
from functools import partial

from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import AlertLog
from .mailer import queue_email
from .notify_channels import send_dingtalk, send_wecom
from .notify_templates import render_scene
from .settings import get_setting

logger = logging.getLogger("sms.alerts")

PUSH_TIMEOUT = 5

# ---------------- 外部告警通道（环境变量配置） ----------------
# 单次推送超时（秒）与失败重试次数：超时时间必须短，避免后台线程堆积
ALERT_TIMEOUT = 5
ALERT_RETRY = 1
ALERT_RETRY_DELAY = 0.5
# 支持的外部 Webhook 类型：钉钉 / 企业微信 / 飞书 / 通用
WEBHOOK_TYPES = ("dingtalk", "wecom", "feishu", "generic")
# 告警级别中文名，直接写进邮件标题与消息正文
LEVEL_LABELS = {"info": "通知", "warning": "警告", "critical": "严重"}
# SMTP 加密方式按端口自动选择：465/994 走 SSL，其余端口（587/25/2525）走 STARTTLS
SMTP_SSL_PORTS = (465, 994)
# 真值写法，ALERT_ENABLED 支持 1/true/yes/on
_TRUTHY = ("1", "true", "yes", "on")


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def alert_config() -> dict:
    """读取外部告警配置。

    每次调用实时读取环境变量（不缓存）：运维改完配置重启即生效，测试也方便注入。
    """
    webhook_type = (_env("ALERT_WEBHOOK_TYPE") or "generic").lower()
    if webhook_type not in WEBHOOK_TYPES:
        webhook_type = "generic"
    try:
        smtp_port = int(_env("ALERT_SMTP_PORT") or 465)
    except ValueError:
        smtp_port = 465
    return {
        # 总开关默认关闭：没显式打开时一个包都不会发出去
        "enabled": _env("ALERT_ENABLED").lower() in _TRUTHY,
        "webhook_url": _env("ALERT_WEBHOOK_URL"),
        "webhook_type": webhook_type,
        "smtp_host": _env("ALERT_SMTP_HOST"),
        "smtp_port": smtp_port,
        "smtp_user": _env("ALERT_SMTP_USER"),
        "smtp_password": os.getenv("ALERT_SMTP_PASSWORD") or "",
        "smtp_from": _env("ALERT_SMTP_FROM"),
        # 收件人逗号分隔，兼容中文逗号
        "smtp_to": [
            item.strip()
            for item in _env("ALERT_SMTP_TO").replace("，", ",").split(",")
            if item.strip()
        ],
    }


def _alert_text(level: str, title: str, content: str, extra: dict | None = None) -> str:
    """统一的消息正文：级别 + 标题 + 正文 + 附加字段（来源、时间等）。"""
    lines = [
        f"【平台告警·{LEVEL_LABELS.get(level, level)}】{title or '未命名告警'}",
        content or "",
    ]
    for key, value in (extra or {}).items():
        if value not in (None, ""):
            lines.append(f"{key}：{value}")
    return "\n".join(line for line in lines if line)


def build_webhook_payload(
    webhook_type: str, level: str, title: str, content: str, extra: dict | None = None
) -> dict:
    """按各家机器人的消息体格式组装请求体。

    钉钉与企业微信一致（msgtype=text）；飞书（msg_type=text）；generic 直接发业务字段。
    """
    if webhook_type in ("dingtalk", "wecom"):
        return {"msgtype": "text", "text": {"content": _alert_text(level, title, content, extra)}}
    if webhook_type == "feishu":
        return {"msg_type": "text", "content": {"text": _alert_text(level, title, content, extra)}}
    return {"level": level, "title": title or "", "content": content or ""}


def _post_json(url: str, payload: dict) -> tuple[bool, str]:
    """POST 一条 JSON，网络异常与非 2xx 都返回失败（不抛异常）。"""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "YunXinTong-Alert/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=ALERT_TIMEOUT) as response:
            status = response.status
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001  超时 / DNS / 连接拒绝等一律按失败处理
        logger.warning("外部告警 Webhook 推送失败 %s：%s", url, exc)
        return False, f"{type(exc).__name__}: {exc}"
    if not 200 <= status < 300:
        return False, f"HTTP {status}"
    return True, f"HTTP {status}"


def send_webhook_alert(
    level: str, title: str, content: str, extra: dict | None = None
) -> tuple[bool, str]:
    """按 ALERT_WEBHOOK_URL / ALERT_WEBHOOK_TYPE 推送一条告警，失败重试 1 次。"""
    config = alert_config()
    url = config["webhook_url"]
    kind = config["webhook_type"]
    if not url:
        return False, "未配置"
    payload = build_webhook_payload(kind, level, title, content, extra)
    detail = ""
    for attempt in range(ALERT_RETRY + 1):
        ok, detail = _post_json(url, payload)
        if ok:
            return True, f"{kind} {detail}"
        if attempt < ALERT_RETRY:
            logger.info("外部告警 Webhook 第 %s 次推送失败（%s），%.1f 秒后重试", attempt + 1, detail, ALERT_RETRY_DELAY)
            time.sleep(ALERT_RETRY_DELAY)
    logger.warning("外部告警 Webhook 推送失败（已重试 %s 次）：%s", ALERT_RETRY, detail)
    return False, detail


def send_email_alert(
    level: str, title: str, content: str, extra: dict | None = None
) -> tuple[bool, str]:
    """按 ALERT_SMTP_* 推送一条告警邮件；未配置时返回失败原因，异常只记日志。"""
    config = alert_config()
    recipients = config["smtp_to"]
    if not config["smtp_host"] or not recipients:
        return False, "未配置"
    sender = config["smtp_from"] or config["smtp_user"]
    if not sender:
        return False, "未配置发件人（ALERT_SMTP_FROM 或 ALERT_SMTP_USER）"

    message = EmailMessage()
    message["Subject"] = f"【平台告警·{LEVEL_LABELS.get(level, level)}】{title or '未命名告警'}"
    message["From"] = sender
    message["To"] = ", ".join(recipients)
    message.set_content(_alert_text(level, title, content, extra))

    host, port = config["smtp_host"], config["smtp_port"]
    try:
        # 加密方式按端口自动选择：465/994 走 SSL，其余端口先建明文连接再 STARTTLS
        if port in SMTP_SSL_PORTS:
            client = smtplib.SMTP_SSL(host, port, timeout=ALERT_TIMEOUT)
        else:
            client = smtplib.SMTP(host, port, timeout=ALERT_TIMEOUT)
        try:
            if port not in SMTP_SSL_PORTS:
                try:
                    client.starttls()
                except smtplib.SMTPException:
                    # 服务端不支持 STARTTLS（内网中继常见）：继续用明文投递，不阻断告警
                    logger.info("告警 SMTP 服务端不支持 STARTTLS，改用明文投递")
            if config["smtp_user"] and config["smtp_password"]:
                client.login(config["smtp_user"], config["smtp_password"])
            client.send_message(message)
        finally:
            try:
                client.quit()
            except Exception:  # noqa: BLE001  连接已被服务端断开时忽略
                pass
    except Exception as exc:  # noqa: BLE001
        logger.warning("外部告警邮件发送失败 %s:%s：%s", host, port, exc)
        return False, f"{type(exc).__name__}: {exc}"
    return True, f"已发送 {len(recipients)} 个收件人"


def deliver_alert(
    level: str, title: str, content: str, extra: dict | None = None
) -> dict[str, dict]:
    """同步推送一条告警并返回各通道结果（上线自检接口用，业务代码请用 push_alert）。

    返回：{通道名: {"status": sent/failed/skipped, "detail": 说明}}
    """
    config = alert_config()
    results: dict[str, dict] = {}
    if not config["enabled"]:
        return {"enabled": {"status": "skipped", "detail": "总开关未开启（ALERT_ENABLED）"}}

    if config["webhook_url"]:
        webhook_ok, webhook_detail = send_webhook_alert(level, title, content, extra)
        results["webhook"] = {
            "status": "sent" if webhook_ok else "failed",
            "type": config["webhook_type"],
            "detail": webhook_detail,
        }
    else:
        results["webhook"] = {"status": "skipped", "type": config["webhook_type"], "detail": "未配置"}

    if config["smtp_host"] and config["smtp_to"]:
        email_ok, email_detail = send_email_alert(level, title, content, extra)
        results["email"] = {
            "status": "sent" if email_ok else "failed",
            "type": f"smtp:{config['smtp_port']}",
            "detail": email_detail,
        }
    else:
        results["email"] = {"status": "skipped", "type": "smtp", "detail": "未配置"}
    return results


def push_alert(level: str, title: str, content: str, extra: dict | None = None) -> None:
    """把一条告警异步推送到外部通道（Webhook / 邮件）。

    由告警落库点（send_alert）调用：
    - 总开关关闭，或 Webhook / 邮件一个都没配时直接静默返回，不建线程；
    - 推送放在 daemon 线程执行，业务请求不会被网络耗时拖住；
    - 任何异常只写日志，绝不向上抛。
    """
    config = alert_config()
    if not config["enabled"] or not (config["webhook_url"] or (config["smtp_host"] and config["smtp_to"])):
        return

    def worker() -> None:
        try:
            results = deliver_alert(level, title, content, extra)
            logger.info("外部告警推送完成：%s | %s", title, results)
        except Exception:  # noqa: BLE001  后台线程内异常必须吞掉，否则会污染调用方日志
            logger.warning("外部告警推送异常：%s", title, exc_info=True)

    threading.Thread(target=worker, daemon=True).start()


def _save_result(alert_id: int, status: str, response: str) -> None:
    """用独立会话回写推送结果，避免影响调用方事务。"""
    try:
        with SessionLocal() as db:
            item = None
            for _ in range(5):
                item = db.get(AlertLog, alert_id)
                if item:
                    break
                # 调用方事务可能尚未提交，结束本次只读事务后再重试
                db.rollback()
                time.sleep(0.2)
            if not item:
                return
            item.status = status
            item.response = (response or "")[:300]
            db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("告警推送结果回写失败")


def _push_webhook(url: str, payload: dict) -> tuple[bool, str]:
    """投递通用 Webhook（POST JSON），返回 (是否成功, 结果摘要)。"""
    try:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": "YunXinTong-Alert/1.0"},
        )
        with urllib.request.urlopen(request, timeout=PUSH_TIMEOUT) as resp:
            status = resp.status
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001
        logger.warning("告警 Webhook 推送失败 %s: %s", url, exc)
        return False, f"{type(exc).__name__}: {exc}"
    if not 200 <= status < 300:
        return False, f"HTTP {status}"
    return True, f"HTTP {status}"


def _push_channel(name: str, sender, results: dict) -> None:
    """在独立线程执行单个通道推送，结果写入共享字典。"""
    try:
        ok, detail = sender()
    except Exception as exc:  # noqa: BLE001
        logger.warning("告警通道 %s 推送异常：%s", name, exc)
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    results[name] = (ok, f"{name}{'成功' if ok else '失败'}" + (f"：{detail}" if detail else ""))


def _push_all(alert_id: int, tasks: list[tuple[str, object]]) -> None:
    """后台并行推送各通道，完成后把结果摘要回写到告警记录的 response。"""
    results: dict[str, tuple[bool, str]] = {}
    threads = [
        threading.Thread(target=_push_channel, args=(name, sender, results), daemon=True)
        for name, sender in tasks
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    summary = "；".join(results.get(name, (False, f"{name}未执行"))[1] for name, _ in tasks)
    ok = all(results.get(name, (False, ""))[0] for name, _ in tasks)
    _save_result(alert_id, "sent" if ok else "failed", summary)


def send_alert(db: Session, level: str, title: str, content: str, source: str = "system") -> AlertLog:
    """记录一条平台告警；开启告警后由后台线程并行推送已配置的通道。

    告警记录随调用方事务提交；推送结果由线程内的独立会话回写。
    配置了告警邮箱且启用邮件通道时，同步补发一封邮件。
    邮件主题/正文与企业微信、钉钉 markdown 内容按 alert 场景模板渲染，
    模板渲染异常时回退默认文案，不影响告警落库与推送。
    另外无论站内推送开关如何，都会把这条告警交给 push_alert 异步推到外部通道
    （ALERT_ENABLED 关闭或未配置通道时静默跳过），覆盖通道熔断、余额不足、备份失败、SLA 超时等来源。
    """
    item = AlertLog(level=level, source=source, title=(title or "")[:100], content=content or "")
    db.add(item)
    db.flush()  # 先取得主键，便于推送线程定位记录
    # 告警一落库就异步推外部通道：daemon 线程 + 内部吞异常，绝不阻塞或影响业务请求
    push_alert(level, item.title, item.content, extra={"source": source})
    alert_email = (get_setting(db, "alert_email", "") or "").strip()
    level_names = {"info": "通知", "warning": "警告", "critical": "严重"}
    time_text = item.created_at.strftime("%Y-%m-%d %H:%M:%S") if item.created_at else ""
    context = {
        "title": item.title,
        "content": item.content,
        "time": time_text,
        "enterprise": "平台",
    }
    if alert_email and get_setting(db, "email_enabled") == "1":
        subject, body = render_scene(
            db,
            "alert",
            "email",
            context,
            f"【平台告警·{level_names.get(level, level)}】{item.title}",
            f"{item.content}\n\n来源：{source}\n时间：{time_text}",
        )
        queue_email(alert_email, subject, body)
    if get_setting(db, "alert_enabled") != "1":
        return item
    payload = {
        "title": item.title,
        "content": item.content,
        "level": level,
        "source": source,
        "time": time_text,
    }
    tasks: list[tuple[str, object]] = []
    webhook_url = (get_setting(db, "alert_webhook_url", "") or "").strip()
    if webhook_url:
        tasks.append(("Webhook", lambda url=webhook_url: _push_webhook(url, payload)))
    wecom_url = (get_setting(db, "wecom_webhook_url", "") or "").strip()
    if wecom_url:
        wecom_subject, wecom_body = render_scene(
            db, "alert", "wecom", context, item.title, item.content
        )
        tasks.append(
            ("企业微信", partial(send_wecom, wecom_url, wecom_subject, wecom_body))
        )
    dingtalk_url = (get_setting(db, "dingtalk_webhook_url", "") or "").strip()
    if dingtalk_url:
        dingtalk_secret = get_setting(db, "dingtalk_secret", "") or ""
        dingtalk_subject, dingtalk_body = render_scene(
            db, "alert", "dingtalk", context, item.title, item.content
        )
        tasks.append(
            (
                "钉钉",
                partial(
                    send_dingtalk,
                    dingtalk_url,
                    dingtalk_secret,
                    dingtalk_subject,
                    dingtalk_body,
                ),
            )
        )
    if not tasks:
        return item
    threading.Thread(target=_push_all, args=(item.id, tasks), daemon=True).start()
    return item

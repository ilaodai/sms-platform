"""平台告警与运维通知：写入告警记录，并按配置异步推送 Webhook / 企业微信 / 钉钉。"""

import json
import logging
import threading
import time
import urllib.error
import urllib.request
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
    """
    item = AlertLog(level=level, source=source, title=(title or "")[:100], content=content or "")
    db.add(item)
    db.flush()  # 先取得主键，便于推送线程定位记录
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

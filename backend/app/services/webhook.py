import hashlib
import hmac
import json
import logging
import time
import urllib.error
import urllib.request

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ApiKey

logger = logging.getLogger("sms.webhook")


def send_webhook(url: str, secret: str, payload: dict, timeout: int = 5) -> tuple[bool, str]:
    """同步投递一条 Webhook，返回是否成功与失败原因。"""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    timestamp = str(int(time.time()))
    signature = hmac.new(
        (secret or "").encode("utf-8"), f"{timestamp}.".encode("utf-8") + body, hashlib.sha256
    ).hexdigest()
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Sms-Timestamp": timestamp,
            "X-Sms-Signature": signature,
            "User-Agent": "YunXinTong-Webhook/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if 200 <= response.status < 300:
                return True, "ok"
            return False, f"HTTP {response.status}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001
        logger.warning("Webhook 投递失败 %s: %s", url, exc)
        return False, str(exc)[:180]


def dispatch(
    background_tasks,
    db: Session,
    enterprise_id: int,
    event: str,
    data: dict,
) -> int:
    """向企业已配置回调地址的启用密钥异步推送事件。"""
    keys = db.scalars(
        select(ApiKey).where(
            ApiKey.enterprise_id == enterprise_id,
            ApiKey.status == "enabled",
            ApiKey.webhook_url != "",
        )
    ).all()
    payload = {"event": event, "sent_at": time.strftime("%Y-%m-%d %H:%M:%S"), **data}
    for key in keys:
        background_tasks.add_task(send_webhook, key.webhook_url, key.secret_key, payload)
    return len(keys)

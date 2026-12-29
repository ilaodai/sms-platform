"""企业微信 / 钉钉机器人通知通道。

send_wecom / send_dingtalk 用后台线程执行 urllib POST，最多等待 5 秒，
统一返回 (是否成功, 结果摘要)；未配置机器人地址时返回 (False, "未配置")，
推送失败仅记录日志，不影响调用方的业务事务。
"""

import base64
import hashlib
import hmac
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

logger = logging.getLogger("sms.notify")

PUSH_TIMEOUT = 5


def _post(url: str, payload: dict) -> tuple[bool, str]:
    """POST JSON 到机器人地址，按企业微信 / 钉钉统一的 errcode 字段判断结果。"""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "YunXinTong-Notify/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=PUSH_TIMEOUT) as response:
            status = response.status
            text = response.read(2000).decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001
        logger.warning("机器人通知推送失败 %s: %s", url, exc)
        return False, f"{type(exc).__name__}: {exc}"
    if not 200 <= status < 300:
        return False, f"HTTP {status}"
    try:
        data = json.loads(text) if text else {}
    except ValueError:
        data = {}
    code = data.get("errcode") if isinstance(data, dict) else None
    if code not in (None, 0, "0"):
        return False, f"errcode {code}：{data.get('errmsg', '')}"
    return True, f"HTTP {status}"


def _deliver(url: str, payload: dict) -> tuple[bool, str]:
    """后台线程投递，最多等待 5 秒；超时按失败返回，避免阻塞调用方。"""
    result: list[tuple[bool, str]] = []

    def worker() -> None:
        result.append(_post(url, payload))

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join(PUSH_TIMEOUT + 1)
    if not result:
        return False, f"推送超时（{PUSH_TIMEOUT} 秒）"
    return result[0]


def _sign_url(webhook_url: str, secret: str) -> str:
    """钉钉加签：timestamp + HMAC-SHA256(secret) 后 base64 并 URL 编码拼接。"""
    secret = (secret or "").strip()
    if not secret:
        return webhook_url
    timestamp = str(round(time.time() * 1000))
    string_to_sign = f"{timestamp}\n{secret}"
    digest = hmac.new(
        secret.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha256
    ).digest()
    sign = urllib.parse.quote_plus(base64.b64encode(digest))
    separator = "&" if "?" in webhook_url else "?"
    return f"{webhook_url}{separator}timestamp={timestamp}&sign={sign}"


def send_wecom(webhook_url: str, title: str, content: str) -> tuple[bool, str]:
    """企业微信群机器人：markdown 消息，地址为空时返回 (False, "未配置")。"""
    url = (webhook_url or "").strip()
    if not url:
        return False, "未配置"
    payload = {
        "msgtype": "markdown",
        "markdown": {"content": f"**{title or '平台通知'}**\n{content or ''}"},
    }
    return _deliver(url, payload)


def send_dingtalk(webhook_url: str, secret: str, title: str, content: str) -> tuple[bool, str]:
    """钉钉群机器人：markdown 消息，配置加签密钥时自动拼接 timestamp 与 sign。"""
    url = (webhook_url or "").strip()
    if not url:
        return False, "未配置"
    payload = {
        "msgtype": "markdown",
        "markdown": {
            "title": title or "平台通知",
            "text": f"### {title or '平台通知'}\n{content or ''}",
        },
    }
    return _deliver(_sign_url(url, secret), payload)

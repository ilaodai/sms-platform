import hashlib
import hmac
import json
import time
from datetime import datetime, timezone

import httpx

from .base import BaseProvider, SendResult, field, register

HOST = "sms.tencentcloudapi.com"
SERVICE = "sms"
VERSION = "2021-01-11"


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


@register
class TencentProvider(BaseProvider):
    """腾讯云短信服务（TC3-HMAC-SHA256 签名）。"""

    code = "tencent"
    name = "腾讯云短信"
    description = "使用腾讯云 SendSms 接口发送，需配置短信应用 SdkAppId、审核通过的签名与模板（模板变量约定为 {1}）。"
    fields = [
        field("secret_id", "SecretId", "text"),
        field("secret_key", "SecretKey", "password"),
        field("sdk_app_id", "SdkAppId", "text", True, help="短信应用 ID，如 1400000000"),
        field("sign_name", "签名内容", "text", True),
        field("template_id", "模板 ID", "text", True),
        field("region", "地域", "text", False, default="ap-guangzhou"),
    ]

    async def send(self, phone: str, content: str, config: dict) -> SendResult:
        secret_id = config.get("secret_id") or ""
        secret_key = config.get("secret_key") or ""
        if not secret_id or not secret_key:
            return SendResult(False, error_code="CONFIG_ERROR", error_msg="未配置腾讯云 SecretId/SecretKey")
        app_id = str(config.get("sdk_app_id") or "")
        template_id = str(config.get("template_id") or "")
        sign_name = str(config.get("sign_name") or "")
        region = config.get("region") or "ap-guangzhou"

        payload = json.dumps(
            {
                "PhoneNumberSet": [f"+86{phone}"],
                "SmsSdkAppId": app_id,
                "SignName": sign_name,
                "TemplateId": template_id,
                "TemplateParamSet": [content],
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        timestamp = int(time.time())
        date = datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%d")
        canonical_request = "\n".join(
            [
                "POST",
                "/",
                "",
                "content-type:application/json; charset=utf-8",
                f"host:{HOST}",
                "x-tc-action:sendsms",
                "",
                "content-type;host;x-tc-action",
                hashlib.sha256(payload.encode()).hexdigest(),
            ]
        )
        scope = f"{date}/{SERVICE}/tc3_request"
        string_to_sign = "\n".join(
            ["TC3-HMAC-SHA256", str(timestamp), scope, hashlib.sha256(canonical_request.encode()).hexdigest()]
        )
        secret_date = _hmac(f"TC3{secret_key}".encode(), date)
        secret_service = _hmac(secret_date, SERVICE)
        secret_signing = _hmac(secret_service, "tc3_request")
        signature = hmac.new(secret_signing, string_to_sign.encode(), hashlib.sha256).hexdigest()
        authorization = (
            f"TC3-HMAC-SHA256 Credential={secret_id}/{scope}, "
            f"SignedHeaders=content-type;host;x-tc-action, Signature={signature}"
        )
        headers = {
            "Authorization": authorization,
            "Content-Type": "application/json; charset=utf-8",
            "Host": HOST,
            "X-TC-Action": "SendSms",
            "X-TC-Timestamp": str(timestamp),
            "X-TC-Version": VERSION,
            "X-TC-Region": region,
        }

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(f"https://{HOST}", content=payload, headers=headers)
            data = resp.json()
        except Exception as exc:  # noqa: BLE001
            return SendResult(False, error_code="NETWORK_ERROR", error_msg=f"请求腾讯云失败：{exc}")

        result = data.get("Response", {})
        if result.get("Error"):
            err = result["Error"]
            return SendResult(False, error_code=str(err.get("Code")), error_msg=str(err.get("Message"))[:180])
        status = (result.get("SendStatusSet") or [{}])[0]
        if str(status.get("Code")) == "Ok":
            return SendResult(True, provider_msg_id=str(status.get("SerialNo") or ""))
        return SendResult(
            False,
            error_code=str(status.get("Code") or "TENCENT_ERROR"),
            error_msg=str(status.get("Message") or "腾讯云返回失败")[:180],
        )

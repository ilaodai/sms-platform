import base64
import hashlib
import hmac
import json
import uuid
from datetime import datetime, timezone
from urllib.parse import quote

import httpx

from .base import BaseProvider, SendResult, field, register


def _pe(value: str) -> str:
    return quote(str(value), safe="~")


@register
class AliyunProvider(BaseProvider):
    """阿里云短信服务（dysmsapi 2017-05-25，RPC 签名）。"""

    code = "aliyun"
    name = "阿里云短信"
    description = "使用阿里云 SendSms 接口发送，需在阿里云控制台申请签名与模板，并把短信正文变量约定为 ${content}。"
    fields = [
        field("access_key_id", "AccessKeyId", "text"),
        field("access_key_secret", "AccessKeySecret", "password"),
        field("sign_name", "签名名称", "text", True, help="阿里云审核通过的签名，如：云信通"),
        field("template_code", "模板 CODE", "text", True, help="如 SMS_123456789，模板内容需包含 ${content} 变量"),
        field("region_id", "区域", "text", False, default="cn-hangzhou"),
    ]

    async def send(self, phone: str, content: str, config: dict) -> SendResult:
        key_id = config.get("access_key_id") or ""
        key_secret = config.get("access_key_secret") or ""
        if not key_id or not key_secret:
            return SendResult(False, error_code="CONFIG_ERROR", error_msg="未配置阿里云 AccessKey")
        params = {
            "AccessKeyId": key_id,
            "Action": "SendSms",
            "Format": "JSON",
            "PhoneNumbers": phone,
            "RegionId": config.get("region_id") or "cn-hangzhou",
            "SignName": config.get("sign_name") or "",
            "SignatureMethod": "HMAC-SHA1",
            "SignatureNonce": uuid.uuid4().hex,
            "SignatureVersion": "1.0",
            "TemplateCode": config.get("template_code") or "",
            "TemplateParam": json.dumps({"content": content}, ensure_ascii=False),
            "Timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "Version": "2017-05-25",
        }
        canonical = "&".join(f"{_pe(k)}={_pe(v)}" for k, v in sorted(params.items()))
        string_to_sign = f"GET&%2F&{_pe(canonical)}"
        digest = hmac.new(f"{key_secret}&".encode(), string_to_sign.encode(), hashlib.sha1).digest()
        signature = base64.b64encode(digest).decode()
        url = f"https://dysmsapi.aliyuncs.com/?Signature={_pe(signature)}&{canonical}"

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(url)
            data = resp.json()
        except Exception as exc:  # noqa: BLE001
            return SendResult(False, error_code="NETWORK_ERROR", error_msg=f"请求阿里云失败：{exc}")

        if str(data.get("Code")) == "OK":
            return SendResult(True, provider_msg_id=str(data.get("BizId") or ""))
        return SendResult(
            False,
            error_code=str(data.get("Code") or "ALIYUN_ERROR"),
            error_msg=str(data.get("Message") or "阿里云返回失败")[:180],
        )

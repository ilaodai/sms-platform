import json
import time
from urllib.parse import parse_qsl, urlencode

import httpx

from .base import BaseProvider, SendResult, field, register


def dig(data, path: str):
    """按 a.b.0.c 形式从 JSON 中取值。"""
    if not path:
        return data
    cur = data
    for part in path.split("."):
        if cur is None:
            return None
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


@register
class GenericHttpProvider(BaseProvider):
    """通用 HTTP 通道：按你的接口文档填写地址、参数与成功判定即可直接对接。"""

    code = "generic"
    name = "通用 HTTP 接口"
    description = "适配大多数国内短信服务商的 HTTP 接口，支持自定义请求体、请求头与返回值判定。"
    fields = [
        field("url", "接口地址", "text", True, placeholder="https://api.example.com/sms/send"),
        field("method", "请求方法", "select", False, default="POST", options=["POST", "GET"]),
        field("content_type", "请求体格式", "select", False, default="json", options=["json", "form"]),
        field("headers", "请求头(JSON)", "textarea", False, default='{"Content-Type": "application/json"}'),
        field(
            "body_template",
            "请求体模板",
            "textarea",
            True,
            default='{"mobile": "{phone}", "content": "{content}", "apikey": "{api_key}"}',
            help="可用变量：{phone} {content} {timestamp} {api_key}，以及下面自定义参数",
        ),
        field("success_path", "成功判定字段", "text", False, default="code", help="如 code 或 data.status"),
        field("success_value", "成功值", "text", False, default="0"),
        field("msg_id_path", "回执ID字段", "text", False, default="data.msgId"),
        field("error_msg_path", "错误信息字段", "text", False, default="msg"),
        field("api_key", "接口密钥", "password", False),
        field("timeout_ms", "超时(毫秒)", "number", False, default=10000),
    ]

    async def send(self, phone: str, content: str, config: dict) -> SendResult:
        url = (config.get("url") or "").strip()
        if not url:
            return SendResult(False, error_code="CONFIG_ERROR", error_msg="通道未配置接口地址")

        method = (config.get("method") or "POST").upper()
        content_type = config.get("content_type") or "json"
        timeout = int(config.get("timeout_ms") or 10000) / 1000
        api_key = config.get("api_key") or ""

        # JSON 模式下对内容做转义，避免引号破坏报文
        is_json = content_type == "json"
        escape = (lambda v: json.dumps(v, ensure_ascii=False)[1:-1]) if is_json else (lambda v: v)
        repl = {
            "{phone}": escape(phone),
            "{content}": escape(content),
            "{timestamp}": str(int(time.time())),
            "{api_key}": escape(api_key),
        }
        for key, value in config.items():
            if key not in ("url", "method", "content_type", "headers", "body_template"):
                repl[f"{{{key}}}"] = escape(str(value))

        body = str(config.get("body_template") or "")
        for key, value in repl.items():
            body = body.replace(key, str(value))

        headers: dict = {}
        raw_headers = config.get("headers") or ""
        if raw_headers:
            try:
                headers = json.loads(raw_headers) if isinstance(raw_headers, str) else dict(raw_headers)
                headers = {k: str(v) for k, v in headers.items()}
            except json.JSONDecodeError:
                return SendResult(False, error_code="CONFIG_ERROR", error_msg="请求头不是合法的 JSON")
        for key, value in list(headers.items()):
            for ph, pv in repl.items():
                value = value.replace(ph, pv)
            headers[key] = value

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                if method == "GET":
                    params = dict(parse_qsl(body, keep_blank_values=True))
                    resp = await client.get(url, params=params, headers=headers)
                elif is_json:
                    payload = json.loads(body) if body.strip() else {}
                    resp = await client.request(method, url, json=payload, headers=headers)
                else:
                    data = dict(parse_qsl(body, keep_blank_values=True))
                    resp = await client.request(method, url, data=data, headers=headers)
        except json.JSONDecodeError:
            return SendResult(False, error_code="CONFIG_ERROR", error_msg="请求体模板不是合法的 JSON")
        except httpx.HTTPError as exc:
            return SendResult(False, error_code="NETWORK_ERROR", error_msg=f"请求异常：{exc}")

        if resp.status_code >= 400:
            return SendResult(False, error_code=f"HTTP_{resp.status_code}", error_msg=resp.text[:180])

        try:
            data = resp.json()
        except ValueError:
            return SendResult(False, error_code="BAD_RESPONSE", error_msg=f"接口返回非 JSON：{resp.text[:150]}")

        actual = dig(data, config.get("success_path") or "")
        expected = str(config.get("success_value") or "0")
        if str(actual) != expected:
            msg = dig(data, config.get("error_msg_path") or "") or resp.text[:150]
            return SendResult(False, error_code=f"PROVIDER_{actual}", error_msg=str(msg)[:180])

        msg_id = dig(data, config.get("msg_id_path") or "") or ""
        return SendResult(True, provider_msg_id=str(msg_id))

"""漫道（mandao）短信通道适配器。

接口：POST {base_url}/api/send，请求体 JSON，鉴权头按 HMAC-SHA256 签名：

    Authorization: HMAC-SHA256 sn={sn},timestamp={ts},signature={sig}

签名算法（文档约定）：

    StringToSign = "post" + "&" + "/api/send" + "&" + payload + "&sn=" + sn + "&timestamp=" + ts
    signature    = base64(HMAC-SHA256(secret_key, StringToSign))

其中 timestamp 为东八区毫秒时间戳（yyyyMMddHHmmssfff），payload 为「请求消息体摘要信息，
按参数名称正序排序」——文档未给出精确序列化形式，这里默认实现为规范化 JSON
（sort_keys + 紧凑分隔符 + 保留中文），并可通过通道配置 payload_mode 切换为 urlencoded。
"""

import base64
import hashlib
import hmac
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx

from .base import BaseProvider, SendResult, field, register

logger = logging.getLogger("sms.provider.mandao")

# 东八区时区：签名时间戳必须按北京时间生成，避免服务器时区不同导致验签失败
SHANGHAI_TZ = timezone(timedelta(hours=8))
SEND_PATH = "/api/send"
BALANCE_PATH = "/api/balance"
TIMEOUT = 10

# 供应商返回 status 与中文描述的映射（文档「返回状态说明」章节）
STATUS_MESSAGES = {
    1: "成功",
    -4: "余额不足",
    -8: "流量控制",
    -10: "内容超长",
    -21: "IP 鉴权失败",
    -23: "账号不存在",
    -601: "序列号为空",
    -604: "手机号为空或错误",
    -605: "内容为空",
    -628: "签名校验错误",
    -999: "异常错误",
}


def timestamp_now(moment: datetime | None = None) -> str:
    """生成 yyyyMMddHHmmssfff（东八区毫秒），如 20261230123045123。"""
    current = moment or datetime.now(SHANGHAI_TZ)
    if current.tzinfo is not None:
        current = current.astimezone(SHANGHAI_TZ)
    return current.strftime("%Y%m%d%H%M%S") + f"{current.microsecond // 1000:03d}"


def canonical_payload(body: dict, mode: str = "canonical_json") -> str:
    """把请求体规整成签名用的 payload 摘要。

    文档只说明「请求消息体摘要信息，按参数名称正序排序」，这里按两种可行理解实现：
    - canonical_json（默认）：json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)，
      即参数名正序、无多余空白的规范 JSON；
    - urlencoded：参数名升序后 urllib.parse.urlencode 的查询串形式。
    供应商实际要求不同时，管理后台把 payload_mode 切换即可，无需改代码。
    """
    if mode == "urlencoded":
        items = [(str(key), "" if value is None else str(value)) for key, value in body.items()]
        return urlencode(sorted(items))
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def build_string_to_sign(
    payload: str, sn: str, timestamp: str, path: str = SEND_PATH, method: str = "post"
) -> str:
    """按文档拼接待签名字符串：method&path&payload&sn={sn}&timestamp={ts}。"""
    return f"{method}&{path}&{payload}&sn={sn}&timestamp={timestamp}"


def sign(secret_key: str, string_to_sign: str) -> str:
    """base64(HMAC-SHA256(secret_key, StringToSign))。"""
    digest = hmac.new(
        secret_key.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha256
    ).digest()
    return base64.b64encode(digest).decode()


def authorization_header(secret_key: str, sn: str, timestamp: str, payload: str) -> str:
    """组装鉴权头；注意 `HMAC-SHA256` 后必须有一个空格。"""
    signature = sign(secret_key, build_string_to_sign(payload, sn, timestamp))
    return f"HMAC-SHA256 sn={sn},timestamp={timestamp},signature={signature}"


def build_body(
    phone: str,
    content: str,
    config: dict,
    msgid: str | None = None,
    stime: str = "",
) -> dict:
    """构造请求体：空字段一律不序列化（msgfmt 空时按文档默认 15）。"""
    body: dict = {
        "content": content,
        "mobile": phone,
        "msgfmt": str(config.get("msgfmt") or "15"),
        "msgid": msgid or f"MD{uuid.uuid4().hex[:20]}",
    }
    # 扩展码与定时发送时间仅在配置/启用时携带
    ext = str(config.get("ext") or "").strip()
    if ext:
        body["ext"] = ext
    if stime:
        body["stime"] = stime
    return body


def parse_response(data) -> SendResult:
    """解析 {"status":1,"msg":"成功","result":"123456"} 形式的返回。"""
    if not isinstance(data, dict):
        return SendResult(False, error_code="BAD_RESPONSE", error_msg="通道返回格式不正确")
    raw_status = data.get("status")
    try:
        code = int(raw_status)
    except (TypeError, ValueError):
        code = None
    message = str(data.get("msg") or "")
    if code == 1:
        return SendResult(True, provider_msg_id=str(data.get("result") or ""))
    if code in STATUS_MESSAGES:
        return SendResult(
            False,
            error_code=f"MANDAO_{code}",
            error_msg=STATUS_MESSAGES[code] + (f"：{message}" if message else ""),
        )
    return SendResult(
        False,
        error_code=f"MANDAO_{raw_status}",
        error_msg=(message or "通道返回失败")[:180],
    )


@register
class MandaoProvider(BaseProvider):
    """漫道短信通道（HMAC-SHA256 签名，支持批量号码与定时发送）。"""

    code = "mandao"
    name = "漫道短信"
    description = (
        "对接漫道 /api/send 接口，按 HMAC-SHA256 签名鉴权；"
        "content 需自带前置签名（【签名】正文），多个号码用英文逗号分隔。"
    )
    # 漫道要求 content 自带【签名】前缀，由引擎在发送前按任务签名自动补回
    needs_signature_prefix = True
    fields = [
        field("sn", "账号 SN", "text", True, help="供应商提供的账号序列号"),
        field("secret_key", "密钥 SecretKey", "password", True, help="供应商提供的签名密钥，仅用于本地计算签名"),
        field(
            "base_url",
            "接口域名",
            "text",
            True,
            default="https://api.example.com",
            placeholder="https://api.example.com",
            help="填写供应商给的接口域名，不要带 /api/send 路径",
        ),
        field("msgfmt", "消息格式", "select", False, default="15", options=["15", "8"], help="留空默认 15"),
        field(
            "payload_mode",
            "签名摘要方式",
            "select",
            False,
            default="canonical_json",
            options=["canonical_json", "urlencoded"],
            help="canonical_json：参数名正序的规范 JSON；urlencoded：参数名升序的查询串",
        ),
        field("ext", "扩展码", "text", False, help="选填，供应商侧的扩展通道码"),
    ]

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        # transport 仅供测试注入 MockTransport，生产环境保持 None 走真实网络
        self.transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=TIMEOUT, transport=self.transport)

    @staticmethod
    def _base_url(config: dict) -> str:
        return str(config.get("base_url") or "").strip().rstrip("/")

    async def send(self, phone: str, content: str, config: dict) -> SendResult:
        sn = str(config.get("sn") or "").strip()
        secret_key = str(config.get("secret_key") or "").strip()
        base_url = self._base_url(config)
        if not sn or not secret_key or not base_url:
            return SendResult(
                False, error_code="CONFIG_ERROR", error_msg="漫道通道缺少 sn / secret_key / base_url 配置"
            )

        body = build_body(phone, content, config, stime=str(config.get("stime") or "").strip())
        payload = canonical_payload(body, str(config.get("payload_mode") or "canonical_json"))
        timestamp = timestamp_now()
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": authorization_header(secret_key, sn, timestamp, payload),
        }
        url = f"{base_url}{SEND_PATH}"

        try:
            async with self._client() as client:
                response = await client.post(
                    url,
                    content=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                    headers=headers,
                )
        except Exception as exc:  # noqa: BLE001  网络异常统一按通道级失败处理
            return SendResult(False, error_code="NETWORK_ERROR", error_msg=f"请求漫道接口失败：{exc}")

        if response.status_code != 200:
            return SendResult(
                False,
                error_code="NETWORK_ERROR",
                error_msg=f"漫道接口返回 HTTP {response.status_code}：{response.text[:150]}",
            )

        try:
            data = response.json()
        except ValueError:
            return SendResult(
                False, error_code="BAD_RESPONSE", error_msg=f"漫道接口返回非 JSON：{response.text[:150]}"
            )
        return parse_response(data)

    async def query_balance(self, config: dict) -> dict:
        """余额查询（文档第八节）：成功返回 {"balance":..., "raw":...}，失败返回 {"error": "..."}。"""
        sn = str(config.get("sn") or "").strip()
        secret_key = str(config.get("secret_key") or "").strip()
        base_url = self._base_url(config)
        if not sn or not secret_key or not base_url:
            return {"error": "漫道通道缺少 sn / secret_key / base_url 配置"}

        timestamp = timestamp_now()
        # 文档未给出余额接口的完整签名示例，这里沿用同一套签名算法，方法为 get、路径为 /api/balance
        string_to_sign = build_string_to_sign("", sn, timestamp, path=BALANCE_PATH, method="get")
        headers = {
            "Authorization": f"HMAC-SHA256 sn={sn},timestamp={timestamp},signature={sign(secret_key, string_to_sign)}"
        }
        try:
            async with self._client() as client:
                response = await client.get(f"{base_url}{BALANCE_PATH}", headers=headers)
            data = response.json()
        except Exception as exc:  # noqa: BLE001  余额查询失败不影响发送，只返回错误说明
            logger.warning("漫道余额查询失败：%s", exc)
            return {"error": f"余额查询失败：{exc}"}

        if response.status_code != 200:
            return {"error": f"余额查询返回 HTTP {response.status_code}"}
        if not isinstance(data, dict):
            return {"error": "余额查询返回格式不正确"}
        try:
            if int(data.get("status", 0)) != 1:
                return {"error": str(data.get("msg") or "余额查询失败")}
        except (TypeError, ValueError):
            return {"error": str(data.get("msg") or "余额查询失败")}
        balance = data.get("balance", data.get("result"))
        return {"balance": balance, "raw": data}

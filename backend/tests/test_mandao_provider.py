"""漫道通道适配器：签名算法、payload 规范化与响应解析。

签名断言全部按文档算法在用例内独立重算，不依赖被测算法的中间结果；
网络请求一律用 httpx.MockTransport 拦截，不发起真实请求。
"""

import asyncio
import base64
import hashlib
import hmac
import json
import re
from datetime import datetime, timezone

import httpx

from app.providers.mandao import (
    SHANGHAI_TZ,
    MandaoProvider,
    authorization_header,
    build_body,
    build_string_to_sign,
    canonical_payload,
    sign,
    timestamp_now,
)

SN = "SDK-TEST-0001"
SECRET = "9f1c1e0d5a6b4c7d8e9f001122334455"
TS = "20261230123045123"
PHONE = "13800138000,13900139000"
CONTENT = "【云信通】您的验证码是 1234，5 分钟内有效。"

CONFIG = {
    "sn": SN,
    "secret_key": SECRET,
    "base_url": "https://sms.example.com/",
    "msgfmt": "15",
    "payload_mode": "canonical_json",
}


def _expected_payload(body: dict) -> str:
    """按「参数名正序」的规范 JSON 重算 payload。"""
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _expected_signature(string_to_sign: str) -> str:
    digest = hmac.new(SECRET.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def _run_send(handler, config=None) -> tuple:
    """用 MockTransport 执行一次发送，返回 (结果, 捕获的请求)。"""
    captured: dict = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = request.headers
        captured["body"] = json.loads(request.content)
        return handler(request)

    provider = MandaoProvider(transport=httpx.MockTransport(_handler))
    result = asyncio.run(provider.send(PHONE, CONTENT, config or CONFIG))
    return result, captured


def test_string_to_sign_and_signature_match_document():
    """固定 sn / secret / timestamp / body：StringToSign 与签名结果与文档算法一致。"""
    body = {"content": CONTENT, "mobile": PHONE, "msgfmt": "15", "msgid": "MD20261230000001"}
    payload = _expected_payload(body)
    assert canonical_payload(body) == payload

    expected_sts = f"post&/api/send&{payload}&sn={SN}&timestamp={TS}"
    assert build_string_to_sign(payload, SN, TS) == expected_sts
    assert sign(SECRET, expected_sts) == _expected_signature(expected_sts)

    header = authorization_header(SECRET, SN, TS, payload)
    assert header == f"HMAC-SHA256 sn={SN},timestamp={TS},signature={_expected_signature(expected_sts)}"
    # HMAC-SHA256 之后必须有一个空格
    assert header.startswith("HMAC-SHA256 ")


def test_payload_mode_urlencoded_sorted_by_key():
    """payload_mode=urlencoded 时按参数名升序拼接查询串。"""
    body = {"content": "【签名】正文", "mobile": PHONE, "msgfmt": "15", "msgid": "ABC123"}
    assert canonical_payload(body, "urlencoded") == (
        "content=%E3%80%90%E7%AD%BE%E5%90%8D%E3%80%91%E6%AD%A3%E6%96%87"
        "&mobile=13800138000%2C13900139000&msgfmt=15&msgid=ABC123"
    )


def test_timestamp_is_shanghai_millisecond_format():
    """时间戳固定 17 位 yyyyMMddHHmmssfff，且按东八区计算。"""
    moment = datetime(2026, 12, 30, 12, 30, 45, 123000, tzinfo=timezone.utc)
    shanghai = moment.astimezone(SHANGHAI_TZ)
    assert timestamp_now(moment) == shanghai.strftime("%Y%m%d%H%M%S") + "123"
    assert re.fullmatch(r"\d{17}", timestamp_now())
    # UTC 04:30:45 等价于东八区 12:30:45
    assert timestamp_now(datetime(2026, 12, 30, 4, 30, 45, 0, tzinfo=timezone.utc)) == "20261230123045000"


def test_send_success_returns_provider_msg_id():
    """status=1 视为成功，result 作为 provider_msg_id；请求体与鉴权头自洽。"""
    result, captured = _run_send(lambda request: httpx.Response(200, json={"status": 1, "msg": "成功", "result": "123456"}))

    assert result.success is True
    assert result.provider_msg_id == "123456"
    assert result.error_code == ""

    body = captured["body"]
    assert captured["url"] == "https://sms.example.com/api/send"
    assert captured["headers"]["content-type"] == "application/json; charset=utf-8"
    assert body["content"] == CONTENT
    assert body["mobile"] == PHONE
    assert body["msgfmt"] == "15"
    # 定时发送以外不传 stime，空字段不序列化
    assert "stime" not in body
    assert "ext" not in body
    # msgid 为字母数字且不超过 30 位
    assert body["msgid"].isalnum() and len(body["msgid"]) <= 30

    authorization = captured["headers"]["authorization"]
    timestamp = authorization.split("timestamp=", 1)[1].split(",", 1)[0]
    assert re.fullmatch(r"\d{17}", timestamp)
    assert authorization == authorization_header(SECRET, SN, timestamp, _expected_payload(body))


def test_send_insufficient_balance_maps_to_error_code():
    """status=-4 映射成 MANDAO_-4 与中文描述。"""
    result, _ = _run_send(lambda request: httpx.Response(200, json={"status": -4, "msg": "余额不足"}))

    assert result.success is False
    assert result.error_code == "MANDAO_-4"
    assert "余额不足" in result.error_msg


def test_send_http_error_returns_network_error():
    """HTTP 非 200 返回 NETWORK_ERROR，并带上状态码便于排查。"""
    result, _ = _run_send(lambda request: httpx.Response(502, text="bad gateway"))

    assert result.success is False
    assert result.error_code == "NETWORK_ERROR"
    assert "502" in result.error_msg


def test_send_raises_network_error_on_transport_failure():
    """连接异常同样按 NETWORK_ERROR 返回，不向上抛异常。"""

    def _boom(request):
        raise httpx.ConnectError("connection refused", request=request)

    result, _ = _run_send(_boom)
    assert result.success is False
    assert result.error_code == "NETWORK_ERROR"
    assert "connection refused" in result.error_msg


def test_send_missing_config_returns_config_error():
    """缺少 sn / secret_key / base_url 时不发请求，直接返回配置错误。"""
    provider = MandaoProvider(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})))
    result = asyncio.run(provider.send(PHONE, CONTENT, {"sn": SN}))
    assert result.success is False
    assert result.error_code == "CONFIG_ERROR"


def test_query_balance_success_and_failure():
    """余额查询成功返回 balance/raw，失败返回 error 且不抛异常。"""
    provider = MandaoProvider(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"status": 1, "msg": "成功", "balance": "128.50"})
        )
    )
    data = asyncio.run(provider.query_balance(CONFIG))
    assert data["balance"] == "128.50"
    assert data["raw"]["status"] == 1

    failed = asyncio.run(MandaoProvider(transport=httpx.MockTransport(lambda request: httpx.Response(500))).query_balance(CONFIG))
    assert "error" in failed


def test_build_body_skips_empty_optional_fields():
    """请求体不序列化空字段：msgfmt 为空时补默认 15，ext / stime 为空则不出现。"""
    body = build_body(PHONE, CONTENT, {"msgfmt": "", "ext": ""})
    assert body["msgfmt"] == "15"
    assert set(body) == {"content", "mobile", "msgfmt", "msgid"}

    with_ext = build_body(PHONE, CONTENT, {"ext": "1001"}, stime="2026-12-31 09:00:00")
    assert with_ext["ext"] == "1001"
    assert with_ext["stime"] == "2026-12-31 09:00:00"

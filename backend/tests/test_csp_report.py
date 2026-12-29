"""CSP 违规上报：响应头 report-uri、两种上报格式、按 fingerprint 聚合、限流与突增告警。

每个用例开始前清空上报限流/突增窗口，并通过 X-Forwarded-For 使用独立来源 IP，
避免用例之间互相消耗同一窗口的配额。
"""

import hashlib
import json

import pytest
from sqlalchemy import select

from app.models import AlertLog, ClientError
from app.routers.csp_report import BURST_ALERT_THRESHOLD, REPORT_MAX_PER_MINUTE

REPORT_URL = "/api/csp-report"
CSP_IP = {"X-Forwarded-For": "203.0.113.9"}


@pytest.fixture(autouse=True)
def reset_csp_windows():
    """CSP 上报的限流与突增窗口是进程级状态，逐用例清空保证断言确定性。"""
    from app.routers import csp_report

    csp_report._ip_hits.clear()
    csp_report._burst_hits.clear()
    yield


def _send(client, report: dict, content_type: str = "application/csp-report"):
    """按浏览器上报的原始报文格式提交，content-type 可切换为 application/json。"""
    body = json.dumps({"csp-report": report}, ensure_ascii=False).encode("utf-8")
    return client.post(REPORT_URL, content=body, headers={"Content-Type": content_type, **CSP_IP})


def test_csp_header_contains_report_uri(client):
    """安全响应头中的 CSP 保留原有指令，并追加 report-uri 指向本地上报接口。"""
    csp = client.get("/api/health").headers["content-security-policy"]
    assert "report-uri /api/csp-report;" in csp
    for directive in (
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "connect-src 'self'",
        "object-src 'none'",
        "frame-ancestors 'self'",
    ):
        assert directive in csp


def test_csp_report_only_env_switch(client, monkeypatch):
    """CSP_REPORT_ONLY=1 时改用 Report-Only 头：只上报不拦截。"""
    monkeypatch.setenv("CSP_REPORT_ONLY", "1")
    headers = client.get("/api/health").headers
    assert "content-security-policy-report-only" in headers
    assert "content-security-policy" not in headers
    assert "report-uri /api/csp-report;" in headers["content-security-policy-report-only"]

    monkeypatch.setenv("CSP_REPORT_ONLY", "0")
    headers = client.get("/api/health").headers
    assert "content-security-policy" in headers
    assert "content-security-policy-report-only" not in headers


def test_csp_report_both_formats_aggregate(client, admin_token, auth_headers, db):
    """csp-report 包裹格式与扁平 JSON 都接收，同一违规按 fingerprint 聚合成一行。"""
    report = {
        "document-uri": "https://console.example.com/members-fuzz",
        "violated-directive": "script-src 'self'",
        "blocked-uri": "https://evil.example.com/x.js",
        "source-file": "https://console.example.com/assets/index.js",
        "line-number": 42,
    }
    assert _send(client, report).status_code == 204
    assert _send(client, report, "application/json").status_code == 204
    # 扁平 JSON（不带 csp-report 外层）同样兼容
    flat = client.post(
        REPORT_URL,
        content=json.dumps(report).encode("utf-8"),
        headers={"Content-Type": "application/json", **CSP_IP},
    )
    assert flat.status_code == 204

    message = "script-src 'self' 拦截 https://evil.example.com/x.js"
    page = "CSP: https://console.example.com/members-fuzz"
    fingerprint = hashlib.sha256(f"{message}{page}".encode()).hexdigest()

    db.expire_all()
    row = db.scalar(select(ClientError).where(ClientError.fingerprint == fingerprint))
    assert row is not None
    assert row.count == 3
    assert row.message == message
    assert row.page == page
    # 定位信息（来源文件与行号）复用 stack 字段保存
    assert "https://console.example.com/assets/index.js" in row.stack
    assert "42" in row.stack

    # 管理端列表可见该条记录，并带聚合后的次数
    listed = client.get(
        "/api/admin/client-errors",
        headers=auth_headers(admin_token),
        params={"keyword": "members-fuzz"},
    )
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert [item["fingerprint"] for item in items] == [fingerprint]
    assert items[0]["count"] == 3
    assert items[0]["page"] == page


def test_csp_report_missing_fields_fallback(client, db):
    """只上报 document-uri 时用兜底文案落库，不因缺字段报错。"""
    response = client.post(
        REPORT_URL,
        content=json.dumps({"csp-report": {"document-uri": "https://console.example.com/only-uri"}}).encode(),
        headers={"Content-Type": "application/csp-report", **CSP_IP},
    )
    assert response.status_code == 204
    db.expire_all()
    row = db.scalar(
        select(ClientError).where(ClientError.page == "CSP: https://console.example.com/only-uri")
    )
    assert row is not None
    assert row.message == "未知指令 拦截 未知资源"


def test_csp_report_rate_limit(client, db):
    """同 IP 每分钟最多 60 条：第 61 条仍返回 204，但不再落库。"""
    for index in range(REPORT_MAX_PER_MINUTE):
        response = _send(
            client,
            {
                "document-uri": f"https://limit.example.com/{index}",
                "violated-directive": "img-src",
                "blocked-uri": f"https://limit.example.com/{index}.png",
            },
        )
        assert response.status_code == 204

    over = _send(
        client,
        {
            "document-uri": "https://limit.example.com/over",
            "violated-directive": "img-src",
            "blocked-uri": "https://limit.example.com/over.png",
        },
    )
    assert over.status_code == 204
    db.expire_all()
    assert (
        db.scalar(select(ClientError).where(ClientError.page == "CSP: https://limit.example.com/over"))
        is None
    )


def test_csp_report_burst_alert(client, db):
    """同一 fingerprint 5 分钟内达到 5 次时告警一次，后续不再重复告警。"""
    report = {
        "document-uri": "https://burst.example.com/page",
        "violated-directive": "style-src 'self'",
        "blocked-uri": "https://burst.example.com/a.css",
    }
    for _ in range(BURST_ALERT_THRESHOLD - 1):
        assert _send(client, report).status_code == 204
    db.expire_all()
    assert db.scalar(select(AlertLog).where(AlertLog.title == "CSP 违规突增")) is None

    assert _send(client, report).status_code == 204
    db.expire_all()
    alerts = db.scalars(select(AlertLog).where(AlertLog.title == "CSP 违规突增")).all()
    assert len(alerts) == 1
    assert alerts[0].level == "warning"
    assert alerts[0].source == "system"
    assert "style-src 'self'" in alerts[0].content
    assert "https://burst.example.com/a.css" in alerts[0].content

    # 继续上报：计数仍在增长，但同一窗口内不再重复告警
    for _ in range(3):
        assert _send(client, report).status_code == 204
    db.expire_all()
    assert len(db.scalars(select(AlertLog).where(AlertLog.title == "CSP 违规突增")).all()) == 1


@pytest.mark.parametrize(
    "body,content_type",
    [
        (b"not-json", "application/csp-report"),
        (b"[1,2,3]", "application/json"),
        (b'"just-a-string"', "application/json"),
        (b'{"csp-report": "oops"}', "application/csp-report"),
        (b'{"csp-report": {"document-uri": ["x"], "blocked-uri": {"a": 1}}}', "application/csp-report"),
        (b"", "application/json"),
        (b"{\xff\xfe invalid utf-8", "application/csp-report"),
        (b"a" * 10240, "application/csp-report"),
    ],
)
def test_csp_report_malformed_payload_is_silent(client, body, content_type):
    """脏数据一律静默丢弃返回 204，不产生 500 也不回显输入。"""
    response = client.post(REPORT_URL, content=body, headers={"Content-Type": content_type, **CSP_IP})
    assert response.status_code == 204
    assert response.text == ""

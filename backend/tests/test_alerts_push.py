"""外部告警通道（app/services/alerts.py）回归测试。

覆盖：
- 四种 Webhook 类型（钉钉 / 企业微信 / 飞书 / generic）的消息体格式；
- 5xx、超时都不抛异常，只写日志，且 5xx 会按配置重试 1 次；
- 未配置 / 总开关关闭时静默跳过；
- 邮件通道按端口自动选择 SSL / STARTTLS，收件人逗号分隔；
- send_alert 落库后会把同一条告警推到外部通道，并校验自检接口。
"""

import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.services import alerts


class _Recorder:
    """本地临时 HTTP 服务：记录收到的 JSON 请求体，可配置响应码与延迟。"""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.status = 200
        self.delay = 0.0
        self.url = ""
        self.lock = threading.Lock()

    def handler_class(self):
        recorder = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802  标准库要求的方法名
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                with recorder.lock:
                    recorder.requests.append(json.loads(raw.decode("utf-8")))
                if recorder.delay:
                    time.sleep(recorder.delay)
                self.send_response(recorder.status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args):  # 屏蔽 http.server 打到 stderr 的访问日志
                return

        return Handler


@pytest.fixture(autouse=True)
def _direct_connection(monkeypatch):
    """直连本地临时服务：清掉代理变量，避免请求被环境里的代理带走。"""
    for name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        monkeypatch.delenv(name, raising=False)
    yield


@pytest.fixture
def webhook_server():
    recorder = _Recorder()
    server = ThreadingHTTPServer(("127.0.0.1", 0), recorder.handler_class())
    recorder.url = f"http://127.0.0.1:{server.server_address[1]}/alert"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield recorder
    finally:
        server.shutdown()
        server.server_close()


def _enable_webhook(monkeypatch, url: str, kind: str) -> None:
    monkeypatch.setenv("ALERT_ENABLED", "1")
    monkeypatch.setenv("ALERT_WEBHOOK_URL", url)
    monkeypatch.setenv("ALERT_WEBHOOK_TYPE", kind)


def test_webhook_payload_matches_each_vendor(webhook_server, monkeypatch):
    """钉钉 / 企业微信 msgtype=text，飞书 msg_type=text，generic 发原始业务字段。"""
    for kind in ("dingtalk", "wecom", "feishu", "generic"):
        _enable_webhook(monkeypatch, webhook_server.url, kind)
        webhook_server.requests.clear()
        ok, detail = alerts.send_webhook_alert(
            "critical", "通道自动熔断：阿里云主通道", "连续 5 次通道级失败", {"source": "channel"}
        )
        assert ok is True, f"{kind} 推送失败：{detail}"
        assert len(webhook_server.requests) == 1
        body = webhook_server.requests[0]
        if kind in ("dingtalk", "wecom"):
            assert set(body) == {"msgtype", "text"}
            assert body["msgtype"] == "text"
            assert "通道自动熔断：阿里云主通道" in body["text"]["content"]
            assert "连续 5 次通道级失败" in body["text"]["content"]
        elif kind == "feishu":
            assert set(body) == {"msg_type", "content"}
            assert body["msg_type"] == "text"
            assert "通道自动熔断：阿里云主通道" in body["content"]["text"]
        else:
            assert body == {
                "level": "critical",
                "title": "通道自动熔断：阿里云主通道",
                "content": "连续 5 次通道级失败",
            }


def test_webhook_500_retries_once_and_only_logs(webhook_server, monkeypatch, caplog):
    """接收端 500：重试 1 次后返回失败，不抛异常，只有告警日志。"""
    webhook_server.status = 500
    _enable_webhook(monkeypatch, webhook_server.url, "generic")
    monkeypatch.setattr(alerts, "ALERT_RETRY_DELAY", 0)
    with caplog.at_level(logging.WARNING, logger="sms.alerts"):
        ok, detail = alerts.send_webhook_alert("warning", "企业余额不足", "余额低于预警线")
    assert ok is False
    assert "500" in detail
    assert len(webhook_server.requests) == 2  # 首次 + 重试 1 次
    assert any("外部告警 Webhook 推送失败" in record.getMessage() for record in caplog.records)


def test_webhook_timeout_does_not_raise(webhook_server, monkeypatch, caplog):
    """接收端超时：按失败返回，不抛异常。"""
    webhook_server.delay = 0.6
    _enable_webhook(monkeypatch, webhook_server.url, "feishu")
    monkeypatch.setattr(alerts, "ALERT_TIMEOUT", 0.2)
    monkeypatch.setattr(alerts, "ALERT_RETRY_DELAY", 0)
    with caplog.at_level(logging.WARNING, logger="sms.alerts"):
        ok, detail = alerts.send_webhook_alert("critical", "数据库备份失败", "备份任务异常退出")
    assert ok is False
    assert "timeout" in detail.lower()
    assert any("外部告警 Webhook 推送失败" in record.getMessage() for record in caplog.records)


def test_unconfigured_or_disabled_channels_are_skipped(monkeypatch):
    """总开关关闭 / 什么都没配时静默跳过，不发任何请求。"""
    monkeypatch.delenv("ALERT_ENABLED", raising=False)
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "")
    results = alerts.deliver_alert("info", "测试告警", "忽略")
    assert results == {"enabled": {"status": "skipped", "detail": "总开关未开启（ALERT_ENABLED）"}}
    # push_alert 同样直接返回（不建线程、不发请求）
    assert alerts.push_alert("info", "测试告警", "忽略") is None

    monkeypatch.setenv("ALERT_ENABLED", "1")
    results = alerts.deliver_alert("info", "测试告警", "忽略")
    assert results["webhook"]["status"] == "skipped"
    assert results["email"]["status"] == "skipped"


class _FakeSMTP:
    """替身 SMTP 客户端：记录连接参数、STARTTLS 与发出的邮件。"""

    instances: list["_FakeSMTP"] = []
    use_ssl = False

    def __init__(self, host, port, timeout=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.started_tls = False
        self.messages = []
        _FakeSMTP.instances.append(self)

    def starttls(self):
        self.started_tls = True

    def login(self, user, password):
        self.credentials = (user, password)

    def send_message(self, message):
        self.messages.append(message)

    def quit(self):
        return


class _FakeSMTPSSL(_FakeSMTP):
    use_ssl = True


def test_email_alert_uses_ssl_on_465(monkeypatch):
    _FakeSMTP.instances = []
    monkeypatch.setenv("ALERT_ENABLED", "1")
    monkeypatch.setenv("ALERT_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("ALERT_SMTP_PORT", "465")
    monkeypatch.setenv("ALERT_SMTP_USER", "ops@example.com")
    monkeypatch.setenv("ALERT_SMTP_PASSWORD", "smtp-secret")
    monkeypatch.setenv("ALERT_SMTP_FROM", "alert@example.com")
    monkeypatch.setenv("ALERT_SMTP_TO", "oncall@example.com，boss@example.com")
    monkeypatch.setattr(alerts.smtplib, "SMTP", _FakeSMTP)
    monkeypatch.setattr(alerts.smtplib, "SMTP_SSL", _FakeSMTPSSL)

    ok, detail = alerts.send_email_alert("critical", "数据库备份失败", "备份任务异常退出")
    assert ok is True, detail
    client = _FakeSMTP.instances[-1]
    assert client.use_ssl is True  # 465 端口走 SSL
    assert client.started_tls is False
    message = client.messages[0]
    assert message["To"] == "oncall@example.com, boss@example.com"
    assert "数据库备份失败" in message["Subject"]
    assert "备份任务异常退出" in message.get_content()


def test_email_alert_uses_starttls_on_587(monkeypatch):
    _FakeSMTP.instances = []
    monkeypatch.setenv("ALERT_ENABLED", "1")
    monkeypatch.setenv("ALERT_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("ALERT_SMTP_PORT", "587")
    monkeypatch.setenv("ALERT_SMTP_USER", "ops@example.com")
    monkeypatch.setenv("ALERT_SMTP_PASSWORD", "smtp-secret")
    monkeypatch.setenv("ALERT_SMTP_TO", "oncall@example.com")
    monkeypatch.setattr(alerts.smtplib, "SMTP", _FakeSMTP)
    monkeypatch.setattr(alerts.smtplib, "SMTP_SSL", _FakeSMTPSSL)

    ok, _ = alerts.send_email_alert("warning", "通道熔断", "通道已自动停用")
    assert ok is True
    client = _FakeSMTP.instances[-1]
    assert client.use_ssl is False
    assert client.started_tls is True


def test_email_unconfigured_returns_failure(monkeypatch):
    monkeypatch.setenv("ALERT_ENABLED", "1")
    monkeypatch.delenv("ALERT_SMTP_HOST", raising=False)
    monkeypatch.delenv("ALERT_SMTP_TO", raising=False)
    assert alerts.send_email_alert("info", "测试", "内容") == (False, "未配置")


def test_send_alert_pushes_existing_alert_to_external_channel(
    client, db, webhook_server, monkeypatch
):
    """既有告警来源（通道熔断等）落库后会异步推到外部通道。"""
    _enable_webhook(monkeypatch, webhook_server.url, "generic")
    alerts.send_alert(
        db, "critical", "通道自动熔断：A 通道", "连续 5 次通道级失败，已自动熔断", source="channel"
    )
    db.commit()
    for _ in range(100):
        if webhook_server.requests:
            break
        time.sleep(0.05)
    assert webhook_server.requests, "告警落库后没有推送到外部 Webhook"
    body = webhook_server.requests[0]
    assert body["level"] == "critical"
    assert body["title"] == "通道自动熔断：A 通道"
    assert "连续 5 次通道级失败" in body["content"]


def test_channels_test_endpoint_reports_each_channel(
    client, auth_headers, admin_token, demo_token, webhook_server, monkeypatch
):
    """超管自检接口返回各通道结果；企业账号与未登录访问被拒。"""
    _enable_webhook(monkeypatch, webhook_server.url, "dingtalk")
    monkeypatch.delenv("ALERT_SMTP_HOST", raising=False)
    response = client.get("/api/admin/alerts/channels-test", headers=auth_headers(admin_token))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["enabled"] is True
    assert body["channels"]["webhook"]["status"] == "sent"
    assert body["channels"]["webhook"]["type"] == "dingtalk"
    assert body["channels"]["email"]["status"] == "skipped"
    assert client.get(
        "/api/admin/alerts/channels-test", headers=auth_headers(demo_token)
    ).status_code == 403
    assert client.get("/api/admin/alerts/channels-test").status_code == 401

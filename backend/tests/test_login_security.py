"""登录审计与 TOTP 二次验证。

覆盖：成功/失败审计落库、企业端与平台端查询（含租户隔离）、强制下线、
新 IP 登录提醒（30 天窗口 + 24 小时去重）、TOTP 开启/登录/关闭全流程与票据一次性。
"""

import pyotp
from sqlalchemy import select

from app.models import LoginAudit, Notification

# 专用子账号口令，避免与 conftest 的默认口令冲突
AUDIT_PASSWORD = "QaAudit123"
MEMBER_PASSWORD = "QaMember123"
ADMIN_AUDIT_PASSWORD = "QaAdminAudit123"
KICK_PASSWORD = "QaKick123"
NEW_IP_PASSWORD = "QaNewIp123"
TOTP_PASSWORD = "QaTotp123"
TOTP_LOCK_PASSWORD = "QaTotpLock123"


def _audit_rows(db, username: str) -> list[LoginAudit]:
    db.expire_all()
    return list(
        db.scalars(
            select(LoginAudit).where(LoginAudit.username == username).order_by(LoginAudit.id)
        ).all()
    )


def _notifications(db, ip: str) -> list[Notification]:
    db.expire_all()
    return list(
        db.scalars(
            select(Notification)
            .where(Notification.category == "security", Notification.content.like(f"%{ip}%"))
            .order_by(Notification.id)
        ).all()
    )


def test_login_success_and_failure_are_audited(client, login, db, make_team_user):
    """登录成功与密码错误都会落一条审计，失败原因与 IP 记录正确。"""
    username, password = make_team_user("qa_audit", "viewer", AUDIT_PASSWORD)
    assert login(username, password).status_code == 200
    assert login(username, "wrong-password").status_code == 400

    rows = _audit_rows(db, username)
    assert any(row.success for row in rows)
    failures = [row for row in rows if not row.success]
    assert failures and failures[-1].reason == "密码错误"
    assert failures[-1].ip == "testclient"
    assert failures[-1].user_id is not None
    assert failures[-1].enterprise_id is not None


def test_console_login_audits_tenant_visibility(
    client, login, auth_headers, demo_token, viewer_token, make_team_user
):
    """企业主账号看本企业全部登录记录，普通成员只看自己的。"""
    username, password = make_team_user("qa_audit_member", "viewer", MEMBER_PASSWORD)
    assert login(username, password).status_code == 200

    owner_view = client.get("/api/console/security/login-audits", headers=auth_headers(demo_token))
    assert owner_view.status_code == 200
    owner_body = owner_view.json()
    assert owner_body["total"] >= 1
    assert any(item["username"] == "qa_audit_member" for item in owner_body["items"])
    for key in ("username", "ip", "success", "reason", "created_at"):
        assert key in owner_body["items"][0]

    me = client.get("/api/auth/me", headers=auth_headers(viewer_token)).json()["user"]
    member_view = client.get(
        "/api/console/security/login-audits", headers=auth_headers(viewer_token)
    )
    assert member_view.status_code == 200
    member_items = member_view.json()["items"]
    assert member_items
    assert all(item["user_id"] == me["id"] for item in member_items)


def test_admin_login_audits(client, login, auth_headers, admin_token, viewer_token, make_team_user):
    """平台管理员可按用户名筛选全平台登录记录，企业账号无权访问。"""
    username, password = make_team_user("qa_audit_admin", "viewer", ADMIN_AUDIT_PASSWORD)
    assert login(username, password).status_code == 200

    response = client.get(
        "/api/admin/security/login-audits",
        params={"username": "qa_audit_admin"},
        headers=auth_headers(admin_token),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["username"] == "qa_audit_admin"
    assert item["success"] is True
    assert item["enterprise_id"]

    assert (
        client.get("/api/admin/security/login-audits", headers=auth_headers(viewer_token)).status_code
        == 403
    )


def test_kick_user_invalidates_token(client, login, auth_headers, demo_token, make_team_user):
    """企业主账号强制下线本企业成员：旧令牌立即失效。"""
    username, password = make_team_user("qa_kick", "viewer", KICK_PASSWORD)
    token = login(username, password).json()["token"]
    headers = auth_headers(token)
    me = client.get("/api/auth/me", headers=headers).json()["user"]
    assert me["username"] == "qa_kick"

    kicked = client.post(
        f"/api/console/security/kick/{me['id']}", headers=auth_headers(demo_token)
    )
    assert kicked.status_code == 200
    assert kicked.json()["user_id"] == me["id"]
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_kick_rejects_self_other_tenant_and_non_owner(
    client, login, auth_headers, demo_token, viewer_token
):
    """不能踢自己、不能踢其它企业成员，非企业主账号无权调用。"""
    demo_me = client.get("/api/auth/me", headers=auth_headers(demo_token)).json()["user"]
    blocked = client.post(
        f"/api/console/security/kick/{demo_me['id']}", headers=auth_headers(demo_token)
    )
    assert blocked.status_code == 400
    assert blocked.json()["detail"] == "不能强制下线自己"

    other = login("yuexiang", "yx123456")
    assert other.status_code == 200
    other_id = other.json()["user"]["id"]
    assert (
        client.post(
            f"/api/console/security/kick/{other_id}", headers=auth_headers(demo_token)
        ).status_code
        == 404
    )

    assert (
        client.post(
            f"/api/console/security/kick/{other_id}", headers=auth_headers(viewer_token)
        ).status_code
        == 403
    )


def test_new_ip_login_notification(client, db, make_team_user):
    """首次登录不提醒；换 IP 提醒一次；同一 IP 24 小时内不重复提醒。"""
    username, password = make_team_user("qa_newip", "viewer", NEW_IP_PASSWORD)
    first_ip, second_ip = "198.51.100.11", "198.51.100.12"

    first = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"X-Forwarded-For": first_ip},
    )
    assert first.status_code == 200
    assert not _notifications(db, first_ip)

    second = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"X-Forwarded-For": second_ip},
    )
    assert second.status_code == 200
    rows = _notifications(db, second_ip)
    assert len(rows) == 1
    assert "如非本人操作请立即修改密码" in rows[0].content
    assert second_ip in rows[0].content

    # 同一 IP 24 小时内只提醒一次
    third = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"X-Forwarded-For": second_ip},
    )
    assert third.status_code == 200
    assert len(_notifications(db, second_ip)) == 1


def test_totp_full_flow(client, login, auth_headers, db, make_team_user):
    """TOTP 开启 → 两步登录 → 票据一次性 → 关闭 的完整流程。"""
    username, password = make_team_user("qa_totp", "operator", TOTP_PASSWORD)
    token = login(username, password).json()["token"]
    headers = auth_headers(token)

    assert client.get("/api/auth/totp/status", headers=headers).json() == {"enabled": False}

    setup = client.post("/api/auth/totp/setup", headers=headers)
    assert setup.status_code == 200
    secret = setup.json()["secret"]
    otpauth_url = setup.json()["otpauth_url"]
    assert secret and otpauth_url.startswith("otpauth://totp/")
    assert username in otpauth_url
    # setup 只暂存不开启
    assert client.get("/api/auth/totp/status", headers=headers).json()["enabled"] is False

    # 动态码错误时不能开启
    bad_enable = client.post("/api/auth/totp/enable", headers=headers, json={"code": "000000"})
    assert bad_enable.status_code == 400
    enabled = client.post(
        "/api/auth/totp/enable", headers=headers, json={"code": pyotp.TOTP(secret).now()}
    )
    assert enabled.status_code == 200
    assert enabled.json()["enabled"] is True
    assert client.get("/api/auth/totp/status", headers=headers).json()["enabled"] is True

    # 第一步登录：不再直接返回 token
    step1 = login(username, password)
    assert step1.status_code == 200
    body = step1.json()
    assert body["totp_required"] is True
    assert body["ticket"]
    assert "token" not in body

    # 第二步：动态码错误
    wrong = client.post("/api/auth/login/totp", json={"ticket": body["ticket"], "code": "000000"})
    assert wrong.status_code == 400
    assert wrong.json()["detail"] == "动态验证码错误"
    assert any(row.reason == "TOTP 错误" for row in _audit_rows(db, username))

    # 第二步：动态码正确，返回与原登录完全一致的结构
    ok = client.post(
        "/api/auth/login/totp",
        json={"ticket": body["ticket"], "code": pyotp.TOTP(secret).now()},
    )
    assert ok.status_code == 200
    payload = ok.json()
    assert payload["token"]
    assert payload["user"]["username"] == username
    assert "permissions" in payload and "enterprise" in payload
    assert client.get("/api/auth/me", headers=auth_headers(payload["token"])).status_code == 200

    # 票据一次性：重放直接拒绝
    replay = client.post(
        "/api/auth/login/totp",
        json={"ticket": body["ticket"], "code": pyotp.TOTP(secret).now()},
    )
    assert replay.status_code == 400
    assert replay.json()["detail"] == "验证已过期，请重新登录"

    new_token_headers = auth_headers(payload["token"])
    # 关闭：密码错误或动态码错误都拒绝
    assert (
        client.post(
            "/api/auth/totp/disable",
            headers=new_token_headers,
            json={"password": "wrong-password", "code": pyotp.TOTP(secret).now()},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/auth/totp/disable",
            headers=new_token_headers,
            json={"password": password, "code": "000000"},
        ).status_code
        == 400
    )
    disabled = client.post(
        "/api/auth/totp/disable",
        headers=new_token_headers,
        json={"password": password, "code": pyotp.TOTP(secret).now()},
    )
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False

    # 关闭后恢复账号密码直登
    direct = login(username, password)
    assert direct.status_code == 200
    assert direct.json()["token"]


def test_totp_wrong_codes_lock_account(client, login, auth_headers, db, make_team_user):
    """连续动态码错误计入既有失败次数，达阈值后锁定账号。"""
    username, password = make_team_user("qa_totp_lock", "operator", TOTP_LOCK_PASSWORD)
    token = login(username, password).json()["token"]
    secret = client.post("/api/auth/totp/setup", headers=auth_headers(token)).json()["secret"]
    assert (
        client.post(
            "/api/auth/totp/enable",
            headers=auth_headers(token),
            json={"code": pyotp.TOTP(secret).now()},
        ).status_code
        == 200
    )
    ticket = login(username, password).json()["ticket"]

    # 每次换来源 IP，避免先触发 IP 维度的限流
    for index in range(4):
        attempt = client.post(
            "/api/auth/login/totp",
            json={"ticket": ticket, "code": "000000"},
            headers={"X-Forwarded-For": f"203.0.113.{index + 1}"},
        )
        assert attempt.status_code == 400
        assert attempt.json()["detail"] == "动态验证码错误"

    locked = client.post(
        "/api/auth/login/totp",
        json={"ticket": ticket, "code": "000000"},
        headers={"X-Forwarded-For": "203.0.113.9"},
    )
    assert locked.status_code == 400
    assert "锁定" in locked.json()["detail"]

    # 锁定后即使密码正确也进不来
    blocked = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"X-Forwarded-For": "203.0.113.10"},
    )
    assert blocked.status_code == 400
    assert "锁定" in blocked.json()["detail"]
    assert any(row.reason == "账号锁定" for row in _audit_rows(db, username))

"""平台管理员代企业账号登录（客服代登录）。

覆盖：仅超管可发起、票据一次性与过期、代登录令牌 30 分钟且带 act/typ、
目标企业账号权限（含代登录响应头）、受限操作 403、审计与登录审计落库。
"""

import time
from datetime import timedelta

from sqlalchemy import select

from app.db import SessionLocal, now
from app.models import Enterprise, ImpersonationTicket, LoginAudit, OperationLog, User
from app.security import IMPERSONATION_TOKEN_SECONDS, hash_password, parse_token

OPS_ADMIN_PASSWORD = "QaImpersonateOps123"
BLOCKED_DETAIL = "代登录状态下不允许执行该操作"


def _enterprise_id(code: str = "E10000001") -> int:
    with SessionLocal() as db:
        return db.scalar(select(Enterprise.id).where(Enterprise.code == code))


def _start(client, admin_token, enterprise_id: int, user_id: int | None = None):
    body = {"user_id": user_id} if user_id else None
    return client.post(
        f"/api/admin/enterprises/{enterprise_id}/impersonate",
        headers={"Authorization": f"Bearer {admin_token}"},
        json=body,
    )


def _exchange(client, ticket: str):
    return client.post("/api/auth/impersonate", json={"ticket": ticket})


def test_impersonation_full_flow(client, admin_token, demo_token):
    """发起 → 兑换 → 企业端可用 → 改密/删除受限 → 票据不可重放。"""
    enterprise_id = _enterprise_id()

    started = _start(client, admin_token, enterprise_id)
    assert started.status_code == 200, started.text
    body = started.json()
    assert body["expires_in"] == 60
    assert body["ticket"]
    target = body["target"]
    assert target["username"] == "demo"
    assert target["enterprise_id"] == enterprise_id
    assert target["enterprise_name"] == "优鲜生活商贸有限公司"

    exchanged = _exchange(client, body["ticket"])
    assert exchanged.status_code == 200, exchanged.text
    payload = exchanged.json()
    # 与普通登录结构一致，额外带 impersonation
    for key in ("token", "user", "permissions", "enterprise", "impersonation"):
        assert key in payload
    assert payload["user"]["username"] == "demo"
    assert payload["impersonation"]["admin_username"] == "admin"
    assert payload["impersonation"]["expires_at"]
    # 只拿企业账号权限，不含平台管理员通配符
    assert payload["permissions"] and "*" not in payload["permissions"]
    assert "member:read" in payload["permissions"]

    token_payload = parse_token(payload["token"])
    assert token_payload["typ"] == "imp"
    assert token_payload["act"] is not None
    assert token_payload["uid"] == payload["user"]["id"]
    remaining = token_payload["exp"] - int(time.time())
    assert IMPERSONATION_TOKEN_SECONDS - 5 <= remaining <= IMPERSONATION_TOKEN_SECONDS

    imp_headers = {"Authorization": f"Bearer {payload['token']}"}
    members = client.get("/api/console/members", headers=imp_headers)
    assert members.status_code == 200, members.text
    # 代登录会话的响应头标明发起管理员
    assert members.headers.get("X-Impersonated-By") == "admin"

    password = client.post(
        "/api/auth/password",
        headers=imp_headers,
        json={"old_password": "demo123", "new_password": "QaNewPass123"},
    )
    assert password.status_code == 403
    assert password.json()["detail"] == BLOCKED_DETAIL

    # 同一票据二次兑换直接拒绝（一次性）
    replay = _exchange(client, body["ticket"])
    assert replay.status_code == 400
    assert replay.json()["detail"] == "代登录票据无效或已过期，请重新发起"

    # 管理员原登录态不受影响，代登录令牌也不影响管理员本人
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {admin_token}"}).status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {demo_token}"}).status_code == 200

    with SessionLocal() as db:
        log_row = db.scalar(
            select(OperationLog).where(OperationLog.action == "管理员代登录").order_by(OperationLog.id.desc())
        )
        assert log_row and log_row.actor == "admin"
        assert "优鲜生活商贸有限公司" in log_row.target and "demo" in log_row.target
        assert log_row.ip and log_row.enterprise_id == enterprise_id
        audit_row = db.scalar(
            select(LoginAudit).where(LoginAudit.reason == "管理员代登录").order_by(LoginAudit.id.desc())
        )
        assert audit_row and audit_row.username == "demo" and audit_row.success


def test_impersonation_only_super_admin(client, admin_token, db, auth_headers):
    """运营角色与普通企业账号都不能发起代登录。"""
    enterprise_id = _enterprise_id()
    with SessionLocal() as session:
        ops = User(
            username="qa_imp_ops",
            password_hash=hash_password(OPS_ADMIN_PASSWORD),
            name="运营小张",
            role="admin",
            sub_role="admin",
            admin_role="ops",
        )
        session.add(ops)
        session.commit()
        ops_id = ops.id
    try:
        login = client.post(
            "/api/auth/login", json={"username": "qa_imp_ops", "password": OPS_ADMIN_PASSWORD}
        )
        assert login.status_code == 200, login.text
        ops_token = login.json()["token"]
        denied = _start(client, ops_token, enterprise_id)
        assert denied.status_code == 403
        assert denied.json()["detail"] == "仅平台超级管理员可发起代登录"
    finally:
        with SessionLocal() as session:
            session.query(User).filter(User.id == ops_id).delete()
            session.commit()

    demo_login = client.post("/api/auth/login", json={"username": "demo", "password": "demo123"})
    assert demo_login.status_code == 200
    assert _start(client, demo_login.json()["token"], enterprise_id).status_code == 403


def test_impersonation_rejects_bad_targets_and_tickets(client, admin_token):
    """企业停用、目标账号越权、无效票据均返回 400 中文提示。"""
    pending_enterprise = _enterprise_id("E10000002")
    disabled = _start(client, admin_token, pending_enterprise)
    assert disabled.status_code == 400
    assert disabled.json()["detail"] == "企业已停用或未通过审核，无法代登录"

    other_enterprise = _enterprise_id("E10000003")
    with SessionLocal() as session:
        other_owner = session.scalar(
            select(User).where(User.enterprise_id == other_enterprise, User.sub_role == "owner")
        )
        cross_tenant = _start(client, admin_token, other_enterprise, other_owner.id)
    assert cross_tenant.status_code == 200
    cross_tenant_ticket = cross_tenant.json()["ticket"]

    # 目标账号不属于该企业
    with SessionLocal() as session:
        demo_user = session.scalar(select(User).where(User.username == "demo"))
        demo_user_id = demo_user.id
    mismatch = _start(client, admin_token, other_enterprise, demo_user_id)
    assert mismatch.status_code == 400
    assert mismatch.json()["detail"] == "目标账号不属于该企业"

    # 无主账号的企业
    with SessionLocal() as session:
        no_owner_ent = Enterprise(
            name="QA代登录无主账号企业",
            code="EQAIMP0001",
            status="active",
            activated_at=now(),
        )
        session.add(no_owner_ent)
        session.commit()
        without_owner = no_owner_ent.id
    try:
        missing = _start(client, admin_token, without_owner)
        assert missing.status_code == 400
        assert missing.json()["detail"] == "该企业暂无主账号，无法代登录"
    finally:
        with SessionLocal() as session:
            session.query(Enterprise).filter(Enterprise.id == without_owner).delete()
            session.commit()

    # 无效 / 过期票据
    assert _exchange(client, "not-a-ticket").status_code == 400
    assert _exchange(client, cross_tenant_ticket.split(".")[0]).status_code == 400
    # 过期票据：把落库的过期时间改到过去，签名仍合法但兑换被拒
    with SessionLocal() as session:
        record = session.scalar(
            select(ImpersonationTicket).order_by(ImpersonationTicket.id.desc())
        )
        assert record is not None
        record.expires_at = now() - timedelta(seconds=1)
        session.commit()
    assert _exchange(client, cross_tenant_ticket).status_code == 400


def test_impersonation_blocked_destructive_actions(client, admin_token, db):
    """代登录会话不能删除会员与子账号。"""
    enterprise_id = _enterprise_id()
    started = _start(client, admin_token, enterprise_id)
    assert started.status_code == 200
    token = _exchange(client, started.json()["ticket"]).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    from app.models import Member

    member_id = db.scalar(
        select(Member.id).where(Member.enterprise_id == enterprise_id, Member.deleted_at.is_(None))
    )
    assert member_id
    response = client.delete(f"/api/console/members/{member_id}", headers=headers)
    assert response.status_code == 403
    assert response.json()["detail"] == BLOCKED_DETAIL

    batch = client.post("/api/console/members/batch-delete", headers=headers, json={"ids": [member_id]})
    assert batch.status_code == 403
    assert batch.json()["detail"] == BLOCKED_DETAIL

    team = client.get("/api/console/team", headers=headers).json()
    staff = next((item for item in team if item["sub_role"] != "owner"), None)
    assert staff
    deleted = client.delete(f"/api/console/team/{staff['id']}", headers=headers)
    assert deleted.status_code == 403
    assert deleted.json()["detail"] == BLOCKED_DETAIL


def test_impersonation_token_invalidated_when_admin_downgraded(client, admin_token, db):
    """发起人被降级为运营后，已下发的代登录令牌立即失效。"""
    enterprise_id = _enterprise_id()
    started = _start(client, admin_token, enterprise_id)
    assert started.status_code == 200
    token = _exchange(client, started.json()["ticket"]).json()["token"]

    with SessionLocal() as session:
        admin = session.scalar(select(User).where(User.username == "admin"))
        admin.admin_role = "ops"
        session.commit()
    try:
        response = client.get("/api/console/members", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401
        assert response.json()["detail"] == "代登录已失效，请重新登录"
    finally:
        with SessionLocal() as session:
            admin = session.scalar(select(User).where(User.username == "admin"))
            admin.admin_role = "owner"
            session.commit()

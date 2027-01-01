"""登录安全收尾回归测试。

覆盖：
- 生产环境（APP_ENV=production）下平台超管仍用内置默认口令 admin123 时，
  登录响应与 /api/auth/me 都带 must_change_password=true；
- 改成强口令后该字段消失；
- 企业演示账号 demo/demo123 不受影响；
- IP 维度新增的「10 分钟累计失败 20 次」限流（滑动窗口）生效且不影响账号锁定逻辑。
"""

from sqlalchemy import select

from app import config as app_config
from app.models import User
from app.routers import auth as auth_router
from app.security import hash_password

STRONG_PASSWORD = "QaStrong2027"
QA_SUPER_ADMIN = "qa_super_admin"


def _login(client, username: str, password: str, ip: str):
    return client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"X-Forwarded-For": ip},
    )


def _me(client, token: str):
    return client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})


def test_default_admin_password_requires_change_in_production(client, monkeypatch):
    """生产环境 + 默认口令：登录响应与 /me 都要求改密，前端据此锁死到账号设置页。"""
    monkeypatch.setattr(app_config, "IS_PRODUCTION", True)
    response = _login(client, "admin", "admin123", ip="203.0.113.201")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["must_change_password"] is True

    me = _me(client, body["token"])
    assert me.status_code == 200
    assert me.json()["must_change_password"] is True


def test_demo_account_is_not_forced_to_change_password(client, monkeypatch):
    """企业演示账号 demo/demo123 在生产环境仍可正常演示。"""
    monkeypatch.setattr(app_config, "IS_PRODUCTION", True)
    response = _login(client, "demo", "demo123", ip="203.0.113.202")
    assert response.status_code == 200, response.text
    assert "must_change_password" not in response.json()
    assert "must_change_password" not in _me(client, response.json()["token"]).json()


def test_dev_environment_never_forces_password_change(client, monkeypatch):
    """非生产环境不做强制改密，避免影响本地开发与回归测试。"""
    monkeypatch.setattr(app_config, "IS_PRODUCTION", False)
    response = _login(client, "admin", "admin123", ip="203.0.113.203")
    assert response.status_code == 200, response.text
    assert "must_change_password" not in response.json()


def test_strong_password_clears_must_change_flag(client, db, monkeypatch):
    """改密后该字段消失（用独立超管账号验证，不动内置 admin 的密码）。"""
    monkeypatch.setattr(app_config, "IS_PRODUCTION", True)
    exists = db.scalar(select(User).where(User.username == QA_SUPER_ADMIN))
    if not exists:
        db.add(
            User(
                username=QA_SUPER_ADMIN,
                password_hash=hash_password("admin123"),
                name="QA 超管",
                role="admin",
                sub_role="admin",
                admin_role="owner",
            )
        )
        db.commit()

    first = _login(client, QA_SUPER_ADMIN, "admin123", ip="203.0.113.204")
    assert first.status_code == 200, first.text
    assert first.json()["must_change_password"] is True

    changed = client.post(
        "/api/auth/password",
        headers={"Authorization": f"Bearer {first.json()['token']}"},
        json={"old_password": "admin123", "new_password": STRONG_PASSWORD},
    )
    assert changed.status_code == 200, changed.text

    again = _login(client, QA_SUPER_ADMIN, STRONG_PASSWORD, ip="203.0.113.205")
    assert again.status_code == 200, again.text
    assert "must_change_password" not in again.json()
    assert "must_change_password" not in _me(client, again.json()["token"]).json()


def test_ip_blocked_after_20_failures_within_10_minutes(client, monkeypatch):
    """同一 IP 10 分钟内累计失败 20 次后返回 429（每次间隔 20 秒，不触发 60 秒短窗口规则）。"""
    clock = {"now": 1000.0}
    monkeypatch.setattr(auth_router, "_clock", lambda: clock["now"])
    ip = "198.51.100.77"

    statuses = []
    for index in range(21):
        clock["now"] += 20  # 20 秒一次：60 秒窗口内最多 3 次失败，不会先被短窗口拦下
        response = _login(client, f"qa_ghost_{index}", "wrong-password", ip=ip)
        statuses.append(response.status_code)

    assert statuses[:20] == [400] * 20
    assert statuses[20] == 429

    # 换一个干净 IP 不受影响（限流按 IP 隔离）
    clock["now"] += 20
    assert _login(client, "qa_ghost_clean", "wrong-password", ip="198.51.100.78").status_code == 400

    # 超过 10 分钟窗口后计数清零，该 IP 恢复可用
    clock["now"] += 601
    assert _login(client, "qa_ghost_reset", "wrong-password", ip=ip).status_code == 400


def test_ip_failure_counter_is_bounded_by_window(client, monkeypatch):
    """未达 20 次上限时不会被拦（19 次失败仍返回密码错误）。"""
    clock = {"now": 2000.0}
    monkeypatch.setattr(auth_router, "_clock", lambda: clock["now"])
    ip = "198.51.100.90"
    for index in range(19):
        clock["now"] += 20
        response = _login(client, f"qa_ghost_b{index}", "wrong-password", ip=ip)
        assert response.status_code == 400

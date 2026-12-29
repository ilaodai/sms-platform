"""认证与登录安全：登录、密码错误、未登录拦截、改密后旧令牌失效。"""


def test_login_success(client, login, auth_headers):
    """演示账号登录成功，并返回可用的令牌与企业信息。"""
    response = login("demo", "demo123")
    assert response.status_code == 200
    data = response.json()
    assert data["token"]
    assert data["user"]["username"] == "demo"
    assert data["enterprise"]["name"] == "优鲜生活商贸有限公司"

    me = client.get("/api/auth/me", headers=auth_headers(data["token"]))
    assert me.status_code == 200
    assert me.json()["user"]["username"] == "demo"
    assert "member:write" in me.json()["permissions"]


def test_login_wrong_password(client, login, make_team_user):
    """密码错误返回 400；用独立子账号，避免锁定演示账号。"""
    username, password = make_team_user("qa_wrongpwd", "viewer", "QaWrong123")
    response = login(username, "wrong-password")
    assert response.status_code == 400
    assert response.json()["detail"] == "账号或密码错误"

    # 正确口令仍可登录，说明失败计数会被重置
    assert login(username, password).status_code == 200


def test_protected_api_requires_token(client):
    """未携带令牌、令牌非法时均返回 401。"""
    assert client.get("/api/console/members").status_code == 401
    invalid = client.get("/api/console/members", headers={"Authorization": "Bearer bad.token"})
    assert invalid.status_code == 401
    assert invalid.json()["detail"] == "登录已过期，请重新登录"


def test_change_password_invalidates_old_token(client, login, auth_headers, make_team_user):
    """改密后旧令牌立即失效，接口返回的新令牌可继续使用（测试子账号，避免影响 demo）。"""
    username, old_password = make_team_user("qa_auth", "viewer", "QaAuth123")
    old_token = login(username, old_password).json()["token"]
    assert client.get("/api/auth/me", headers=auth_headers(old_token)).status_code == 200

    changed = client.post(
        "/api/auth/password",
        headers=auth_headers(old_token),
        json={"old_password": old_password, "new_password": "QaAuth456"},
    )
    assert changed.status_code == 200
    new_token = changed.json()["token"]
    assert new_token != old_token

    # 旧令牌因 token_version 递增而失效
    assert client.get("/api/auth/me", headers=auth_headers(old_token)).status_code == 401
    assert client.get("/api/auth/me", headers=auth_headers(new_token)).status_code == 200

    # 旧密码不能再登录，新密码可以
    assert login(username, old_password).status_code == 400
    assert login(username, "QaAuth456").status_code == 200

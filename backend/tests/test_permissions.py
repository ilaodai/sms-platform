"""子账号角色权限：viewer 只读、operator 可写。"""


def test_viewer_read_only(client, viewer_token, auth_headers):
    """只读子账号：查询接口 200，写入接口 403。"""
    headers = auth_headers(viewer_token)

    listed = client.get("/api/console/members", headers=headers)
    assert listed.status_code == 200
    assert "items" in listed.json()

    blocked = client.post(
        "/api/console/members",
        headers=headers,
        json={"name": "只读越权", "phone": "13712340010"},
    )
    assert blocked.status_code == 403
    assert "无权" in blocked.json()["detail"]

    # 权限清单里只有读权限
    permissions = client.get("/api/auth/me", headers=headers).json()["permissions"]
    assert "member:read" in permissions
    assert "member:write" not in permissions


def test_operator_can_create_member(client, operator_token, auth_headers):
    """运营子账号可创建会员（member:write）。"""
    headers = auth_headers(operator_token)
    phone = "13712340011"
    created = client.post(
        "/api/console/members",
        headers=headers,
        json={"name": "运营新建会员", "phone": phone, "level": "普通会员"},
    )
    assert created.status_code == 200
    data = created.json()
    assert data["phone"] == phone
    assert data["name"] == "运营新建会员"

    found = client.get("/api/console/members", headers=headers, params={"keyword": phone})
    assert found.status_code == 200
    assert found.json()["total"] == 1

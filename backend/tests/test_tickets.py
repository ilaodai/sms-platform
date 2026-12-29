"""工单：企业建单 → 管理员回复 → 企业补充 → 关闭，校验状态流转与站内消息。"""


def test_ticket_flow(client, demo_token, admin_token, auth_headers):
    enterprise_headers = auth_headers(demo_token)
    admin_headers = auth_headers(admin_token)

    created = client.post(
        "/api/console/tickets",
        headers=enterprise_headers,
        json={
            "title": "回归工单-群发短信全部失败",
            "category": "send",
            "priority": "high",
            "content": "今天下午的任务 3 条短信全部失败，请协助排查通道状态。",
        },
    )
    assert created.status_code == 200, created.text
    ticket = created.json()
    ticket_id = ticket["id"]
    assert ticket["status"] == "open"
    assert ticket["no"].startswith("T")
    assert ticket["reply_count"] == 1
    assert [item["sender_type"] for item in ticket["replies"]] == ["enterprise"]

    # 管理员回复：待处理 → 处理中，并给企业推送站内消息
    replied = client.post(
        f"/api/admin/tickets/{ticket_id}/reply",
        headers=admin_headers,
        json={"content": "已定位为通道限流，正在联系网关侧处理，预计 1 小时恢复。"},
    )
    assert replied.status_code == 200, replied.text
    assert replied.json()["status"] == "processing"

    notes = client.get("/api/console/notifications", headers=enterprise_headers).json()["items"]
    assert any(ticket["no"] in item["title"] and "工单回复" in item["title"] for item in notes)

    # 管理员标记已解决
    resolved = client.post(
        f"/api/admin/tickets/{ticket_id}/status",
        headers=admin_headers,
        json={"status": "resolved", "remark": "通道已恢复"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"

    # 企业补充说明：已解决的工单自动重新打开
    supplement = client.post(
        f"/api/console/tickets/{ticket_id}/reply",
        headers=enterprise_headers,
        json={"content": "仍有 1 条未送达，麻烦再确认。"},
    )
    assert supplement.status_code == 200, supplement.text
    assert supplement.json()["status"] == "open"
    assert [item["sender_type"] for item in supplement.json()["replies"]] == [
        "enterprise",
        "admin",
        "enterprise",
    ]

    # 企业关闭工单
    closed = client.post(f"/api/console/tickets/{ticket_id}/close", headers=enterprise_headers)
    assert closed.status_code == 200
    assert closed.json()["ticket"]["status"] == "closed"

    # 关闭后不可继续补充
    rejected = client.post(
        f"/api/console/tickets/{ticket_id}/reply",
        headers=enterprise_headers,
        json={"content": "再来一条"},
    )
    assert rejected.status_code == 400

    # 企业侧列表能按状态筛选到该工单
    listed = client.get(
        "/api/console/tickets", headers=enterprise_headers, params={"status": "closed"}
    ).json()
    assert any(item["id"] == ticket_id for item in listed["items"])

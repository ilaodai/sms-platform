"""短信任务：草稿与预估（A/B、level/activity 圈选）、提交后经引擎发送与计费。"""

import asyncio

from sqlalchemy import func, select

from app.models import Campaign, EnterprisePackage, SmsMessage, Transaction
from app.services.engine import engine as sms_engine

CONTENT_A = "{name}您好，本周会员日全场8折，回T退订。"
CONTENT_B = "{name}您好，会员日专属礼包已到账，回T退订。"


def _signature_id(client, headers) -> int:
    items = client.get("/api/console/signatures", headers=headers).json()
    return next(item["id"] for item in items if item["status"] == "approved")


def _create_members(client, headers, phones, level) -> list[int]:
    ids = []
    for index, phone in enumerate(phones):
        response = client.post(
            "/api/console/members",
            headers=headers,
            json={"name": f"回归成员{index}", "phone": phone, "level": level},
        )
        assert response.status_code == 200, response.text
        ids.append(response.json()["id"])
    return ids


def _expire_packages(db, enterprise_id: int) -> None:
    """把已有套餐置为过期，确保本次发送走「余额扣费」分支。"""
    for item in db.scalars(
        select(EnterprisePackage).where(EnterprisePackage.enterprise_id == enterprise_id)
    ).all():
        item.status = "expired"
    db.commit()


def _disable_audit(client, admin_token, auth_headers) -> None:
    response = client.put(
        "/api/admin/settings", headers=auth_headers(admin_token), json={"audit_required": "0"}
    )
    assert response.status_code == 200, response.text


def _run_engine(campaign_id: int) -> None:
    """直接调用引擎处理函数，替代后台轮询，保证时序可控。"""
    asyncio.run(sms_engine._process_campaign(campaign_id))


def test_create_draft_and_estimate(client, demo_token, auth_headers, demo_profile):
    """创建草稿（含 A/B 字段）并按 levels/activity 圈选预估人数与费用。"""
    headers = auth_headers(demo_token)
    unit = demo_profile["price_cent"]
    level = "回归金卡"
    phones = ["13712340201", "13712340202", "13712340203"]
    _create_members(client, headers, phones, level)
    signature_id = _signature_id(client, headers)

    payload = {
        "title": "回归测试-A/B草稿",
        "signature_id": signature_id,
        "content": CONTENT_A,
        "ab_enabled": True,
        "content_b": CONTENT_B,
        "ab_split": 60,
        "recipient": {"levels": [level]},
        "send_type": "now",
        "submit": False,
    }
    created = client.post("/api/console/campaigns", headers=headers, json=payload)
    assert created.status_code == 200, created.text
    draft = created.json()
    assert draft["status"] == "draft"
    assert draft["total_count"] == 3
    assert draft["ab_enabled"] is True
    assert draft["ab_split"] == 60
    assert draft["content_b"] == CONTENT_B
    assert draft["total_cost"] == round(3 * unit / 100, 2)
    assert draft["recipient"]["levels"] == [level]

    # 预估：等级圈选命中 3 人，短文案 1 条/人
    estimate = client.post(
        "/api/console/estimate",
        headers=headers,
        json={"signature_id": signature_id, "content": CONTENT_A, "recipient": {"levels": [level]}},
    )
    assert estimate.status_code == 200
    data = estimate.json()
    assert data["count"] == 3
    assert data["parts"] == 3
    assert data["cost"] == round(3 * unit / 100, 2)
    assert data["unit_price"] == round(unit / 100, 2)

    # 活跃度圈选：新会员从未互动 → lost 命中，active 为空
    lost = client.post(
        "/api/console/estimate",
        headers=headers,
        json={"recipient": {"levels": [level], "activity": ["lost"]}},
    ).json()
    assert lost["count"] == 3
    active = client.post(
        "/api/console/estimate",
        headers=headers,
        json={"recipient": {"levels": [level], "activity": ["active"]}},
    ).json()
    assert active["count"] == 0


def test_submit_and_send_charges_balance(client, demo_token, admin_token, auth_headers, db, demo_profile):
    """关闭审核后提交直接进入排队，引擎发送成功后按单价扣减余额并写消费流水。"""
    headers = auth_headers(demo_token)
    _disable_audit(client, admin_token, auth_headers)
    _expire_packages(db, demo_profile["id"])

    unit = demo_profile["price_cent"]
    level = "回归金卡二组"
    phones = ["13712340211", "13712340212"]
    _create_members(client, headers, phones, level)
    signature_id = _signature_id(client, headers)

    created = client.post(
        "/api/console/campaigns",
        headers=headers,
        json={
            "title": "回归测试-余额扣费",
            "signature_id": signature_id,
            "content": CONTENT_A,
            "ab_enabled": True,
            "content_b": CONTENT_B,
            "ab_split": 50,
            "recipient": {"levels": [level]},
            "send_type": "now",
            "submit": True,
        },
    )
    assert created.status_code == 200, created.text
    campaign = created.json()
    assert campaign["status"] == "queued"
    campaign_id = campaign["id"]
    expected_cost = 2 * unit

    balance_before = demo_profile["balance_cent"]
    _run_engine(campaign_id)

    detail = client.get(f"/api/console/campaigns/{campaign_id}", headers=headers).json()
    assert detail["status"] == "finished"
    assert detail["success_count"] == 2
    assert detail["fail_count"] == 0
    assert detail["messages_total"] == 2
    # A/B 各 1 条
    assert detail["ab_stats"]["a"]["total"] == 1
    assert detail["ab_stats"]["b"]["total"] == 1

    messages = client.get(f"/api/console/campaigns/{campaign_id}/messages", headers=headers).json()
    assert messages["total"] == 2
    assert {item["status"] for item in messages["items"]} == {"success"}
    assert {item["variant"] for item in messages["items"]} == {"A", "B"}

    # 扣费：余额减少、消费流水金额一致
    db.expire_all()
    after = client.get("/api/auth/me", headers=headers).json()["enterprise"]
    assert balance_before - after["balance_cent"] == expected_cost
    consume = db.scalar(
        select(Transaction).where(
            Transaction.campaign_id == campaign_id, Transaction.type == "consume"
        )
    )
    assert consume is not None
    assert consume.amount_cent == -expected_cost
    assert consume.balance_after == after["balance_cent"]


def test_package_priority_over_balance(client, demo_token, admin_token, auth_headers, db, demo_profile):
    """购买套餐后，发送优先消耗套餐额度：明细 package_used=True、cost=0、余额不变。"""
    headers = auth_headers(demo_token)
    _disable_audit(client, admin_token, auth_headers)
    _expire_packages(db, demo_profile["id"])

    package = client.post(
        "/api/admin/packages",
        headers=auth_headers(admin_token),
        json={"name": "回归测试套餐", "sms_count": 5, "price": 0.05, "valid_days": 30},
    )
    assert package.status_code == 200, package.text
    package_id = package.json()["id"]

    purchase = client.post(f"/api/console/packages/{package_id}/purchase", headers=headers)
    assert purchase.status_code == 200, purchase.text
    mine = purchase.json()
    assert mine["total"] == 5
    assert mine["used"] == 0
    assert mine["status"] == "active"

    level = "回归银卡"
    _create_members(client, headers, ["13712340221", "13712340222"], level)
    signature_id = _signature_id(client, headers)
    created = client.post(
        "/api/console/campaigns",
        headers=headers,
        json={
            "title": "回归测试-套餐优先",
            "signature_id": signature_id,
            "content": CONTENT_A,
            "recipient": {"levels": [level]},
            "send_type": "now",
            "submit": True,
        },
    )
    assert created.status_code == 200, created.text
    campaign_id = created.json()["id"]

    balance_before = demo_profile["balance_cent"]
    _run_engine(campaign_id)

    db.expire_all()
    messages = db.scalars(select(SmsMessage).where(SmsMessage.campaign_id == campaign_id)).all()
    assert len(messages) == 2
    assert all(item.status == "success" for item in messages)
    assert all(item.package_used for item in messages)
    assert all(item.cost_cent == 0 for item in messages)

    stored = db.get(EnterprisePackage, mine["id"])
    assert stored.used == 2
    assert stored.status == "active"

    after = client.get("/api/auth/me", headers=headers).json()["enterprise"]
    assert after["balance_cent"] == balance_before

    campaign = db.get(Campaign, campaign_id)
    db.refresh(campaign)
    assert campaign.success_count == 2
    assert db.scalar(
        select(func.count(Transaction.id)).where(
            Transaction.campaign_id == campaign_id, Transaction.type == "consume"
        )
    ) == 0

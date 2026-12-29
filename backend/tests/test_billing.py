"""计费：充值申请、在线支付入账、自动充值规则触发、套餐购买与用量扣减。"""

import asyncio

from sqlalchemy import select

from app.models import Enterprise, EnterprisePackage, SmsMessage, Transaction
from app.services.engine import engine as sms_engine

CONTENT = "{name}您好，会员日8折，回T退订。"


def _signature_id(client, headers) -> int:
    items = client.get("/api/console/signatures", headers=headers).json()
    return next(item["id"] for item in items if item["status"] == "approved")


def _create_member(client, headers, phone, level) -> int:
    response = client.post(
        "/api/console/members",
        headers=headers,
        json={"name": "回归计费会员", "phone": phone, "level": level},
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _disable_audit(client, admin_token, auth_headers) -> None:
    response = client.put(
        "/api/admin/settings", headers=auth_headers(admin_token), json={"audit_required": "0"}
    )
    assert response.status_code == 200, response.text


def _run_campaign(client, headers, level: str, title: str) -> int:
    """按等级圈选创建一个立即发送的任务，返回任务 ID。"""
    created = client.post(
        "/api/console/campaigns",
        headers=headers,
        json={
            "title": title,
            "signature_id": _signature_id(client, headers),
            "content": CONTENT,
            "recipient": {"levels": [level]},
            "send_type": "now",
            "submit": True,
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["status"] == "queued"
    return created.json()["id"]


def _expire_packages(db, enterprise_id: int) -> None:
    """把已有套餐置为过期，确保本次发送走「余额扣费」分支（与用例执行顺序无关）。"""
    for item in db.scalars(
        select(EnterprisePackage).where(EnterprisePackage.enterprise_id == enterprise_id)
    ).all():
        item.status = "expired"
    db.commit()


def test_recharge_request_and_online_payment(client, demo_token, auth_headers):
    """线下充值申请待审核；在线支付订单支付后余额立即入账。"""
    headers = auth_headers(demo_token)
    before = client.get("/api/console/billing/summary", headers=headers).json()["balance"]

    applied = client.post(
        "/api/console/billing/recharge-requests",
        headers=headers,
        json={"amount": 100, "method": "线下转账", "remark": "回归测试充值"},
    )
    assert applied.status_code == 200
    assert applied.json()["status"] == "pending"
    assert applied.json()["amount"] == 100

    listed = client.get("/api/console/billing/recharge-requests", headers=headers).json()
    assert any(item["id"] == applied.json()["id"] for item in listed["items"])

    order = client.post(
        "/api/console/billing/payment-orders", headers=headers, json={"amount": 50, "method": "支付宝"}
    )
    assert order.status_code == 200
    assert order.json()["status"] == "pending"

    paid = client.post(
        f"/api/console/billing/payment-orders/{order.json()['id']}/pay", headers=headers
    )
    assert paid.status_code == 200
    assert paid.json()["status"] == "paid"

    after = client.get("/api/console/billing/summary", headers=headers).json()["balance"]
    assert round(after - before, 2) == 50


def test_auto_recharge_triggered_on_send(client, demo_token, admin_token, auth_headers, db, demo_profile):
    """余额低于自动充值阈值时，发送后由引擎自动充值并写流水与站内消息。"""
    headers = auth_headers(demo_token)
    _disable_audit(client, admin_token, auth_headers)
    _expire_packages(db, demo_profile["id"])

    rule = client.put(
        "/api/console/billing/auto-recharge",
        headers=headers,
        json={"enabled": True, "threshold": 100, "amount": 200},
    )
    assert rule.status_code == 200
    assert rule.json()["enabled"] is True
    assert rule.json()["threshold_cent"] == 10000
    assert rule.json()["amount_cent"] == 20000

    # 把余额压到 10 元，确保低于阈值（10 元 < 100 元）
    enterprise = db.get(Enterprise, demo_profile["id"])
    enterprise.balance_cent = 1000
    db.commit()

    level = "回归自动充值"
    _create_member(client, headers, "13712340301", level)
    campaign_id = _run_campaign(client, headers, level, "回归测试-自动充值")
    asyncio.run(sms_engine._process_campaign(campaign_id))

    db.expire_all()
    enterprise = db.get(Enterprise, demo_profile["id"])
    # 10 元 - 1 条 0.05 元 + 自动充值 200 元
    assert enterprise.balance_cent == 1000 - 5 + 20000

    orders = client.get(
        "/api/console/billing/payment-orders", headers=headers, params={"status": "paid"}
    ).json()["items"]
    auto_orders = [item for item in orders if item["method"] == "auto"]
    assert auto_orders
    assert auto_orders[0]["amount"] == 200

    recharge = db.scalar(
        select(Transaction).where(
            Transaction.enterprise_id == enterprise.id,
            Transaction.type == "recharge",
            Transaction.operator == "system",
            Transaction.remark.like("自动充值%"),
        )
    )
    assert recharge is not None
    assert recharge.amount_cent == 20000
    assert recharge.balance_after == enterprise.balance_cent

    notes = client.get("/api/console/notifications", headers=headers).json()["items"]
    assert any(item["title"] == "自动充值已到账" for item in notes)

    # 复原自动充值配置，避免影响后续用例
    client.put(
        "/api/console/billing/auto-recharge",
        headers=headers,
        json={"enabled": False, "threshold": 0, "amount": 0},
    )


def test_package_purchase_and_usage_deduction(client, demo_token, admin_token, auth_headers, db, demo_profile):
    """购买套餐后发送优先消耗套餐额度（used 递增、余额不变、明细标记 package_used）。"""
    headers = auth_headers(demo_token)
    _disable_audit(client, admin_token, auth_headers)

    # 过期历史套餐，保证本次命中的是新购套餐
    _expire_packages(db, demo_profile["id"])

    package = client.post(
        "/api/admin/packages",
        headers=auth_headers(admin_token),
        json={"name": "回归计费套餐", "sms_count": 3, "price": 0.03, "valid_days": 30},
    )
    assert package.status_code == 200, package.text
    package_id = package.json()["id"]

    purchased = client.post(f"/api/console/packages/{package_id}/purchase", headers=headers)
    assert purchased.status_code == 200, purchased.text
    record = purchased.json()
    assert record["total"] == 3
    assert record["used"] == 0
    assert record["remaining"] == 3

    center = client.get("/api/console/packages", headers=headers).json()
    assert any(item["id"] == record["id"] and item["package_id"] == package_id for item in center["mine"])

    orders = client.get("/api/console/billing/payment-orders", headers=headers).json()["items"]
    package_order = next(item for item in orders if item["method"] == "package")
    assert package_order["status"] == "paid"
    assert "回归计费套餐" in package_order["remark"]

    level = "回归白金"
    _create_member(client, headers, "13712340311", level)
    balance_before = client.get("/api/auth/me", headers=headers).json()["enterprise"]["balance_cent"]

    campaign_id = _run_campaign(client, headers, level, "回归测试-套餐扣减")
    asyncio.run(sms_engine._process_campaign(campaign_id))

    db.expire_all()
    stored = db.get(EnterprisePackage, record["id"])
    assert stored.used == 1
    assert stored.status == "active"

    message = db.scalar(select(SmsMessage).where(SmsMessage.campaign_id == campaign_id))
    assert message is not None
    assert message.status == "success"
    assert message.package_used is True
    assert message.cost_cent == 0

    balance_after = client.get("/api/auth/me", headers=headers).json()["enterprise"]["balance_cent"]
    assert balance_after == balance_before

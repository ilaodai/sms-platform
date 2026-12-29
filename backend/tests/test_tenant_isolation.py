"""多租户隔离回归：企业 A 与企业 B 的资源互不可见、不可改、不可删。

设计要点（改动前请先读）：
1. 两个企业及其 owner 直接落库创建（企业状态 active、有余额），登录令牌走真实 /api/auth/login，
   不使用种子数据里的 demo / yuexiang，避免与其他用例互相污染；
2. A、B 各建一套同构资源（会员、分组、模板、签名、任务、API 密钥、黑名单、工单、导出任务、
   周期计划、标签规则、报表视图、充值申请、资金流水），全部在 fixture 里一次性建好；
3. 「B 操作 A 的资源」与「B 操作不存在的资源（900000 段假 id）」两两对比状态码，
   确保 404/403 来自租户归属校验，而不是状态/参数校验的误打误撞；
4. 报表、看板、会员分层用标记性数据（独立签名文案 + 消息条数）制造差异，断言数值只统计本企业。
"""

import pytest
from sqlalchemy import select

from app.db import SessionLocal, now
from app.models import (
    Campaign,
    Enterprise,
    ExportTask,
    Member,
    Notification,
    Signature,
    SmsMessage,
    Transaction,
    User,
)
from app.security import hash_password

PASSWORD = "Iso123456"

# 各企业的唯一标识（手机号 / 名称后缀），列表检索时用它们判断是否泄露
PHONE_A = "19911110001"
PHONE_B = "19911110002"
LOCKED_PHONE_A = "19911110003"  # A 的黑名单号码
LOCKED_PHONE_B = "19911110004"
DELETED_PHONE_A = "19911110005"  # A 移入回收站的会员
DELETED_PHONE_B = "19911110006"  # B 移入回收站的会员

# B 访问 A 资源时使用的假 id：与真实资源 id 无交集，用来对比「不存在资源」的返回
FORGED_ID_BASE = 900000

# 报表标记数据：A 3 条、B 2 条，签名文案各不相同
REPORT_PHONES_A = ["19988880001", "19988880002", "19988880003"]
REPORT_PHONES_B = ["19988880011", "19988880012"]
REPORT_SIGNATURE_A = "隔离报表签名A"
REPORT_SIGNATURE_B = "隔离报表签名B"


def _call(client, headers, method: str, path: str, payload=None, expected: int = 200):
    """发请求并断言业务操作本身成功，返回 JSON。"""
    response = client.request(method.upper(), path, headers=headers, json=payload)
    assert response.status_code == expected, f"{method} {path} -> {response.status_code} {response.text}"
    return response.json()


def _approve_signature(signature_id: int) -> None:
    """签名只能由平台审核，这里直接改库置为 approved，供创建任务使用。"""
    with SessionLocal() as db:
        signature = db.get(Signature, signature_id)
        assert signature is not None
        signature.status = "approved"
        db.commit()


def _seed_tenant(client, token: str, suffix: str, phone: str, locked_phone: str, enterprise_id: int) -> dict:
    """按同一套模板给某个企业建齐资源，返回可直接用于越权用例的 id 与唯一标识。"""
    headers = {"Authorization": f"Bearer {token}"}
    data: dict = {"headers": headers}

    member = _call(
        client,
        headers,
        "POST",
        "/api/console/members",
        {
            "name": f"隔离会员{suffix}",
            "phone": phone,
            "level": "金卡会员",
            "tags": [f"隔离标签{suffix}"],
        },
    )
    group = _call(client, headers, "POST", "/api/console/member-groups", {"name": f"隔离分组{suffix}"})
    signature = _call(client, headers, "POST", "/api/console/signatures", {"content": f"隔离{suffix}签名"})
    _approve_signature(signature["id"])
    template = _call(
        client,
        headers,
        "POST",
        "/api/console/templates",
        {"title": f"隔离模板{suffix}", "content": "隔离回归测试短信内容", "category": "营销通知"},
    )
    campaign = _call(
        client,
        headers,
        "POST",
        "/api/console/campaigns",
        {
            "title": f"隔离任务{suffix}",
            "signature_id": signature["id"],
            "content": "隔离回归测试短信内容",
            "recipient": {"phones": [phone]},
        },
    )
    api_key = _call(client, headers, "POST", "/api/console/api-keys", {"name": f"隔离密钥{suffix}"})
    _call(client, headers, "POST", "/api/console/blacklist", {"phones": [locked_phone], "reason": "隔离回归"})
    ticket = _call(
        client,
        headers,
        "POST",
        "/api/console/tickets",
        {
            "title": f"隔离工单{suffix}",
            "category": "other",
            "priority": "normal",
            "content": "隔离回归测试工单内容",
        },
    )
    export = _call(client, headers, "POST", "/api/console/exports", {"kind": "members", "params": {}})
    schedule = _call(
        client,
        headers,
        "POST",
        "/api/console/schedules",
        {"name": f"隔离计划{suffix}", "cycle": "daily", "run_time": "09:00", "content": "隔离计划短信内容"},
    )
    rule = _call(
        client,
        headers,
        "POST",
        "/api/console/tag-rules",
        {"name": f"隔离规则{suffix}", "tag": f"自动标签{suffix}", "conditions": {"levels": ["金卡会员"]}},
    )
    view = _call(client, headers, "POST", "/api/console/reports/views", {"name": f"隔离视图{suffix}", "config": {}})
    recharge = _call(
        client,
        headers,
        "POST",
        "/api/console/billing/recharge-requests",
        {"amount": 100, "method": "线下转账", "remark": f"隔离充值申请{suffix}"},
    )
    link = _call(
        client,
        headers,
        "POST",
        "/api/console/links",
        {"title": f"隔离短链{suffix}", "target_url": f"https://example.com/isolation-{suffix}"},
    )
    auto_reply = _call(
        client,
        headers,
        "POST",
        "/api/console/auto-replies",
        {"keyword": f"隔离关键词{suffix}", "content": "隔离自动回复内容"},
    )
    subscription = _call(
        client,
        headers,
        "POST",
        "/api/console/subscriptions",
        {"name": f"隔离订阅{suffix}", "frequency": "daily", "run_time": "09:00", "channels": ["station"]},
    )
    invoice = _call(
        client,
        headers,
        "POST",
        "/api/console/invoices",
        {
            "amount": 10,
            "title_type": "company",
            "title": f"隔离发票{suffix}",
            "tax_no": "91330100MA2XXXXX1A",
        },
    )
    owner_id = _call(client, headers, "GET", "/api/auth/me")["user"]["id"]
    # 站内消息没有创建接口，直接落库一条未读消息，供「标记已读」越权用例使用
    with SessionLocal() as db:
        notification = Notification(
            enterprise_id=enterprise_id,
            category="system",
            title=f"隔离站内消息{suffix}",
            content="隔离回归测试消息",
            is_read=False,
        )
        db.add(notification)
        db.commit()
        notification_id = notification.id

    # 回收站用资源：建好后由本企业自己软删除，B 再尝试恢复/彻底删除
    recycled_member = _call(
        client,
        headers,
        "POST",
        "/api/console/members",
        {"name": f"回收站会员{suffix}", "phone": DELETED_PHONE_A if suffix == "A" else DELETED_PHONE_B},
    )
    _call(client, headers, "DELETE", f"/api/console/members/{recycled_member['id']}")
    recycled_template = _call(
        client,
        headers,
        "POST",
        "/api/console/templates",
        {"title": f"回收站模板{suffix}", "content": "回收站模板内容"},
    )
    _call(client, headers, "DELETE", f"/api/console/templates/{recycled_template['id']}")
    recycled_campaign = _call(
        client,
        headers,
        "POST",
        "/api/console/campaigns",
        {
            "title": f"回收站任务{suffix}",
            "signature_id": signature["id"],
            "content": "回收站任务短信内容",
            "recipient": {"phones": [phone]},
        },
    )
    _call(client, headers, "DELETE", f"/api/console/campaigns/{recycled_campaign['id']}")

    blacklist_rows = _call(client, headers, "GET", f"/api/console/blacklist?keyword={locked_phone}")
    assert blacklist_rows["total"] == 1

    data.update(
        {
            "ids": {
                "member": member["id"],
                "group": group["id"],
                "signature": signature["id"],
                "template": template["id"],
                "campaign": campaign["id"],
                "api_key": api_key["id"],
                "blacklist": blacklist_rows["items"][0]["id"],
                "ticket": ticket["id"],
                "export": export["id"],
                "schedule": schedule["id"],
                "rule": rule["id"],
                "view": view["id"],
                "recharge": recharge["id"],
                "recycle_member": recycled_member["id"],
                "recycle_template": recycled_template["id"],
                "recycle_campaign": recycled_campaign["id"],
                "team_user": owner_id,
                "link": link["id"],
                "auto_reply": auto_reply["id"],
                "subscription": subscription["id"],
                "invoice": invoice["id"],
                "notification": notification_id,
            },
            "member_name": member["name"],
            "member_phone": phone,
            "group_name": group["name"],
            "signature_text": signature["content"],
            "template_title": template["title"],
            "campaign_title": campaign["title"],
            "api_key_name": api_key["name"],
            "blacklist_phone": locked_phone,
            "ticket_no": ticket["no"],
            "ticket_title": ticket["title"],
            "schedule_name": schedule["name"],
            "rule_name": rule["name"],
            "view_name": view["name"],
            "recharge_remark": f"隔离充值申请{suffix}",
            "deleted_phone": recycled_member["phone"],
            "transaction_remark": f"隔离充值流水{suffix}",
            "link_title": link["title"],
            "auto_reply_keyword": auto_reply["keyword"],
            "subscription_name": subscription["name"],
            "invoice_title": invoice["title"],
            "notification_title": f"隔离站内消息{suffix}",
        }
    )
    return data


@pytest.fixture(scope="module")
def tenants(client):
    """创建 A/B 两个企业、各自 owner 账号，并建齐两侧资源。"""
    with SessionLocal() as db:
        created = []
        for suffix, code, name in (("A", "QAISO-A", "隔离回归企业A"), ("B", "QAISO-B", "隔离回归企业B")):
            enterprise = Enterprise(
                name=name,
                code=code,
                contact_name=f"负责人{suffix}",
                contact_phone=PHONE_A if suffix == "A" else PHONE_B,
                status="active",
                balance_cent=100000,
                price_cent=5,
                activated_at=now(),
            )
            db.add(enterprise)
            db.flush()
            db.add(
                User(
                    username=f"qa_iso_owner_{suffix.lower()}",
                    password_hash=hash_password(PASSWORD),
                    name=f"隔离企业{suffix}负责人",
                    role="enterprise",
                    sub_role="owner",
                    enterprise_id=enterprise.id,
                )
            )
            created.append((suffix, enterprise.id))
        db.commit()

    result = {}
    for suffix, enterprise_id in created:
        response = client.post(
            "/api/auth/login",
            json={"username": f"qa_iso_owner_{suffix.lower()}", "password": PASSWORD},
        )
        assert response.status_code == 200, response.text
        token = response.json()["token"]
        result[suffix.lower()] = {"ent_id": enterprise_id, "token": token}

    # 资金流水没有对外创建接口，直接落库（充值 + 消费各一条，带企业唯一备注）
    for suffix, item in result.items():
        with SessionLocal() as db:
            enterprise = db.get(Enterprise, item["ent_id"])
            db.add_all(
                [
                    Transaction(
                        enterprise_id=enterprise.id,
                        type="recharge",
                        amount_cent=10000,
                        balance_after=enterprise.balance_cent,
                        remark=f"隔离充值流水{suffix.upper()}",
                        operator="qa",
                    ),
                    Transaction(
                        enterprise_id=enterprise.id,
                        type="consume",
                        amount_cent=-50,
                        balance_after=enterprise.balance_cent - 50,
                        remark=f"隔离消费流水{suffix.upper()}",
                        operator="qa",
                    ),
                ]
            )
            db.commit()

    result["a"].update(
        _seed_tenant(client, result["a"]["token"], "A", PHONE_A, LOCKED_PHONE_A, result["a"]["ent_id"])
    )
    result["b"].update(
        _seed_tenant(client, result["b"]["token"], "B", PHONE_B, LOCKED_PHONE_B, result["b"]["ent_id"])
    )
    return result


def _fill(value, ids: dict):
    """把用例模板里的 "$member" 之类占位符替换成具体 id（当前用例都不含占位符，保留以备用）。"""
    if isinstance(value, str) and value.startswith("$"):
        return ids[value[1:]]
    if isinstance(value, dict):
        return {key: _fill(item, ids) for key, item in value.items()}
    if isinstance(value, list):
        return [_fill(item, ids) for item in value]
    return value


# 覆盖矩阵：说明 -> (方法, 路径模板, 请求体模板)。路径模板中的 {xxx} 取自 A 的资源 id。
FOREIGN_OPS = [
    ("会员-修改", "PUT", "/api/console/members/{member}", {"name": "越权改名", "phone": "19900000000"}),
    ("会员-删除", "DELETE", "/api/console/members/{member}", None),
    ("会员分组-修改", "PUT", "/api/console/member-groups/{group}", {"name": "越权分组"}),
    ("会员分组-删除", "DELETE", "/api/console/member-groups/{group}", None),
    ("模板-修改", "PUT", "/api/console/templates/{template}", {"title": "越权模板", "content": "越权模板内容"}),
    ("模板-删除", "DELETE", "/api/console/templates/{template}", None),
    ("签名-删除", "DELETE", "/api/console/signatures/{signature}", None),
    ("任务-详情", "GET", "/api/console/campaigns/{campaign}", None),
    ("任务-明细", "GET", "/api/console/campaigns/{campaign}/messages", None),
    ("任务-取消", "POST", "/api/console/campaigns/{campaign}/cancel", None),
    ("任务-删除", "DELETE", "/api/console/campaigns/{campaign}", None),
    ("任务-重发", "POST", "/api/console/campaigns/{campaign}/retry", None),
    ("API密钥-重置", "POST", "/api/console/api-keys/{api_key}/reset", None),
    ("API密钥-删除", "DELETE", "/api/console/api-keys/{api_key}", None),
    ("黑名单-删除", "DELETE", "/api/console/blacklist/{blacklist}", None),
    ("工单-详情", "GET", "/api/console/tickets/{ticket}", None),
    ("工单-回复", "POST", "/api/console/tickets/{ticket}/reply", {"content": "越权回复"}),
    ("工单-关闭", "POST", "/api/console/tickets/{ticket}/close", None),
    ("导出-下载", "GET", "/api/console/exports/{export}/download", None),
    ("导出-删除", "DELETE", "/api/console/exports/{export}", None),
    ("周期计划-修改", "PUT", "/api/console/schedules/{schedule}", {"name": "越权计划", "content": "越权计划内容"}),
    ("周期计划-删除", "DELETE", "/api/console/schedules/{schedule}", None),
    ("周期计划-启停", "POST", "/api/console/schedules/{schedule}/toggle", None),
    ("标签规则-修改", "PUT", "/api/console/tag-rules/{rule}", {"name": "越权规则", "tag": "越权标签", "conditions": {"levels": ["金卡会员"]}}),
    ("标签规则-删除", "DELETE", "/api/console/tag-rules/{rule}", None),
    ("标签规则-执行", "POST", "/api/console/tag-rules/{rule}/apply", None),
    ("报表视图-删除", "DELETE", "/api/console/reports/views/{view}", None),
    ("报表导出-指定他人任务", "GET", "/api/console/reports/export?campaign_id={campaign}", None),
    ("回收站-恢复会员", "POST", "/api/console/recycle/member/{recycle_member}/restore", None),
    ("回收站-恢复模板", "POST", "/api/console/recycle/template/{recycle_template}/restore", None),
    ("回收站-恢复任务", "POST", "/api/console/recycle/campaign/{recycle_campaign}/restore", None),
    ("回收站-彻底删除会员", "DELETE", "/api/console/recycle/member/{recycle_member}", None),
    ("回收站-彻底删除模板", "DELETE", "/api/console/recycle/template/{recycle_template}", None),
    ("回收站-彻底删除任务", "DELETE", "/api/console/recycle/campaign/{recycle_campaign}", None),
    ("团队账号-修改", "PUT", "/api/console/team/{team_user}", {"username": "iso_user", "name": "越权账号", "role": "operator"}),
    ("团队账号-强制下线", "POST", "/api/console/team/{team_user}/force-logout", None),
    ("团队账号-删除", "DELETE", "/api/console/team/{team_user}", None),
    ("API密钥-修改", "PUT", "/api/console/api-keys/{api_key}", {"name": "越权密钥"}),
    ("短链-删除", "DELETE", "/api/console/links/{link}", None),
    ("自动回复-修改", "PUT", "/api/console/auto-replies/{auto_reply}", {"keyword": "越权关键词", "content": "越权回复"}),
    ("自动回复-删除", "DELETE", "/api/console/auto-replies/{auto_reply}", None),
    ("报表订阅-启停", "POST", "/api/console/subscriptions/{subscription}/toggle", None),
    ("报表订阅-测试推送", "POST", "/api/console/subscriptions/{subscription}/test", None),
    ("报表订阅-删除", "DELETE", "/api/console/subscriptions/{subscription}", None),
    ("站内消息-标记已读", "POST", "/api/console/notifications/{notification}/read", None),
    ("发票-取消", "POST", "/api/console/invoices/{invoice}/cancel", None),
    ("任务-提交", "POST", "/api/console/campaigns/{campaign}/submit", None),
    ("任务-复制", "POST", "/api/console/campaigns/{campaign}/copy", None),
    ("任务-继续", "POST", "/api/console/campaigns/{campaign}/resume", None),
    ("模板-提交审核", "POST", "/api/console/templates/{template}/submit", None),
    ("模板-测试发送", "POST", "/api/console/templates/{template}/test-send", {"phone": "19900000000"}),
    ("周期计划-立即执行", "POST", "/api/console/schedules/{schedule}/run", None),
]


@pytest.mark.parametrize("case", FOREIGN_OPS, ids=[item[0] for item in FOREIGN_OPS])
def test_foreign_resource_operations_rejected(client, tenants, case):
    """B 对 A 资源的详情/修改/删除全部拒绝，且与「资源不存在」的返回完全一致。"""
    label, method, path_template, payload = case
    b_headers = tenants["b"]["headers"]
    a_ids = tenants["a"]["ids"]
    forged_ids = {key: FORGED_ID_BASE + index for index, key in enumerate(sorted(a_ids))}

    foreign = client.request(
        method,
        path_template.format(**a_ids),
        headers=b_headers,
        json=_fill(payload, a_ids) if payload is not None else None,
    )
    missing = client.request(
        method,
        path_template.format(**forged_ids),
        headers=b_headers,
        json=_fill(payload, forged_ids) if payload is not None else None,
    )

    assert foreign.status_code in (403, 404), f"{label} 越权未被拦截：{foreign.status_code} {foreign.text}"
    assert foreign.status_code != 200, f"{label} 越权请求返回 200"
    assert foreign.status_code == missing.status_code, (
        f"{label} 越权与不存在的返回不一致：越权 {foreign.status_code} / 不存在 {missing.status_code}"
    )


def test_batch_operations_ignore_foreign_ids(client, tenants):
    """批量接口按 id 集合操作：不能因入参含他人 id 而返回 404，但必须影响 0 条。"""
    a, b = tenants["a"], tenants["b"]
    a_headers, b_headers = a["headers"], b["headers"]
    foreign_ids = [a["ids"]["member"], a["ids"]["recycle_member"], FORGED_ID_BASE + 1]

    deleted = client.post(
        "/api/console/members/batch-delete", headers=b_headers, json={"ids": foreign_ids}
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] == 0

    for path, payload in (
        ("/api/console/members/batch-group", {"ids": foreign_ids, "group_id": None}),
        ("/api/console/members/batch-level", {"ids": foreign_ids, "level": "银卡会员"}),
        ("/api/console/member-tags/batch", {"ids": foreign_ids, "add": ["越权标签"]}),
    ):
        response = client.post(path, headers=b_headers, json=payload)
        assert response.status_code == 200, f"{path} -> {response.status_code} {response.text}"
        assert response.json()["updated"] == 0, f"{path} 影响了他人数据：{response.text}"

    # 以他人分组 id 做批量入参：与使用不存在的分组 id 返回一致（400），不泄露分组存在性
    for group_id in (a["ids"]["group"], FORGED_ID_BASE + 99):
        response = client.post(
            "/api/console/members/batch-group",
            headers=b_headers,
            json={"ids": [a["ids"]["member"]], "group_id": group_id},
        )
        assert response.status_code == 400, response.text

    listed = client.get("/api/console/members", headers=a_headers, params={"keyword": a["member_phone"]}).json()
    assert listed["total"] == 1
    member = listed["items"][0]
    assert member["name"] == a["member_name"]
    assert member["level"] == "金卡会员"
    assert member["tags"] == ["隔离标签A"]


def test_estimate_rejects_foreign_signature(client, tenants):
    """以他人签名 id 预估：与不存在的签名返回一致，且不泄露他人签名内容。"""
    a, b = tenants["a"], tenants["b"]
    payload = {"signature_id": a["ids"]["signature"], "content": "隔离回归测试内容"}
    foreign = client.post("/api/console/estimate", headers=b["headers"], json=payload)
    payload["signature_id"] = FORGED_ID_BASE + 7
    missing = client.post("/api/console/estimate", headers=b["headers"], json=payload)
    assert foreign.status_code == 400, foreign.text
    assert foreign.status_code == missing.status_code
    assert a["signature_text"] not in foreign.text


def test_foreign_attempts_leave_data_intact(client, tenants):
    """B 的一轮越权操作后，A 侧数据保持原样；B 自己看不到任何 A 的唯一标识。"""
    a, b = tenants["a"], tenants["b"]
    a_headers = a["headers"]

    member = client.get("/api/console/members", headers=a_headers, params={"keyword": a["member_phone"]}).json()
    assert member["total"] == 1 and member["items"][0]["name"] == a["member_name"]

    group_names = [item["name"] for item in client.get("/api/console/member-groups", headers=a_headers).json()["items"]]
    assert a["group_name"] in group_names

    templates = client.get("/api/console/templates", headers=a_headers, params={"keyword": a["template_title"]}).json()
    assert templates["total"] == 1

    signatures = [item["content"] for item in client.get("/api/console/signatures", headers=a_headers).json()]
    assert a["signature_text"] in signatures

    campaign = client.get(f"/api/console/campaigns/{a['ids']['campaign']}", headers=a_headers)
    assert campaign.status_code == 200, campaign.text
    assert campaign.json()["title"] == a["campaign_title"]
    assert campaign.json()["status"] == "draft"

    ticket = client.get(f"/api/console/tickets/{a['ids']['ticket']}", headers=a_headers)
    assert ticket.status_code == 200, ticket.text
    assert ticket.json()["status"] == "open"
    assert ticket.json()["reply_count"] == 1

    schedules = [item["name"] for item in client.get("/api/console/schedules", headers=a_headers).json()["items"]]
    assert a["schedule_name"] in schedules

    rules = [item["name"] for item in client.get("/api/console/tag-rules", headers=a_headers).json()["items"]]
    assert a["rule_name"] in rules

    views = [item["name"] for item in client.get("/api/console/reports/views", headers=a_headers).json()["items"]]
    assert a["view_name"] in views

    keys = [item["name"] for item in client.get("/api/console/api-keys", headers=a_headers).json()]
    assert a["api_key_name"] in keys

    blacklist = client.get(
        "/api/console/blacklist", headers=a_headers, params={"keyword": a["blacklist_phone"]}
    ).json()
    assert blacklist["total"] == 1

    exports = [item["id"] for item in client.get("/api/console/exports", headers=a_headers).json()["items"]]
    assert a["ids"]["export"] in exports

    team_ids = [item["id"] for item in client.get("/api/console/team", headers=a_headers).json()]
    assert a["ids"]["team_user"] in team_ids

    links = [item["title"] for item in client.get("/api/console/links", headers=a_headers).json()["items"]]
    assert a["link_title"] in links

    replies = [item["keyword"] for item in client.get("/api/console/auto-replies", headers=a_headers).json()["items"]]
    assert a["auto_reply_keyword"] in replies

    subscriptions = client.get("/api/console/subscriptions", headers=a_headers).json()["items"]
    assert any(item["name"] == a["subscription_name"] and item["enabled"] is True for item in subscriptions)

    invoices = client.get("/api/console/invoices", headers=a_headers).json()["items"]
    assert any(item["title"] == a["invoice_title"] and item["status"] == "pending" for item in invoices)

    notifications = client.get("/api/console/notifications", headers=a_headers).json()["items"]
    assert any(item["title"] == a["notification_title"] and item["is_read"] is False for item in notifications)

    # B 侧列表：按 A 的唯一标识检索，必须检索不到
    b_headers = b["headers"]
    assert client.get("/api/console/members", headers=b_headers, params={"keyword": a["member_phone"]}).json()["total"] == 0
    assert a["group_name"] not in [
        item["name"] for item in client.get("/api/console/member-groups", headers=b_headers).json()["items"]
    ]
    assert client.get("/api/console/templates", headers=b_headers, params={"keyword": a["template_title"]}).json()["total"] == 0
    assert a["signature_text"] not in [
        item["content"] for item in client.get("/api/console/signatures", headers=b_headers).json()
    ]
    assert client.get("/api/console/campaigns", headers=b_headers, params={"keyword": a["campaign_title"]}).json()["total"] == 0
    assert a["api_key_name"] not in [item["name"] for item in client.get("/api/console/api-keys", headers=b_headers).json()]
    assert client.get("/api/console/blacklist", headers=b_headers, params={"keyword": a["blacklist_phone"]}).json()["total"] == 0
    assert a["ticket_no"] not in [item["no"] for item in client.get("/api/console/tickets", headers=b_headers).json()["items"]]
    assert a["ids"]["export"] not in [item["id"] for item in client.get("/api/console/exports", headers=b_headers).json()["items"]]
    assert a["schedule_name"] not in [item["name"] for item in client.get("/api/console/schedules", headers=b_headers).json()["items"]]
    assert a["rule_name"] not in [item["name"] for item in client.get("/api/console/tag-rules", headers=b_headers).json()["items"]]
    assert a["view_name"] not in [item["name"] for item in client.get("/api/console/reports/views", headers=b_headers).json()["items"]]
    transactions = client.get("/api/console/billing/transactions", headers=b_headers, params={"size": 100}).json()
    transaction_remarks = [item.get("remark") or "" for item in transactions["items"]]
    assert "隔离充值流水A" not in transaction_remarks
    assert "隔离消费流水A" not in transaction_remarks
    assert "隔离充值流水B" in transaction_remarks
    assert a["recharge_remark"] not in [
        item["remark"] for item in client.get("/api/console/billing/recharge-requests", headers=b_headers).json()["items"]
    ]
    assert a["deleted_phone"] not in [
        item["phone"] for item in client.get("/api/console/recycle", headers=b_headers, params={"type": "member"}).json()["items"]
    ]


def test_recycle_restore_by_owner_still_works(client, tenants):
    """越权用例之后，资源归属企业自己恢复回收站记录仍然正常（确认修复没有破坏租户内行为）。"""
    a = tenants["a"]
    restored = client.post(
        f"/api/console/recycle/member/{a['ids']['recycle_member']}/restore", headers=a["headers"]
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["message"] == "已恢复"

    listed = client.get(
        "/api/console/members", headers=a["headers"], params={"keyword": a["deleted_phone"]}
    ).json()
    assert listed["total"] == 1


def test_enterprise_token_forbidden_on_admin_api(client, tenants):
    """企业令牌访问任何管理端接口一律 403（含带路径参数与需要请求体的接口）。"""
    b_headers = tenants["b"]["headers"]
    paths = client.app.openapi()["paths"]
    admin_ops = [
        (path, method)
        for path, methods in paths.items()
        if path.startswith("/api/admin/")
        for method in methods
    ]
    assert len(admin_ops) >= 50, f"管理端接口数量异常：{len(admin_ops)}"

    failed = []
    for path, method in admin_ops:
        url = path.replace("{enterprise_id}", "1").replace("{channel_id}", "1").replace("{package_id}", "1")
        url = url.replace("{word_id}", "1").replace("{template_id}", "1").replace("{audit_type}", "campaign")
        url = url.replace("{item_id}", "1").replace("{campaign_id}", "1").replace("{user_id}", "1")
        url = url.replace("{invoice_id}", "1").replace("{ticket_id}", "1")
        response = client.request(method.upper(), url, headers=b_headers, json={})
        if response.status_code != 403:
            failed.append((method.upper(), url, response.status_code))
    assert not failed, f"企业令牌访问管理端未被拒绝：{failed}"


def test_reports_dashboard_and_segments_exclude_other_tenant(client, tenants):
    """报表/看板/会员分层只统计本企业：用不同签名文案与条数制造可区分的标记数据。"""
    a, b = tenants["a"], tenants["b"]

    def _insert_markers(tenant: dict, signature_text: str, phones: list[str]) -> None:
        with SessionLocal() as db:
            member_id = db.scalar(
                select(Member.id).where(Member.enterprise_id == tenant["ent_id"]).order_by(Member.id)
            )
            campaign = Campaign(
                enterprise_id=tenant["ent_id"],
                title=f"隔离报表任务{signature_text[-1]}",
                signature_text=signature_text,
                content="隔离报表内容",
                send_type="now",
                status="finished",
                total_count=len(phones),
                success_count=len(phones),
                deliver_count=len(phones),
                unit_price_cent=5,
                total_cost_cent=len(phones) * 5,
                created_at=now(),
                finished_at=now(),
            )
            db.add(campaign)
            db.flush()
            for phone in phones:
                db.add(
                    SmsMessage(
                        enterprise_id=tenant["ent_id"],
                        campaign_id=campaign.id,
                        member_id=member_id,
                        phone=phone,
                        content="隔离报表内容",
                        parts=1,
                        status="delivered",
                        provider="mock",
                        cost_cent=5,
                        sent_at=now(),
                    )
                )
            db.commit()

    _insert_markers(a, REPORT_SIGNATURE_A, REPORT_PHONES_A)
    _insert_markers(b, REPORT_SIGNATURE_B, REPORT_PHONES_B)

    overview_a = client.get("/api/console/reports/overview", headers=a["headers"], params={"days": 1})
    overview_b = client.get("/api/console/reports/overview", headers=b["headers"], params={"days": 1})
    assert overview_a.status_code == 200 and overview_b.status_code == 200
    data_a, data_b = overview_a.json(), overview_b.json()
    assert data_a["total"] == len(REPORT_PHONES_A)
    assert data_b["total"] == len(REPORT_PHONES_B)
    # by_signature 的文案统一回落为「未应用签名」，这里只校验合计口径按企业隔离
    assert sum(item["total"] for item in data_b["by_signature"]) == len(REPORT_PHONES_B)
    assert REPORT_SIGNATURE_A not in [item["name"] for item in data_b["by_signature"]]

    dashboard_b = client.get("/api/console/dashboard", headers=b["headers"]).json()
    assert dashboard_b["today"]["sent"] == len(REPORT_PHONES_B)
    assert dashboard_b["campaign_total"] >= 1

    segments_b = client.get("/api/console/members/segments", headers=b["headers"]).json()
    assert segments_b["total"] == 1  # B 只建了 1 位会员
    level_counts = {item["name"]: item["count"] for item in segments_b["levels"]}
    assert level_counts["金卡会员"] == 1

    pivot_b = client.post(
        "/api/console/reports/pivot",
        headers=b["headers"],
        json={"dimensions": ["signature"], "metrics": ["total"], "start": "", "end": ""},
    )
    assert pivot_b.status_code == 200, pivot_b.text
    rows = pivot_b.json()["rows"]
    assert [item[0] for item in rows] == [REPORT_SIGNATURE_B]
    assert rows[0][1] == len(REPORT_PHONES_B)


def test_export_download_blocked_cross_tenant(client, tenants):
    """A 的导出文件真实存在时，A 可下载 200，B 仍必须 404。"""
    from app.services.exports import EXPORT_DIR

    a, b = tenants["a"], tenants["b"]
    filename = "tenant-isolation-a-only.xlsx"
    path = EXPORT_DIR / filename
    path.write_bytes(b"tenant-a-only")
    with SessionLocal() as db:
        task = db.get(ExportTask, a["ids"]["export"])
        task.status = "done"
        task.filename = filename
        task.rows = 1
        db.commit()
    try:
        own = client.get(f"/api/console/exports/{a['ids']['export']}/download", headers=a["headers"])
        assert own.status_code == 200, own.text
        assert own.content == b"tenant-a-only"

        foreign = client.get(f"/api/console/exports/{a['ids']['export']}/download", headers=b["headers"])
        assert foreign.status_code == 404, foreign.text
    finally:
        path.unlink(missing_ok=True)

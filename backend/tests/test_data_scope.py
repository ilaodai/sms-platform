"""企业子账号数据权限：按会员分组/标签限制可见范围。

设计要点（改动前请先读）：
1. 独立企业 + 4 位会员（2 个分组、互不相同的标签）、1 条已审核签名，全部直接落库，
   避免与 demo 种子数据或其他用例互相污染；
2. 子账号覆盖四种范围：仅分组、仅标签、分组∪标签（并集）、空（不限制），
   外加强制对照的企业主账号；
3. 断言覆盖会员列表/导出/分层统计、批量操作、发送记录、上行会话与收件人解析（预估 + 建任务），
   群发任务只核对 total_count 与预估人数，不真正发送。
"""

import io
from datetime import timedelta

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.db import SessionLocal, now
from app.models import (
    Enterprise,
    InboundMessage,
    Member,
    MemberGroup,
    Signature,
    SmsMessage,
    User,
)
from app.security import hash_password

PASSWORD = "Scope123456"

PHONE_A1 = "19922220001"
PHONE_A2 = "19922220002"
PHONE_B1 = "19922220003"
PHONE_U1 = "19922220004"
PHONE_UNKNOWN = "19922229999"  # 不属于任何会员的外部号码

TAG_A = "范围标签A"
TAG_B = "范围标签B"
TAG_OTHER = "其他标签"
TAG_PLAIN = "普通标签"


def _login(client, username: str) -> str:
    response = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200, f"登录失败 {username}: {response.text}"
    return response.json()["token"]


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def env(client):
    """建立独立企业与子账号矩阵，返回 id、手机号与各账号令牌。"""
    with SessionLocal() as db:
        enterprise = Enterprise(
            name="数据权限回归企业",
            code="QASCOPE-MAIN",
            contact_name="范围负责人",
            contact_phone=PHONE_A1,
            status="active",
            balance_cent=100000,
            price_cent=5,
            activated_at=now(),
        )
        other = Enterprise(
            name="数据权限回归他人企业",
            code="QASCOPE-OTHER",
            contact_name="他人负责人",
            contact_phone=PHONE_UNKNOWN,
            status="active",
            balance_cent=100000,
            price_cent=5,
            activated_at=now(),
        )
        db.add_all([enterprise, other])
        db.flush()

        group_a = MemberGroup(enterprise_id=enterprise.id, name="范围分组A")
        group_b = MemberGroup(enterprise_id=enterprise.id, name="范围分组B")
        foreign_group = MemberGroup(enterprise_id=other.id, name="他人分组")
        db.add_all([group_a, group_b, foreign_group])
        db.flush()

        members = {
            "a1": Member(enterprise_id=enterprise.id, group_id=group_a.id, name="范围会员A1", phone=PHONE_A1, tags=[TAG_A]),
            "a2": Member(enterprise_id=enterprise.id, group_id=group_a.id, name="范围会员A2", phone=PHONE_A2, tags=[TAG_OTHER]),
            "b1": Member(enterprise_id=enterprise.id, group_id=group_b.id, name="范围会员B1", phone=PHONE_B1, tags=[TAG_B]),
            "u1": Member(enterprise_id=enterprise.id, group_id=None, name="范围会员U1", phone=PHONE_U1, tags=[TAG_PLAIN]),
        }
        db.add_all(list(members.values()))
        db.flush()

        signature = Signature(
            enterprise_id=enterprise.id, content="范围签名", status="approved", reviewed_at=now()
        )
        db.add(signature)

        db.add_all(
            [
                User(
                    username="qa_scope_owner",
                    password_hash=hash_password(PASSWORD),
                    name="范围企业主账号",
                    role="enterprise",
                    sub_role="owner",
                    enterprise_id=enterprise.id,
                ),
                User(
                    username="qa_scope_group",
                    password_hash=hash_password(PASSWORD),
                    name="仅分组子账号",
                    role="enterprise",
                    sub_role="operator",
                    enterprise_id=enterprise.id,
                    scope_group_ids=[group_a.id],
                    scope_tags=[],
                ),
                User(
                    username="qa_scope_tag",
                    password_hash=hash_password(PASSWORD),
                    name="仅标签子账号",
                    role="enterprise",
                    sub_role="viewer",
                    enterprise_id=enterprise.id,
                    scope_group_ids=[],
                    scope_tags=[TAG_A],
                ),
                User(
                    username="qa_scope_union",
                    password_hash=hash_password(PASSWORD),
                    name="并集子账号",
                    role="enterprise",
                    sub_role="operator",
                    enterprise_id=enterprise.id,
                    scope_group_ids=[group_b.id],
                    scope_tags=[TAG_A],
                ),
                User(
                    username="qa_scope_all",
                    password_hash=hash_password(PASSWORD),
                    name="不限制子账号",
                    role="enterprise",
                    sub_role="viewer",
                    enterprise_id=enterprise.id,
                    scope_group_ids=[],
                    scope_tags=[],
                ),
            ]
        )

        # 发送记录：4 条带 member_id + 1 条无 member_id 但手机号命中可见会员 + 1 条外部号码
        # 发送时间早于默认 24 小时频控窗口，避免影响后续预估用例的收件人解析
        sent_at = now() - timedelta(days=3)
        for key, phone, member_id in (
            ("a1", PHONE_A1, members["a1"].id),
            ("a2", PHONE_A2, members["a2"].id),
            ("b1", PHONE_B1, members["b1"].id),
            ("u1", PHONE_U1, members["u1"].id),
            ("none", PHONE_A1, None),
        ):
            db.add(
                SmsMessage(
                    enterprise_id=enterprise.id,
                    member_id=member_id,
                    phone=phone,
                    content=f"范围回归短信 {key}",
                    status="success",
                    sent_at=sent_at,
                )
            )
        db.add(
            SmsMessage(
                enterprise_id=enterprise.id,
                member_id=None,
                phone=PHONE_UNKNOWN,
                content="范围回归短信 外部号码",
                status="success",
                sent_at=sent_at,
            )
        )

        # 上行会话：可见会员 A1、范围外会员 B1、外部号码各 1 条未读
        for phone in (PHONE_A1, PHONE_B1, PHONE_UNKNOWN):
            db.add(
                InboundMessage(
                    enterprise_id=enterprise.id,
                    phone=phone,
                    content="范围回归上行内容",
                    handled=False,
                )
            )
        db.commit()

        data = {
            "ent_id": enterprise.id,
            "group_a": group_a.id,
            "group_b": group_b.id,
            "foreign_group": foreign_group.id,
            "signature_id": signature.id,
            "member_ids": {key: item.id for key, item in members.items()},
        }

    tokens = {
        "owner": _login(client, "qa_scope_owner"),
        "group": _login(client, "qa_scope_group"),
        "tag": _login(client, "qa_scope_tag"),
        "union": _login(client, "qa_scope_union"),
        "all": _login(client, "qa_scope_all"),
    }
    data["tokens"] = tokens
    data["headers"] = {key: _headers(value) for key, value in tokens.items()}
    return data


def _phones(payload: dict) -> set[str]:
    return {item["phone"] for item in payload["items"]}


def _members(client, headers, **params) -> dict:
    response = client.get("/api/console/members", headers=headers, params={"size": 100, **params})
    assert response.status_code == 200, response.text
    return response.json()


def _all_groups_recipient(env: dict) -> dict:
    """等价「全部会员」：勾选本企业全部分组，且不限标签/等级。"""
    return {
        "group_ids": [env["group_a"], env["group_b"]],
        "tags": [],
        "levels": [],
        "activity": [],
        "phones": [],
        "member_ids": [],
    }


def test_member_list_export_and_segments_scoped(client, env):
    """会员列表、导出与分层统计只包含可见范围内的会员。"""
    group_headers = env["headers"]["group"]
    listed = _members(client, group_headers)
    assert listed["total"] == 2
    assert _phones(listed) == {PHONE_A1, PHONE_A2}

    # 仅标签：跨分组只命中带该标签的会员
    tagged = _members(client, env["headers"]["tag"])
    assert tagged["total"] == 1
    assert _phones(tagged) == {PHONE_A1}

    # 分组 ∪ 标签
    union = _members(client, env["headers"]["union"])
    assert _phones(union) == {PHONE_A1, PHONE_B1}

    # 两项为空：不限制，可见全部；企业主账号同样不受限
    assert _members(client, env["headers"]["all"])["total"] == 4
    assert _members(client, env["headers"]["owner"])["total"] == 4

    # 分层统计按范围收敛
    segments = client.get("/api/console/members/segments", headers=group_headers)
    assert segments.status_code == 200, segments.text
    assert segments.json()["total"] == 2
    owner_segments = client.get("/api/console/members/segments", headers=env["headers"]["owner"])
    assert owner_segments.json()["total"] == 4

    # 导出文件只包含范围内会员
    exported = client.get("/api/console/members/export", headers=group_headers)
    assert exported.status_code == 200, exported.text
    sheet = load_workbook(io.BytesIO(exported.content)).active
    rows = list(sheet.iter_rows(min_row=2, values_only=True))
    phones = {row[1] for row in rows if row and row[1]}
    assert phones == {PHONE_A1, PHONE_A2}
    assert len(rows) == 2

    owner_export = client.get("/api/console/members/export", headers=env["headers"]["owner"])
    owner_sheet = load_workbook(io.BytesIO(owner_export.content)).active
    owner_phones = {row[1] for row in owner_sheet.iter_rows(min_row=2, values_only=True) if row and row[1]}
    assert owner_phones == {PHONE_A1, PHONE_A2, PHONE_B1, PHONE_U1}


def test_batch_operations_limited_to_scope(client, env):
    """批量接口只作用于可见会员，范围外 id 被忽略。"""
    headers = env["headers"]["group"]
    all_ids = list(env["member_ids"].values())

    leveled = client.post(
        "/api/console/members/batch-level", headers=headers, json={"ids": all_ids, "level": "银卡会员"}
    )
    assert leveled.status_code == 200, leveled.text
    assert leveled.json()["updated"] == 2

    tagged = client.post(
        "/api/console/member-tags/batch", headers=headers, json={"ids": all_ids, "add": ["批量标记"]}
    )
    assert tagged.status_code == 200, tagged.text
    assert tagged.json()["updated"] == 2

    # 范围外会员批量删除：与「不存在」一致，影响 0 条
    deleted = client.post(
        "/api/console/members/batch-delete",
        headers=headers,
        json={"ids": [env["member_ids"]["b1"], env["member_ids"]["u1"]]},
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] == 0

    with SessionLocal() as db:
        levels = {
            item.phone: item.level
            for item in db.scalars(select(Member).where(Member.enterprise_id == env["ent_id"])).all()
        }
    assert levels[PHONE_A1] == "银卡会员" and levels[PHONE_A2] == "银卡会员"
    assert levels[PHONE_B1] == "普通会员" and levels[PHONE_U1] == "普通会员"


def test_message_records_scoped(client, env):
    """发送记录：按 member_id 关联可见会员，无 member_id 的按手机号匹配。"""
    def _list(headers) -> dict:
        response = client.get("/api/console/messages", headers=headers, params={"size": 100})
        assert response.status_code == 200, response.text
        return response.json()

    group_rows = _list(env["headers"]["group"])
    assert group_rows["total"] == 3
    assert _phones(group_rows) == {PHONE_A1, PHONE_A2}
    assert PHONE_B1 not in [item["phone"] for item in group_rows["items"]]

    tag_rows = _list(env["headers"]["tag"])
    assert tag_rows["total"] == 2
    assert _phones(tag_rows) == {PHONE_A1}

    assert _list(env["headers"]["owner"])["total"] == 6
    assert _list(env["headers"]["all"])["total"] == 6


def test_inbound_conversations_scoped(client, env):
    """上行会话列表与详情：范围外号码不可见。"""
    headers = env["headers"]["group"]
    listed = client.get("/api/console/inbound/conversations", headers=headers)
    assert listed.status_code == 200, listed.text
    data = listed.json()
    assert data["total"] == 1
    assert _phones(data) == {PHONE_A1}
    assert data["unread"] == 1

    visible = client.get(f"/api/console/inbound/conversations/{PHONE_A1}", headers=headers)
    assert visible.status_code == 200, visible.text
    assert visible.json()["total"] == 1

    hidden = client.get(f"/api/console/inbound/conversations/{PHONE_B1}", headers=headers)
    assert hidden.status_code == 404, hidden.text
    missing = client.get("/api/console/inbound/conversations/19922228888", headers=headers)
    assert hidden.status_code == missing.status_code

    owner = client.get("/api/console/inbound/conversations", headers=env["headers"]["owner"]).json()
    assert {PHONE_A1, PHONE_B1, PHONE_UNKNOWN} <= _phones(owner)


def test_estimate_and_campaign_respect_scope(client, env):
    """群发收件人解析与 scope 取交集：预估人数与任务 total_count 均不越界。"""
    recipient = _all_groups_recipient(env)
    payload = {"signature_id": env["signature_id"], "content": "范围回归群发内容", "recipient": recipient}

    owner_estimate = client.post("/api/console/estimate", headers=env["headers"]["owner"], json=payload)
    assert owner_estimate.status_code == 200, owner_estimate.text
    assert owner_estimate.json()["count"] == 3

    group_estimate = client.post("/api/console/estimate", headers=env["headers"]["group"], json=payload)
    assert group_estimate.status_code == 200, group_estimate.text
    assert group_estimate.json()["count"] == 2

    union_estimate = client.post("/api/console/estimate", headers=env["headers"]["union"], json=payload)
    assert union_estimate.json()["count"] == 2

    # 手输号码同样受范围限制：范围外号码不会被解析成收件人
    manual = {
        "signature_id": env["signature_id"],
        "content": "范围回归手输号码",
        "recipient": {**recipient, "group_ids": [], "phones": [PHONE_A1, PHONE_B1, PHONE_UNKNOWN]},
    }
    manual_estimate = client.post("/api/console/estimate", headers=env["headers"]["group"], json=manual)
    assert manual_estimate.status_code == 200, manual_estimate.text
    assert manual_estimate.json()["count"] == 1

    # 子账号创建「全部会员」任务：total_count 与 scope 内人数一致
    created = client.post(
        "/api/console/campaigns",
        headers=env["headers"]["group"],
        json={"title": "范围回归全部会员任务", "signature_id": env["signature_id"], "content": "范围回归群发内容", "recipient": recipient},
    )
    assert created.status_code == 200, created.text
    assert created.json()["total_count"] == 2

    detail = client.get(f"/api/console/campaigns/{created.json()['id']}/messages", headers=env["headers"]["group"])
    assert detail.json()["total"] == 0  # 未真正发送，明细为空即范围外号码不会进入明细

    owner_created = client.post(
        "/api/console/campaigns",
        headers=env["headers"]["owner"],
        json={"title": "范围回归全部会员任务-owner", "signature_id": env["signature_id"], "content": "范围回归群发内容", "recipient": recipient},
    )
    assert owner_created.json()["total_count"] == 3


def test_team_scope_management(client, env):
    """团队接口：创建/更新返回数据范围，分组归属校验，scope-options 提供可选项。"""
    owner_headers = env["headers"]["owner"]
    options = client.get("/api/console/team/scope-options", headers=owner_headers)
    assert options.status_code == 200, options.text
    groups = {item["name"]: item["id"] for item in options.json()["groups"]}
    assert groups["范围分组A"] == env["group_a"]
    tags = {item["tag"] for item in options.json()["tags"]}
    assert {TAG_A, TAG_B, TAG_OTHER, TAG_PLAIN} <= tags

    created = client.post(
        "/api/console/team",
        headers=owner_headers,
        json={
            "username": "qa_scope_created",
            "name": "新建范围子账号",
            "password": PASSWORD,
            "role": "operator",
            "scope_group_ids": [env["group_a"]],
            "scope_tags": [TAG_B],
        },
    )
    assert created.status_code == 200, created.text
    data = created.json()
    assert data["scope_group_ids"] == [env["group_a"]]
    assert data["scope_tags"] == [TAG_B]
    assert data["scope_summary"] == "1 个分组 / 1 个标签"

    # 更新：清空范围后摘要回到「全部」
    updated = client.put(
        f"/api/console/team/{data['id']}",
        headers=owner_headers,
        json={
            "username": "qa_scope_created",
            "name": "新建范围子账号",
            "password": "",
            "role": "operator",
            "scope_group_ids": [],
            "scope_tags": [],
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["scope_summary"] == "全部"

    # 分组归属校验：他人企业分组与不存在的分组返回一致（400）
    for group_id in (env["foreign_group"], 999999):
        rejected = client.put(
            f"/api/console/team/{data['id']}",
            headers=owner_headers,
            json={
                "username": "qa_scope_created",
                "name": "新建范围子账号",
                "password": "",
                "role": "operator",
                "scope_group_ids": [group_id],
                "scope_tags": [],
            },
        )
        assert rejected.status_code == 400, rejected.text

    # 列表返回范围字段，owner 自身为「全部」
    listed = {item["username"]: item for item in client.get("/api/console/team", headers=owner_headers).json()}
    assert listed["qa_scope_group"]["scope_group_ids"] == [env["group_a"]]
    assert listed["qa_scope_group"]["scope_summary"] == "1 个分组"
    assert listed["qa_scope_owner"]["scope_summary"] == "全部"

    client.delete(f"/api/console/team/{data['id']}", headers=owner_headers)

"""会员管理：增删改查、软删除与回收站恢复、批量导入（xlsx 错误行与重复策略）。"""

import io

from openpyxl import Workbook

from app.models import Member

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _build_member_xlsx(rows: list[tuple[str, str, str]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "会员导入模板"
    sheet.append(["姓名", "手机号", "性别"])
    for row in rows:
        sheet.append(list(row))
    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def test_member_crud_and_recycle_restore(client, demo_token, auth_headers, db):
    """新增 → 修改 → 软删除 → 回收站可见 → 恢复。"""
    headers = auth_headers(demo_token)
    phone = "13712340101"

    created = client.post(
        "/api/console/members",
        headers=headers,
        json={"name": "回归会员", "phone": phone, "level": "银卡会员", "tags": ["回归"]},
    )
    assert created.status_code == 200
    member_id = created.json()["id"]

    updated = client.put(
        f"/api/console/members/{member_id}",
        headers=headers,
        json={"name": "回归会员改名", "phone": phone, "level": "金卡会员"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "回归会员改名"
    assert updated.json()["level"] == "金卡会员"

    # 同号码重复新增被拒绝
    duplicated = client.post(
        "/api/console/members", headers=headers, json={"name": "重复号码", "phone": phone}
    )
    assert duplicated.status_code == 400
    assert duplicated.json()["detail"] == "该手机号已存在"

    # 软删除：列表不可见，数据库仍有记录且 deleted_at 非空
    deleted = client.delete(f"/api/console/members/{member_id}", headers=headers)
    assert deleted.status_code == 200
    listed = client.get("/api/console/members", headers=headers, params={"keyword": phone})
    assert listed.json()["total"] == 0

    db.expire_all()
    row = db.get(Member, member_id)
    assert row is not None
    assert row.deleted_at is not None

    # 回收站中可见，并可恢复
    recycle = client.get("/api/console/recycle", headers=headers, params={"type": "member"})
    assert recycle.status_code == 200
    assert any(item["id"] == member_id and item["phone"] == phone for item in recycle.json()["items"])

    restored = client.post(f"/api/console/recycle/member/{member_id}/restore", headers=headers)
    assert restored.status_code == 200
    assert restored.json()["message"] == "已恢复"

    listed = client.get("/api/console/members", headers=headers, params={"keyword": phone})
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["name"] == "回归会员改名"


def test_member_import_with_errors_and_duplicate_strategy(client, demo_token, auth_headers):
    """导入：校验错误行明细、文件内重复，并验证 skip / update 两种重复策略。"""
    headers = auth_headers(demo_token)
    existing_phone = "13712340102"
    new_phone = "13712340103"
    created = client.post(
        "/api/console/members", headers=headers, json={"name": "已存在会员", "phone": existing_phone}
    )
    assert created.status_code == 200

    content = _build_member_xlsx(
        [
            ("导入新客", new_phone, "男"),
            ("错误手机号", "12345", "女"),
            ("文件内重复", new_phone, "男"),
            ("覆盖更新", existing_phone, "女"),
        ]
    )

    def _import(strategy: str):
        return client.post(
            "/api/console/members/import",
            headers=headers,
            files={"file": ("members.xlsx", content, XLSX_MIME)},
            data={"duplicate_strategy": strategy},
        )

    skipped = _import("skip")
    assert skipped.status_code == 200
    data = skipped.json()
    assert data["total"] == 4  # 表头之外共 4 行
    assert data["valid"] == 2
    assert data["imported"] == 1
    assert data["duplicated"] == 1
    assert data["invalid"] == 2
    errors = {(item["row"], item["phone"], item["reason"]) for item in data["errors"]}
    assert (3, "12345", "手机号格式不正确") in errors
    assert (4, new_phone, "文件内手机号重复") in errors

    # 新号码已入库，来源标记为 import
    listed = client.get("/api/console/members", headers=headers, params={"keyword": new_phone})
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["source"] == "import"

    # update 策略：两条号码均已存在，全部走覆盖更新
    updated = _import("update")
    assert updated.status_code == 200
    data = updated.json()
    assert data["imported"] == 0
    assert data["duplicated"] == 2
    assert data["updated"] == 2

    listed = client.get("/api/console/members", headers=headers, params={"keyword": existing_phone})
    assert listed.json()["items"][0]["name"] == "覆盖更新"

    # 非法策略直接拒绝
    assert _import("unknown").status_code == 400

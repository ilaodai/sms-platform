"""导出中心：创建导出任务 + 直接调用 build_file 生成 Excel 并校验行数。"""

from openpyxl import load_workbook
from sqlalchemy import func, select

from app.models import ExportTask, Member
from app.services import exports as export_service


def test_create_export_and_build_file(client, demo_token, auth_headers, db, tmp_path, monkeypatch):
    """创建任务后手动触发 build_file：文件落到临时目录，行数与库中会员数一致。"""
    headers = auth_headers(demo_token)
    enterprise_id = client.get("/api/auth/me", headers=headers).json()["enterprise"]["id"]

    created = client.post(
        "/api/console/exports", headers=headers, json={"kind": "members", "params": {}}
    )
    assert created.status_code == 200, created.text
    task = created.json()
    assert task["kind"] == "members"
    assert task["status"] == "pending"
    assert task["creator"] == "李经理"

    listed = client.get("/api/console/exports", headers=headers).json()
    assert any(item["id"] == task["id"] for item in listed["items"])

    # 导出线程在测试中已停用，这里直接调用生成逻辑，避免异步竞态
    monkeypatch.setattr(export_service, "EXPORT_DIR", tmp_path)
    expected_rows = db.scalar(
        select(func.count(Member.id)).where(
            Member.enterprise_id == enterprise_id, Member.deleted_at.is_(None)
        )
    )
    assert expected_rows > 0

    task_model = db.get(ExportTask, task["id"])
    path, rows = export_service.build_file(db, task_model)
    assert path.exists()
    assert path.parent == tmp_path
    assert path.suffix == ".xlsx"
    assert rows == expected_rows

    workbook = load_workbook(path)
    sheet = workbook.active
    assert sheet.title == "会员资料"
    assert sheet.max_row == expected_rows + 1
    assert [cell.value for cell in sheet[1]][:3] == ["姓名", "手机号", "性别"]


def test_export_reject_unknown_kind(client, demo_token, auth_headers):
    """不支持的导出类型直接拒绝。"""
    response = client.post(
        "/api/console/exports",
        headers=auth_headers(demo_token),
        json={"kind": "unknown", "params": {}},
    )
    assert response.status_code == 400

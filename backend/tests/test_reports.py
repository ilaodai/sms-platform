"""报表：reports/overview 的 by_hour / by_group 结构与合计一致性、短时缓存命中。"""

from datetime import datetime, timedelta

from app.db import now
from app.models import SmsMessage
from app.services.cache import report_cache


def _overview(client, headers, days: int = 7):
    return client.get(
        "/api/console/reports/overview", headers=headers, params={"days": days}
    )


def test_reports_overview_structure_and_totals(client, demo_token, auth_headers):
    response = _overview(client, auth_headers(demo_token))
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["range"]["days"] == 7
    assert data["total"] >= data["success"]
    assert data["fail"] == data["total"] - data["success"]

    # by_hour：固定 24 个时段，合计必须与总览一致
    by_hour = data["by_hour"]
    assert len(by_hour) == 24
    assert [item["hour"] for item in by_hour] == list(range(24))
    assert [item["label"] for item in by_hour][:3] == ["00:00", "01:00", "02:00"]
    assert sum(item["total"] for item in by_hour) == data["total"]
    assert sum(item["success"] for item in by_hour) == data["success"]
    for item in by_hour:
        assert item["fail"] == item["total"] - item["success"]

    # 按天序列同样需要对账
    assert sum(item["total"] for item in data["series"]) == data["total"]
    assert len(data["series"]) == 7

    # by_group：分组维度合计与总览一致，且每条记录的失败数自洽
    by_group = data["by_group"]
    assert isinstance(by_group, list) and by_group
    assert sum(item["total"] for item in by_group) == data["total"]
    assert sum(item["success"] for item in by_group) == data["success"]
    for item in by_group:
        assert item["name"]
        assert item["fail"] == item["total"] - item["success"]
        assert 0 <= item["rate"] <= 100


def test_reports_cache_hit(client, demo_token, auth_headers, db):
    """同一企业同一区间重复请求命中缓存：返回一致，且不重新统计新增数据。"""
    headers = auth_headers(demo_token)
    first = _overview(client, headers)
    assert first.status_code == 200
    payload = first.json()

    enterprise_id = client.get("/api/auth/me", headers=headers).json()["enterprise"]["id"]
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    key = (
        f"report:{enterprise_id}:{(today - timedelta(days=6)):%Y%m%d}:"
        f"{(today + timedelta(days=1)):%Y%m%d}"
    )
    assert report_cache.get(key) is not None

    second = _overview(client, headers)
    assert second.status_code == 200
    assert second.json() == payload

    # 缓存有效期内直接写库不会改变返回结果，说明命中的是缓存
    probe = SmsMessage(
        enterprise_id=enterprise_id,
        phone="13700009999",
        content="报表缓存校验专用",
        parts=1,
        status="success",
        provider="mock",
        cost_cent=0,
        sent_at=now(),
    )
    db.add(probe)
    db.commit()
    try:
        third = _overview(client, headers).json()
        assert third == payload
    finally:
        db.delete(probe)
        db.commit()

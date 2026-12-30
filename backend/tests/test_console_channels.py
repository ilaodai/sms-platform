"""企业端通道绑定：通道商元数据、密钥掩码与加密落库、默认通道、租户隔离与参数校验。

用例结束时会清掉所有企业级通道，避免残留通道影响后续发送相关用例。
"""

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.models import Channel, Enterprise
from app.providers.base import SendResult, registry
from app.services.engine import engine as sms_engine
from app.services.secrets import decrypt_config, encrypt_value, is_encrypted

MANDAO_CONFIG = {
    "sn": "SN-REGRESSION-001",
    "secret_key": "regression-secret-key",
    "base_url": "https://sms.example.com",
    "msgfmt": "15",
    "payload_mode": "canonical_json",
    "ext": "",
}


@pytest.fixture(autouse=True)
def cleanup_enterprise_channels(db):
    """清理本文件产生的企业级通道，保证其他用例只看到平台级通道。"""
    yield
    for item in db.scalars(select(Channel).where(Channel.enterprise_id.is_not(None))).all():
        db.delete(item)
    db.commit()


def _bind(client, headers, name="回归漫道通道", config=None):
    return client.post(
        "/api/console/channels",
        headers=headers,
        json={"provider": "mandao", "name": name, "config": config or MANDAO_CONFIG, "remark": "回归用例"},
    )


def test_providers_metadata_excludes_mock(client, demo_token, auth_headers):
    headers = auth_headers(demo_token)
    providers = client.get("/api/console/channels/providers", headers=headers).json()
    codes = {item["code"] for item in providers}
    assert "mandao" in codes
    assert "mock" not in codes
    mandao = next(item for item in providers if item["code"] == "mandao")
    keys = {item["key"] for item in mandao["fields"]}
    assert {"sn", "secret_key", "base_url"} <= keys
    secret_field = next(item for item in mandao["fields"] if item["key"] == "secret_key")
    assert secret_field["type"] == "password"


def test_bind_channel_masks_and_encrypts_config(client, demo_token, auth_headers, db):
    headers = auth_headers(demo_token)
    created = _bind(client, headers)
    assert created.status_code == 200, created.text
    data = created.json()
    assert data["provider"] == "mandao"
    assert data["provider_name"] == "漫道短信"
    assert data["config"]["secret_key"] == "******"
    assert data["config"]["sn"] == MANDAO_CONFIG["sn"]
    # 企业第一条通道直接作为默认通道
    assert data["is_default"] is True

    # 落库的密钥必须是密文
    db.expire_all()
    stored = db.get(Channel, data["id"])
    assert stored.enterprise_id is not None
    assert stored.config["secret_key"] != MANDAO_CONFIG["secret_key"]
    assert is_encrypted(stored.config["secret_key"])

    # 同一明文两次加密结果不同（随机 nonce）
    assert encrypt_value("same-secret") != encrypt_value("same-secret")

    # 列表只返回本企业通道，密钥始终掩码
    listed = client.get("/api/console/channels", headers=headers).json()
    mine = next(item for item in listed if item["id"] == data["id"])
    assert mine["config"]["secret_key"] == "******"


def test_update_keeps_secret_when_masked_and_sets_default(client, demo_token, auth_headers, db):
    headers = auth_headers(demo_token)
    first = _bind(client, headers, name="默认候选一").json()
    second = _bind(client, headers, name="默认候选二").json()

    # 用掩码回传配置：密钥保持原明文
    updated = client.put(
        f"/api/console/channels/{second['id']}",
        headers=headers,
        json={"name": "改名后的通道", "config": {**MANDAO_CONFIG, "secret_key": "******"}, "is_default": True},
    )
    assert updated.status_code == 200, updated.text
    db.expire_all()
    stored = db.get(Channel, second["id"])
    assert stored.name == "改名后的通道"
    assert decrypt_config(stored.config)["secret_key"] == MANDAO_CONFIG["secret_key"]
    assert stored.is_default is True
    # 同企业其他通道被取消默认
    assert db.get(Channel, first["id"]).is_default is False

    disabled = client.put(f"/api/console/channels/{second['id']}", headers=headers, json={"status": "disabled"})
    assert disabled.status_code == 200 and disabled.json()["status"] == "disabled"


def test_delete_default_promotes_remaining_channel(client, demo_token, auth_headers, db):
    headers = auth_headers(demo_token)
    first = _bind(client, headers, name="待删默认通道").json()
    second = _bind(client, headers, name="剩下的通道").json()
    client.put(f"/api/console/channels/{first['id']}", headers=headers, json={"is_default": True})

    removed = client.delete(f"/api/console/channels/{first['id']}", headers=headers)
    assert removed.status_code == 200
    db.expire_all()
    assert db.get(Channel, first["id"]) is None
    assert db.get(Channel, second["id"]).is_default is True


def test_parameter_validation_rejects_bad_address(client, demo_token, auth_headers):
    headers = auth_headers(demo_token)
    for base_url in ("http://127.0.0.1:8080", "http://192.168.1.10", "http://169.254.1.1", "ftp://sms.example.com"):
        response = _bind(client, headers, name="非法地址", config={**MANDAO_CONFIG, "base_url": base_url})
        assert response.status_code == 400, (base_url, response.text)
        assert "地址" in response.json()["detail"]

    missing = _bind(client, headers, name="缺少密钥", config={**MANDAO_CONFIG, "secret_key": ""})
    assert missing.status_code == 400
    assert "密钥" in missing.json()["detail"]


def test_tenant_isolation_and_engine_candidates(client, demo_token, admin_token, auth_headers, db, demo_profile):
    headers = auth_headers(demo_token)
    mine = _bind(client, headers, name="本企业专属通道").json()

    # 平台代其他企业绑定一条通道：本企业列表不可见
    other = db.scalars(select(Enterprise).where(Enterprise.id != demo_profile["id"])).first()
    assert other is not None
    foreign = client.post(
        "/api/admin/channels",
        headers=auth_headers(admin_token),
        json={"name": "其他企业通道", "provider": "mock", "config": {}, "enterprise_id": other.id},
    )
    assert foreign.status_code == 200, foreign.text
    assert foreign.json()["enterprise_id"] == other.id
    assert foreign.json()["enterprise_name"] == other.name

    listed = client.get("/api/console/channels", headers=headers).json()
    assert foreign.json()["id"] not in {item["id"] for item in listed}

    # 平台端按企业过滤，且返回 enterprise_id / enterprise_name
    admin_list = client.get(
        "/api/admin/channels", headers=auth_headers(admin_token), params={"enterprise_id": other.id}
    ).json()
    assert [item["id"] for item in admin_list] == [foreign.json()["id"]]
    assert admin_list[0]["enterprise_name"] == other.name
    all_channels = client.get("/api/admin/channels", headers=auth_headers(admin_token)).json()
    assert "enterprise_name" in all_channels[0]

    # 不能操作别的企业的通道
    assert (
        client.put(f"/api/console/channels/{foreign.json()['id']}", headers=headers, json={"name": "越权改名"}).status_code
        == 404
    )
    assert client.delete(f"/api/console/channels/{foreign.json()['id']}", headers=headers).status_code == 404

    # 引擎候选：本企业通道 + 平台级通道，不含其他企业通道
    db.expire_all()
    candidates = sms_engine._channel_candidates(
        db, SimpleNamespace(enterprise_id=demo_profile["id"], channel_id=None)
    )
    ids = {item.id for item in candidates}
    assert mine["id"] in ids
    assert foreign.json()["id"] not in ids
    assert all(item.enterprise_id in (None, demo_profile["id"]) for item in candidates)

    # 任务指定通道优先
    preferred = sms_engine._channel_candidates(
        db, SimpleNamespace(enterprise_id=demo_profile["id"], channel_id=mine["id"])
    )
    assert preferred[0].id == mine["id"]


def test_test_send_prefixes_signature_and_uses_decrypted_config(
    client, demo_token, auth_headers, monkeypatch
):
    headers = auth_headers(demo_token)
    channel = _bind(client, headers, name="测试发送通道").json()
    sent: dict = {}

    class FakeProvider:
        async def send(self, phone, content, config):
            sent.update({"phone": phone, "content": content, "config": config})
            return SendResult(True, provider_msg_id="FAKE-1")

    monkeypatch.setitem(registry, "mandao", FakeProvider())

    result = client.post(
        f"/api/console/channels/{channel['id']}/test",
        headers=headers,
        json={"phone": "13800138000", "content": "回归测试内容"},
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["success"] is True
    assert body["provider_msg_id"] == "FAKE-1"
    assert body["error_code"] == ""
    # 内容自动带企业默认签名前缀，且使用解密后的配置发送
    assert sent["content"].startswith("【") and sent["content"].endswith("回归测试内容")
    assert sent["config"]["secret_key"] == MANDAO_CONFIG["secret_key"]
    assert sent["phone"] == "13800138000"

    bad_phone = client.post(
        f"/api/console/channels/{channel['id']}/test", headers=headers, json={"phone": "12345"}
    )
    assert bad_phone.status_code == 400


def test_viewer_cannot_bind_channel(client, viewer_token, auth_headers):
    headers = auth_headers(viewer_token)
    assert client.get("/api/console/channels", headers=headers).status_code == 200
    assert _bind(client, headers, name="只读越权绑定").status_code == 403

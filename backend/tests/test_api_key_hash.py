"""开放接口密钥哈希存储回归测试。

覆盖：创建时一次性返回明文、库里只有 sha256 摘要与前缀、明文可正常调用开放接口、
篡改一个字即 401、重置后旧密钥失效、未迁移的历史明文记录仍可鉴权并被自动升级。
"""

import hashlib

from sqlalchemy import text

from app.models import ApiKey


def _create_key(client, headers, name: str) -> dict:
    response = client.post("/api/console/api-keys", headers=headers, json={"name": name})
    assert response.status_code == 200, response.text
    return response.json()


def _balance(client, api_key: str):
    return client.get("/api/open/v1/balance", headers={"X-Api-Key": api_key})


def test_create_returns_plaintext_once_and_stores_only_hash(client, auth_headers, demo_token, db):
    """新建密钥返回明文，数据库里只有 sha256 与前 8 位前缀，列表接口不再给明文。"""
    data = _create_key(client, auth_headers(demo_token), "qa-hash-key")
    plain = data["access_key"]
    assert plain.startswith("ak_")
    assert data["key_prefix"] == plain[:8]
    assert data["secret_key"].startswith("sk_")

    db.expire_all()
    row = db.get(ApiKey, data["id"])
    assert row.key_hash == hashlib.sha256(plain.encode()).hexdigest()
    assert row.key_hash != plain
    assert row.key_prefix == plain[:8]

    # 整张表里都搜不到明文（只有摘要）
    leaked = db.execute(
        text("SELECT COUNT(*) FROM api_keys WHERE access_key = :plain"), {"plain": plain}
    ).scalar()
    assert leaked == 0

    listing = client.get("/api/console/api-keys", headers=auth_headers(demo_token)).json()
    item = next(i for i in listing if i["id"] == data["id"])
    assert item["access_key"] != plain
    assert "已隐藏" in item["access_key"]
    assert item["key_prefix"] == plain[:8]


def test_plaintext_key_authenticates_and_tampering_is_rejected(client, auth_headers, demo_token):
    """明文可正常调用开放接口；篡改一个字后按摘要查不到，返回 401。"""
    data = _create_key(client, auth_headers(demo_token), "qa-hash-key-tamper")
    plain = data["access_key"]

    assert _balance(client, plain).status_code == 200

    tampered = plain[:-1] + ("a" if plain[-1] != "a" else "b")
    rejected = _balance(client, tampered)
    assert rejected.status_code == 401
    assert rejected.json()["detail"] == "API Key 无效或已停用"


def test_reset_rotates_hash_and_invalidates_old_key(client, auth_headers, demo_token):
    data = _create_key(client, auth_headers(demo_token), "qa-hash-key-reset")
    old_plain = data["access_key"]

    response = client.post(
        f"/api/console/api-keys/{data['id']}/reset", headers=auth_headers(demo_token)
    )
    assert response.status_code == 200, response.text
    rotated = response.json()
    new_plain = rotated["access_key"]
    assert new_plain != old_plain
    assert rotated["key_prefix"] == new_plain[:8]
    assert _balance(client, old_plain).status_code == 401
    assert _balance(client, new_plain).status_code == 200


def test_legacy_plaintext_row_still_authenticates_and_is_upgraded(client, db, demo_profile):
    """历史明文记录：迁移前后都能鉴权，首次鉴权成功即就地转成摘要存储。"""
    legacy = "ak_legacy0000000000000"
    row = ApiKey(
        enterprise_id=demo_profile["id"],
        name="qa-legacy-key",
        key_hash=legacy,  # 模拟未迁移的旧库：该列里存的还是明文
        key_prefix="",
        secret_key="sk_legacy0000000000000000000000",
    )
    db.add(row)
    db.commit()
    key_id = row.id

    assert _balance(client, legacy).status_code == 200

    db.expire_all()
    upgraded = db.get(ApiKey, key_id)
    assert upgraded.key_hash == hashlib.sha256(legacy.encode()).hexdigest()
    assert upgraded.key_prefix == legacy[:8]
    # 升级之后依旧能用同一把明文密钥
    assert _balance(client, legacy).status_code == 200

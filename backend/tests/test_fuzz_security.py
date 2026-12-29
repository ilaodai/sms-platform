"""安全 fuzz：对关键入口发送异常输入，断言不出现 500，也不回显堆栈与服务器路径。

载荷以固定恶意集合为主，再用 random 做随机组合（固定种子，结果可复现），
不引入 hypothesis 等额外依赖。断言只关心「不 500 + 响应安全」，
不绑定具体业务分支，因此接口调整后仍可作为安全基线。
"""

import random

from sqlalchemy import select

from app.models import Member

# 200/204 表示请求被安全接受（服务端已做截断/兜底），其余为预期内的拒绝状态
SAFE_STATUS = (200, 204, 400, 401, 403, 404, 413, 422, 429)
# 响应中绝不允许出现的痕迹：堆栈、ORM/驱动名称、服务器文件路径
LEAK_MARKERS = (
    "Traceback",
    "sqlalchemy",
    "SQLAlchemy",
    "sqlite3",
    "OperationalError",
    "IntegrityError",
    "/workspace",
    "app/routers",
    "site-packages",
)
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SQL_INJECTIONS = ["' OR '1'='1", "1;DROP TABLE members;--", "1 OR 1=1", "'||(SELECT 1)--"]


def assert_no_leak(response, label: str) -> None:
    """统一断言：状态码在白名单内，且响应体不含堆栈/ORM/服务器路径。"""
    assert response.status_code in SAFE_STATUS, f"{label} 返回 {response.status_code}: {response.text[:300]}"
    for marker in LEAK_MARKERS:
        assert marker not in response.text, f"{label} 响应泄漏 {marker}: {response.text[:300]}"


def _approved_signature_id(client, headers: dict) -> int:
    items = client.get("/api/console/signatures", headers=headers).json()
    return next(item["id"] for item in items if item["status"] == "approved")


def test_fuzz_login(client):
    """登录：超长、unicode、空值、JSON 类型错误均按 400/422/429 拒绝。"""
    long_text = "a" * 10240
    payloads = [
        {"username": long_text, "password": long_text},
        {"username": "用户名😀\x00", "password": "密码🙂"},
        {"username": "", "password": ""},
        {"username": SQL_INJECTIONS[0], "password": SQL_INJECTIONS[1]},
        {"username": 123456789, "password": 987654321},
        {"username": ["admin"], "password": {"x": 1}},
        {"username": True, "password": None},
        {},
    ]
    for index, payload in enumerate(payloads):
        assert_no_leak(client.post("/api/auth/login", json=payload), f"登录#{index}")


def test_fuzz_garbage_token(client):
    """令牌异常：空、超长、伪造、非 Bearer 一律 401，且不泄漏解析细节。"""
    values = [
        "",
        "Bearer",
        "Bearer " + "x" * 10000,
        "Bearer eyJhbGciOiJIUzI1NiJ9.e30.forged",
        "Basic YWRtaW46YWRtaW4=",
        "Bearer ..\\..\\etc\\passwd",
    ]
    for value in values:
        headers = {"Authorization": value} if value else {}
        assert_no_leak(client.get("/api/console/members", headers=headers), f"令牌:{value[:24]}")


def test_fuzz_member_create(client, demo_token, auth_headers, db):
    """会员新增：SQL 注入串、超长字段、非数组 tags、非法生日均不产生 500。"""
    headers = auth_headers(demo_token)
    cases = [
        {"phone": "1380000' OR '1'='1", "name": "注入"},
        {"phone": "1;DROP TABLE members;--", "name": "注入"},
        ({"phone": "13800009011", "name": "长" * 10240}),
        {"phone": "13800009012", "remark": "备注" * 5000, "gender": "男" * 100},
        {"phone": "13800009013", "tags": "vip"},
        {"phone": "13800009014", "tags": [None, 1, [2]]},
        {"phone": "13800009015", "birthday": "1990-13-45"},
        {"phone": "13800009016", "birthday": "0000-00-00T99:99"},
        {"phone": None, "name": "缺手机号"},
        {"phone": "13800009017", "group_id": "1 OR 1=1"},
        {"phone": "13800009018", "extra": "not-a-dict"},
        {"phone": "13800009019", "level": "等级" * 1000},
    ]
    for index, case in enumerate(cases):
        assert_no_leak(client.post("/api/console/members", headers=headers, json=case), f"会员新增#{index}")

    # 超长字段按列宽截断落库，避免 MySQL 严格模式下写库失败
    long_name = db.scalar(select(Member).where(Member.phone == "13800009011"))
    assert long_name is not None
    assert len(long_name.name) == 50
    assert len(long_name.level) <= 20

    # 注入串没有被当成手机号写入
    assert db.scalar(select(Member).where(Member.phone.like("%OR%'1'='1%"))) is None


def test_fuzz_member_import(client, demo_token, auth_headers):
    """会员导入：伪文件、空文件、错误扩展名、超大文件统一 400 并给出可读提示。"""
    headers = auth_headers(demo_token)
    cases = [
        ("fake.xlsx", b"PK\x03\x04garbage-not-xlsx", XLSX_MIME),
        ("empty.xlsx", b"", XLSX_MIME),
        ("binary.xlsx", b"\xff\xfe\x00\x00 not a zip", XLSX_MIME),
        ("evil.pdf", b"%PDF-1.7", "application/pdf"),
        ("huge.xlsx", b"0" * (11 * 1024 * 1024), XLSX_MIME),
    ]
    for name, content, content_type in cases:
        response = client.post(
            "/api/console/members/import",
            headers=headers,
            files={"file": (name, content, content_type)},
        )
        assert_no_leak(response, f"会员导入:{name}")
        assert response.status_code == 400, f"{name} 应被拒绝: {response.text[:200]}"

    # 手机号列带 SQL 注入串：只作为格式错误行返回，不会写入任何会员
    injected = client.post(
        "/api/console/members/import",
        headers=headers,
        files={"file": ("inject.csv", "姓名,手机号\n' OR 1=1,1380000' OR '1'='1\n".encode(), "text/csv")},
    )
    assert_no_leak(injected, "会员导入:注入csv")
    assert injected.status_code == 200
    assert injected.json()["imported"] == 0
    assert injected.json()["invalid"] == 1


def test_fuzz_campaign_create(client, demo_token, auth_headers):
    """任务创建：超长内容、recipient 结构异常、负数单价、非法定时时间均不产生 500。"""
    headers = auth_headers(demo_token)
    base = {
        "title": "fuzz 任务",
        "signature_id": _approved_signature_id(client, headers),
        "content": "测试 {name}",
        "recipient": {"phones": ["13800009999"]},
    }
    cases = [
        {**base, "content": "长" * 102400},
        {**base, "recipient": "13800009999"},
        {**base, "recipient": [["13800009999"]]},
        {**base, "recipient": {"phones": [[["13800009999"]]]}},
        {**base, "recipient": {"group_ids": ["1 OR 1=1"]}},
        {**base, "unit_price": -100},
        {**base, "unit_price": "1e309"},
        {**base, "scheduled_at": "not-a-date", "send_type": "schedule"},
        {**base, "scheduled_at": "1970-01-01T00:00:00", "send_type": "schedule"},
        {**base, "signature_id": "1 OR 1=1"},
        {**base, "ab_enabled": True, "ab_split": -1, "content_b": ""},
        {**base, "variable_values": {"name": ["x"]}},
    ]
    for index, case in enumerate(cases):
        assert_no_leak(client.post("/api/console/campaigns", headers=headers, json=case), f"任务创建#{index}")

    # 超长标题按 80 字截断后落库，响应仍是安全的 JSON
    long_title = client.post("/api/console/campaigns", headers=headers, json={**base, "title": "标题" * 5000})
    assert long_title.status_code == 200
    assert len(long_title.json()["title"]) <= 80


def test_fuzz_query_parameters(client, demo_token, admin_token, auth_headers):
    """查询参数：注入串、负数、超大整数、超长关键字、超大分页都在白名单内被拒绝或钳制。"""
    headers = auth_headers(demo_token)
    cases = [
        {"page": "1 OR 1=1"},
        {"size": "1e9"},
        {"size": "-1"},
        {"size": "9999999999999999999999"},
        {"keyword": "k" * 5000},
        {"group_id": "-1"},
        {"group_id": "99999999999999999999"},
        {"page": "-5", "size": "0"},
        {"tag": "' OR 1=1 --"},
        {"level": "' OR '1'='1"},
        {"status": "x' UNION SELECT 1 --"},
    ]
    for index, params in enumerate(cases):
        assert_no_leak(
            client.get("/api/console/members", headers=headers, params=params), f"会员查询#{index}"
        )

    # 分页上限 200，超大整数不会真的按 1e9 取数
    huge = client.get("/api/console/members", headers=headers, params={"size": "9999999999999999999999"})
    assert huge.json()["size"] == 200

    admin_headers = auth_headers(admin_token)
    for index, params in enumerate(
        [{"size": "1e9"}, {"page": "1 OR 1=1"}, {"keyword": "' OR 1=1 --"}, {"size": "-100"}]
    ):
        assert_no_leak(
            client.get("/api/admin/client-errors", headers=admin_headers, params=params),
            f"管理端查询#{index}",
        )


def test_fuzz_path_parameters(client, demo_token, auth_headers):
    """路径参数：注入串、负数、极大整数、目录穿越都返回 4xx，不触碰文件系统。"""
    headers = auth_headers(demo_token)
    values = [
        "1 OR 1=1",
        "-1",
        "0",
        "9999999999999999999999",
        "../../etc/passwd",
        "%2e%2e%2f%2e%2e%2fetc%2fpasswd",
        "%2fetc%2fpasswd",
        "1e9",
        "%00",
        "null",
    ]
    for value in values:
        assert_no_leak(
            client.get(f"/api/console/campaigns/{value}", headers=headers), f"任务详情:{value}"
        )
        assert_no_leak(
            client.get(f"/api/console/materials/{value}/file", headers=headers), f"素材文件:{value}"
        )


def test_fuzz_material_upload(client, demo_token, auth_headers):
    """素材上传：超大伪文件、错误扩展名、空文件、穿越文件名、伪装图片全部安全处理。"""
    headers = auth_headers(demo_token)
    uploads = [
        ("big.png", b"\x89PNG\r\n\x1a\n" + b"0" * (3 * 1024 * 1024), "image/png"),
        ("shell.exe", b"MZ\x90\x00payload", "application/octet-stream"),
        ("empty.png", b"", "image/png"),
        ("../../etc/passwd", b"\x89PNG", "image/png"),
        ("evil.php.png", b"<?php system($_GET['c']); ?>", "image/png"),
        ("a.gif", b"GIF89a" + b"0" * 1024, "image/gif"),
    ]
    for name, content, content_type in uploads:
        response = client.post(
            "/api/console/materials/image",
            headers=headers,
            files={"file": (name, content, content_type)},
        )
        assert_no_leak(response, f"上传:{name}")
        if response.status_code == 200:
            # 存储名由服务端生成，绝不回显原始文件名（防目录穿越与可执行后缀）
            stored = response.json()["content"]
            assert ".." not in stored
            assert not stored.lower().endswith((".php", ".exe"))

    # 缺少文件字段
    assert_no_leak(client.post("/api/console/materials/image", headers=headers), "上传:缺少文件")


def test_fuzz_client_errors_report(client):
    """前端错误上报：脏数据静默丢弃，不产生 500 也不回显内容。"""
    headers = {"X-Forwarded-For": "203.0.113.77"}
    payloads = [
        {"message": "m" * 20000, "stack": "s" * 20000, "page": "p" * 2000},
        {"message": ["not", "a", "string"]},
        {},
        {"message": "ok", "browser": {"x": 1}},
    ]
    for index, payload in enumerate(payloads):
        assert_no_leak(client.post("/api/client-errors", json=payload, headers=headers), f"错误上报#{index}")
    assert_no_leak(
        client.post(
            "/api/client-errors",
            content=b"\xff\xfe not-json",
            headers={"Content-Type": "application/json", **headers},
        ),
        "错误上报:非JSON",
    )


def test_fuzz_random_combinations(client, demo_token, auth_headers):
    """随机组合恶意片段（固定种子）：覆盖入口的组合式脏数据同样不产生 500。"""
    rng = random.Random(20261229)
    headers = auth_headers(demo_token)
    fragments = [
        "' OR 1=1 --",
        "<script>alert(1)</script>",
        "../../etc/passwd",
        "\x00",
        "😀",
        "a" * 500,
        "{}",
        "[]",
        "-1",
        "1e309",
        "null",
        "【签名】",
    ]
    for index in range(10):
        chunk = "".join(rng.choice(fragments) for _ in range(rng.randint(1, 5)))
        payload = {
            "phone": f"1380000{rng.randint(1000, 9999)}",
            "name": chunk,
            "remark": chunk,
            "tags": [chunk],
        }
        assert_no_leak(client.post("/api/console/members", headers=headers, json=payload), f"随机新增#{index}")
        assert_no_leak(
            client.get("/api/console/members", headers=headers, params={"keyword": chunk}),
            f"随机会员查询#{index}",
        )
        assert_no_leak(
            client.post("/api/auth/login", json={"username": chunk, "password": chunk}),
            f"随机登录#{index}",
        )

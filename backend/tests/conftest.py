"""回归测试公共环境：临时数据库、TestClient 与登录令牌。

三条硬性约束（改动前请先读）：
1. 必须在导入 app 之前设置 DATABASE_URL，确保 init_db/create_all/种子数据都落在临时库，
   绝不会读写 backend/data/sms.db；
2. client 通过 TestClient 的 with 上下文触发 lifespan（建表 + 种子 + 后台线程），
   启动后立即把发送引擎/调度器/导出线程置为停止轮询，改由用例内手动触发，保证断言确定性；
3. 登录接口按 IP 限流（60 秒内 20 次尝试、失败 5 次直接 429），
   因此令牌统一在会话级缓存复用，且每个用例开始前清空限流窗口。
"""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

# 允许直接执行 `pytest`（而非 python -m pytest）时也能 import app
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# 临时数据库目录：导入 app 之前生效，进程退出时自动清理
TMP_DIR = Path(tempfile.mkdtemp(prefix="sms-regression-"))
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_DIR / 'test.db'}"
# 备份目录同样隔离：调度器启动首轮会执行每日自动备份，避免写进仓库的 data/backups
os.environ["BACKUP_DIR"] = str(TMP_DIR / "backups")
os.environ.setdefault("SECRET_KEY", "regression-test-secret-key")
atexit.register(shutil.rmtree, TMP_DIR, ignore_errors=True)

import pytest  # noqa: E402

# 演示账号与子账号口令（与 app/seed.py 保持一致）
ADMIN_CREDENTIALS = ("admin", "admin123")
DEMO_CREDENTIALS = ("demo", "demo123")
DEFAULT_SUB_PASSWORD = "Qa123456"

# 会话级令牌缓存：避免重复登录触发限流
_TOKEN_CACHE: dict[str, str] = {}


def _login(client, username: str, password: str):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def _token(client, username: str, password: str) -> str:
    if username not in _TOKEN_CACHE:
        response = _login(client, username, password)
        assert response.status_code == 200, f"登录失败 {username}: {response.text}"
        _TOKEN_CACHE[username] = response.json()["token"]
    return _TOKEN_CACHE[username]


@pytest.fixture(scope="session")
def client():
    """带 lifespan 的测试客户端（整个测试会话共用一个临时库）。"""
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services.engine import engine as sms_engine
    from app.services.exports import worker as export_worker
    from app.services.scheduler import scheduler

    with TestClient(app) as test_client:
        # 关闭后台轮询：发送、定时调度、异步导出均改为用例内手动触发。
        # 这里直接 await 各自的 stop()（cancel + await 当前协程），确保启动期正在执行的
        # 那一轮任务彻底跑完，不会有后台写事务在用例执行时与业务请求抢 SQLite 写锁。
        for background in (sms_engine, scheduler, export_worker):
            test_client.portal.call(background.stop)
        yield test_client


@pytest.fixture(autouse=True)
def reset_runtime_state(client):
    """每个用例前重置登录限流窗口与报表缓存，避免用例互相干扰。"""
    from app.routers import auth as auth_router
    from app.services.cache import report_cache

    auth_router._login_attempts.clear()
    auth_router._login_fails.clear()
    report_cache.clear()
    yield


@pytest.fixture(autouse=True)
def stable_mock_channel(client):
    """内置模拟通道固定为 100% 成功、0 延迟，避免随机失败造成用例抖动。"""
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import Channel

    with SessionLocal() as db:
        for channel in db.scalars(select(Channel)).all():
            channel.config = {"success_rate": 100, "latency_ms": 0, "fail_phones": ""}
        db.commit()
    yield


@pytest.fixture
def db():
    """同步数据库会话，用于断言落库结果或准备测试数据。"""
    from app.db import SessionLocal

    with SessionLocal() as session:
        yield session


@pytest.fixture
def auth_headers():
    def _headers(token: str) -> dict:
        return {"Authorization": f"Bearer {token}"}

    return _headers


@pytest.fixture
def login(client):
    def _do(username: str, password: str):
        return _login(client, username, password)

    return _do


@pytest.fixture(scope="session")
def admin_token(client) -> str:
    return _token(client, *ADMIN_CREDENTIALS)


@pytest.fixture(scope="session")
def demo_token(client) -> str:
    return _token(client, *DEMO_CREDENTIALS)


@pytest.fixture(scope="session")
def make_team_user(client, demo_token):
    """以企业主账号身份创建子账号（已存在时忽略），返回 (用户名, 口令)。"""

    def _make(username: str, role: str, password: str = DEFAULT_SUB_PASSWORD):
        response = client.post(
            "/api/console/team",
            headers={"Authorization": f"Bearer {demo_token}"},
            json={"username": username, "name": username, "password": password, "role": role},
        )
        assert response.status_code in (200, 400), response.text
        return username, password

    return _make


@pytest.fixture(scope="session")
def viewer_token(client, make_team_user) -> str:
    username, password = make_team_user("qa_viewer", "viewer")
    return _token(client, username, password)


@pytest.fixture(scope="session")
def operator_token(client, make_team_user) -> str:
    username, password = make_team_user("qa_operator", "operator")
    return _token(client, username, password)


@pytest.fixture
def demo_profile(client, demo_token, auth_headers) -> dict:
    """演示企业的实时资料（余额、单价等），随用例执行变化。"""
    response = client.get("/api/auth/me", headers=auth_headers(demo_token))
    assert response.status_code == 200, response.text
    return response.json()["enterprise"]

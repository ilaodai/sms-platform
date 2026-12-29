import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

# 生产环境可通过环境变量覆盖：DATABASE_URL=mysql+pymysql://user:pass@host:3306/sms?charset=utf8mb4
# 空字符串按未设置处理：PaaS 上声明了变量但没填值时，不能把引擎建在空 URL 上
_raw_database_url = (os.getenv("DATABASE_URL") or "").strip()
if _raw_database_url.startswith("postgres://"):
    # 部分平台（Heroku/Neon 控制台拷贝等）会给 postgres:// 旧前缀，统一成 SQLAlchemy 认识的形式
    _raw_database_url = "postgresql://" + _raw_database_url[len("postgres://"):]
if _raw_database_url.startswith("postgresql://"):
    # SQLAlchemy 的裸 postgresql:// 默认使用 psycopg2，本项目只装了 psycopg3，必须显式指定驱动
    _raw_database_url = "postgresql+psycopg://" + _raw_database_url[len("postgresql://"):]
DATABASE_URL = _raw_database_url or f"sqlite:///{DATA_DIR / 'sms.db'}"
SECRET_KEY = os.getenv("SECRET_KEY", "sms-platform-secret-change-me-in-production")
TOKEN_EXPIRE_HOURS = int(os.getenv("TOKEN_EXPIRE_HOURS", "24"))
APP_NAME = os.getenv("APP_NAME", "云信通短信平台")

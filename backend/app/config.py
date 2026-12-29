import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

# 生产环境可通过环境变量覆盖：DATABASE_URL=mysql+pymysql://user:pass@host:3306/sms?charset=utf8mb4
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'sms.db'}")
SECRET_KEY = os.getenv("SECRET_KEY", "sms-platform-secret-change-me-in-production")
TOKEN_EXPIRE_HOURS = int(os.getenv("TOKEN_EXPIRE_HOURS", "24"))
APP_NAME = os.getenv("APP_NAME", "云信通短信平台")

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

# 运行环境：dev（默认，本地开发与回归测试）或 production（生产上线）。
# 设为 production 时启用生产级安全校验：拒绝弱签名密钥启动、关闭接口文档、演示口令改为随机生成。
APP_ENV = (os.getenv("APP_ENV") or "dev").strip().lower()
IS_PRODUCTION = APP_ENV == "production"

# 历史遗留的默认签名密钥：生产环境仍在使用它（或长度不足 32 位）将直接拒绝启动
DEFAULT_SECRET_KEY = "sms-platform-secret-change-me-in-production"
SECRET_KEY = (os.getenv("SECRET_KEY") or DEFAULT_SECRET_KEY).strip()
TOKEN_EXPIRE_HOURS = int(os.getenv("TOKEN_EXPIRE_HOURS", "24"))
APP_NAME = os.getenv("APP_NAME", "云信通短信平台")

# 允许跨域访问的来源，逗号分隔（兼容中文逗号），例如：https://sms.example.com,https://admin.example.com
# 留空表示只允许同源访问（前端与后端同域部署时就是这种模式），不再放行任意来源。
CORS_ORIGINS = [
    item.strip()
    for item in (os.getenv("CORS_ORIGINS") or "").replace("，", ",").split(",")
    if item.strip()
]

# /api/metrics 指标出口的独立访问令牌（给 Prometheus 之类的采集器用）。
# 配置后采集器可用请求头 X-Metrics-Token 免登录拉取指标；留空则关闭这条通道，只允许平台管理员令牌访问。
METRICS_TOKEN = (os.getenv("METRICS_TOKEN") or "").strip()

# 平台超管 admin 的初始登录口令。留空时：dev 环境沿用内置的 admin123，
# production 环境随机生成 16 位口令并打印到启动日志（渲染平台可在 Logs 里查看）。
ADMIN_PASSWORD = (os.getenv("ADMIN_PASSWORD") or "").strip()

# 演示企业账号（demo / demo_staff / lanhai / yuexiang）的初始登录口令。留空时：
# dev 环境沿用内置演示口令，production 环境随机生成 16 位口令并打印到启动日志。
DEMO_PASSWORD = (os.getenv("DEMO_PASSWORD") or "").strip()


def validate_production_settings() -> None:
    """生产环境启动前的配置校验：签名密钥必须由环境变量注入且足够长。

    dev 环境保持现状不校验，否则本地开发与回归测试无法启动。
    """
    if not IS_PRODUCTION:
        return
    if SECRET_KEY == DEFAULT_SECRET_KEY or len(SECRET_KEY) < 32:
        raise RuntimeError(
            "生产环境（APP_ENV=production）必须在环境变量里配置至少 32 位的 SECRET_KEY："
            "当前使用的是内置默认值或长度不足的密钥，已拒绝启动。"
            "可用 `openssl rand -hex 32` 生成后写入环境变量。"
        )


# 模块导入即校验：任何进程只要加载配置（Web 服务、脚本、定时任务）都会被拦住
validate_production_settings()

import logging
import os
import re
import time
from datetime import datetime

from sqlalchemy import Date, create_engine, event, inspect, text
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.sql.functions import FunctionElement

from .config import DATABASE_URL

is_sqlite = DATABASE_URL.startswith("sqlite")
is_postgresql = DATABASE_URL.startswith(("postgresql", "postgres"))

# 连接池：读多写少场景下把容量抬到 30（10 常驻 + 20 溢出），
# pool_timeout 限制在 8 秒，避免请求在池上长时间排队把线程池/事件循环一起拖死。
# PostgreSQL 部署可通过 DB_POOL_SIZE / DB_MAX_OVERFLOW / DB_POOL_TIMEOUT 调整（见 .env.example）
POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "10"))
MAX_OVERFLOW = int(os.getenv("DB_MAX_OVERFLOW", "20"))
POOL_TIMEOUT = int(os.getenv("DB_POOL_TIMEOUT", "8"))
POOL_RECYCLE = 1800

if is_sqlite:
    # SQLite：单文件 + 多线程共享连接，需要关闭 check_same_thread；
    # WAL / busy_timeout 等连接级设置由下方 connect 事件的 PRAGMA 统一注入
    engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False},
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
        pool_timeout=POOL_TIMEOUT,
        pool_recycle=POOL_RECYCLE,
        pool_pre_ping=True,
    )
else:
    # PostgreSQL / MySQL：连接参数与 SQLite 完全不同——
    # 1) 服务端（或中间件）会主动断开空闲连接，pool_pre_ping 必须开启，否则会取到死连接；
    # 2）不传 connect_args，也绝不注册 SQLite PRAGMA（PG 不支持 PRAGMA 语法）。
    engine = create_engine(
        DATABASE_URL,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
        pool_timeout=POOL_TIMEOUT,
        pool_recycle=POOL_RECYCLE,
        pool_pre_ping=True,
    )
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

# 慢查询阈值（毫秒）与日志器：超过阈值以 WARNING 记录 SQL 摘要，便于定位性能问题
SLOW_QUERY_MS = 200
sql_logger = logging.getLogger("sms.sql")
logger = logging.getLogger("sms.db")

# 启动初始化锁：多 worker 同时启动时串行执行补列/补索引，ttl 只需覆盖一次 ALTER 耗时
INIT_LOCK_NAME = "db:init"
INIT_LOCK_TTL = 120

# 手机号脱敏：保留前 3 位与后 4 位
PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)")


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_conn, _connection_record) -> None:
    """SQLite 连接建立时统一设置 WAL 等 PRAGMA，其他数据库直接跳过。"""
    if not is_sqlite:
        return
    cursor = dbapi_conn.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()


def _mask_phone(value: str) -> str:
    return PHONE_RE.sub(lambda m: f"{m.group(1)}****{m.group(2)}", value)


def _param_repr(value) -> str:
    if isinstance(value, str):
        return _mask_phone(value if len(value) <= 80 else value[:80] + "...")
    return str(value)


def _mask_params(parameters) -> str:
    """参数摘要：批量语句取前 3 组，手机号脱敏，整体截断避免日志过大。"""
    if parameters is None:
        return "()"
    if isinstance(parameters, dict):
        parts = [f"{key}={_param_repr(value)}" for key, value in parameters.items()]
    elif isinstance(parameters, (list, tuple)):
        if parameters and isinstance(parameters[0], (list, tuple, dict)):
            rows = [_mask_params(row) for row in parameters[:3]]
            parts = rows + ([f"...共 {len(parameters)} 组"] if len(parameters) > 3 else [])
        else:
            parts = [_param_repr(value) for value in parameters]
    else:
        parts = [_param_repr(parameters)]
    summary = ", ".join(parts)
    return summary if len(summary) <= 300 else summary[:300] + "..."


@event.listens_for(engine, "before_cursor_execute")
def _before_cursor_execute(conn, _cursor, _statement, _parameters, _context, _executemany) -> None:
    conn.info.setdefault("_sql_start", []).append(time.perf_counter())


@event.listens_for(engine, "after_cursor_execute")
def _after_cursor_execute(conn, _cursor, statement, parameters, _context, _executemany) -> None:
    starts = conn.info.get("_sql_start")
    if not starts:
        return
    elapsed_ms = (time.perf_counter() - starts.pop()) * 1000
    if elapsed_ms < SLOW_QUERY_MS:
        return
    sql = " ".join(str(statement).split())
    if len(sql) > 300:
        sql = sql[:300] + "..."
    sql_logger.warning("慢查询 %.1fms | SQL: %s | 参数: %s", elapsed_ms, sql, _mask_params(parameters))

# 轻量级增量字段补丁：create_all 无法给已存在的表补列，启动时自动 ALTER
COLUMN_PATCHES = {
    "campaigns": [
        ("blacklist_count", "INTEGER DEFAULT 0 NOT NULL"),
        ("freq_count", "INTEGER DEFAULT 0 NOT NULL"),
        ("schedule_id", "INTEGER"),
        ("ab_enabled", "BOOLEAN DEFAULT 0 NOT NULL"),
        ("content_b", "TEXT DEFAULT '' NOT NULL"),
        ("ab_split", "INTEGER DEFAULT 50 NOT NULL"),
        ("deleted_at", "DATETIME"),
        ("audit_level", "INTEGER DEFAULT 0 NOT NULL"),
        ("audit_history", "TEXT DEFAULT '[]' NOT NULL"),
    ],
    "api_keys": [
        ("webhook_url", "VARCHAR(300) DEFAULT '' NOT NULL"),
        ("daily_quota", "INTEGER DEFAULT 0 NOT NULL"),
        # 与 alembic 0017 保持一致：密钥只存 sha256 摘要（沿用 access_key 列）与展示前缀
        ("key_prefix", "VARCHAR(16) DEFAULT '' NOT NULL"),
    ],
    "sms_messages": [
        ("next_retry_at", "DATETIME"),
        ("variant", "VARCHAR(1) DEFAULT '' NOT NULL"),
        ("package_used", "BOOLEAN DEFAULT 0 NOT NULL"),
    ],
    "users": [
        ("login_fail_count", "INTEGER DEFAULT 0 NOT NULL"),
        ("locked_until", "DATETIME"),
        ("token_version", "INTEGER DEFAULT 0 NOT NULL"),
        ("admin_role", "VARCHAR(20) DEFAULT 'owner' NOT NULL"),
        # 子账号数据范围（与 alembic 0008 保持一致）：空 JSON 数组表示不限制
        ("scope_group_ids", "TEXT DEFAULT '[]' NOT NULL"),
        ("scope_tags", "TEXT DEFAULT '[]' NOT NULL"),
        # TOTP 二次验证（与 alembic 0014 保持一致）：secret 可空表示未绑定，
        # nonce 为一次性登录票据的随机数，校验通过后清空
        ("totp_secret", "VARCHAR(64)"),
        ("totp_enabled", "BOOLEAN DEFAULT 0 NOT NULL"),
        ("totp_ticket_nonce", "VARCHAR(64)"),
    ],
    "enterprises": [
        ("minute_limit", "INTEGER DEFAULT 60 NOT NULL"),
        ("cost_price_cent", "INTEGER DEFAULT 3 NOT NULL"),
        ("auto_recharge_enabled", "BOOLEAN DEFAULT 0 NOT NULL"),
        ("auto_recharge_threshold_cent", "INTEGER DEFAULT 0 NOT NULL"),
        ("auto_recharge_amount_cent", "INTEGER DEFAULT 0 NOT NULL"),
    ],
    "channels": [
        ("fail_streak", "INTEGER DEFAULT 0 NOT NULL"),
        ("disabled_reason", "VARCHAR(200) DEFAULT '' NOT NULL"),
        # 与 alembic 0015 保持一致：通道归属企业，NULL 表示平台级通道
        ("enterprise_id", "INTEGER"),
    ],
    "members": [
        ("level", "VARCHAR(20) DEFAULT '普通会员' NOT NULL"),
        ("deleted_at", "DATETIME"),
    ],
    "sms_templates": [
        ("deleted_at", "DATETIME"),
        # 与 alembic 0012 保持一致：最近一次内容合规检查时间
        ("checked_at", "DATETIME"),
    ],
    "inbound_messages": [
        ("handled", "BOOLEAN DEFAULT 0 NOT NULL"),
        ("reply_content", "TEXT DEFAULT '' NOT NULL"),
        ("reply_at", "DATETIME"),
        ("reply_by", "VARCHAR(50) DEFAULT '' NOT NULL"),
        ("auto_reply", "BOOLEAN DEFAULT 0 NOT NULL"),
    ],
    "report_subscriptions": [
        ("email", "VARCHAR(100) DEFAULT '' NOT NULL"),
        ("channels", "VARCHAR(200) DEFAULT '' NOT NULL"),
        # 与 alembic 0006 保持一致：存量 SQLite 库启动时自动补列，避免报表订阅查询缺列
        ("attach_excel", "BOOLEAN DEFAULT 0 NOT NULL"),
    ],
    "sensitive_words": [
        # 与 alembic 0012 保持一致：词库分类，存量词默认未分类且级别仍为 block
        ("category", "VARCHAR(30) DEFAULT '' NOT NULL"),
    ],
    "tickets": [
        # 与 alembic 0013 保持一致：工单 SLA 首次响应时间、响应/解决时限、状态与告警去重时间
        ("first_response_at", "DATETIME"),
        ("sla_response_due", "DATETIME"),
        ("sla_resolve_due", "DATETIME"),
        ("sla_state", "VARCHAR(20) DEFAULT 'ok' NOT NULL"),
        ("sla_alert_at", "DATETIME"),
    ],
}


# 增量复合索引补丁：create_all 不会给已存在的表补索引，启动时统一兜底创建
# 命名与 models.py 中 __table_args__ 的 Index 保持一致
INDEX_PATCHES = [
    ("ix_sms_messages_enterprise_sent_at", "sms_messages", "enterprise_id, sent_at"),
    ("ix_sms_messages_campaign_status", "sms_messages", "campaign_id, status"),
    ("ix_sms_messages_status_next_retry", "sms_messages", "status, next_retry_at"),
    ("ix_campaigns_enterprise_created_at", "campaigns", "enterprise_id, created_at"),
    ("ix_campaigns_status_send_type", "campaigns", "status, send_type"),
    ("ix_transactions_enterprise_created_at", "transactions", "enterprise_id, created_at"),
    ("ix_operation_logs_enterprise_created_at", "operation_logs", "enterprise_id, created_at"),
    ("ix_notifications_enterprise_is_read", "notifications", "enterprise_id, is_read"),
    ("ix_members_enterprise_phone", "members", "enterprise_id, phone"),
    ("ix_members_enterprise_level", "members", "enterprise_id, level"),
    ("ix_inbound_messages_enterprise_created_at", "inbound_messages", "enterprise_id, created_at"),
    ("ix_export_tasks_enterprise_created_at", "export_tasks", "enterprise_id, created_at"),
    (
        "ix_enterprise_packages_enterprise_status",
        "enterprise_packages",
        "enterprise_id, status",
    ),
    # 以下 4 个单列索引在 models.py 中声明，但对应字段历史上由 COLUMN_PATCHES 的
    # ALTER TABLE 补出（ALTER 不会建索引），这里补齐以便与 create_all / Alembic 建出的库一致
    ("ix_campaigns_deleted_at", "campaigns", "deleted_at"),
    ("ix_members_deleted_at", "members", "deleted_at"),
    ("ix_sms_templates_deleted_at", "sms_templates", "deleted_at"),
    ("ix_inbound_messages_handled", "inbound_messages", "handled"),
    # 通道企业归属索引：历史库由 COLUMN_PATCHES 补列，索引在此补齐
    ("ix_channels_enterprise_id", "channels", "enterprise_id"),
]


def get_db():
    """请求级会话：无论正常返回还是抛异常，都在 finally 归还连接，避免连接泄漏。"""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def now() -> datetime:
    """系统统一使用东八区本地时间（naive datetime）。"""
    return datetime.now().replace(microsecond=0)


class DayTrunc(FunctionElement):
    """按天截断时间列的编译期构造：SQLite 用 date(x)，其他方言用 CAST(x AS DATE)。"""

    type = Date()
    inherit_cache = True


@compiles(DayTrunc, "sqlite")
def _compile_day_trunc_sqlite(element, compiler, **kw):
    column = list(element.clauses)[0]
    return f"date({compiler.process(column, **kw)})"


@compiles(DayTrunc)
def _compile_day_trunc_default(element, compiler, **kw):
    column = list(element.clauses)[0]
    return f"CAST({compiler.process(column, **kw)} AS DATE)"


def day_expr(column):
    """按天截断的时间表达式，供报表聚合的 select / group_by 复用（编译期按方言展开）。

    SQLite 展开为 date(col)（返回 'YYYY-MM-DD' 字符串）；PostgreSQL/MySQL 展开为
    CAST(col AS DATE)（返回 date 对象）。不能一律用 CAST：SQLite 的 DATE 是 NUMERIC
    亲和性，CAST 后得到整数而不是日期字符串，所以必须按方言分支。
    两端结果在 Python 侧都用 str() 归一成 'YYYY-MM-DD'。
    """
    return DayTrunc(column)


def _portable_ddl(ddl: str) -> str:
    """把 COLUMN_PATCHES 里的 SQLite 风格列 DDL 转成目标方言可执行的写法。

    SQLite 不校验类型、布尔用 0/1；PostgreSQL 有严格类型，`DATETIME` 与
    `BOOLEAN DEFAULT 0` 都会直接报错，因此非 SQLite 时做最小替换。
    SQLite 分支保持原样，存量部署行为不变。
    """
    if is_sqlite:
        return ddl
    portable = ddl.replace("DATETIME", "TIMESTAMP")
    portable = portable.replace("BOOLEAN DEFAULT 0", "BOOLEAN DEFAULT FALSE")
    portable = portable.replace("BOOLEAN DEFAULT 1", "BOOLEAN DEFAULT TRUE")
    return portable


def _ensure_columns() -> None:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    for table, patches in COLUMN_PATCHES.items():
        if table not in tables:
            continue
        existing = {column["name"] for column in inspector.get_columns(table)}
        for name, ddl in patches:
            if name in existing:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {_portable_ddl(ddl)}"))
            except Exception:  # noqa: BLE001  多进程并发补列时可能已被另一进程添加，忽略继续
                logger.warning("补列 %s.%s 失败（可能已被其他进程添加），跳过", table, name, exc_info=True)


def _create_indexes() -> None:
    """补齐复合索引：已存在的表同样生效，SQLite / PostgreSQL 用 IF NOT EXISTS，其他库忽略重复错误。"""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    existing: dict[str, set[str]] = {}
    for name, table, columns in INDEX_PATCHES:
        if table not in tables:
            continue
        if table not in existing:
            existing[table] = {item["name"] for item in inspector.get_indexes(table)}
        if name in existing[table]:
            continue
        try:
            with engine.begin() as conn:
                if is_sqlite or is_postgresql:
                    # SQLite 与 PostgreSQL 均支持 CREATE INDEX IF NOT EXISTS
                    conn.execute(text(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({columns})"))
                else:
                    conn.execute(text(f"CREATE INDEX {name} ON {table} ({columns})"))
        except Exception:  # noqa: BLE001  索引已存在或权限不足时忽略，不影响启动
            logger.debug("创建索引 %s 失败（可能已存在）", name, exc_info=True)
        else:
            existing[table].add(name)


def init_db():
    """启动时兜底建表：create_all + 补列 + 补索引，兼容存量部署的自动升级。

    多 worker / 多实例同时启动时：
    - create_all 内部按 checkfirst 跳过已存在的表，并发冲突时重试一次；
    - 补列 / 补索引通过 service_locks 的初始化锁串行化，抢不到锁的进程直接跳过
      （另一个进程已经完成），失败只记录警告，不阻断启动。

    注意：新增/变更表结构请走 Alembic 迁移（backend/alembic/，`alembic revision
    --autogenerate` 生成），这里只做「全新库建表」与「存量库缺列/缺索引」兜底。
    COLUMN_PATCHES / INDEX_PATCHES 仅为向后兼容保留，不要再往里添加新字段。
    """
    from . import models  # noqa: F401

    _warn_sqlite_multi_worker()
    try:
        Base.metadata.create_all(bind=engine)
    except Exception:  # noqa: BLE001
        logger.warning("建表遇到并发冲突（另一进程可能正在初始化），重试一次", exc_info=True)
        Base.metadata.create_all(bind=engine)
    _run_schema_patches()


def _warn_sqlite_multi_worker() -> None:
    """SQLite 下多 worker 只给启动警告，不阻断（单实例行为保持不变）。"""
    if not is_sqlite:
        return
    try:
        workers = int(os.getenv("WEB_CONCURRENCY", "1") or 1)
    except ValueError:
        workers = 1
    if workers > 1:
        logger.warning(
            "检测到 SQLite + %s 个 worker：SQLite 写并发能力有限，多 worker 建议改用 PostgreSQL"
            "（DATABASE_URL=postgresql+psycopg://user:pass@host:5432/sms）",
            workers,
        )
    else:
        logger.warning(
            "当前使用 SQLite：如以多 worker（WEB_CONCURRENCY=2 或 uvicorn --workers 2）部署，"
            "建议改用 PostgreSQL，否则存在写锁竞争与性能瓶颈"
        )


def _run_schema_patches() -> None:
    """补列 / 补索引加跨进程锁：只有一个进程执行，其余跳过，避免并发 ALTER 报错。"""
    from .services import locks

    owner = locks.new_owner()
    acquired = locks.acquire(None, INIT_LOCK_NAME, INIT_LOCK_TTL, owner)
    if not acquired:
        logger.warning("另一个进程正在执行数据库补列/补索引，本进程跳过")
        return
    try:
        _ensure_columns()
        _create_indexes()
        locks.cleanup_expired()
    except Exception:  # noqa: BLE001  升级失败不阻断启动（另一进程可能已完成）
        logger.warning("数据库补列/补索引失败，继续启动", exc_info=True)
    finally:
        locks.release(None, INIT_LOCK_NAME, owner)


class Base(DeclarativeBase):
    pass

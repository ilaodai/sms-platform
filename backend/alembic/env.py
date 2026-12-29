"""Alembic 运行环境。

设计要点：
1. 数据库地址只从 app.config.DATABASE_URL 读取（与运行时完全一致），不在 alembic.ini 里重复配置；
2. target_metadata 取 app.db.Base.metadata，并显式导入 app.models 触发全部表注册；
3. compare_type=True，后续 autogenerate 能识别字段类型变更；
4. SQLite 下开启 batch 模式（render_as_batch），后续 ALTER TABLE 可自动改写成整表重建，
   PostgreSQL 走原生 ALTER TABLE。

与 init_db 的分工：新库可 `alembic upgrade head` 一次建齐；存量库（历史版本由
create_all + COLUMN_PATCHES 演进而来）执行一次 `alembic stamp head` 对齐版本号即可，
之后的结构变更一律新增迁移脚本，不要修改 baseline 迁移。
"""

import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# 兼容 `alembic` 在 backend/ 或其他目录下执行：把 backend 加入 sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app import models  # noqa: E402,F401  导入即注册全部 ORM 表
from app.config import DATABASE_URL  # noqa: E402
from app.db import Base  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# configparser 会把 % 当插值符号，密码里含 % 时需要转义
config.set_main_option("sqlalchemy.url", DATABASE_URL.replace("%", "%%"))

target_metadata = Base.metadata


def _is_sqlite() -> bool:
    return DATABASE_URL.startswith("sqlite")


def run_migrations_offline() -> None:
    """离线模式：只输出 SQL，不建立连接（用于生成上线脚本）。"""
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """在线模式：直连 DATABASE_URL 执行迁移。"""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            # SQLite 不支持大部分 ALTER TABLE，开启 batch 模式以便后续迁移自动重建表
            render_as_batch=_is_sqlite(),
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

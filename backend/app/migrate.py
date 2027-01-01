"""启动期数据库迁移引导（容器入口 deploy/entrypoint.sh 调用，也可手动执行）。

手动执行：cd backend && python -m app.migrate

为什么需要它：
历史版本的库结构由 init_db() 的 create_all + COLUMN_PATCHES 演进而来，库里没有
alembic_version 表；而新版本的结构变更一律走 Alembic。启动时把「实际结构」与
「迁移版本号」对齐，后续才能安全地 `alembic upgrade head`。

三种情况（按库的现状自动判定，可重复执行）：
1. 全新空库：init_db() 建表后 `alembic stamp head`，把版本直接标记到最新；
2. 已有表但没有 alembic_version（现存生产库）：同样先 init_db()（补列机制照旧生效）
   再 `alembic stamp head`，避免 Alembic 把这些表当成未创建而重复建表；
3. 已有 alembic_version 且落后于 head：执行 `alembic upgrade head` 做增量升级。

任何一步失败都以中文日志说明原因并以非零退出码结束——结构不一致若继续启动，
只会在业务路径上以隐性 bug 的形式暴露，代价远大于一次启动失败。
"""

import logging
import re
import sys

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect

from .config import BASE_DIR, DATABASE_URL
from .db import engine, init_db

logger = logging.getLogger("sms.migrate")

# 镜像内布局：/app/backend/alembic.ini + /app/backend/alembic/（见 Dockerfile）
ALEMBIC_INI = BASE_DIR / "alembic.ini"
ALEMBIC_DIR = BASE_DIR / "alembic"
VERSION_TABLE = "alembic_version"

_URL_PASSWORD_RE = re.compile(r"(://[^:/@]+:)[^@]*@")


class MigrationError(RuntimeError):
    """迁移引导失败：由 main() 统一记录日志并转成非零退出码。"""


def _mask_url(url: str) -> str:
    """日志里隐去连接串密码，避免泄露生产库口令。"""
    return _URL_PASSWORD_RE.sub(r"\1***@", url)


def _alembic_config() -> Config:
    """构造 Alembic 配置：路径用绝对路径，避免受启动时工作目录影响。"""
    if not ALEMBIC_INI.is_file():
        raise MigrationError(
            f"未找到 Alembic 配置文件 {ALEMBIC_INI}：镜像内必须同时复制 backend/alembic.ini"
            " 与 backend/alembic/ 目录（见 Dockerfile）"
        )
    if not ALEMBIC_DIR.is_dir():
        raise MigrationError(f"未找到 Alembic 迁移目录 {ALEMBIC_DIR}：无法执行结构迁移")
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    config.set_main_option("prepend_sys_path", str(BASE_DIR))
    return config


def _head_revision(config: Config) -> str:
    """取迁移脚本的 head 版本号；多条 head（分支未合并）直接报错。"""
    script = ScriptDirectory.from_config(config)
    heads = script.get_heads()
    if not heads:
        raise MigrationError(f"{ALEMBIC_DIR} 下没有任何迁移脚本，无法确定目标版本")
    if len(heads) > 1:
        raise MigrationError(
            f"检测到多个 head 分支 {sorted(heads)}：请先人工合并 Alembic 迁移分支"
            "（alembic merge）后再启动"
        )
    return heads[0]


def _has_version_table() -> bool:
    return VERSION_TABLE in set(inspect(engine).get_table_names())


def _current_revision() -> str | None:
    """读当前版本号；版本表为空时返回 None。"""
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def bootstrap() -> str:
    """执行迁移引导，返回最终生效的版本号；失败抛 MigrationError。"""
    config = _alembic_config()
    head = _head_revision(config)

    if not _has_version_table():
        # 情况 1 与情况 2：库结构由 create_all 建出（全新库或存量库），先把表补齐再对齐版本号
        logger.info(
            "未检测到 %s 表：判定为全新库或存量库，先执行 init_db() 建表与补列", VERSION_TABLE
        )
        init_db()
        logger.info("init_db() 完成，执行 alembic stamp head（版本标记为 %s）", head)
        command.stamp(config, "head")
    else:
        current = _current_revision()
        if current is None:
            logger.warning("%s 表存在但为空：执行 alembic stamp head（版本标记为 %s）", VERSION_TABLE, head)
            command.stamp(config, "head")
        elif current == head:
            logger.info("数据库结构已是最新版本 %s，无需迁移", head)
            return current
        else:
            logger.info("数据库版本 %s 落后于 head %s，执行 alembic upgrade head", current, head)
            command.upgrade(config, "head")

    final = _current_revision()
    if final != head:
        raise MigrationError(
            f"迁移引导后版本仍为 {final or '空'}，期望 {head}：请检查迁移脚本与数据库权限"
        )
    return final


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    logger.info("开始数据库迁移引导：%s", _mask_url(DATABASE_URL))
    try:
        revision = bootstrap()
    except Exception as exc:  # noqa: BLE001  统一转成非零退出码，绝不静默继续启动
        logger.error("数据库迁移引导失败，服务拒绝启动：%s", exc, exc_info=True)
        return 1
    logger.info("数据库迁移引导完成，当前版本：%s", revision)
    return 0


if __name__ == "__main__":
    sys.exit(main())

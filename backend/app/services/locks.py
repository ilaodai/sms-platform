"""跨进程互斥锁：基于 service_locks 表实现，多 worker / 多实例部署下共享使用。

实现思路（不依赖 Redis 等外部组件，SQLite / PostgreSQL / MySQL 通用）：
1. acquire 先尝试插入一行「INSERT INTO service_locks」，name 上有 UNIQUE 约束，
   插入成功即拿到锁；插入冲突说明锁已被别人持有；
2. 冲突时再执行条件更新「UPDATE ... WHERE name = ? AND expires_at < 当前时间」，
   这是数据库层面的原子操作，只有过期锁才会被抢占，行数 > 0 才算抢到；
3. release 只删除 owner 与自己一致的记录，避免误删别人的锁；
4. 进程异常退出不会留下永久死锁：expires_at 到期后其他实例即可抢占。

锁记录与业务数据分开使用独立事务（engine.begin），既不提交调用方 Session 里的
未完成改动，也不会被调用方的事务回滚牵连。
"""

import logging
import os
import socket
import uuid
from contextlib import contextmanager
from datetime import timedelta

from sqlalchemy import delete, insert, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..db import engine, now
from ..models import ServiceLock

logger = logging.getLogger("sms.locks")

DEFAULT_TTL = 30


def new_owner() -> str:
    """生成锁持有者标识：主机名:进程号:随机串，便于排查是哪个实例持有。"""
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


def _bind(db):
    """支持传入 Session 或 Engine；传 None 时使用全局 engine。"""
    if db is None:
        return engine
    return db.get_bind() if hasattr(db, "get_bind") else db


def acquire(db, name: str, ttl_seconds: int = DEFAULT_TTL, owner: str | None = None) -> bool:
    """尝试获取名为 name 的锁，成功返回 True，被他人持有且未过期返回 False。

    ttl_seconds 为租期：持有方崩溃后，锁最多在 ttl_seconds 秒后失效。
    """
    owner = owner or new_owner()
    bind = _bind(db)
    # 统一按秒取整（now() 已去掉微秒），保证 SQLite 文本日期比较与入库格式一致
    expires_at = now() + timedelta(seconds=max(int(ttl_seconds), 1))

    try:
        with bind.begin() as conn:
            conn.execute(
                insert(ServiceLock).values(
                    name=name, owner=owner, expires_at=expires_at, updated_at=now()
                )
            )
        return True
    except IntegrityError:
        # name 唯一约束冲突：锁已存在，走下面的过期抢占
        pass
    except SQLAlchemyError:
        logger.warning("获取锁 %s 失败，按未获取处理", name, exc_info=True)
        return False

    try:
        with bind.begin() as conn:
            result = conn.execute(
                update(ServiceLock)
                .where(ServiceLock.name == name, ServiceLock.expires_at < now())
                .values(owner=owner, expires_at=expires_at, updated_at=now())
            )
        return (result.rowcount or 0) > 0
    except SQLAlchemyError:
        logger.warning("抢占过期锁 %s 失败，按未获取处理", name, exc_info=True)
        return False


def release(db, name: str, owner: str) -> bool:
    """释放自己持有的锁；name/owner 不匹配时不做任何改动。"""
    try:
        with _bind(db).begin() as conn:
            result = conn.execute(
                delete(ServiceLock).where(ServiceLock.name == name, ServiceLock.owner == owner)
            )
        return (result.rowcount or 0) > 0
    except SQLAlchemyError:
        logger.warning("释放锁 %s 失败", name, exc_info=True)
        return False


def cleanup_expired(db=None) -> int:
    """清理已过期的锁记录，启动时调用，避免过期行长期堆积。"""
    try:
        with _bind(db).begin() as conn:
            result = conn.execute(delete(ServiceLock).where(ServiceLock.expires_at < now()))
        removed = result.rowcount or 0
        if removed:
            logger.info("已清理 %s 条过期锁记录", removed)
        return removed
    except SQLAlchemyError:
        logger.warning("清理过期锁失败", exc_info=True)
        return 0


@contextmanager
def lock(name: str, ttl_seconds: int = DEFAULT_TTL, owner: str | None = None):
    """上下文管理器：yield True 表示拿到锁，False 表示本轮应跳过。

    用法：
        with lock("scheduler:tick", 25) as acquired:
            if not acquired:
                return   # 其他实例正在执行，直接跳过
            do_work()
    """
    owner = owner or new_owner()
    if not acquire(None, name, ttl_seconds, owner):
        yield False
        return
    try:
        yield True
    finally:
        release(None, name, owner)

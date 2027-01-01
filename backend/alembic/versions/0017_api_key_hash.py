"""开放接口密钥改为哈希存储：access_key 列存 sha256 摘要，新增 key_prefix 展示前缀

Revision ID: 0017_api_key_hash
Revises: 0016_impersonation_ticket
Create Date: 2027-01-01 10:00:00.000000

说明：
- 明文密钥不再落库，只保留 sha256 摘要（沿用历史列名 access_key，列宽 60 -> 64）
  与前 8 位展示前缀 key_prefix；
- 存量明文记录在本次迁移里就地转成摘要，明文密钥本身不变，企业侧无需改配置即可继续调用；
- 迁移可重复执行：已经是 64 位十六进制摘要的行会被跳过。
"""
import hashlib
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0017_api_key_hash'
down_revision: Union[str, Sequence[str], None] = '0016_impersonation_ticket'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# 与 app/security.py 的 API_KEY_PREFIX_LENGTH 保持一致
PREFIX_LENGTH = 8
HEX_CHARS = set("0123456789abcdef")


def _hash(raw: str) -> str:
    """明文密钥的 sha256 十六进制摘要（与 app/security.py 的 hash_api_key 一致）。"""
    return hashlib.sha256((raw or "").strip().encode("utf-8")).hexdigest()


def _looks_hashed(value: str) -> bool:
    """64 位小写十六进制视为已迁移的摘要，避免重复哈希。"""
    return len(value) == 64 and set(value) <= HEX_CHARS


def upgrade() -> None:
    # 1) 新增密钥展示前缀列（历史数据由下方 UPDATE 回填）
    op.add_column(
        'api_keys',
        sa.Column('key_prefix', sa.String(length=16), nullable=False, server_default=''),
    )
    # 2) 列宽扩展到 64：sha256 十六进制摘要固定 64 位
    bind = op.get_bind()
    if bind.dialect.name != 'sqlite':
        # SQLite 不校验 VARCHAR 长度（改类型需要重建整表），直接跳过
        op.alter_column(
            'api_keys',
            'access_key',
            existing_type=sa.String(length=60),
            type_=sa.String(length=64),
            existing_nullable=False,
        )
    # 3) 存量明文就地转为摘要 + 抽取展示前缀
    rows = bind.execute(sa.text("SELECT id, access_key FROM api_keys")).fetchall()
    for item_id, raw in rows:
        value = (raw or "").strip()
        if _looks_hashed(value):
            continue
        bind.execute(
            sa.text(
                "UPDATE api_keys SET access_key = :digest, key_prefix = :prefix WHERE id = :item_id"
            ),
            {"digest": _hash(value), "prefix": value[:PREFIX_LENGTH], "item_id": item_id},
        )


def downgrade() -> None:
    """只回退结构：摘要不可逆，降级后旧明文密钥无法恢复，需要重置密钥后重新下发。"""
    bind = op.get_bind()
    if bind.dialect.name != 'sqlite':
        op.alter_column(
            'api_keys',
            'access_key',
            existing_type=sa.String(length=64),
            type_=sa.String(length=60),
            existing_nullable=False,
        )
    op.drop_column('api_keys', 'key_prefix')

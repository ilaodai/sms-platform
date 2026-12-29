"""企业子账号数据范围：users 增加 scope_group_ids / scope_tags

Revision ID: 0008_user_data_scope
Revises: 0007_material
Create Date: 2026-12-29 23:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0008_user_data_scope'
down_revision: Union[str, Sequence[str], None] = '0007_material'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _user_columns() -> set[str]:
    """存量库可能已由 COLUMN_PATCHES 补列，迁移需幂等。"""
    inspector = sa.inspect(op.get_bind())
    return {col["name"] for col in inspector.get_columns("users")}


def upgrade() -> None:
    # 默认空数组：存量子账号保持「不限制」，行为不变；仅企业子账号（非 owner）生效
    existing = _user_columns()
    missing = [
        sa.Column(name, sa.JSON(), nullable=False, server_default="[]")
        for name in ("scope_group_ids", "scope_tags")
        if name not in existing
    ]
    if not missing:
        return
    with op.batch_alter_table('users', schema=None) as batch_op:
        for column in missing:
            batch_op.add_column(column)


def downgrade() -> None:
    existing = _user_columns()
    with op.batch_alter_table('users', schema=None) as batch_op:
        for name in ("scope_tags", "scope_group_ids"):
            if name in existing:
                batch_op.drop_column(name)

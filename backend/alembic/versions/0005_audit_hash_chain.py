"""操作日志防篡改：operation_logs 增加 prev_hash / entry_hash

Revision ID: 0005_audit_hash_chain
Revises: 0004_notify_template
Create Date: 2026-12-29 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0005_audit_hash_chain'
down_revision: Union[str, Sequence[str], None] = '0004_notify_template'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 哈希链字段：历史数据 server_default 为空串，由 scripts/backfill_audit.py 补齐链
    with op.batch_alter_table('operation_logs', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('prev_hash', sa.String(length=64), nullable=False, server_default='')
        )
        batch_op.add_column(
            sa.Column('entry_hash', sa.String(length=64), nullable=False, server_default='')
        )
        batch_op.create_index('ix_operation_logs_entry_hash', ['entry_hash'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('operation_logs', schema=None) as batch_op:
        batch_op.drop_index('ix_operation_logs_entry_hash')
        batch_op.drop_column('entry_hash')
        batch_op.drop_column('prev_hash')

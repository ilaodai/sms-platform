"""新增前端错误监控表 client_errors

Revision ID: 0009_client_error
Revises: 0008_user_data_scope
Create Date: 2026-12-29 23:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0009_client_error'
down_revision: Union[str, Sequence[str], None] = '0008_user_data_scope'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 前端错误按 fingerprint 聚合：已存在的 fingerprint 只累加次数与最近时间
    op.create_table('client_errors',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('fingerprint', sa.String(length=64), nullable=False),
    sa.Column('message', sa.String(length=300), nullable=False),
    sa.Column('stack', sa.Text(), nullable=False),
    sa.Column('page', sa.String(length=200), nullable=False),
    sa.Column('version', sa.String(length=40), nullable=False),
    sa.Column('browser', sa.String(length=120), nullable=False),
    sa.Column('user_role', sa.String(length=20), nullable=False),
    sa.Column('count', sa.Integer(), nullable=False),
    sa.Column('first_at', sa.DateTime(), nullable=False),
    sa.Column('last_at', sa.DateTime(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('client_errors', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_client_errors_fingerprint'), ['fingerprint'], unique=False)
        batch_op.create_index(batch_op.f('ix_client_errors_last_at'), ['last_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_client_errors_status'), ['status'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('client_errors', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_client_errors_status'))
        batch_op.drop_index(batch_op.f('ix_client_errors_last_at'))
        batch_op.drop_index(batch_op.f('ix_client_errors_fingerprint'))

    op.drop_table('client_errors')

"""新增套餐/余额提醒记录表 reminder_logs

Revision ID: 0010_reminder_log
Revises: 0009_client_error
Create Date: 2026-12-29 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0010_reminder_log'
down_revision: Union[str, Sequence[str], None] = '0009_client_error'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 提醒去重记录：套餐到期/余量不足按天去重，余额提醒按 24 小时去重
    op.create_table('reminder_logs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('ref_id', sa.Integer(), nullable=False),
    sa.Column('channel', sa.String(length=100), nullable=False),
    sa.Column('sent_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('reminder_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_reminder_logs_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_reminder_logs_kind'), ['kind'], unique=False)
        batch_op.create_index(batch_op.f('ix_reminder_logs_sent_at'), ['sent_at'], unique=False)
        batch_op.create_index('ix_reminder_logs_kind_ref', ['kind', 'ref_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('reminder_logs', schema=None) as batch_op:
        batch_op.drop_index('ix_reminder_logs_kind_ref')
        batch_op.drop_index(batch_op.f('ix_reminder_logs_sent_at'))
        batch_op.drop_index(batch_op.f('ix_reminder_logs_kind'))
        batch_op.drop_index(batch_op.f('ix_reminder_logs_enterprise_id'))

    op.drop_table('reminder_logs')

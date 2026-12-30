"""管理员代登录一次性票据表 impersonation_tickets

Revision ID: 0016_impersonation_ticket
Revises: 0015_channel_enterprise
Create Date: 2026-12-30 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0016_impersonation_ticket'
down_revision: Union[str, Sequence[str], None] = '0015_channel_enterprise'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 代登录票据：nonce 唯一且一次性，used=True 后不可重放（60 秒内有效）
    op.create_table('impersonation_tickets',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('nonce', sa.String(length=64), nullable=False),
    sa.Column('admin_id', sa.Integer(), nullable=False),
    sa.Column('target_user_id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('expires_at', sa.DateTime(), nullable=False),
    sa.Column('used', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('used_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('impersonation_tickets', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_impersonation_tickets_nonce'), ['nonce'], unique=True)
        batch_op.create_index(batch_op.f('ix_impersonation_tickets_admin_id'), ['admin_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_impersonation_tickets_target_user_id'), ['target_user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_impersonation_tickets_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_impersonation_tickets_expires_at'), ['expires_at'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('impersonation_tickets', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_impersonation_tickets_expires_at'))
        batch_op.drop_index(batch_op.f('ix_impersonation_tickets_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_impersonation_tickets_target_user_id'))
        batch_op.drop_index(batch_op.f('ix_impersonation_tickets_admin_id'))
        batch_op.drop_index(batch_op.f('ix_impersonation_tickets_nonce'))

    op.drop_table('impersonation_tickets')

"""登录审计表 login_audits 与 TOTP 二次验证字段

Revision ID: 0014_login_audit
Revises: 0013_ticket_sla
Create Date: 2026-12-30 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0014_login_audit'
down_revision: Union[str, Sequence[str], None] = '0013_ticket_sla'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 登录审计：成功与各类失败都记一行，失败且用户名不存在时 user_id 为空
    op.create_table('login_audits',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('username', sa.String(length=50), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=True),
    sa.Column('ip', sa.String(length=64), nullable=False),
    sa.Column('user_agent', sa.String(length=255), nullable=False),
    sa.Column('success', sa.Boolean(), nullable=False),
    sa.Column('reason', sa.String(length=100), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('login_audits', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_login_audits_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_login_audits_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_login_audits_ip'), ['ip'], unique=False)
        batch_op.create_index(batch_op.f('ix_login_audits_created_at'), ['created_at'], unique=False)
        batch_op.create_index(
            'ix_login_audits_enterprise_created_at', ['enterprise_id', 'created_at'], unique=False
        )

    # TOTP 二次验证：存量用户默认关闭，totp_secret 为空表示尚未生成密钥
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('totp_secret', sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column('totp_enabled', sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(sa.Column('totp_ticket_nonce', sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('totp_ticket_nonce')
        batch_op.drop_column('totp_enabled')
        batch_op.drop_column('totp_secret')

    with op.batch_alter_table('login_audits', schema=None) as batch_op:
        batch_op.drop_index('ix_login_audits_enterprise_created_at')
        batch_op.drop_index(batch_op.f('ix_login_audits_created_at'))
        batch_op.drop_index(batch_op.f('ix_login_audits_ip'))
        batch_op.drop_index(batch_op.f('ix_login_audits_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_login_audits_user_id'))

    op.drop_table('login_audits')

"""通道增加企业归属：企业级通道与企业绑定，NULL 表示平台级通道

Revision ID: 0015_channel_enterprise
Revises: 0014_login_audit
Create Date: 2026-12-30 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0015_channel_enterprise'
down_revision: Union[str, Sequence[str], None] = '0014_login_audit'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 存量通道全部保持 NULL（平台级），行为与升级前一致
    with op.batch_alter_table('channels', schema=None) as batch_op:
        batch_op.add_column(sa.Column('enterprise_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_channels_enterprise_id'), ['enterprise_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('channels', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_channels_enterprise_id'))
        batch_op.drop_column('enterprise_id')

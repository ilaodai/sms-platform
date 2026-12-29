"""新增企业健康度快照表 health_snapshots

Revision ID: 0011_health_snapshot
Revises: 0010_reminder_log
Create Date: 2026-12-29 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0011_health_snapshot'
down_revision: Union[str, Sequence[str], None] = '0010_reminder_log'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 每日健康度快照：企业 + 日期联合唯一，保证同一天重复计算只更新不新增
    op.create_table('health_snapshots',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('date', sa.Date(), nullable=False),
    sa.Column('score', sa.Integer(), nullable=False),
    sa.Column('level', sa.String(length=20), nullable=False),
    sa.Column('factors', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('health_snapshots', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_health_snapshots_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_health_snapshots_date'), ['date'], unique=False)
        batch_op.create_index(batch_op.f('ix_health_snapshots_level'), ['level'], unique=False)
        batch_op.create_index('uq_health_snapshots_enterprise_date', ['enterprise_id', 'date'], unique=True)


def downgrade() -> None:
    with op.batch_alter_table('health_snapshots', schema=None) as batch_op:
        batch_op.drop_index('uq_health_snapshots_enterprise_date')
        batch_op.drop_index(batch_op.f('ix_health_snapshots_level'))
        batch_op.drop_index(batch_op.f('ix_health_snapshots_date'))
        batch_op.drop_index(batch_op.f('ix_health_snapshots_enterprise_id'))

    op.drop_table('health_snapshots')

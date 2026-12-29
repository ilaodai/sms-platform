"""新增数据对账报告表 reconcile_reports

Revision ID: 0002_reconcile_report
Revises: 0001_baseline
Create Date: 2026-12-29 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0002_reconcile_report'
down_revision: Union[str, Sequence[str], None] = '0001_baseline'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 数据对账报告：只保存每次校验的统计与问题明细，不修改业务数据
    op.create_table('reconcile_reports',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('checked', sa.Integer(), nullable=False),
    sa.Column('issues', sa.Integer(), nullable=False),
    sa.Column('details', sa.JSON(), nullable=False),
    sa.Column('duration_ms', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('reconcile_reports', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_reconcile_reports_created_at'), ['created_at'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('reconcile_reports', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_reconcile_reports_created_at'))

    op.drop_table('reconcile_reports')

"""新增报表分析视图表 report_views

Revision ID: 0003_report_view
Revises: 0002_reconcile_report
Create Date: 2026-12-29 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0003_report_view'
down_revision: Union[str, Sequence[str], None] = '0002_reconcile_report'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 报表自助分析视图：保存日期区间、维度与指标组合，按企业隔离
    op.create_table('report_views',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('config', sa.JSON(), nullable=False),
    sa.Column('created_by', sa.String(length=50), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('report_views', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_report_views_enterprise_id'), ['enterprise_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('report_views', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_report_views_enterprise_id'))

    op.drop_table('report_views')

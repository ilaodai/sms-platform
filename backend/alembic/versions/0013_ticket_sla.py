"""工单 SLA：首次响应时间、响应/解决时限、状态与告警去重时间

Revision ID: 0013_ticket_sla
Revises: 0012_compliance_level
Create Date: 2026-12-29 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0013_ticket_sla'
down_revision: Union[str, Sequence[str], None] = '0012_compliance_level'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 存量工单没有 SLA 数据：状态统一为 ok，时限由刷新服务按当前配置补算
    with op.batch_alter_table('tickets', schema=None) as batch_op:
        batch_op.add_column(sa.Column('first_response_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('sla_response_due', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('sla_resolve_due', sa.DateTime(), nullable=True))
        batch_op.add_column(
            sa.Column('sla_state', sa.String(length=20), nullable=False, server_default='ok')
        )
        batch_op.add_column(sa.Column('sla_alert_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('tickets', schema=None) as batch_op:
        batch_op.drop_column('sla_alert_at')
        batch_op.drop_column('sla_state')
        batch_op.drop_column('sla_resolve_due')
        batch_op.drop_column('sla_response_due')
        batch_op.drop_column('first_response_at')

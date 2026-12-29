"""报表订阅附带 Excel 附件：report_subscriptions 增加 attach_excel

Revision ID: 0006_report_subscription_excel
Revises: 0005_audit_hash_chain
Create Date: 2026-12-29 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0006_report_subscription_excel'
down_revision: Union[str, Sequence[str], None] = '0005_audit_hash_chain'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 默认关闭：存量订阅保持原有纯文本推送行为，开启后每次推送额外生成 Excel 明细
    with op.batch_alter_table('report_subscriptions', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('attach_excel', sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table('report_subscriptions', schema=None) as batch_op:
        batch_op.drop_column('attach_excel')

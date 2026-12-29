"""敏感词分级分类与模板合规检查时间

Revision ID: 0012_compliance_level
Revises: 0011_health_snapshot
Create Date: 2026-12-29 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0012_compliance_level'
down_revision: Union[str, Sequence[str], None] = '0011_health_snapshot'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 敏感词分类：存量词统一为空串（未分类），级别沿用既有 level，默认 block 行为不变
    with op.batch_alter_table('sensitive_words', schema=None) as batch_op:
        batch_op.add_column(sa.Column('category', sa.String(length=30), nullable=False, server_default=''))
    # 模板最近一次内容合规检查时间
    with op.batch_alter_table('sms_templates', schema=None) as batch_op:
        batch_op.add_column(sa.Column('checked_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('sms_templates', schema=None) as batch_op:
        batch_op.drop_column('checked_at')
    with op.batch_alter_table('sensitive_words', schema=None) as batch_op:
        batch_op.drop_column('category')

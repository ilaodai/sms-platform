"""新增通知模板表 notify_templates

Revision ID: 0004_notify_template
Revises: 0003_report_view
Create Date: 2026-12-29 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0004_notify_template'
down_revision: Union[str, Sequence[str], None] = '0003_report_view'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 通知模板中心：按场景 × 渠道保存主题与正文，scene + channel 唯一
    op.create_table('notify_templates',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('scene', sa.String(length=20), nullable=False),
    sa.Column('channel', sa.String(length=20), nullable=False),
    sa.Column('subject', sa.String(length=120), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('notify_templates', schema=None) as batch_op:
        batch_op.create_index(
            'uq_notify_templates_scene_channel', ['scene', 'channel'], unique=True
        )


def downgrade() -> None:
    with op.batch_alter_table('notify_templates', schema=None) as batch_op:
        batch_op.drop_index('uq_notify_templates_scene_channel')

    op.drop_table('notify_templates')

"""baseline schema：与 models.py / create_all 等价的初始建表

包含全部 32 张业务表与索引，由 autogenerate 基于空库生成，保证
`alembic upgrade head` 建出的结构与 init_db 的 create_all 完全一致。

存量库（数据库已由历史版本的 create_all + COLUMN_PATCHES 建好）不要执行本迁移，
直接 `alembic stamp head` 把版本号对齐到 0001_baseline 即可，不会产生任何结构变更。

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-29 11:40:28.129574

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# 迁移版本标识
revision: str = '0001_baseline'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 由 autogenerate 生成：与 Base.metadata.create_all() 等价的建表 / 建索引语句
    op.create_table('alert_logs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('level', sa.String(length=20), nullable=False),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('title', sa.String(length=100), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('response', sa.String(length=300), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('alert_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_alert_logs_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_alert_logs_level'), ['level'], unique=False)
        batch_op.create_index(batch_op.f('ix_alert_logs_source'), ['source'], unique=False)

    op.create_table('api_call_logs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=True),
    sa.Column('api_key_id', sa.Integer(), nullable=True),
    sa.Column('path', sa.String(length=100), nullable=False),
    sa.Column('method', sa.String(length=10), nullable=False),
    sa.Column('ip', sa.String(length=40), nullable=False),
    sa.Column('status_code', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('api_call_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_api_call_logs_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_api_call_logs_enterprise_id'), ['enterprise_id'], unique=False)

    op.create_table('channels',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=50), nullable=False),
    sa.Column('provider', sa.String(length=30), nullable=False),
    sa.Column('config', sa.JSON(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('is_default', sa.Boolean(), nullable=False),
    sa.Column('fail_streak', sa.Integer(), nullable=False),
    sa.Column('disabled_reason', sa.String(length=200), nullable=False),
    sa.Column('remark', sa.String(length=200), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('enterprises',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('code', sa.String(length=30), nullable=False),
    sa.Column('contact_name', sa.String(length=50), nullable=False),
    sa.Column('contact_phone', sa.String(length=20), nullable=False),
    sa.Column('email', sa.String(length=100), nullable=False),
    sa.Column('industry', sa.String(length=50), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('balance_cent', sa.Integer(), nullable=False),
    sa.Column('price_cent', sa.Integer(), nullable=False),
    sa.Column('cost_price_cent', sa.Integer(), nullable=False),
    sa.Column('daily_limit', sa.Integer(), nullable=False),
    sa.Column('minute_limit', sa.Integer(), nullable=False),
    sa.Column('audit_note', sa.String(length=200), nullable=False),
    sa.Column('remark', sa.String(length=200), nullable=False),
    sa.Column('auto_recharge_enabled', sa.Boolean(), nullable=False),
    sa.Column('auto_recharge_threshold_cent', sa.Integer(), nullable=False),
    sa.Column('auto_recharge_amount_cent', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('activated_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('code')
    )
    with op.batch_alter_table('enterprises', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_enterprises_name'), ['name'], unique=False)
        batch_op.create_index(batch_op.f('ix_enterprises_status'), ['status'], unique=False)

    op.create_table('operation_logs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('actor', sa.String(length=50), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=True),
    sa.Column('action', sa.String(length=80), nullable=False),
    sa.Column('target', sa.String(length=120), nullable=False),
    sa.Column('detail', sa.String(length=400), nullable=False),
    sa.Column('ip', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('operation_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_operation_logs_created_at'), ['created_at'], unique=False)
        batch_op.create_index('ix_operation_logs_enterprise_created_at', ['enterprise_id', 'created_at'], unique=False)

    op.create_table('sensitive_words',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('word', sa.String(length=50), nullable=False),
    sa.Column('level', sa.String(length=10), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('word')
    )
    op.create_table('settings',
    sa.Column('key', sa.String(length=50), nullable=False),
    sa.Column('value', sa.String(length=500), nullable=False),
    sa.PrimaryKeyConstraint('key')
    )
    op.create_table('sms_packages',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('sms_count', sa.Integer(), nullable=False),
    sa.Column('price_cent', sa.Integer(), nullable=False),
    sa.Column('valid_days', sa.Integer(), nullable=False),
    sa.Column('description', sa.String(length=200), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('api_keys',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=50), nullable=False),
    sa.Column('access_key', sa.String(length=60), nullable=False),
    sa.Column('secret_key', sa.String(length=80), nullable=False),
    sa.Column('ip_whitelist', sa.String(length=300), nullable=False),
    sa.Column('webhook_url', sa.String(length=300), nullable=False),
    sa.Column('daily_quota', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('remark', sa.String(length=200), nullable=False),
    sa.Column('last_used_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('api_keys', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_api_keys_access_key'), ['access_key'], unique=True)
        batch_op.create_index(batch_op.f('ix_api_keys_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_api_keys_status'), ['status'], unique=False)

    op.create_table('auto_reply_rules',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('keyword', sa.String(length=50), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('hit_count', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('auto_reply_rules', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_auto_reply_rules_enabled'), ['enabled'], unique=False)
        batch_op.create_index(batch_op.f('ix_auto_reply_rules_enterprise_id'), ['enterprise_id'], unique=False)

    op.create_table('campaign_schedules',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('title', sa.String(length=80), nullable=False),
    sa.Column('cycle', sa.String(length=20), nullable=False),
    sa.Column('run_time', sa.String(length=5), nullable=False),
    sa.Column('weekday', sa.Integer(), nullable=False),
    sa.Column('month_day', sa.Integer(), nullable=False),
    sa.Column('signature_id', sa.Integer(), nullable=True),
    sa.Column('template_id', sa.Integer(), nullable=True),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('recipient', sa.JSON(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('next_run_at', sa.DateTime(), nullable=True),
    sa.Column('last_run_at', sa.DateTime(), nullable=True),
    sa.Column('run_count', sa.Integer(), nullable=False),
    sa.Column('last_campaign_id', sa.Integer(), nullable=True),
    sa.Column('creator', sa.String(length=50), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('campaign_schedules', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_campaign_schedules_enabled'), ['enabled'], unique=False)
        batch_op.create_index(batch_op.f('ix_campaign_schedules_enterprise_id'), ['enterprise_id'], unique=False)

    op.create_table('campaigns',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('title', sa.String(length=80), nullable=False),
    sa.Column('signature_id', sa.Integer(), nullable=True),
    sa.Column('signature_text', sa.String(length=30), nullable=False),
    sa.Column('template_id', sa.Integer(), nullable=True),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('ab_enabled', sa.Boolean(), nullable=False),
    sa.Column('content_b', sa.Text(), nullable=False),
    sa.Column('ab_split', sa.Integer(), nullable=False),
    sa.Column('variable_values', sa.JSON(), nullable=False),
    sa.Column('recipient', sa.JSON(), nullable=False),
    sa.Column('send_type', sa.String(length=20), nullable=False),
    sa.Column('scheduled_at', sa.DateTime(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('audit_reason', sa.String(length=200), nullable=False),
    sa.Column('audit_level', sa.Integer(), nullable=False),
    sa.Column('audit_history', sa.JSON(), nullable=False),
    sa.Column('pause_reason', sa.String(length=200), nullable=False),
    sa.Column('sensitive_hits', sa.JSON(), nullable=False),
    sa.Column('channel_id', sa.Integer(), nullable=True),
    sa.Column('blacklist_count', sa.Integer(), nullable=False),
    sa.Column('freq_count', sa.Integer(), nullable=False),
    sa.Column('total_count', sa.Integer(), nullable=False),
    sa.Column('success_count', sa.Integer(), nullable=False),
    sa.Column('fail_count', sa.Integer(), nullable=False),
    sa.Column('deliver_count', sa.Integer(), nullable=False),
    sa.Column('unit_price_cent', sa.Integer(), nullable=False),
    sa.Column('total_cost_cent', sa.Integer(), nullable=False),
    sa.Column('schedule_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('reviewed_at', sa.DateTime(), nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=True),
    sa.Column('finished_at', sa.DateTime(), nullable=True),
    sa.Column('deleted_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('campaigns', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_campaigns_deleted_at'), ['deleted_at'], unique=False)
        batch_op.create_index('ix_campaigns_enterprise_created_at', ['enterprise_id', 'created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_campaigns_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_campaigns_status'), ['status'], unique=False)
        batch_op.create_index('ix_campaigns_status_send_type', ['status', 'send_type'], unique=False)

    op.create_table('enterprise_packages',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('package_id', sa.Integer(), nullable=False),
    sa.Column('package_name', sa.String(length=60), nullable=False),
    sa.Column('total', sa.Integer(), nullable=False),
    sa.Column('used', sa.Integer(), nullable=False),
    sa.Column('price_cent', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('purchased_at', sa.DateTime(), nullable=False),
    sa.Column('expire_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('enterprise_packages', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_enterprise_packages_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index('ix_enterprise_packages_enterprise_status', ['enterprise_id', 'status'], unique=False)
        batch_op.create_index(batch_op.f('ix_enterprise_packages_package_id'), ['package_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_enterprise_packages_status'), ['status'], unique=False)

    op.create_table('export_tasks',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('params', sa.JSON(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('filename', sa.String(length=120), nullable=False),
    sa.Column('rows', sa.Integer(), nullable=False),
    sa.Column('error', sa.String(length=200), nullable=False),
    sa.Column('creator', sa.String(length=50), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('finished_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('export_tasks', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_export_tasks_created_at'), ['created_at'], unique=False)
        batch_op.create_index('ix_export_tasks_enterprise_created_at', ['enterprise_id', 'created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_export_tasks_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_export_tasks_status'), ['status'], unique=False)

    op.create_table('inbound_messages',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=True),
    sa.Column('channel_id', sa.Integer(), nullable=True),
    sa.Column('campaign_id', sa.Integer(), nullable=True),
    sa.Column('phone', sa.String(length=20), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('keyword', sa.String(length=30), nullable=False),
    sa.Column('action', sa.String(length=20), nullable=False),
    sa.Column('provider_msg_id', sa.String(length=80), nullable=False),
    sa.Column('handled', sa.Boolean(), nullable=False),
    sa.Column('reply_content', sa.Text(), nullable=False),
    sa.Column('reply_at', sa.DateTime(), nullable=True),
    sa.Column('reply_by', sa.String(length=50), nullable=False),
    sa.Column('auto_reply', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('inbound_messages', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_inbound_messages_action'), ['action'], unique=False)
        batch_op.create_index(batch_op.f('ix_inbound_messages_created_at'), ['created_at'], unique=False)
        batch_op.create_index('ix_inbound_messages_enterprise_created_at', ['enterprise_id', 'created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_inbound_messages_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_inbound_messages_handled'), ['handled'], unique=False)
        batch_op.create_index(batch_op.f('ix_inbound_messages_phone'), ['phone'], unique=False)

    op.create_table('invoice_requests',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('title_type', sa.String(length=10), nullable=False),
    sa.Column('title', sa.String(length=100), nullable=False),
    sa.Column('tax_no', sa.String(length=30), nullable=False),
    sa.Column('invoice_type', sa.String(length=20), nullable=False),
    sa.Column('content', sa.String(length=50), nullable=False),
    sa.Column('amount_cent', sa.Integer(), nullable=False),
    sa.Column('email', sa.String(length=100), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('invoice_no', sa.String(length=40), nullable=False),
    sa.Column('remark', sa.String(length=200), nullable=False),
    sa.Column('reject_reason', sa.String(length=200), nullable=False),
    sa.Column('operator', sa.String(length=50), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('reviewed_at', sa.DateTime(), nullable=True),
    sa.Column('issued_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('invoice_requests', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_invoice_requests_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_invoice_requests_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_invoice_requests_status'), ['status'], unique=False)

    op.create_table('member_groups',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=50), nullable=False),
    sa.Column('remark', sa.String(length=200), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('member_groups', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_member_groups_enterprise_id'), ['enterprise_id'], unique=False)

    op.create_table('notifications',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('category', sa.String(length=20), nullable=False),
    sa.Column('title', sa.String(length=100), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('link', sa.String(length=200), nullable=False),
    sa.Column('is_read', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('notifications', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_notifications_category'), ['category'], unique=False)
        batch_op.create_index(batch_op.f('ix_notifications_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_notifications_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index('ix_notifications_enterprise_is_read', ['enterprise_id', 'is_read'], unique=False)
        batch_op.create_index(batch_op.f('ix_notifications_is_read'), ['is_read'], unique=False)

    op.create_table('opt_outs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('phone', sa.String(length=20), nullable=False),
    sa.Column('reason', sa.String(length=100), nullable=False),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('opt_outs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_opt_outs_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_opt_outs_phone'), ['phone'], unique=False)

    op.create_table('payment_orders',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('order_no', sa.String(length=40), nullable=False),
    sa.Column('amount_cent', sa.Integer(), nullable=False),
    sa.Column('method', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('remark', sa.String(length=200), nullable=False),
    sa.Column('paid_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('payment_orders', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_payment_orders_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_payment_orders_order_no'), ['order_no'], unique=True)
        batch_op.create_index(batch_op.f('ix_payment_orders_status'), ['status'], unique=False)

    op.create_table('recharge_requests',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('amount_cent', sa.Integer(), nullable=False),
    sa.Column('method', sa.String(length=30), nullable=False),
    sa.Column('remark', sa.String(length=200), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('reject_reason', sa.String(length=200), nullable=False),
    sa.Column('operator', sa.String(length=50), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('reviewed_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('recharge_requests', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_recharge_requests_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_recharge_requests_status'), ['status'], unique=False)

    op.create_table('report_subscriptions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('frequency', sa.String(length=20), nullable=False),
    sa.Column('run_time', sa.String(length=5), nullable=False),
    sa.Column('weekday', sa.Integer(), nullable=False),
    sa.Column('month_day', sa.Integer(), nullable=False),
    sa.Column('webhook_url', sa.String(length=300), nullable=False),
    sa.Column('email', sa.String(length=100), nullable=False),
    sa.Column('channels', sa.String(length=200), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('last_run_at', sa.DateTime(), nullable=True),
    sa.Column('next_run_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('report_subscriptions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_report_subscriptions_enabled'), ['enabled'], unique=False)
        batch_op.create_index(batch_op.f('ix_report_subscriptions_enterprise_id'), ['enterprise_id'], unique=False)

    op.create_table('short_links',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('code', sa.String(length=12), nullable=False),
    sa.Column('title', sa.String(length=60), nullable=False),
    sa.Column('target_url', sa.String(length=500), nullable=False),
    sa.Column('clicks', sa.Integer(), nullable=False),
    sa.Column('last_click_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('short_links', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_short_links_code'), ['code'], unique=True)
        batch_op.create_index(batch_op.f('ix_short_links_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_short_links_enterprise_id'), ['enterprise_id'], unique=False)

    op.create_table('signatures',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('content', sa.String(length=30), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('reject_reason', sa.String(length=200), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('reviewed_at', sa.DateTime(), nullable=True),
    sa.Column('reviewer_id', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('signatures', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_signatures_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_signatures_status'), ['status'], unique=False)

    op.create_table('sms_templates',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=60), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('variables', sa.JSON(), nullable=False),
    sa.Column('category', sa.String(length=30), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('reject_reason', sa.String(length=200), nullable=False),
    sa.Column('use_count', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('reviewed_at', sa.DateTime(), nullable=True),
    sa.Column('deleted_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('sms_templates', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_sms_templates_deleted_at'), ['deleted_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_sms_templates_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_sms_templates_status'), ['status'], unique=False)

    op.create_table('tag_rules',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('tag', sa.String(length=30), nullable=False),
    sa.Column('conditions', sa.JSON(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('last_run_at', sa.DateTime(), nullable=True),
    sa.Column('matched_count', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('tag_rules', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_tag_rules_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_tag_rules_enterprise_id'), ['enterprise_id'], unique=False)

    op.create_table('tickets',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('no', sa.String(length=20), nullable=False),
    sa.Column('title', sa.String(length=100), nullable=False),
    sa.Column('category', sa.String(length=20), nullable=False),
    sa.Column('priority', sa.String(length=10), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('creator', sa.String(length=50), nullable=False),
    sa.Column('assignee', sa.String(length=50), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('closed_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('tickets', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_tickets_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_tickets_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_tickets_no'), ['no'], unique=True)
        batch_op.create_index(batch_op.f('ix_tickets_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_tickets_updated_at'), ['updated_at'], unique=False)

    op.create_table('transactions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('type', sa.String(length=20), nullable=False),
    sa.Column('amount_cent', sa.Integer(), nullable=False),
    sa.Column('balance_after', sa.Integer(), nullable=False),
    sa.Column('remark', sa.String(length=200), nullable=False),
    sa.Column('operator', sa.String(length=50), nullable=False),
    sa.Column('campaign_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('transactions', schema=None) as batch_op:
        batch_op.create_index('ix_transactions_enterprise_created_at', ['enterprise_id', 'created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_transactions_enterprise_id'), ['enterprise_id'], unique=False)

    op.create_table('users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('username', sa.String(length=50), nullable=False),
    sa.Column('password_hash', sa.String(length=200), nullable=False),
    sa.Column('name', sa.String(length=50), nullable=False),
    sa.Column('phone', sa.String(length=20), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('sub_role', sa.String(length=20), nullable=False),
    sa.Column('admin_role', sa.String(length=20), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('last_login_at', sa.DateTime(), nullable=True),
    sa.Column('login_fail_count', sa.Integer(), nullable=False),
    sa.Column('locked_until', sa.DateTime(), nullable=True),
    sa.Column('token_version', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_users_username'), ['username'], unique=True)

    op.create_table('members',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('group_id', sa.Integer(), nullable=True),
    sa.Column('name', sa.String(length=50), nullable=False),
    sa.Column('phone', sa.String(length=20), nullable=False),
    sa.Column('gender', sa.String(length=10), nullable=False),
    sa.Column('birthday', sa.String(length=20), nullable=False),
    sa.Column('tags', sa.JSON(), nullable=False),
    sa.Column('remark', sa.String(length=200), nullable=False),
    sa.Column('extra', sa.JSON(), nullable=False),
    sa.Column('source', sa.String(length=30), nullable=False),
    sa.Column('level', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('deleted_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.ForeignKeyConstraint(['group_id'], ['member_groups.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('members', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_members_deleted_at'), ['deleted_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_members_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index('ix_members_enterprise_level', ['enterprise_id', 'level'], unique=False)
        batch_op.create_index('ix_members_enterprise_phone', ['enterprise_id', 'phone'], unique=False)
        batch_op.create_index(batch_op.f('ix_members_phone'), ['phone'], unique=False)

    op.create_table('sms_messages',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('campaign_id', sa.Integer(), nullable=True),
    sa.Column('enterprise_id', sa.Integer(), nullable=False),
    sa.Column('member_id', sa.Integer(), nullable=True),
    sa.Column('phone', sa.String(length=20), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('variant', sa.String(length=1), nullable=False),
    sa.Column('parts', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('provider', sa.String(length=30), nullable=False),
    sa.Column('provider_msg_id', sa.String(length=80), nullable=False),
    sa.Column('error_code', sa.String(length=40), nullable=False),
    sa.Column('error_msg', sa.String(length=200), nullable=False),
    sa.Column('cost_cent', sa.Integer(), nullable=False),
    sa.Column('package_used', sa.Boolean(), nullable=False),
    sa.Column('retry_count', sa.Integer(), nullable=False),
    sa.Column('next_retry_at', sa.DateTime(), nullable=True),
    sa.Column('sent_at', sa.DateTime(), nullable=True),
    sa.Column('delivered_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['campaign_id'], ['campaigns.id'], ),
    sa.ForeignKeyConstraint(['enterprise_id'], ['enterprises.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('sms_messages', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_sms_messages_campaign_id'), ['campaign_id'], unique=False)
        batch_op.create_index('ix_sms_messages_campaign_status', ['campaign_id', 'status'], unique=False)
        batch_op.create_index(batch_op.f('ix_sms_messages_enterprise_id'), ['enterprise_id'], unique=False)
        batch_op.create_index('ix_sms_messages_enterprise_sent_at', ['enterprise_id', 'sent_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_sms_messages_phone'), ['phone'], unique=False)
        batch_op.create_index(batch_op.f('ix_sms_messages_status'), ['status'], unique=False)
        batch_op.create_index('ix_sms_messages_status_next_retry', ['status', 'next_retry_at'], unique=False)

    op.create_table('ticket_replies',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('ticket_id', sa.Integer(), nullable=False),
    sa.Column('sender_type', sa.String(length=20), nullable=False),
    sa.Column('sender', sa.String(length=50), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['ticket_id'], ['tickets.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ticket_replies', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ticket_replies_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_ticket_replies_ticket_id'), ['ticket_id'], unique=False)

    # 迁移语句结束


def downgrade() -> None:
    # 由 autogenerate 生成：与 Base.metadata.create_all() 等价的建表 / 建索引语句
    with op.batch_alter_table('ticket_replies', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ticket_replies_ticket_id'))
        batch_op.drop_index(batch_op.f('ix_ticket_replies_created_at'))

    op.drop_table('ticket_replies')
    with op.batch_alter_table('sms_messages', schema=None) as batch_op:
        batch_op.drop_index('ix_sms_messages_status_next_retry')
        batch_op.drop_index(batch_op.f('ix_sms_messages_status'))
        batch_op.drop_index(batch_op.f('ix_sms_messages_phone'))
        batch_op.drop_index('ix_sms_messages_enterprise_sent_at')
        batch_op.drop_index(batch_op.f('ix_sms_messages_enterprise_id'))
        batch_op.drop_index('ix_sms_messages_campaign_status')
        batch_op.drop_index(batch_op.f('ix_sms_messages_campaign_id'))

    op.drop_table('sms_messages')
    with op.batch_alter_table('members', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_members_phone'))
        batch_op.drop_index('ix_members_enterprise_phone')
        batch_op.drop_index('ix_members_enterprise_level')
        batch_op.drop_index(batch_op.f('ix_members_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_members_deleted_at'))

    op.drop_table('members')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_users_username'))

    op.drop_table('users')
    with op.batch_alter_table('transactions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_transactions_enterprise_id'))
        batch_op.drop_index('ix_transactions_enterprise_created_at')

    op.drop_table('transactions')
    with op.batch_alter_table('tickets', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_tickets_updated_at'))
        batch_op.drop_index(batch_op.f('ix_tickets_status'))
        batch_op.drop_index(batch_op.f('ix_tickets_no'))
        batch_op.drop_index(batch_op.f('ix_tickets_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_tickets_created_at'))

    op.drop_table('tickets')
    with op.batch_alter_table('tag_rules', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_tag_rules_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_tag_rules_created_at'))

    op.drop_table('tag_rules')
    with op.batch_alter_table('sms_templates', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_sms_templates_status'))
        batch_op.drop_index(batch_op.f('ix_sms_templates_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_sms_templates_deleted_at'))

    op.drop_table('sms_templates')
    with op.batch_alter_table('signatures', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_signatures_status'))
        batch_op.drop_index(batch_op.f('ix_signatures_enterprise_id'))

    op.drop_table('signatures')
    with op.batch_alter_table('short_links', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_short_links_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_short_links_created_at'))
        batch_op.drop_index(batch_op.f('ix_short_links_code'))

    op.drop_table('short_links')
    with op.batch_alter_table('report_subscriptions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_report_subscriptions_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_report_subscriptions_enabled'))

    op.drop_table('report_subscriptions')
    with op.batch_alter_table('recharge_requests', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_recharge_requests_status'))
        batch_op.drop_index(batch_op.f('ix_recharge_requests_enterprise_id'))

    op.drop_table('recharge_requests')
    with op.batch_alter_table('payment_orders', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_payment_orders_status'))
        batch_op.drop_index(batch_op.f('ix_payment_orders_order_no'))
        batch_op.drop_index(batch_op.f('ix_payment_orders_enterprise_id'))

    op.drop_table('payment_orders')
    with op.batch_alter_table('opt_outs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_opt_outs_phone'))
        batch_op.drop_index(batch_op.f('ix_opt_outs_enterprise_id'))

    op.drop_table('opt_outs')
    with op.batch_alter_table('notifications', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_notifications_is_read'))
        batch_op.drop_index('ix_notifications_enterprise_is_read')
        batch_op.drop_index(batch_op.f('ix_notifications_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_notifications_created_at'))
        batch_op.drop_index(batch_op.f('ix_notifications_category'))

    op.drop_table('notifications')
    with op.batch_alter_table('member_groups', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_member_groups_enterprise_id'))

    op.drop_table('member_groups')
    with op.batch_alter_table('invoice_requests', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_invoice_requests_status'))
        batch_op.drop_index(batch_op.f('ix_invoice_requests_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_invoice_requests_created_at'))

    op.drop_table('invoice_requests')
    with op.batch_alter_table('inbound_messages', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_inbound_messages_phone'))
        batch_op.drop_index(batch_op.f('ix_inbound_messages_handled'))
        batch_op.drop_index(batch_op.f('ix_inbound_messages_enterprise_id'))
        batch_op.drop_index('ix_inbound_messages_enterprise_created_at')
        batch_op.drop_index(batch_op.f('ix_inbound_messages_created_at'))
        batch_op.drop_index(batch_op.f('ix_inbound_messages_action'))

    op.drop_table('inbound_messages')
    with op.batch_alter_table('export_tasks', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_export_tasks_status'))
        batch_op.drop_index(batch_op.f('ix_export_tasks_enterprise_id'))
        batch_op.drop_index('ix_export_tasks_enterprise_created_at')
        batch_op.drop_index(batch_op.f('ix_export_tasks_created_at'))

    op.drop_table('export_tasks')
    with op.batch_alter_table('enterprise_packages', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_enterprise_packages_status'))
        batch_op.drop_index(batch_op.f('ix_enterprise_packages_package_id'))
        batch_op.drop_index('ix_enterprise_packages_enterprise_status')
        batch_op.drop_index(batch_op.f('ix_enterprise_packages_enterprise_id'))

    op.drop_table('enterprise_packages')
    with op.batch_alter_table('campaigns', schema=None) as batch_op:
        batch_op.drop_index('ix_campaigns_status_send_type')
        batch_op.drop_index(batch_op.f('ix_campaigns_status'))
        batch_op.drop_index(batch_op.f('ix_campaigns_enterprise_id'))
        batch_op.drop_index('ix_campaigns_enterprise_created_at')
        batch_op.drop_index(batch_op.f('ix_campaigns_deleted_at'))

    op.drop_table('campaigns')
    with op.batch_alter_table('campaign_schedules', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_campaign_schedules_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_campaign_schedules_enabled'))

    op.drop_table('campaign_schedules')
    with op.batch_alter_table('auto_reply_rules', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_auto_reply_rules_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_auto_reply_rules_enabled'))

    op.drop_table('auto_reply_rules')
    with op.batch_alter_table('api_keys', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_api_keys_status'))
        batch_op.drop_index(batch_op.f('ix_api_keys_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_api_keys_access_key'))

    op.drop_table('api_keys')
    op.drop_table('sms_packages')
    op.drop_table('settings')
    op.drop_table('sensitive_words')
    with op.batch_alter_table('operation_logs', schema=None) as batch_op:
        batch_op.drop_index('ix_operation_logs_enterprise_created_at')
        batch_op.drop_index(batch_op.f('ix_operation_logs_created_at'))

    op.drop_table('operation_logs')
    with op.batch_alter_table('enterprises', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_enterprises_status'))
        batch_op.drop_index(batch_op.f('ix_enterprises_name'))

    op.drop_table('enterprises')
    op.drop_table('channels')
    with op.batch_alter_table('api_call_logs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_api_call_logs_enterprise_id'))
        batch_op.drop_index(batch_op.f('ix_api_call_logs_created_at'))

    op.drop_table('api_call_logs')
    with op.batch_alter_table('alert_logs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_alert_logs_source'))
        batch_op.drop_index(batch_op.f('ix_alert_logs_level'))
        batch_op.drop_index(batch_op.f('ix_alert_logs_created_at'))

    op.drop_table('alert_logs')
    # 迁移语句结束

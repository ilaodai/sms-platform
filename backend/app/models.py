from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, now


class Enterprise(Base):
    """企业租户（短信发送主体）"""

    __tablename__ = "enterprises"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), index=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    contact_name: Mapped[str] = mapped_column(String(50), default="")
    contact_phone: Mapped[str] = mapped_column(String(20), default="")
    email: Mapped[str] = mapped_column(String(100), default="")
    industry: Mapped[str] = mapped_column(String(50), default="")
    # pending 待审核 / active 正常 / disabled 停用 / rejected 已驳回
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    balance_cent: Mapped[int] = mapped_column(Integer, default=0)
    price_cent: Mapped[int] = mapped_column(Integer, default=5)  # 单条价格（分）
    # 平台结算给通道的成本价（分/条），用于毛利核算
    cost_price_cent: Mapped[int] = mapped_column(Integer, default=3)
    daily_limit: Mapped[int] = mapped_column(Integer, default=5000)
    # 每分钟发送上限，0 表示不限制
    minute_limit: Mapped[int] = mapped_column(Integer, default=60)
    audit_note: Mapped[str] = mapped_column(String(200), default="")
    remark: Mapped[str] = mapped_column(String(200), default="")
    # 余额自动充值：开启后余额低于阈值时自动入账，金额与阈值单位均为分
    auto_recharge_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    auto_recharge_threshold_cent: Mapped[int] = mapped_column(Integer, default=0)
    auto_recharge_amount_cent: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    users: Mapped[list["User"]] = relationship(back_populates="enterprise")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(50), default="")
    phone: Mapped[str] = mapped_column(String(20), default="")
    # admin 平台管理员 / enterprise 企业用户
    role: Mapped[str] = mapped_column(String(20), default="enterprise")
    # owner 企业主账号 / staff 企业子账号 / admin
    sub_role: Mapped[str] = mapped_column(String(20), default="owner")
    # 平台管理员角色：owner 超级管理员 / ops 运营 / support 客服 / finance 财务，仅 role=admin 时有意义
    admin_role: Mapped[str] = mapped_column(String(20), default="owner")
    enterprise_id: Mapped[int | None] = mapped_column(ForeignKey("enterprises.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    # 企业子账号数据范围：可见的会员分组 id 与会员标签，两者取并集；
    # 都为空表示不限制（可见本企业全部会员），企业主账号始终不受限
    scope_group_ids: Mapped[list] = mapped_column(JSON, default=list)
    scope_tags: Mapped[list] = mapped_column(JSON, default=list)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 登录安全：连续失败次数、锁定截止时间、令牌版本（递增后旧 token 立即失效）
    login_fail_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    # TOTP 二次验证：totp_secret 为 base32 密钥（setup 后暂存，enable 后才真正生效）；
    # totp_ticket_nonce 为一次性登录票据的随机数，校验通过后立即清空，保证票据只能用一次
    totp_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_ticket_nonce: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)

    enterprise: Mapped[Enterprise | None] = relationship(back_populates="users")


class MemberGroup(Base):
    __tablename__ = "member_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    name: Mapped[str] = mapped_column(String(50))
    remark: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Member(Base):
    """会员/联系人资料"""

    __tablename__ = "members"
    __table_args__ = (
        Index("ix_members_enterprise_phone", "enterprise_id", "phone"),
        Index("ix_members_enterprise_level", "enterprise_id", "level"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("member_groups.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(50), default="")
    phone: Mapped[str] = mapped_column(String(20), index=True)
    gender: Mapped[str] = mapped_column(String(10), default="")
    birthday: Mapped[str] = mapped_column(String(20), default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    remark: Mapped[str] = mapped_column(String(200), default="")
    extra: Mapped[dict] = mapped_column(JSON, default=dict)
    source: Mapped[str] = mapped_column(String(30), default="manual")
    # 会员等级：普通会员 / 银卡会员 / 金卡会员 / 铂金会员
    level: Mapped[str] = mapped_column(String(20), default="普通会员")
    status: Mapped[str] = mapped_column(String(20), default="normal")  # normal / blacklist
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    # 软删除时间，非空表示已移入回收站
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)


class Signature(Base):
    """短信签名"""

    __tablename__ = "signatures"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    content: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    reject_reason: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reviewer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SmsTemplate(Base):
    __tablename__ = "sms_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    title: Mapped[str] = mapped_column(String(60))
    content: Mapped[str] = mapped_column(Text)
    variables: Mapped[list] = mapped_column(JSON, default=list)
    category: Mapped[str] = mapped_column(String(30), default="营销通知")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    reject_reason: Mapped[str] = mapped_column(String(200), default="")
    use_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 最近一次内容合规检查时间，供「内容合规」页展示模板报备清单
    checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 软删除时间，非空表示已移入回收站
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)


class Campaign(Base):
    """短信群发任务"""

    __tablename__ = "campaigns"
    __table_args__ = (
        Index("ix_campaigns_enterprise_created_at", "enterprise_id", "created_at"),
        Index("ix_campaigns_status_send_type", "status", "send_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String(80))
    signature_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    signature_text: Mapped[str] = mapped_column(String(30), default="")
    template_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content: Mapped[str] = mapped_column(Text, default="")
    # A/B 测试：content 为 A 版，content_b 为 B 版，ab_split 为 A 版占比（%）
    ab_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    content_b: Mapped[str] = mapped_column(Text, default="")
    ab_split: Mapped[int] = mapped_column(Integer, default=50)
    variable_values: Mapped[dict] = mapped_column(JSON, default=dict)
    recipient: Mapped[dict] = mapped_column(JSON, default=dict)
    send_type: Mapped[str] = mapped_column(String(20), default="now")  # now / schedule
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # draft pending_review pending_final rejected queued sending paused finished canceled
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    audit_reason: Mapped[str] = mapped_column(String(200), default="")
    # 多级审核：已通过的审核级数（0 表示尚没有任何一级通过）
    audit_level: Mapped[int] = mapped_column(Integer, default=0)
    # 审核意见历史：[{level, reviewer, action(approve/reject), reason, at}]
    audit_history: Mapped[list] = mapped_column(JSON, default=list)
    pause_reason: Mapped[str] = mapped_column(String(200), default="")
    sensitive_hits: Mapped[list] = mapped_column(JSON, default=list)
    channel_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    blacklist_count: Mapped[int] = mapped_column(Integer, default=0)
    freq_count: Mapped[int] = mapped_column(Integer, default=0)
    total_count: Mapped[int] = mapped_column(Integer, default=0)
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    fail_count: Mapped[int] = mapped_column(Integer, default=0)
    deliver_count: Mapped[int] = mapped_column(Integer, default=0)
    unit_price_cent: Mapped[int] = mapped_column(Integer, default=5)
    total_cost_cent: Mapped[int] = mapped_column(Integer, default=0)
    schedule_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 软删除时间，非空表示已移入回收站（引擎不再轮询该任务）
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)


class SmsMessage(Base):
    __tablename__ = "sms_messages"
    __table_args__ = (
        Index("ix_sms_messages_enterprise_sent_at", "enterprise_id", "sent_at"),
        Index("ix_sms_messages_campaign_status", "campaign_id", "status"),
        Index("ix_sms_messages_status_next_retry", "status", "next_retry_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("campaigns.id"), index=True, nullable=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    member_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    phone: Mapped[str] = mapped_column(String(20), index=True)
    content: Mapped[str] = mapped_column(Text)
    # A/B 测试分组：A / B，未开启 A/B 时为空
    variant: Mapped[str] = mapped_column(String(1), default="")
    parts: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # pending sending success failed delivered
    provider: Mapped[str] = mapped_column(String(30), default="")
    provider_msg_id: Mapped[str] = mapped_column(String(80), default="")
    error_code: Mapped[str] = mapped_column(String(40), default="")
    error_msg: Mapped[str] = mapped_column(String(200), default="")
    cost_cent: Mapped[int] = mapped_column(Integer, default=0)
    # 本条是否由套餐额度支付：为 True 时 cost_cent 为 0，便于报表区分套餐与余额消费
    package_used: Mapped[bool] = mapped_column(Boolean, default=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Channel(Base):
    """短信通道，provider 决定适配器"""

    __tablename__ = "channels"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    provider: Mapped[str] = mapped_column(String(30), default="mock")
    # 所属企业：NULL 为平台级通道（全部企业可用），非空为企业专属通道（仅本企业使用）
    enterprise_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="enabled")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    # 连续通道级失败次数，达到阈值自动熔断
    fail_streak: Mapped[int] = mapped_column(Integer, default=0)
    disabled_reason: Mapped[str] = mapped_column(String(200), default="")
    remark: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class SensitiveWord(Base):
    __tablename__ = "sensitive_words"

    id: Mapped[int] = mapped_column(primary_key=True)
    word: Mapped[str] = mapped_column(String(50), unique=True)
    # block 直接拦截 / warn 提示风险
    level: Mapped[str] = mapped_column(String(10), default="block")
    # 词库分类（广告 / 金融 / 医疗 / 其他），空串表示未分类
    category: Mapped[str] = mapped_column(String(30), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Transaction(Base):
    """资金流水"""

    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_enterprise_created_at", "enterprise_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    # recharge 充值 / consume 消费 / adjust 调账 / refund 退款
    type: Mapped[str] = mapped_column(String(20))
    amount_cent: Mapped[int] = mapped_column(Integer)  # 正数入账，负数出账
    balance_after: Mapped[int] = mapped_column(Integer, default=0)
    remark: Mapped[str] = mapped_column(String(200), default="")
    operator: Mapped[str] = mapped_column(String(50), default="")
    campaign_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class RechargeRequest(Base):
    __tablename__ = "recharge_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    amount_cent: Mapped[int] = mapped_column(Integer)
    method: Mapped[str] = mapped_column(String(30), default="线下转账")
    remark: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    reject_reason: Mapped[str] = mapped_column(String(200), default="")
    operator: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class OperationLog(Base):
    __tablename__ = "operation_logs"
    __table_args__ = (
        Index("ix_operation_logs_enterprise_created_at", "enterprise_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(50), default="")
    role: Mapped[str] = mapped_column(String(20), default="")
    enterprise_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(80))
    target: Mapped[str] = mapped_column(String(120), default="")
    detail: Mapped[str] = mapped_column(String(400), default="")
    ip: Mapped[str] = mapped_column(String(40), default="")
    # 防篡改哈希链：prev_hash 为上一条日志的 entry_hash（首条为空串），
    # entry_hash 为本行内容与 prev_hash 的 HMAC-SHA256（见 services/audit.py）
    prev_hash: Mapped[str] = mapped_column(String(64), default="")
    entry_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(String(500), default="")


class OptOut(Base):
    """退订/黑名单号码，群发时自动排除"""

    __tablename__ = "opt_outs"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    phone: Mapped[str] = mapped_column(String(20), index=True)
    reason: Mapped[str] = mapped_column(String(100), default="")
    source: Mapped[str] = mapped_column(String(20), default="manual")  # manual / member / api / campaign
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ApiKey(Base):
    """企业开放接口密钥

    明文密钥（X-Api-Key）只在创建 / 重置时返回一次，库里只保存 sha256 摘要与前缀：
    - key_hash：明文密钥的 sha256 十六进制摘要，鉴权时按摘要查询；对应列名沿用历史的
      access_key（避免存量库改列名与数据搬迁），列宽已扩展到 64；
    - key_prefix：明文前 8 位，仅用于界面展示，便于用户核对是哪一把密钥；
    - secret_key：仅用于平台向企业投递 Webhook 时的 HMAC 签名，需要原文计算签名，
      因此保留原值，但接口只在创建 / 重置时返回一次，之后只给脱敏值。
    """

    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    name: Mapped[str] = mapped_column(String(50))
    key_hash: Mapped[str] = mapped_column("access_key", String(64), unique=True, index=True)
    key_prefix: Mapped[str] = mapped_column(String(16), default="")
    secret_key: Mapped[str] = mapped_column(String(80))
    ip_whitelist: Mapped[str] = mapped_column(String(300), default="")
    webhook_url: Mapped[str] = mapped_column(String(300), default="")
    # 每日调用配额，0 表示不限制
    daily_quota: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="enabled", index=True)
    remark: Mapped[str] = mapped_column(String(200), default="")
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ApiCallLog(Base):
    """开放接口调用日志"""

    __tablename__ = "api_call_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    api_key_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    path: Mapped[str] = mapped_column(String(100), default="")
    method: Mapped[str] = mapped_column(String(10), default="GET")
    ip: Mapped[str] = mapped_column(String(40), default="")
    status_code: Mapped[int] = mapped_column(Integer, default=200)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class PaymentOrder(Base):
    """在线支付充值订单"""

    __tablename__ = "payment_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    order_no: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    amount_cent: Mapped[int] = mapped_column(Integer, default=0)
    method: Mapped[str] = mapped_column(String(20), default="alipay")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending / paid / canceled
    remark: Mapped[str] = mapped_column(String(200), default="")
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class SmsPackage(Base):
    """平台短信套餐：企业一次性购买固定条数，发送时优先消耗"""

    __tablename__ = "sms_packages"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    # 套餐包含的短信条数
    sms_count: Mapped[int] = mapped_column(Integer, default=0)
    price_cent: Mapped[int] = mapped_column(Integer, default=0)
    # 有效期天数，购买后按该天数计算到期时间
    valid_days: Mapped[int] = mapped_column(Integer, default=365)
    description: Mapped[str] = mapped_column(String(200), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class EnterprisePackage(Base):
    """企业已购套餐：有效期内优先消耗，用尽或过期后回落余额扣费"""

    __tablename__ = "enterprise_packages"
    __table_args__ = (
        Index("ix_enterprise_packages_enterprise_status", "enterprise_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    package_id: Mapped[int] = mapped_column(Integer, index=True)
    # 套餐名称快照，套餐被修改或下架后仍可追溯
    package_name: Mapped[str] = mapped_column(String(60), default="")
    total: Mapped[int] = mapped_column(Integer, default=0)
    used: Mapped[int] = mapped_column(Integer, default=0)
    price_cent: Mapped[int] = mapped_column(Integer, default=0)
    # active 使用中 / used_up 已用尽 / expired 已过期
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    purchased_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    expire_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ReminderLog(Base):
    """套餐/余额提醒记录：按类型与业务对象去重，避免同一风险重复提醒"""

    __tablename__ = "reminder_logs"
    __table_args__ = (
        Index("ix_reminder_logs_kind_ref", "kind", "ref_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    # package_expire 套餐到期 / balance 余额偏低 / low_quota 套餐余量不足
    kind: Mapped[str] = mapped_column(String(20), default="", index=True)
    # 关联业务对象 id：套餐类提醒为 enterprise_packages.id，余额提醒为 0
    ref_id: Mapped[int] = mapped_column(Integer, default=0)
    # 本次提醒实际使用的通道摘要，如 station,email
    channel: Mapped[str] = mapped_column(String(100), default="")
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class InboundMessage(Base):
    """上行短信（会员回复），退订关键词自动加入黑名单"""

    __tablename__ = "inbound_messages"
    __table_args__ = (
        Index("ix_inbound_messages_enterprise_created_at", "enterprise_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int | None] = mapped_column(
        ForeignKey("enterprises.id"), nullable=True, index=True
    )
    channel_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    campaign_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    phone: Mapped[str] = mapped_column(String(20), index=True)
    content: Mapped[str] = mapped_column(Text, default="")
    keyword: Mapped[str] = mapped_column(String(30), default="")
    # opt_out 已自动退订 / none 普通回复
    action: Mapped[str] = mapped_column(String(20), default="none", index=True)
    provider_msg_id: Mapped[str] = mapped_column(String(80), default="")
    # 客服会话：是否已处理（已读）、客服回复内容与时间、命中自动回复
    handled: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    reply_content: Mapped[str] = mapped_column(Text, default="")
    reply_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reply_by: Mapped[str] = mapped_column(String(50), default="")
    auto_reply: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class AutoReplyRule(Base):
    """上行自动回复规则：命中关键词后自动下发一条短信"""

    __tablename__ = "auto_reply_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    keyword: Mapped[str] = mapped_column(String(50))
    content: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Notification(Base):
    """企业站内消息：审核结果、余额预警、发票进度与平台公告"""

    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_enterprise_is_read", "enterprise_id", "is_read"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    # system 平台公告 / audit 审核结果 / billing 充值 / balance 余额预警 / invoice 发票 / inbound 上行
    category: Mapped[str] = mapped_column(String(20), default="system", index=True)
    title: Mapped[str] = mapped_column(String(100))
    content: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str] = mapped_column(String(200), default="")
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class InvoiceRequest(Base):
    """企业开票申请"""

    __tablename__ = "invoice_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    # company 企业 / personal 个人
    title_type: Mapped[str] = mapped_column(String(10), default="company")
    title: Mapped[str] = mapped_column(String(100))
    tax_no: Mapped[str] = mapped_column(String(30), default="")
    invoice_type: Mapped[str] = mapped_column(String(20), default="增值税普通发票")
    content: Mapped[str] = mapped_column(String(50), default="短信服务费")
    amount_cent: Mapped[int] = mapped_column(Integer, default=0)
    email: Mapped[str] = mapped_column(String(100), default="")
    # pending 待开票 / approved 已开票 / rejected 已驳回 / canceled 已取消
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    invoice_no: Mapped[str] = mapped_column(String(40), default="")
    remark: Mapped[str] = mapped_column(String(200), default="")
    reject_reason: Mapped[str] = mapped_column(String(200), default="")
    operator: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CampaignSchedule(Base):
    """周期群发计划：按天/周/月或会员生日自动创建短信任务"""

    __tablename__ = "campaign_schedules"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(80))
    # daily 每天 / weekly 每周 / monthly 每月 / birthday 会员生日
    cycle: Mapped[str] = mapped_column(String(20), default="daily")
    run_time: Mapped[str] = mapped_column(String(5), default="09:00")
    weekday: Mapped[int] = mapped_column(Integer, default=1)
    month_day: Mapped[int] = mapped_column(Integer, default=1)
    signature_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    template_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content: Mapped[str] = mapped_column(Text, default="")
    recipient: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    run_count: Mapped[int] = mapped_column(Integer, default=0)
    last_campaign_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    creator: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ExportTask(Base):
    """异步导出任务：后台生成 Excel，完成后站内消息通知"""

    __tablename__ = "export_tasks"
    __table_args__ = (
        Index("ix_export_tasks_enterprise_created_at", "enterprise_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    # messages 发送明细 / logs 操作日志 / members 会员资料 / transactions 交易流水
    kind: Mapped[str] = mapped_column(String(20), default="messages")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    filename: Mapped[str] = mapped_column(String(120), default="")
    rows: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(String(200), default="")
    creator: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AlertLog(Base):
    """平台告警记录：通道熔断、余额预警、任务暂停等运维事件"""

    __tablename__ = "alert_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    # info 通知 / warning 警告 / critical 严重
    level: Mapped[str] = mapped_column(String(20), default="info", index=True)
    # channel 通道 / balance 余额 / campaign 任务 / system 系统
    source: Mapped[str] = mapped_column(String(20), default="system", index=True)
    title: Mapped[str] = mapped_column(String(100))
    content: Mapped[str] = mapped_column(Text, default="")
    # skipped 未推送 / sent 已推送 / failed 推送失败
    status: Mapped[str] = mapped_column(String(20), default="skipped")
    response: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class ShortLink(Base):
    """短信短链：记录点击量，用于投放效果统计"""

    __tablename__ = "short_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    code: Mapped[str] = mapped_column(String(12), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(60), default="")
    target_url: Mapped[str] = mapped_column(String(500))
    clicks: Mapped[int] = mapped_column(Integer, default=0)
    last_click_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class ReportSubscription(Base):
    """报表订阅：按天/周/月定时生成发送概览，写入站内消息并可选推送 Webhook"""

    __tablename__ = "report_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    # daily 日报 / weekly 周报 / monthly 月报
    frequency: Mapped[str] = mapped_column(String(20), default="daily")
    run_time: Mapped[str] = mapped_column(String(5), default="09:00")
    weekday: Mapped[int] = mapped_column(Integer, default=1)
    month_day: Mapped[int] = mapped_column(Integer, default=1)
    webhook_url: Mapped[str] = mapped_column(String(300), default="")
    # 邮件推送地址，填写后推送时同时发送邮件
    email: Mapped[str] = mapped_column(String(100), default="")
    # 推送通道 JSON 数组：station / email / webhook / wecom / dingtalk，留空时按 email、webhook_url 推导
    channels: Mapped[str] = mapped_column(String(200), default="")
    # 是否同时生成 Excel 明细附件：邮件推送作为附件发送，未选邮件时站内消息提供下载链接
    attach_excel: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ReportView(Base):
    """报表自助分析视图：保存日期区间、维度与指标组合，供企业快速复用"""

    __tablename__ = "report_views"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    # 分析条件：{start, end, dimensions: [...], metrics: [...], limit}
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Ticket(Base):
    """企业工单：企业提交问题，平台客服跟进处理"""

    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    # 工单编号：T + 年月日 + 4 位当日序号
    no: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(100))
    # send 发送问题 / billing 计费充值 / technical 接口技术 / other 其他
    category: Mapped[str] = mapped_column(String(20), default="other")
    # low 低 / normal 普通 / high 紧急
    priority: Mapped[str] = mapped_column(String(10), default="normal")
    # open 待处理 / processing 处理中 / resolved 已解决 / closed 已关闭
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    creator: Mapped[str] = mapped_column(String(50), default="")
    assignee: Mapped[str] = mapped_column(String(50), default="")
    # SLA：首次响应时间（管理端首次回复写入）、响应时限、解决时限、
    # 状态（ok 正常 / warning 即将超时 / overdue 已超时）与超时告警去重时间
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sla_response_due: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sla_resolve_due: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sla_state: Mapped[str] = mapped_column(String(20), default="ok")
    sla_alert_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TicketReply(Base):
    """工单对话：企业补充说明与平台客服回复"""

    __tablename__ = "ticket_replies"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    # enterprise 企业 / admin 平台
    sender_type: Mapped[str] = mapped_column(String(20), default="enterprise")
    sender: Mapped[str] = mapped_column(String(50), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class ServiceLock(Base):
    """跨进程互斥锁：调度器 tick、导出任务、启动初始化等多实例共享的任务靠这张表抢占

    name 唯一；owner 标识持有者（主机名:进程号:随机串），只有 owner 自己能释放；
    expires_at 为过期时间，进程异常退出后锁会在 TTL 后自动可被其他实例抢占。
    """

    __tablename__ = "service_locks"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    owner: Mapped[str] = mapped_column(String(100), default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class CaptchaCode(Base):
    """图形验证码：落库保存，保证多 worker / 多实例下验证码校验一致

    token 唯一；used 标记一次性消费；expires_at 到期后由服务层清理。
    """

    __tablename__ = "captcha_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    code: Mapped[str] = mapped_column(String(10), default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ReconcileReport(Base):
    """数据对账报告：每次对账的统计与问题明细，仅记录校验结果，不修复数据"""

    __tablename__ = "reconcile_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    # 实际参与比较的校验项数
    checked: Mapped[int] = mapped_column(Integer, default=0)
    # 发现的问题数（不含因缺少期初基线而跳过校验的企业）
    issues: Mapped[int] = mapped_column(Integer, default=0)
    # 问题列表：[{type, entity, expected, actual, diff, message}]
    details: Mapped[list] = mapped_column(JSON, default=list)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)


class TagRule(Base):
    """会员自动标签规则：按活跃度/等级/近 30 天发送量与消费/上行回复自动打标"""

    __tablename__ = "tag_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    tag: Mapped[str] = mapped_column(String(30))
    # 筛选条件：activity 活跃度多选 / levels 等级多选 / min_sent 近 30 天发送量下限
    # / min_cost 近 30 天消费下限（分）/ has_inbound 近 30 天是否有上行回复
    conditions: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    matched_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class Material(Base):
    """素材库：文案片段、链接与图片，供群发内容快速插入"""

    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    # text 文案片段 / link 链接 / image 图片
    type: Mapped[str] = mapped_column(String(10), default="text", index=True)
    name: Mapped[str] = mapped_column(String(60))
    # text 存文案片段、link 存 URL、image 存相对路径 {enterprise_id}/{uuid}.{ext}
    content: Mapped[str] = mapped_column(Text, default="")
    # 图片字节数，其他类型为 0
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    # 软删除时间，非空表示已删除（图片文件保留在磁盘上）
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)


class NotifyTemplate(Base):
    """通知模板：按场景 × 渠道维护通知主题与正文，正文支持 {title} 等占位符"""

    __tablename__ = "notify_templates"
    __table_args__ = (Index("uq_notify_templates_scene_channel", "scene", "channel", unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # alert 平台告警 / report 报表订阅 / ticket 工单 / recharge 自动充值
    scene: Mapped[str] = mapped_column(String(20))
    # email 邮件 / wecom 企业微信 / dingtalk 钉钉 / webhook Webhook
    channel: Mapped[str] = mapped_column(String(20))
    subject: Mapped[str] = mapped_column(String(120), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class ClientError(Base):
    """前端错误监控：同一错误按 fingerprint 聚合为一行，记录出现次数与时间范围"""

    __tablename__ = "client_errors"

    id: Mapped[int] = mapped_column(primary_key=True)
    # sha256(message + page + stack 前 500 字符)，相同错误聚合到同一行
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    message: Mapped[str] = mapped_column(String(300), default="")
    stack: Mapped[str] = mapped_column(Text, default="")
    # 发生错误时所在的前端路由
    page: Mapped[str] = mapped_column(String(200), default="")
    version: Mapped[str] = mapped_column(String(40), default="")
    browser: Mapped[str] = mapped_column(String(120), default="")
    user_role: Mapped[str] = mapped_column(String(20), default="")
    count: Mapped[int] = mapped_column(Integer, default=1)
    first_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    last_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    # open 待处理 / ignored 已忽略
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)


class HealthSnapshot(Base):
    """企业健康度快照：每天一家企业一行，记录总分、等级与各维度明细

    enterprise_id + date 联合唯一，保证同一天重复计算只更新不新增（幂等）。
    """

    __tablename__ = "health_snapshots"
    __table_args__ = (
        Index("uq_health_snapshots_enterprise_date", "enterprise_id", "date", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)
    # 快照日期
    date: Mapped[date] = mapped_column(Date, index=True)
    score: Mapped[int] = mapped_column(Integer, default=0)
    # healthy 健康 / watch 关注 / risk 风险
    level: Mapped[str] = mapped_column(String(20), default="healthy", index=True)
    # 各维度明细：[{key, label, score, max, value}]
    factors: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class LoginAudit(Base):
    """登录审计：每次登录尝试（含失败）落一行，用于企业端/平台端排查异常登录"""

    __tablename__ = "login_audits"
    __table_args__ = (
        Index("ix_login_audits_enterprise_created_at", "enterprise_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # 失败且用户名不存在时 user_id 为空，仅记录 username
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    username: Mapped[str] = mapped_column(String(50), default="")
    # 登录账号所属企业：企业端按租户隔离查询使用（平台管理员为空）
    enterprise_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    ip: Mapped[str] = mapped_column(String(64), default="", index=True)
    # 浏览器 UA，超长截断到 255
    user_agent: Mapped[str] = mapped_column(String(255), default="")
    success: Mapped[bool] = mapped_column(Boolean, default=False)
    # 失败原因：密码错误 / 账号锁定 / 验证码错误 / TOTP 错误 / 账号停用 等
    reason: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class ImpersonationTicket(Base):
    """管理员代企业账号登录的一次性票据：60 秒有效，兑换后 used=True 且不可重放"""

    __tablename__ = "impersonation_tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 票据里的 jti，唯一且一次性
    nonce: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    admin_id: Mapped[int] = mapped_column(Integer, index=True)
    target_user_id: Mapped[int] = mapped_column(Integer, index=True)
    enterprise_id: Mapped[int] = mapped_column(Integer, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

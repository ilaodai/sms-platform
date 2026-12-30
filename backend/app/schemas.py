from datetime import datetime

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str
    password: str
    captcha_id: str = ""
    captcha: str = ""


class RegisterIn(BaseModel):
    company_name: str
    contact_name: str = ""
    contact_phone: str = ""
    email: str = ""
    industry: str = ""
    username: str
    password: str


class ChangePasswordIn(BaseModel):
    old_password: str
    new_password: str


class TotpCodeIn(BaseModel):
    """开启 TOTP：只需一次性动态码"""

    code: str


class TotpDisableIn(BaseModel):
    """关闭 TOTP：密码 + 动态码双因子校验"""

    password: str
    code: str


class TotpLoginIn(BaseModel):
    """第二步登录：一次性票据 + 动态码"""

    ticket: str
    code: str


class MemberIn(BaseModel):
    name: str = ""
    phone: str
    gender: str = ""
    birthday: str = ""
    tags: list[str] = Field(default_factory=list)
    group_id: int | None = None
    level: str = "普通会员"
    remark: str = ""
    extra: dict = Field(default_factory=dict)


class GroupIn(BaseModel):
    name: str
    remark: str = ""


class TemplateIn(BaseModel):
    title: str
    content: str
    # 声明的变量列表；不传时按内容中的 {变量} 自动解析
    variables: list[str] | None = None
    category: str = "营销通知"
    submit: bool = False


class SignatureIn(BaseModel):
    content: str


class RecipientIn(BaseModel):
    group_ids: list[int] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    phones: list[str] = Field(default_factory=list)
    member_ids: list[int] = Field(default_factory=list)
    # 会员分层圈选：等级（如 金卡会员）与活跃度（active / silent / lost），与上面条件为「与」关系
    levels: list[str] = Field(default_factory=list)
    activity: list[str] = Field(default_factory=list)


class CampaignIn(BaseModel):
    title: str
    signature_id: int
    template_id: int | None = None
    content: str = ""
    # A/B 测试：开启后按 ab_split 比例的收件人使用 content，其余使用 content_b
    ab_enabled: bool = False
    content_b: str = ""
    ab_split: int = 50
    variable_values: dict = Field(default_factory=dict)
    recipient: RecipientIn = Field(default_factory=RecipientIn)
    send_type: str = "now"
    scheduled_at: datetime | None = None
    channel_id: int | None = None
    submit: bool = False


class EstimateIn(BaseModel):
    signature_id: int | None = None
    content: str = ""
    variable_values: dict = Field(default_factory=dict)
    recipient: RecipientIn = Field(default_factory=RecipientIn)


class RechargeIn(BaseModel):
    amount: float
    method: str = "线下转账"
    remark: str = ""


class AutoRechargeIn(BaseModel):
    """余额自动充值规则：阈值与单次充值金额均为元"""

    enabled: bool = False
    threshold: float = 0
    amount: float = 0


class ReviewIn(BaseModel):
    approve: bool
    reason: str = ""


class BatchReviewIn(BaseModel):
    """批量审核入参：逐条处理，单条失败不影响其他条目"""

    ids: list[int] = Field(default_factory=list)
    # approve 通过 / reject 驳回
    action: str = "approve"
    reason: str = ""
    # 目前批量审核仅支持群发任务
    audit_type: str = "campaign"


class EnterpriseIn(BaseModel):
    name: str
    contact_name: str = ""
    contact_phone: str = ""
    email: str = ""
    industry: str = ""
    price: float = 0.05
    # 平台结算给通道的成本单价（分/条），用于毛利核算
    cost_price_cent: int = Field(default=3, ge=0, le=100)
    daily_limit: int = 5000
    minute_limit: int = 60
    balance: float = 0
    remark: str = ""
    username: str = ""
    password: str = ""


class EnterpriseUpdateIn(BaseModel):
    name: str | None = None
    contact_name: str | None = None
    contact_phone: str | None = None
    email: str | None = None
    industry: str | None = None
    price: float | None = None
    cost_price_cent: int | None = Field(default=None, ge=0, le=100)
    daily_limit: int | None = None
    minute_limit: int | None = None
    remark: str | None = None


class AdjustIn(BaseModel):
    amount: float
    remark: str = ""


class ChannelIn(BaseModel):
    name: str
    provider: str = "mock"
    config: dict = Field(default_factory=dict)
    status: str = "enabled"
    is_default: bool = False
    remark: str = ""
    # 通道归属企业：为空表示平台级通道（全部企业可用），传值即平台代企业绑定
    enterprise_id: int | None = None


class WordIn(BaseModel):
    word: str
    level: str = "block"
    # 词库分类：广告 / 金融 / 医疗 / 其他，空串表示未分类
    category: str = ""
    enabled: bool = True


class SettingsIn(BaseModel):
    platform_name: str | None = None
    audit_required: str | None = None
    # 群发任务审核层级：1 / 2
    audit_levels: str | None = None
    register_enabled: str | None = None
    default_price_cent: str | None = None
    notice: str | None = None
    service_phone: str | None = None
    freq_limit_hours: str | None = None
    balance_alert_cent: str | None = None
    # 套餐/余额到期提醒：提前天数（1-30）与提醒渠道（逗号分隔）
    reminder_days: str | None = None
    reminder_channels: str | None = None
    payment_enabled: str | None = None
    inbound_token: str | None = None
    auto_retry_enabled: str | None = None
    auto_retry_max: str | None = None
    auto_retry_interval: str | None = None
    send_window_enabled: str | None = None
    send_window_start: str | None = None
    send_window_end: str | None = None
    workdays_only: str | None = None
    message_retention_days: str | None = None
    api_log_retention_days: str | None = None
    operation_log_retention_days: str | None = None
    auto_cleanup_enabled: str | None = None
    login_captcha_enabled: str | None = None
    login_captcha_after: str | None = None
    admin_ip_whitelist: str | None = None
    alert_enabled: str | None = None
    alert_webhook_url: str | None = None
    # 邮件通知通道
    email_enabled: str | None = None
    smtp_host: str | None = None
    smtp_port: str | None = None
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    smtp_ssl: str | None = None
    alert_email: str | None = None
    # 机器人通知通道（企业微信 / 钉钉）
    wecom_webhook_url: str | None = None
    dingtalk_webhook_url: str | None = None
    dingtalk_secret: str | None = None
    # 工单 SLA：紧急 / 普通 / 低的首次响应与解决时限（小时）
    sla_first_hours_urgent: str | None = None
    sla_first_hours_normal: str | None = None
    sla_first_hours_low: str | None = None
    sla_resolve_hours_urgent: str | None = None
    sla_resolve_hours_normal: str | None = None
    sla_resolve_hours_low: str | None = None


class ScheduleIn(BaseModel):
    """周期群发计划创建/更新入参"""

    name: str
    title: str = ""
    cycle: str = "daily"
    run_time: str = "09:00"
    weekday: int = 1
    month_day: int = 1
    signature_id: int | None = None
    template_id: int | None = None
    content: str = ""
    recipient: dict = Field(default_factory=dict)
    enabled: bool = True


class ExportIn(BaseModel):
    """异步导出任务入参"""

    kind: str = "messages"
    params: dict = Field(default_factory=dict)


class ReportSubscriptionIn(BaseModel):
    """报表订阅创建/更新入参"""

    name: str
    frequency: str = "daily"
    run_time: str = "09:00"
    weekday: int = 1
    month_day: int = 1
    webhook_url: str = ""
    # 邮件推送地址，填写后推送时同时发送邮件
    email: str = ""
    # 推送通道多选：station 站内消息 / email 邮件 / webhook Webhook / wecom 企业微信 / dingtalk 钉钉
    # 留空时按 email、webhook_url 是否填写推导（兼容旧数据）
    channels: list[str] = Field(default_factory=list)
    # 同时生成 Excel 明细附件：邮件推送作为附件发送，未选邮件时站内消息提供下载链接
    attach_excel: bool = False
    enabled: bool = True


class ShortLinkIn(BaseModel):
    """短链创建入参"""

    title: str = ""
    target_url: str


class MaterialIn(BaseModel):
    """素材新建/修改入参：type 由接口路径决定，不允许修改"""

    name: str
    content: str = ""


class TagRenameIn(BaseModel):
    old: str
    new: str


class MemberTagsIn(BaseModel):
    ids: list[int] = Field(default_factory=list)
    add: list[str] = Field(default_factory=list)
    remove: list[str] = Field(default_factory=list)


class TagRuleIn(BaseModel):
    """会员自动标签规则入参：conditions 见 services/tag_rules.py"""

    name: str
    tag: str
    conditions: dict = Field(default_factory=dict)
    enabled: bool = True


class BlacklistIn(BaseModel):
    phones: list[str] = Field(default_factory=list)
    reason: str = ""


class ApiKeyIn(BaseModel):
    name: str
    ip_whitelist: str = ""
    webhook_url: str = ""
    daily_quota: int = 0
    remark: str = ""


class ApiKeyUpdateIn(BaseModel):
    name: str | None = None
    ip_whitelist: str | None = None
    webhook_url: str | None = None
    daily_quota: int | None = None
    status: str | None = None
    remark: str | None = None


class PaymentOrderIn(BaseModel):
    amount: float
    method: str = "支付宝"


class PackageIn(BaseModel):
    """平台短信套餐创建/更新入参：价格单位为元"""

    name: str
    sms_count: int = 0
    price: float = 0
    valid_days: int = 365
    description: str = ""
    enabled: bool = True


class InboundIn(BaseModel):
    phone: str
    content: str = ""
    enterprise_id: int | None = None
    channel_id: int | None = None
    provider_msg_id: str = ""


class InboundSimulateIn(BaseModel):
    phone: str
    content: str = "TD"


class InboundReplyIn(BaseModel):
    phone: str
    content: str


class InboundPhoneIn(BaseModel):
    phone: str


class AutoReplyIn(BaseModel):
    keyword: str = ""
    content: str = ""
    enabled: bool | None = None


class InvoiceIn(BaseModel):
    amount: float
    title_type: str = "company"
    title: str
    tax_no: str = ""
    invoice_type: str = "增值税普通发票"
    email: str = ""
    remark: str = ""


class InvoiceReviewIn(BaseModel):
    approve: bool
    invoice_no: str = ""
    reason: str = ""


class TemplatePreviewIn(BaseModel):
    content: str
    # 变量示例值：变量名 -> 示例值
    variables: dict = Field(default_factory=dict)
    # 兼容旧调用方传入的 variable_values
    variable_values: dict = Field(default_factory=dict)


class TemplateTestIn(BaseModel):
    phone: str
    variable_values: dict = Field(default_factory=dict)


class BroadcastIn(BaseModel):
    title: str
    content: str = ""


class TeamUserIn(BaseModel):
    username: str
    name: str = ""
    phone: str = ""
    password: str = ""
    status: str = "active"
    role: str = "operator"
    # 数据范围：可见的会员分组 id 与会员标签，两者取并集；均为空表示不限制
    scope_group_ids: list[int] = Field(default_factory=list)
    scope_tags: list[str] = Field(default_factory=list)


class AdminIn(BaseModel):
    username: str
    name: str = ""
    password: str
    admin_role: str = "owner"


class BatchDeleteIn(BaseModel):
    ids: list[int]


class MemberGroupMoveIn(BaseModel):
    ids: list[int] = Field(default_factory=list)
    group_id: int | None = None


class MemberLevelIn(BaseModel):
    """批量设置会员等级"""

    ids: list[int] = Field(default_factory=list)
    level: str = "普通会员"


class WordImportIn(BaseModel):
    words: str
    level: str = "block"
    category: str = ""


class PivotIn(BaseModel):
    """报表自助分析入参：日期区间含首尾，维度 1~2 个，指标任意组合"""

    start: str = ""
    end: str = ""
    dimensions: list[str] = Field(default_factory=lambda: ["template"])
    metrics: list[str] = Field(default_factory=lambda: ["total", "success", "rate", "cost"])
    limit: int = 20


class ReportViewIn(BaseModel):
    """保存自助分析视图"""

    name: str
    config: dict = Field(default_factory=dict)


class TicketIn(BaseModel):
    """企业新建工单入参"""

    title: str
    category: str = "other"
    priority: str = "normal"
    content: str = ""


class TicketReplyIn(BaseModel):
    content: str


class TicketStatusIn(BaseModel):
    """平台端变更工单状态"""

    status: str
    remark: str = ""


class NotifyTemplateIn(BaseModel):
    """通知模板修改：仅允许调整主题、正文与启用状态"""

    subject: str | None = None
    body: str | None = None
    enabled: bool | None = None


class NotifyPreviewIn(BaseModel):
    """通知模板预览：按场景与渠道渲染，不落库"""

    scene: str = "alert"
    channel: str = "email"
    subject: str = ""
    body: str = ""
    context: dict = Field(default_factory=dict)

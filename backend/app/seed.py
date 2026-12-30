import logging
import random
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import ADMIN_PASSWORD, DEMO_PASSWORD, IS_PRODUCTION
from .db import now
from .models import (
    Campaign,
    Channel,
    Enterprise,
    InboundMessage,
    InvoiceRequest,
    Member,
    MemberGroup,
    NotifyTemplate,
    OptOut,
    RechargeRequest,
    SensitiveWord,
    Signature,
    SmsMessage,
    SmsPackage,
    SmsTemplate,
    Transaction,
    User,
)
from .security import hash_password, verify_password
from .services.notify_templates import DEFAULT_TEMPLATES

logger = logging.getLogger("sms.seed")

# 内置默认口令：仅 dev 环境（以及未注入环境变量时）使用，回归测试直接依赖这两个值
DEFAULT_ADMIN_PASSWORD = "admin123"
DEFAULT_DEMO_PASSWORD = "demo123"
# 其余演示企业账号的默认口令（用户名 -> 默认口令）
DEFAULT_ACCOUNT_PASSWORDS = {"lanhai": "lanhai123", "yuexiang": "yx123456"}
# DEMO_PASSWORD 配置后统一作用于这些演示企业账号
DEMO_ACCOUNTS = ("demo", "demo_staff", "lanhai", "yuexiang")
# 随机口令字符集：字母+数字，剔除 0/O/1/l/I 等肉眼易混淆字符
PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"

NAMES = [
    "王伟", "李娜", "张敏", "刘洋", "陈静", "杨帆", "赵磊", "黄丽", "周涛", "吴倩",
    "徐峰", "孙悦", "马超", "朱琳", "胡军", "郭雪", "何平", "高翔", "林晨", "罗静",
    "梁宇", "宋佳", "唐磊", "许诺", "韩雪", "冯刚", "曹颖", "邓超", "彭飞", "曾丽",
    "肖峰", "田甜", "董浩", "袁莉", "潘阳", "蒋雯", "蔡明", "余蕾", "杜鹏", "魏娜",
]
CITIES = ["北京", "上海", "杭州", "深圳", "成都", "武汉", "南京", "广州"]
INDUSTRIES = ["零售电商", "教育培训", "餐饮连锁", "美业门店", "地产中介", "汽车服务"]


def random_password(length: int = 16) -> str:
    """生成 16 位随机初始口令（字母+数字），仅用于生产环境未注入初始口令时。"""
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(length))


def initial_admin_password() -> str:
    """admin 的初始口令：环境变量优先；生产环境未配置时随机生成并打到启动日志；dev 用内置默认口令。"""
    if ADMIN_PASSWORD:
        return ADMIN_PASSWORD
    if IS_PRODUCTION:
        password = random_password()
        logger.warning(
            "【安全提示】未配置 ADMIN_PASSWORD，已为平台超管 admin 生成随机初始口令：%s "
            "—— 请查看本行日志后立即登录并修改密码；如需固定初始口令，请通过环境变量 ADMIN_PASSWORD 注入。",
            password,
        )
        return password
    return DEFAULT_ADMIN_PASSWORD


def initial_demo_password() -> str:
    """演示企业账号的初始口令；返回空串表示沿用各账号的内置默认口令（仅 dev 环境）。"""
    if DEMO_PASSWORD:
        return DEMO_PASSWORD
    if IS_PRODUCTION:
        password = random_password()
        logger.warning(
            "【安全提示】未配置 DEMO_PASSWORD，已为演示企业账号（%s）生成随机初始口令：%s "
            "—— 仅演示环境需要这些账号，正式上线请勿保留演示数据。",
            "、".join(DEMO_ACCOUNTS),
            password,
        )
        return password
    return ""


def seed(db: Session) -> None:
    if db.scalar(select(Enterprise).limit(1)):
        return

    admin_password = initial_admin_password()
    # 空串说明是 dev 环境且未配置 DEMO_PASSWORD，各演示账号沿用各自的内置默认口令
    demo_password = initial_demo_password()
    account_passwords = {
        username: demo_password or DEFAULT_ACCOUNT_PASSWORDS.get(username, DEFAULT_DEMO_PASSWORD)
        for username in DEMO_ACCOUNTS
    }

    admin = User(
        username="admin",
        password_hash=hash_password(admin_password),
        name="平台运营",
        phone="13800000000",
        role="admin",
        sub_role="admin",
    )
    db.add(admin)
    db.add(Channel(name="演示模拟通道", provider="mock", config={"success_rate": 95, "latency_ms": 40}, is_default=True, remark="内置模拟通道，可直接演示发送流程"))
    db.flush()

    main_ent = Enterprise(
        name="优鲜生活商贸有限公司",
        code="E10000001",
        contact_name="李经理",
        contact_phone="13900001111",
        email="li@youxian.com",
        industry="零售电商",
        status="active",
        balance_cent=500000,
        price_cent=5,
        daily_limit=5000,
        remark="演示企业，可直接登录体验",
        activated_at=now() - timedelta(days=30),
        created_at=now() - timedelta(days=30),
    )
    pending_ent = Enterprise(
        name="蓝海教育科技有限公司",
        code="E10000002",
        contact_name="周老师",
        contact_phone="13700002222",
        email="zhou@lanhai.com",
        industry="教育培训",
        status="pending",
        price_cent=5,
        daily_limit=2000,
        remark="自助注册，待审核",
        created_at=now() - timedelta(hours=5),
    )
    second_ent = Enterprise(
        name="悦享美业连锁",
        code="E10000003",
        contact_name="吴店长",
        contact_phone="13600003333",
        email="wu@yuexiang.com",
        industry="美业门店",
        status="active",
        balance_cent=120000,
        price_cent=5,
        daily_limit=3000,
        activated_at=now() - timedelta(days=12),
        created_at=now() - timedelta(days=12),
    )
    db.add_all([main_ent, pending_ent, second_ent])
    db.flush()

    db.add_all(
        [
            User(
                username="demo",
                password_hash=hash_password(account_passwords["demo"]),
                name="李经理",
                phone="13900001111",
                role="enterprise",
                sub_role="owner",
                enterprise_id=main_ent.id,
            ),
            User(
                username="demo_staff",
                password_hash=hash_password(account_passwords["demo_staff"]),
                name="运营专员小陈",
                phone="13900001112",
                role="enterprise",
                sub_role="staff",
                enterprise_id=main_ent.id,
            ),
            User(
                username="lanhai",
                password_hash=hash_password(account_passwords["lanhai"]),
                name="周老师",
                phone="13700002222",
                role="enterprise",
                sub_role="owner",
                enterprise_id=pending_ent.id,
            ),
            User(
                username="yuexiang",
                password_hash=hash_password(account_passwords["yuexiang"]),
                name="吴店长",
                phone="13600003333",
                role="enterprise",
                sub_role="owner",
                enterprise_id=second_ent.id,
            ),
        ]
    )

    groups = [
        MemberGroup(enterprise_id=main_ent.id, name="门店会员", remark="线下门店注册会员"),
        MemberGroup(enterprise_id=main_ent.id, name="线上商城会员", remark="小程序/公众号下单用户"),
        MemberGroup(enterprise_id=main_ent.id, name="沉睡会员", remark="90 天未消费"),
    ]
    db.add_all(groups)
    db.flush()

    tag_pool = ["VIP", "老客户", "新客", "高价值", "待激活"]
    for index, name in enumerate(NAMES):
        phone = f"138{random.randint(10000000, 99999999)}"
        member = Member(
            enterprise_id=main_ent.id,
            group_id=groups[index % 3].id,
            name=name,
            phone=phone,
            gender="男" if index % 2 == 0 else "女",
            birthday=f"199{index % 10}-0{index % 9 + 1}-1{index % 9}",
            tags=random.sample(tag_pool, k=random.randint(1, 2)),
            remark=f"{CITIES[index % len(CITIES)]}会员",
            extra={"城市": CITIES[index % len(CITIES)], "会员等级": "黄金会员" if index % 4 == 0 else "普通会员"},
            source="import" if index % 3 else "manual",
            created_at=now() - timedelta(days=random.randint(1, 40)),
        )
        db.add(member)

    for index in range(18):
        db.add(
            Member(
                enterprise_id=second_ent.id,
                name=NAMES[index],
                phone=f"139{random.randint(10000000, 99999999)}",
                tags=["门店客户"],
                source="import",
            )
        )

    sig_main = Signature(
        enterprise_id=main_ent.id,
        content="优鲜生活",
        status="approved",
        reviewed_at=now() - timedelta(days=28),
    )
    sig_second = Signature(
        enterprise_id=second_ent.id,
        content="悦享美业",
        status="approved",
        reviewed_at=now() - timedelta(days=10),
    )
    sig_pending = Signature(
        enterprise_id=main_ent.id,
        content="优鲜会员中心",
        status="pending",
        created_at=now() - timedelta(hours=6),
    )
    db.add_all([sig_main, sig_second, sig_pending])

    templates = [
        SmsTemplate(
            enterprise_id=main_ent.id,
            title="会员积分到账通知",
            content="尊敬的{name}，您的会员积分已到账，当前可用积分 1280 分，可在小程序兑换好礼，回T退订。",
            variables=["name"],
            category="会员通知",
            status="approved",
            use_count=6,
            reviewed_at=now() - timedelta(days=25),
        ),
        SmsTemplate(
            enterprise_id=main_ent.id,
            title="周末满减活动",
            content="【会员专享】{name}您好，本周末全场满199减50，线上线下同享，凭此短信到店核销，回T退订。",
            variables=["name"],
            category="营销活动",
            status="approved",
            use_count=3,
            reviewed_at=now() - timedelta(days=20),
        ),
        SmsTemplate(
            enterprise_id=main_ent.id,
            title="生日祝福",
            content="亲爱的{name}，生日快乐！专属生日礼包已放入您的账户，有效期7天，回T退订。",
            variables=["name"],
            category="节日关怀",
            status="pending",
            created_at=now() - timedelta(hours=3),
        ),
        SmsTemplate(
            enterprise_id=second_ent.id,
            title="预约提醒",
            content="{name}您好，您预约的美容护理服务将于明天 14:00 开始，请准时到店，回T退订。",
            variables=["name"],
            category="服务提醒",
            status="approved",
            use_count=1,
        ),
    ]
    db.add_all(templates)
    db.flush()

    # 历史已发送任务，用于报表与统计演示
    history_specs = [
        ("双十一会员预热", "【优鲜生活】{name}您好，双十一预热开启，会员专享5折券已到账，点击小程序领取，回T退订。", 3),
        ("门店会员积分提醒", "【优鲜生活】尊敬的{name}，您有 860 积分即将过期，请尽快兑换，回T退订。", 6),
        ("新客首单礼", "【优鲜生活】{name}您好，新客首单立减20元，全场通用，回T退订。", 9),
        ("沉睡会员唤醒", "【优鲜生活】好久不见，{name}！专属回归礼包已备好，本月下单再享9折，回T退订。", 13),
    ]
    members = db.scalars(select(Member).where(Member.enterprise_id == main_ent.id)).all()
    for title, content, days in history_specs:
        recipients = random.sample(members, k=min(len(members), 12))
        total = len(recipients)
        success = total - (1 if total > 6 else 0)
        campaign = Campaign(
            enterprise_id=main_ent.id,
            title=title,
            signature_id=sig_main.id,
            signature_text="优鲜生活",
            content=content,
            recipient={"group_ids": [], "tags": [], "phones": [], "member_ids": []},
            send_type="now",
            status="finished",
            total_count=total,
            success_count=success,
            fail_count=total - success,
            deliver_count=success,
            unit_price_cent=5,
            total_cost_cent=success * 5,
            created_at=now() - timedelta(days=days),
            reviewed_at=now() - timedelta(days=days),
            started_at=now() - timedelta(days=days),
            finished_at=now() - timedelta(days=days, minutes=-2),
        )
        db.add(campaign)
        db.flush()
        for index, member in enumerate(recipients):
            failed = index >= success
            sent_at = now() - timedelta(days=days, minutes=random.randint(0, 30))
            db.add(
                SmsMessage(
                    campaign_id=campaign.id,
                    enterprise_id=main_ent.id,
                    member_id=member.id,
                    phone=member.phone,
                    content=content.replace("{name}", member.name),
                    parts=1,
                    status="failed" if failed else "delivered",
                    provider="mock",
                    provider_msg_id="" if failed else f"MOCKHIST{random.randint(100000, 999999)}",
                    error_code="MOCK_UNREACHABLE" if failed else "",
                    error_msg="空号或停机" if failed else "",
                    cost_cent=0 if failed else 5,
                    sent_at=sent_at,
                    delivered_at=None if failed else sent_at + timedelta(seconds=5),
                )
            )
        db.add(
            Transaction(
                enterprise_id=main_ent.id,
                type="consume",
                amount_cent=-success * 5,
                balance_after=main_ent.balance_cent,
                remark=f"短信群发消费：{title}",
                operator="system",
                campaign_id=campaign.id,
                created_at=now() - timedelta(days=days),
            )
        )

    # 第二家企业的历史发送记录（丰富平台侧统计）
    members2 = db.scalars(select(Member).where(Member.enterprise_id == second_ent.id)).all()
    if members2:
        recipients2 = members2[:10]
        campaign2 = Campaign(
            enterprise_id=second_ent.id,
            title="门店护理套餐到期提醒",
            signature_id=sig_second.id,
            signature_text="悦享美业",
            content="{name}您好，您的护理套餐将于本周到期，续卡享 8 折，回T退订。",
            recipient={"group_ids": [], "tags": [], "phones": [], "member_ids": []},
            send_type="now",
            status="finished",
            total_count=len(recipients2),
            success_count=len(recipients2),
            fail_count=0,
            deliver_count=len(recipients2),
            unit_price_cent=5,
            total_cost_cent=len(recipients2) * 5,
            created_at=now() - timedelta(days=5),
            reviewed_at=now() - timedelta(days=5),
            started_at=now() - timedelta(days=5),
            finished_at=now() - timedelta(days=5, minutes=-1),
        )
        db.add(campaign2)
        db.flush()
        for member in recipients2:
            sent_at = now() - timedelta(days=5, minutes=random.randint(0, 20))
            db.add(
                SmsMessage(
                    campaign_id=campaign2.id,
                    enterprise_id=second_ent.id,
                    member_id=member.id,
                    phone=member.phone,
                    content=f"【悦享美业】{member.name}您好，您的护理套餐将于本周到期，续卡享 8 折，回T退订。",
                    status="delivered",
                    provider="mock",
                    provider_msg_id=f"MOCKYX{random.randint(100000, 999999)}",
                    cost_cent=5,
                    sent_at=sent_at,
                    delivered_at=sent_at + timedelta(seconds=4),
                )
            )
        db.add(
            Transaction(
                enterprise_id=second_ent.id,
                type="consume",
                amount_cent=-len(recipients2) * 5,
                balance_after=second_ent.balance_cent,
                remark="短信群发消费：门店护理套餐到期提醒",
                operator="system",
                campaign_id=campaign2.id,
                created_at=now() - timedelta(days=5),
            )
        )

    # 待审核的群发任务
    pending_campaign = Campaign(
        enterprise_id=main_ent.id,
        title="春节会员关怀短信",
        signature_id=sig_main.id,
        signature_text="优鲜生活",
        template_id=templates[1].id,
        content=templates[1].content,
        variable_values={"name": "会员"},
        recipient={"group_ids": [groups[0].id], "tags": [], "phones": [], "member_ids": []},
        send_type="now",
        status="pending_review",
        sensitive_hits=["限时"],
        total_count=12,
        unit_price_cent=5,
        total_cost_cent=12 * 2 * 5,
        created_at=now() - timedelta(hours=2),
    )
    draft_campaign = Campaign(
        enterprise_id=main_ent.id,
        title="3月会员日预告",
        signature_id=sig_main.id,
        signature_text="优鲜生活",
        content="【优鲜生活】{name}您好，3月8日会员日全场8折，敬请期待，回T退订。",
        recipient={"group_ids": [], "tags": ["VIP"], "phones": [], "member_ids": []},
        send_type="schedule",
        scheduled_at=now() + timedelta(days=2, hours=3),
        status="draft",
        total_count=0,
        unit_price_cent=5,
    )
    db.add_all([pending_campaign, draft_campaign])

    db.add(
        RechargeRequest(
            enterprise_id=main_ent.id,
            amount_cent=200000,
            method="线下转账",
            remark="对公转账，回单号 20240112-8891",
            status="pending",
            created_at=now() - timedelta(hours=1),
        )
    )
    db.add_all(
        [
            OptOut(
                enterprise_id=main_ent.id,
                phone="13800001234",
                reason="会员短信回复 TD 退订",
                source="campaign",
                created_at=now() - timedelta(days=3),
            ),
            OptOut(
                enterprise_id=main_ent.id,
                phone="13800005678",
                reason="客户电话要求不再接收营销短信",
                source="manual",
                created_at=now() - timedelta(days=1),
            ),
        ]
    )
    db.add_all(
        [
            InboundMessage(
                enterprise_id=main_ent.id,
                phone="13800001234",
                content="TD",
                keyword="TD",
                action="opt_out",
                created_at=now() - timedelta(days=3),
            ),
            InboundMessage(
                enterprise_id=main_ent.id,
                phone=members[0].phone if members else "13800009999",
                content="好的，谢谢",
                keyword="好的，谢谢",
                action="none",
                created_at=now() - timedelta(days=1, hours=2),
            ),
        ]
    )
    db.add(
        InvoiceRequest(
            enterprise_id=main_ent.id,
            title_type="company",
            title=main_ent.name,
            tax_no="91330100MA2XXXXX1A",
            invoice_type="增值税普通发票",
            content="短信服务费",
            amount_cent=200000,
            email="li@youxian.com",
            status="pending",
            remark="2026 年度短信服务费开票",
            created_at=now() - timedelta(days=2),
        )
    )
    db.add(
        Transaction(
            enterprise_id=main_ent.id,
            type="recharge",
            amount_cent=500000,
            balance_after=500000,
            remark="开户首充 5000 元",
            operator="admin",
            created_at=now() - timedelta(days=30),
        )
    )

    words = [
        SensitiveWord(word=w, level=lvl, enabled=True)
        for w, lvl in [
            ("赌博", "block"), ("博彩", "block"), ("发票", "block"), ("贷款", "block"), ("套现", "block"),
            ("枪支", "block"), ("毒品", "block"), ("色情", "block"), ("刷单", "block"), ("中奖", "warn"),
            ("免费领取", "warn"), ("限时", "warn"), ("最低价", "warn"), ("稳赚", "warn"), ("加微信", "warn"),
        ]
    ]
    db.add_all(words)
    db.commit()


def seed_packages(db: Session) -> None:
    """演示用短信套餐，已有则跳过（不受企业数据是否已初始化影响）。"""
    if db.scalar(select(SmsPackage.id)):
        return
    db.add_all(
        [
            SmsPackage(name="体验包", sms_count=1000, price_cent=4500, valid_days=30, description="适合小规模验证，30 天有效"),
            SmsPackage(name="标准包", sms_count=10000, price_cent=42000, valid_days=180, description="日常营销常用，折合 0.042 元/条"),
            SmsPackage(name="企业包", sms_count=50000, price_cent=195000, valid_days=365, description="大批量发送，折合 0.039 元/条"),
        ]
    )
    db.commit()


def seed_notify_templates(db: Session) -> None:
    """通知模板为空时，按场景 × 渠道写入内置默认模板。"""
    if db.scalar(select(NotifyTemplate.id).limit(1)):
        return
    db.add_all(
        [
            NotifyTemplate(
                scene=scene,
                channel=channel,
                subject=default["subject"],
                body=default["body"],
                enabled=True,
            )
            for (scene, channel), default in DEFAULT_TEMPLATES.items()
        ]
    )
    db.commit()


def apply_password_overrides(db: Session) -> None:
    """启动时把环境变量里的初始口令同步到「仍在使用内置默认口令」的账号。

    只在库里存的密码仍等于默认口令时才覆盖：用户自己改过的密码不会被每次启动重置；
    两个变量都未配置（dev 环境与回归测试的常态）时不产生任何改动。
    """
    targets: list[tuple[str, str, str]] = []
    if ADMIN_PASSWORD:
        targets.append(("admin", DEFAULT_ADMIN_PASSWORD, ADMIN_PASSWORD))
    if DEMO_PASSWORD:
        targets += [
            (username, DEFAULT_ACCOUNT_PASSWORDS.get(username, DEFAULT_DEMO_PASSWORD), DEMO_PASSWORD)
            for username in DEMO_ACCOUNTS
        ]

    changed = False
    for username, default_password, new_password in targets:
        user = db.scalar(select(User).where(User.username == username))
        if not user or not verify_password(default_password, user.password_hash):
            continue
        user.password_hash = hash_password(new_password)
        # 口令变更后旧登录态立即失效
        user.token_version = (user.token_version or 0) + 1
        changed = True
        logger.warning("【安全提示】账号 %s 仍在使用默认口令，已按环境变量覆盖为新口令", username)
    if changed:
        db.commit()


def seed_if_empty(db: Session) -> None:
    seed(db)
    seed_packages(db)
    seed_notify_templates(db)
    # 种子完成后统一处理"存量库仍是默认口令"的情况
    apply_password_overrides(db)

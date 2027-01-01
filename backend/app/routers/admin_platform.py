import io
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from pydantic import BaseModel
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from ..config import BASE_DIR, DATABASE_URL
from ..db import get_db, now
from ..deps import ADMIN_ROLE_LABELS, admin_role_of, get_admin, log
from ..models import (
    AlertLog,
    Campaign,
    CampaignSchedule,
    Channel,
    Enterprise,
    EnterprisePackage,
    ExportTask,
    NotifyTemplate,
    OperationLog,
    PaymentOrder,
    ReconcileReport,
    SensitiveWord,
    SmsMessage,
    SmsPackage,
    Transaction,
    User,
)
from ..providers import get_provider, list_providers
from ..schemas import (
    AdminIn,
    BroadcastIn,
    ChannelIn,
    NotifyPreviewIn,
    NotifyTemplateIn,
    PackageIn,
    SettingsIn,
    WordImportIn,
    WordIn,
)
from ..serializers import (
    alert_dict,
    campaign_dict,
    channel_dict,
    message_dict,
    package_dict,
    transaction_dict,
    user_dict,
    word_dict,
)
from ..security import hash_password, validate_password
from ..services import audit, observability
from ..services.alerts import alert_config, deliver_alert, send_alert
from ..services.cache import report_cache
from ..services.engine import engine as sms_engine
from ..services.mailer import send_email_result
from ..services.maintenance import cleanup_history, expired_counts, retention_days, total_counts
from ..services.notifications import notify_all
from ..services.notify_channels import send_dingtalk, send_wecom
from ..services.notify_templates import (
    CHANNEL_LABELS,
    PLACEHOLDER_KEYS,
    SCENE_LABELS,
    get_template,
    invalid_placeholders,
    list_templates,
    render,
    reset_template,
    sample_context,
    template_dict,
    update_template,
)
from ..services.reconcile import balance_baselines, report_dict, run_and_save, write_balance_baselines
from ..services.secrets import decrypt_config, encrypt_config, merge_masked_config
from ..services.settings import all_settings, get_setting, set_setting
from ..utils import paginate, to_cent, yuan

router = APIRouter(prefix="/api/admin", tags=["管理后台-平台配置"])

# 运维看板类重接口的短时缓存：10 秒内参数无差异，直接复用聚合结果，避免重复全表扫描
ADMIN_CACHE_TTL = 10
MONITOR_CACHE_KEY = "admin:monitor"
SCREEN_CACHE_KEY = "admin:screen"


class ChannelTestIn(BaseModel):
    phone: str = "13800000000"


class EmailTestIn(BaseModel):
    to: str = ""


class NotifyTestIn(BaseModel):
    channel: str = "wecom"


class AdminUpdateIn(BaseModel):
    name: str | None = None
    password: str = ""
    status: str | None = None
    admin_role: str | None = None


class ReconcileBaselineIn(BaseModel):
    """期初基线入参：enterprise_id 为空表示全部企业，dry_run 默认只预览不落库。"""

    enterprise_id: int | None = None
    dry_run: bool = True


# ---------------- 短信通道 ----------------
def _clear_default_channel(db: Session, enterprise_id: int | None, exclude_id: int | None = None) -> None:
    """把同一归属范围内（平台级或同一企业）的其他通道取消默认。"""
    query = db.query(Channel)
    if enterprise_id is None:
        query = query.filter(Channel.enterprise_id.is_(None))
    else:
        query = query.filter(Channel.enterprise_id == enterprise_id)
    if exclude_id:
        query = query.filter(Channel.id != exclude_id)
    query.update({Channel.is_default: False})


def _enterprise_name(db: Session, enterprise_id: int | None) -> str:
    if not enterprise_id:
        return ""
    enterprise = db.get(Enterprise, enterprise_id)
    return enterprise.name if enterprise else ""


@router.get("/channels")
def list_channels(
    enterprise_id: int | None = None,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """通道列表：不传 enterprise_id 返回全部（平台级 + 企业级）。"""
    query = select(Channel)
    if enterprise_id is not None:
        query = query.where(Channel.enterprise_id == enterprise_id)
    items = db.scalars(query.order_by(Channel.is_default.desc(), Channel.id)).all()
    enterprise_ids = {item.enterprise_id for item in items if item.enterprise_id}
    names = {
        row.id: row.name
        for row in db.scalars(select(Enterprise).where(Enterprise.id.in_(enterprise_ids or {0})))
    }
    rows = []
    for item in items:
        row = channel_dict(item)
        row["enterprise_name"] = names.get(item.enterprise_id, "")
        rows.append(row)
    return rows


@router.get("/channels/stats")
def channel_stats(
    days: int = 7,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """通道运行指标：近 N 天发送量、成功率、送达率与最近失败原因。"""
    days = min(max(days, 1), 30)
    since = (now() - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    items = db.scalars(select(Channel).order_by(Channel.is_default.desc(), Channel.id)).all()
    data = []
    for channel in items:
        total, success, delivered = db.execute(
            select(
                func.count(SmsMessage.id),
                func.sum(case((SmsMessage.status.in_(["success", "delivered"]), 1), else_=0)),
                func.sum(case((SmsMessage.status == "delivered", 1), else_=0)),
            ).where(SmsMessage.provider == channel.provider, SmsMessage.sent_at >= since)
        ).one()
        total = int(total or 0)
        success = int(success or 0)
        delivered = int(delivered or 0)
        last_error = db.scalars(
            select(SmsMessage.error_msg)
            .where(
                SmsMessage.provider == channel.provider,
                SmsMessage.status == "failed",
                SmsMessage.sent_at >= since,
                SmsMessage.error_msg != "",
            )
            .order_by(SmsMessage.id.desc())
            .limit(1)
        ).first()
        row = channel_dict(channel)
        row["stats"] = {
            "days": days,
            "total": total,
            "success": success,
            "fail": total - success,
            "rate": round(success / total * 100, 1) if total else 0,
            "delivered": delivered,
            "deliver_rate": round(delivered / success * 100, 1) if success else 0,
            "last_error": last_error or "",
        }
        data.append(row)
    return data


@router.post("/channels")
def create_channel(
    payload: ChannelIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    # 平台代企业绑定：给了企业就必须存在，否则按平台级通道处理
    if payload.enterprise_id is not None and db.get(Enterprise, payload.enterprise_id) is None:
        raise HTTPException(status_code=404, detail="企业不存在")
    if payload.is_default:
        _clear_default_channel(db, payload.enterprise_id)
    channel = Channel(
        name=payload.name,
        provider=payload.provider,
        enterprise_id=payload.enterprise_id,
        # 密钥类配置落库前加密
        config=encrypt_config(payload.config),
        status=payload.status,
        is_default=payload.is_default,
        remark=payload.remark,
    )
    db.add(channel)
    log(db, admin, "新建短信通道", target=channel.name, detail=channel.provider)
    db.commit()
    row = channel_dict(channel)
    row["enterprise_name"] = _enterprise_name(db, channel.enterprise_id)
    return row


@router.put("/channels/{channel_id}")
def update_channel(
    channel_id: int,
    payload: ChannelIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    channel = db.get(Channel, channel_id)
    if not channel:
        raise HTTPException(status_code=404, detail="通道不存在")
    # enterprise_id 未出现在请求体时保持原归属，兼容既有前端表单
    enterprise_id = (
        payload.enterprise_id if "enterprise_id" in payload.model_fields_set else channel.enterprise_id
    )
    if enterprise_id is not None and db.get(Enterprise, enterprise_id) is None:
        raise HTTPException(status_code=404, detail="企业不存在")
    if payload.is_default:
        _clear_default_channel(db, enterprise_id, exclude_id=channel.id)
    channel.name = payload.name
    channel.provider = payload.provider
    channel.enterprise_id = enterprise_id
    # 前端未修改密钥时回传的是掩码，需保留原密文
    channel.config = encrypt_config(merge_masked_config(payload.config, channel.config))
    channel.status = payload.status
    channel.is_default = payload.is_default
    channel.remark = payload.remark
    if payload.status == "enabled":
        # 管理员重新启用通道时清除熔断状态
        channel.fail_streak = 0
        channel.disabled_reason = ""
    log(db, admin, "修改短信通道", target=channel.name)
    db.commit()
    row = channel_dict(channel)
    row["enterprise_name"] = _enterprise_name(db, channel.enterprise_id)
    return row


@router.delete("/channels/{channel_id}")
def delete_channel(
    channel_id: int,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    channel = db.get(Channel, channel_id)
    if not channel:
        raise HTTPException(status_code=404, detail="通道不存在")
    if db.scalar(select(func.count(Campaign.id)).where(Campaign.channel_id == channel_id)):
        raise HTTPException(status_code=400, detail="该通道已被任务使用，只能停用不能删除")
    db.delete(channel)
    log(db, admin, "删除短信通道", target=channel.name)
    db.commit()
    return {"message": "已删除"}


@router.post("/channels/{channel_id}/test")
async def test_channel(
    channel_id: int,
    payload: ChannelTestIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    channel = db.get(Channel, channel_id)
    if not channel:
        raise HTTPException(status_code=404, detail="通道不存在")
    provider = get_provider(channel.provider)
    # 配置中的密钥已加密落库，发送前解密
    result = await provider.send(
        payload.phone, "【测试】通道连通性测试短信，请忽略。", decrypt_config(channel.config)
    )
    log(
        db,
        admin,
        "测试短信通道",
        target=channel.name,
        detail="成功" if result.success else f"失败：{result.error_msg}",
    )
    db.commit()
    return {
        "success": result.success,
        "provider_msg_id": result.provider_msg_id,
        "error_code": result.error_code,
        "error_msg": result.error_msg,
    }


# ---------------- 短信套餐 ----------------
def _package_values(payload: PackageIn) -> dict:
    """校验套餐入参并转换为模型字段，价格由元转分。"""
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="套餐名称不能为空")
    if payload.sms_count <= 0:
        raise HTTPException(status_code=400, detail="套餐条数必须大于 0")
    price_cent = to_cent(payload.price)
    if price_cent <= 0:
        raise HTTPException(status_code=400, detail="套餐价格必须大于 0")
    if payload.valid_days <= 0:
        raise HTTPException(status_code=400, detail="有效期天数必须大于 0")
    return {
        "name": name[:60],
        "sms_count": payload.sms_count,
        "price_cent": price_cent,
        "valid_days": payload.valid_days,
        "description": payload.description.strip()[:200],
        "enabled": payload.enabled,
    }


@router.get("/packages")
def list_packages(
    keyword: str = "",
    page: int = 1,
    size: int = 20,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """平台套餐列表：附带购买企业数与已消耗条数，便于评估套餐销售情况。"""
    query = select(SmsPackage)
    if keyword:
        query = query.where(SmsPackage.name.like(f"%{keyword.strip()}%"))
    items, total, page, size = paginate(query.order_by(SmsPackage.id.desc()), page, size, db)
    stats = {
        package_id: (int(enterprises or 0), int(used or 0))
        for package_id, enterprises, used in db.execute(
            select(
                EnterprisePackage.package_id,
                func.count(func.distinct(EnterprisePackage.enterprise_id)),
                func.coalesce(func.sum(EnterprisePackage.used), 0),
            ).group_by(EnterprisePackage.package_id)
        ).all()
    }
    rows = []
    for item in items:
        row = package_dict(item)
        buyers, used = stats.get(item.id, (0, 0))
        row["enterprise_count"] = buyers
        row["used_count"] = used
        rows.append(row)
    return {"items": rows, "total": total, "page": page, "size": size}


@router.post("/packages")
def create_package(
    payload: PackageIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    item = SmsPackage(**_package_values(payload))
    db.add(item)
    log(
        db,
        admin,
        "新建短信套餐",
        target=item.name,
        detail=f"{item.sms_count} 条 / {yuan(item.price_cent)} 元",
    )
    db.commit()
    return package_dict(item)


@router.put("/packages/{package_id}")
def update_package(
    package_id: int,
    payload: PackageIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    item = db.get(SmsPackage, package_id)
    if not item:
        raise HTTPException(status_code=404, detail="套餐不存在")
    for key, value in _package_values(payload).items():
        setattr(item, key, value)
    log(db, admin, "修改短信套餐", target=item.name, detail=f"{item.sms_count} 条")
    db.commit()
    return package_dict(item)


@router.delete("/packages/{package_id}")
def delete_package(
    package_id: int,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """删除套餐：已有企业购买记录时不做物理删除，仅下架停用。"""
    item = db.get(SmsPackage, package_id)
    if not item:
        raise HTTPException(status_code=404, detail="套餐不存在")
    purchased = db.scalar(
        select(func.count(EnterprisePackage.id)).where(EnterprisePackage.package_id == package_id)
    )
    if purchased:
        item.enabled = False
        log(db, admin, "下架短信套餐", target=item.name, detail=f"已有 {purchased} 条购买记录，改为停用")
        db.commit()
        return {"message": "该套餐已有企业购买记录，已下架停用", "disabled": True}
    name = item.name
    log(db, admin, "删除短信套餐", target=name, detail="无购买记录，已物理删除")
    db.delete(item)
    db.commit()
    return {"message": "已删除", "disabled": False}


# ---------------- 敏感词 ----------------
@router.get("/sensitive-words")
def list_words(
    keyword: str = "",
    level: str = "",
    category: str = "",
    page: int = 1,
    size: int = 50,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    query = select(SensitiveWord)
    if keyword:
        query = query.where(SensitiveWord.word.like(f"%{keyword.strip()}%"))
    if level:
        query = query.where(SensitiveWord.level == level)
    if category:
        query = query.where(SensitiveWord.category == category)
    items, total, page, size = paginate(query.order_by(SensitiveWord.id.desc()), page, size, db)
    return {"items": [word_dict(i) for i in items], "total": total, "page": page, "size": size}


@router.post("/sensitive-words")
def create_word(
    payload: WordIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    word = payload.word.strip()
    if not word:
        raise HTTPException(status_code=400, detail="敏感词不能为空")
    if db.scalar(select(SensitiveWord).where(SensitiveWord.word == word)):
        raise HTTPException(status_code=400, detail="该敏感词已存在")
    item = SensitiveWord(
        word=word,
        level=payload.level,
        category=payload.category.strip(),
        enabled=payload.enabled,
    )
    db.add(item)
    log(db, admin, "新增敏感词", target=word, detail=f"{payload.level} / {payload.category.strip() or '未分类'}")
    db.commit()
    return word_dict(item)


@router.put("/sensitive-words/{word_id}")
def update_word(
    word_id: int,
    payload: WordIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    item = db.get(SensitiveWord, word_id)
    if not item:
        raise HTTPException(status_code=404, detail="敏感词不存在")
    item.word = payload.word.strip()
    item.level = payload.level
    item.category = payload.category.strip()
    item.enabled = payload.enabled
    log(db, admin, "修改敏感词", target=item.word, detail=f"{item.level} / {item.category or '未分类'}")
    db.commit()
    return word_dict(item)


@router.delete("/sensitive-words/{word_id}")
def delete_word(
    word_id: int,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    item = db.get(SensitiveWord, word_id)
    if not item:
        raise HTTPException(status_code=404, detail="敏感词不存在")
    db.delete(item)
    log(db, admin, "删除敏感词", target=item.word)
    db.commit()
    return {"message": "已删除"}


@router.post("/sensitive-words/import")
def import_words(
    payload: WordImportIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    words = [w.strip() for w in payload.words.replace("，", "\n").replace(",", "\n").split("\n") if w.strip()]
    created = 0
    for word in set(words):
        if db.scalar(select(SensitiveWord).where(SensitiveWord.word == word)):
            continue
        db.add(
            SensitiveWord(
                word=word,
                level=payload.level,
                category=payload.category.strip(),
                enabled=True,
            )
        )
        created += 1
    log(db, admin, "批量导入敏感词", detail=f"新增 {created} 个")
    db.commit()
    return {"created": created, "total": len(set(words))}


# ---------------- 系统设置 ----------------
@router.get("/settings")
def get_settings(_: User = Depends(get_admin), db: Session = Depends(get_db)):
    return all_settings(db)


@router.put("/settings")
def update_settings(
    payload: SettingsIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    for key, value in payload.model_dump(exclude_none=True).items():
        set_setting(db, key, str(value))
    log(db, admin, "修改系统设置")
    db.commit()
    return all_settings(db)


@router.post("/email/test")
def test_email(
    payload: EmailTestIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """按当前 SMTP 配置发送测试邮件，返回是否成功及失败原因。"""
    to = (payload.to or "").strip() or (get_setting(db, "alert_email", "") or "").strip()
    if not to:
        raise HTTPException(status_code=400, detail="请填写收件邮箱")
    ok, reason = send_email_result(
        to,
        "云信通短信平台邮件通道测试",
        "这是一封测试邮件，用于验证平台的 SMTP 配置是否可用，请忽略。",
    )
    log(db, admin, "测试邮件通道", target=to, detail="成功" if ok else f"失败：{reason}")
    db.commit()
    return {"success": ok, "to": to, "message": reason}


@router.post("/notify/test")
def test_notify(
    payload: NotifyTestIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """按当前配置的机器人地址发送一条测试通知，返回是否成功及结果摘要。"""
    channel = (payload.channel or "").strip().lower()
    title = "云信通短信平台通知测试"
    content = "这是一条测试通知，用于验证企业微信 / 钉钉机器人配置是否可用，请忽略。"
    if channel == "wecom":
        ok, message = send_wecom(get_setting(db, "wecom_webhook_url", ""), title, content)
    elif channel == "dingtalk":
        ok, message = send_dingtalk(
            get_setting(db, "dingtalk_webhook_url", ""),
            get_setting(db, "dingtalk_secret", ""),
            title,
            content,
        )
    else:
        raise HTTPException(status_code=400, detail="channel 仅支持 wecom 或 dingtalk")
    log(db, admin, "测试机器人通知", target=channel, detail="成功" if ok else f"失败：{message}")
    db.commit()
    return {"success": ok, "channel": channel, "message": message}


# ---------------- 通知模板中心 ----------------
def _template_or_404(db: Session, template_id: int) -> NotifyTemplate:
    row = db.get(NotifyTemplate, template_id)
    if not row:
        raise HTTPException(status_code=404, detail="通知模板不存在")
    return row


@router.get("/notify-templates")
def list_notify_templates(_: User = Depends(get_admin), db: Session = Depends(get_db)):
    """按场景分组返回通知模板，未配置的渠道展示内置默认文案（is_default=True）。"""
    return list_templates(db)


@router.put("/notify-templates/{template_id}")
def update_notify_template(
    template_id: int,
    payload: NotifyTemplateIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """修改模板的主题 / 正文 / 启用状态，占位符不合法时返回 400 并列出。"""
    row = _template_or_404(db, template_id)
    invalid = invalid_placeholders(payload.subject or "") + invalid_placeholders(payload.body or "")
    invalid = list(dict.fromkeys(invalid))
    if invalid:
        raise HTTPException(status_code=400, detail=f"模板包含非法占位符：{'、'.join(invalid)}")
    update_template(db, row.id, payload.subject, payload.body, payload.enabled)
    log(
        db,
        admin,
        "修改通知模板",
        target=f"{row.scene}/{row.channel}",
        detail=(row.subject or "")[:100],
    )
    db.commit()
    return template_dict(row, row.scene, row.channel)


@router.post("/notify-templates/preview")
def preview_notify_template(
    payload: NotifyPreviewIn,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """按入参主题/正文与示例上下文渲染预览，不落库。"""
    scene = (payload.scene or "").strip()
    channel = (payload.channel or "").strip()
    if scene not in SCENE_LABELS:
        raise HTTPException(status_code=400, detail="通知场景不正确")
    if channel not in CHANNEL_LABELS:
        raise HTTPException(status_code=400, detail="通知渠道不正确")
    context = sample_context(scene)
    for key, value in (payload.context or {}).items():
        if key in PLACEHOLDER_KEYS and value is not None:
            context[key] = value
    template = {"subject": payload.subject, "body": payload.body}
    if not payload.subject and not payload.body:
        # 未传内容时预览当前生效模板
        template = get_template(db, scene, channel)
    return {"scene": scene, "channel": channel, **render(template, context), "context": context}


@router.post("/notify-templates/{template_id}/reset")
def reset_notify_template(
    template_id: int,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """把模板恢复为内置默认文案。"""
    row = _template_or_404(db, template_id)
    reset_template(db, row.id)
    log(db, admin, "恢复通知模板默认内容", target=f"{row.scene}/{row.channel}")
    db.commit()
    return template_dict(row, row.scene, row.channel)


@router.get("/maintenance")
def maintenance_overview(_: User = Depends(get_admin), db: Session = Depends(get_db)):
    """历史数据概况：保留策略、可清理条数与各表总量。"""
    return {
        "retention": retention_days(db),
        "expired": expired_counts(db),
        "totals": total_counts(db),
    }


@router.post("/maintenance/cleanup")
def maintenance_cleanup(admin: User = Depends(get_admin), db: Session = Depends(get_db)):
    result = cleanup_history(db)
    log(
        db,
        admin,
        "清理历史数据",
        detail=(
            f"短信明细 {result['messages']} 条，"
            f"接口日志 {result['api_logs']} 条，操作日志 {result['operation_logs']} 条"
        ),
    )
    db.commit()
    return result


# ---------------- 运维监控 ----------------
def _sqlite_file() -> Path | None:
    """从 DATABASE_URL 解析 SQLite 库文件路径，非 SQLite 时返回 None。"""
    if not DATABASE_URL.startswith("sqlite"):
        return None
    raw = DATABASE_URL.split("///", 1)[-1].split("?")[0]
    if not raw:
        return None
    path = Path(raw)
    return path if path.is_absolute() else BASE_DIR / path


@router.get("/monitor")
def monitor_overview(_: User = Depends(get_admin), db: Session = Depends(get_db)):
    """运维监控看板：引擎队列、发送吞吐、通道健康、告警、后台任务与数据库体积（结果缓存 10 秒）。"""
    cached = report_cache.get(MONITOR_CACHE_KEY)
    if cached is not None:
        return cached
    result = _build_monitor(db)
    report_cache.set(MONITOR_CACHE_KEY, result, ttl=ADMIN_CACHE_TTL)
    return result


def _build_monitor(db: Session) -> dict:
    current = now()
    today_start = current.replace(hour=0, minute=0, second=0, microsecond=0)
    hour_start = current - timedelta(hours=1)
    week_start = (current - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    day_ago = current - timedelta(hours=24)

    def campaign_count(*statuses: str) -> int:
        return db.scalar(select(func.count(Campaign.id)).where(Campaign.status.in_(statuses))) or 0

    def message_count(start: datetime, *conditions) -> int:
        return db.scalar(
            select(func.count(SmsMessage.id)).where(SmsMessage.sent_at >= start, *conditions)
        ) or 0

    pending_messages = (
        db.scalar(select(func.count(SmsMessage.id)).where(SmsMessage.status == "pending")) or 0
    )
    retry_waiting = (
        db.scalar(
            select(func.count(SmsMessage.id)).where(
                SmsMessage.status == "pending",
                SmsMessage.next_retry_at.is_not(None),
                SmsMessage.next_retry_at > current,
            )
        )
        or 0
    )

    today_total = message_count(today_start)
    today_success = message_count(today_start, SmsMessage.status.in_(["success", "delivered"]))
    hour_total = message_count(hour_start)
    hour_success = message_count(hour_start, SmsMessage.status.in_(["success", "delivered"]))

    provider_names = {item["code"]: item["name"] for item in list_providers()}
    channels = db.scalars(select(Channel).order_by(Channel.is_default.desc(), Channel.id)).all()
    channel_items = []
    for channel in channels:
        total, success = db.execute(
            select(
                func.count(SmsMessage.id),
                func.sum(case((SmsMessage.status.in_(["success", "delivered"]), 1), else_=0)),
            ).where(SmsMessage.provider == channel.provider, SmsMessage.sent_at >= week_start)
        ).one()
        total = int(total or 0)
        success = int(success or 0)
        channel_items.append(
            {
                "id": channel.id,
                "name": channel.name,
                "provider": channel.provider,
                "provider_name": provider_names.get(channel.provider, channel.provider),
                "status": channel.status,
                "is_default": bool(channel.is_default),
                "fail_streak": channel.fail_streak or 0,
                "disabled_reason": channel.disabled_reason or "",
                "total": total,
                "success": success,
                "rate": round(success / total * 100, 1) if total else 0,
            }
        )

    alert_counts = {
        level: int(count)
        for level, count in db.execute(
            select(AlertLog.level, func.count(AlertLog.id))
            .where(AlertLog.created_at >= day_ago)
            .group_by(AlertLog.level)
        ).all()
    }
    recent_alerts = db.scalars(select(AlertLog).order_by(AlertLog.id.desc()).limit(5)).all()

    next_run_at = db.scalar(
        select(func.min(CampaignSchedule.next_run_at)).where(CampaignSchedule.enabled.is_(True))
    )

    db_file = _sqlite_file()
    size_mb = round(db_file.stat().st_size / 1024 / 1024, 2) if db_file and db_file.is_file() else 0

    return {
        "generated_at": current.strftime("%Y-%m-%d %H:%M:%S"),
        "engine": {
            "running": sms_engine.running,
            "queued_campaigns": campaign_count("queued", "sending"),
            "sending_campaigns": campaign_count("sending"),
            "paused_campaigns": campaign_count("paused"),
            "pending_messages": pending_messages,
            "retry_waiting": retry_waiting,
        },
        "throughput": {
            "today_total": today_total,
            "today_success": today_success,
            "today_rate": round(today_success / today_total * 100, 1) if today_total else 0,
            "hour_total": hour_total,
            "hour_success": hour_success,
        },
        "channels": {
            "total": len(channel_items),
            "enabled": sum(1 for i in channel_items if i["status"] == "enabled"),
            "disabled": sum(1 for i in channel_items if i["status"] != "enabled"),
            "items": channel_items,
        },
        "alerts": {
            "hours": 24,
            "info": alert_counts.get("info", 0),
            "warning": alert_counts.get("warning", 0),
            "critical": alert_counts.get("critical", 0),
            "total": sum(alert_counts.values()),
            "recent": [
                {
                    "id": item.id,
                    "level": item.level,
                    "title": item.title,
                    "status": item.status,
                    "created_at": item.created_at.strftime("%Y-%m-%d %H:%M:%S")
                    if item.created_at
                    else "",
                }
                for item in recent_alerts
            ],
        },
        "tasks": {
            "export_pending": db.scalar(
                select(func.count(ExportTask.id)).where(ExportTask.status == "pending")
            )
            or 0,
            "export_running": db.scalar(
                select(func.count(ExportTask.id)).where(ExportTask.status == "running")
            )
            or 0,
            "schedules_enabled": db.scalar(
                select(func.count(CampaignSchedule.id)).where(CampaignSchedule.enabled.is_(True))
            )
            or 0,
            "next_run_at": next_run_at.strftime("%Y-%m-%d %H:%M") if next_run_at else None,
        },
        "storage": {
            "database_mb": size_mb,
            "path": str(db_file) if db_file else "",
        },
    }


@router.get("/observability")
def observability_report(_: User = Depends(get_admin)):
    """接口性能：近 1 小时请求量、错误率、慢接口 Top10 与状态码分布。"""
    return observability.window_report()


# ---------------- 数据对账 ----------------
@router.post("/reconcile/run")
def run_reconcile_now(admin: User = Depends(get_admin), db: Session = Depends(get_db)):
    """立即执行一次数据对账并落库报告；发现问题时生成 warning 告警。"""
    report = run_and_save(db)
    log(db, admin, "执行数据对账", detail=f"校验 {report.checked} 项，问题 {report.issues} 个")
    db.commit()
    return report_dict(report)


@router.get("/reconcile/latest")
def latest_reconcile(_: User = Depends(get_admin), db: Session = Depends(get_db)):
    """最近一次对账报告，从未执行过时返回 null。"""
    report = db.scalar(select(ReconcileReport).order_by(ReconcileReport.id.desc()).limit(1))
    return report_dict(report) if report else None


@router.get("/reconcile/history")
def reconcile_history(
    limit: int = 20,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """历史对账报告（按时间倒序）。"""
    limit = min(max(limit, 1), 100)
    items = db.scalars(select(ReconcileReport).order_by(ReconcileReport.id.desc()).limit(limit)).all()
    return [report_dict(i) for i in items]


@router.get("/reconcile/baseline")
def reconcile_baseline(_: User = Depends(get_admin), db: Session = Depends(get_db)):
    """各企业期初基线：当前计算值、已配置值以及是否已配置。"""
    return {"items": balance_baselines(db)}


@router.post("/reconcile/baseline")
def write_reconcile_baseline(
    payload: ReconcileBaselineIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """写入期初基线（默认仅预览）：基线 = 当前余额 − 该企业全部流水合计。"""
    if payload.enterprise_id is not None and db.get(Enterprise, payload.enterprise_id) is None:
        raise HTTPException(status_code=404, detail="企业不存在")
    if payload.dry_run:
        rows = balance_baselines(db, payload.enterprise_id)
    else:
        rows = write_balance_baselines(db, payload.enterprise_id)
        log(
            db,
            admin,
            "写入对账期初基线",
            target=f"企业#{payload.enterprise_id}" if payload.enterprise_id else "全部企业",
            detail=f"共 {len(rows)} 家企业："
            + "；".join(f"{row['name']} {row['baseline']} 分" for row in rows)[:300],
        )
        db.commit()
    items = [
        {
            "enterprise_id": row["enterprise_id"],
            "name": row["name"],
            "balance": row["balance"],
            "tx_sum": row["tx_sum"],
            "baseline": row["baseline"],
            "stored": row["stored"],
            "configured": row["configured"],
            "written": not payload.dry_run,
        }
        for row in rows
    ]
    return {"dry_run": payload.dry_run, "items": items}


# ---------------- 运营大屏 ----------------
@router.get("/screen")
def ops_screen(_: User = Depends(get_admin), db: Session = Depends(get_db)):
    """运营大屏：企业规模、今日发送与收入、14 天趋势、企业排行、通道状态与告警（结果缓存 10 秒）。"""
    cached = report_cache.get(SCREEN_CACHE_KEY)
    if cached is not None:
        return cached
    result = _build_screen(db)
    report_cache.set(SCREEN_CACHE_KEY, result, ttl=ADMIN_CACHE_TTL)
    return result


def _build_screen(db: Session) -> dict:
    current = now()
    today_start = current.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = (current - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    month_ago = current - timedelta(days=30)
    day_ago = current - timedelta(hours=24)

    def message_count(start: datetime, *conditions) -> int:
        return db.scalar(
            select(func.count(SmsMessage.id)).where(SmsMessage.sent_at >= start, *conditions)
        ) or 0

    today_total = message_count(today_start)
    today_success = message_count(today_start, SmsMessage.status.in_(["success", "delivered"]))

    consume_cent = abs(
        int(
            db.scalar(
                select(func.coalesce(func.sum(Transaction.amount_cent), 0)).where(
                    Transaction.type == "consume", Transaction.created_at >= today_start
                )
            )
            or 0
        )
    )
    package_cent = int(
        db.scalar(
            select(func.coalesce(func.sum(PaymentOrder.amount_cent), 0)).where(
                PaymentOrder.method == "package",
                PaymentOrder.status == "paid",
                PaymentOrder.created_at >= today_start,
            )
        )
        or 0
    )

    queue_campaigns = db.scalar(
        select(func.count(Campaign.id)).where(Campaign.status.in_(["queued", "sending"]))
    ) or 0
    queue_messages = db.scalar(
        select(func.count(SmsMessage.id)).where(SmsMessage.status == "pending")
    ) or 0

    trend = []
    for offset in range(13, -1, -1):
        day_start = (current - timedelta(days=offset)).replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        total = db.scalar(
            select(func.count(SmsMessage.id)).where(
                SmsMessage.sent_at >= day_start, SmsMessage.sent_at < day_end
            )
        ) or 0
        success = db.scalar(
            select(func.count(SmsMessage.id)).where(
                SmsMessage.sent_at >= day_start,
                SmsMessage.sent_at < day_end,
                SmsMessage.status.in_(["success", "delivered"]),
            )
        ) or 0
        trend.append({"date": day_start.strftime("%m-%d"), "total": total, "success": success})

    top_rows = db.execute(
        select(Enterprise.name, func.count(SmsMessage.id))
        .join(SmsMessage, SmsMessage.enterprise_id == Enterprise.id)
        .where(SmsMessage.sent_at >= week_start)
        .group_by(Enterprise.id)
        .order_by(func.count(SmsMessage.id).desc())
        .limit(5)
    ).all()

    provider_names = {item["code"]: item["name"] for item in list_providers()}
    channels = []
    for channel in db.scalars(select(Channel).order_by(Channel.is_default.desc(), Channel.id)).all():
        total, success = db.execute(
            select(
                func.count(SmsMessage.id),
                func.sum(case((SmsMessage.status.in_(["success", "delivered"]), 1), else_=0)),
            ).where(SmsMessage.provider == channel.provider, SmsMessage.sent_at >= week_start)
        ).one()
        total = int(total or 0)
        success = int(success or 0)
        channels.append(
            {
                "id": channel.id,
                "name": channel.name,
                "provider": channel.provider,
                "provider_name": provider_names.get(channel.provider, channel.provider),
                "status": channel.status,
                "is_default": bool(channel.is_default),
                "total": total,
                "rate": round(success / total * 100, 1) if total else 0,
            }
        )

    alert_counts = {
        level: int(count)
        for level, count in db.execute(
            select(AlertLog.level, func.count(AlertLog.id))
            .where(AlertLog.created_at >= day_ago)
            .group_by(AlertLog.level)
        ).all()
    }
    recent_alerts = db.scalars(select(AlertLog).order_by(AlertLog.id.desc()).limit(3)).all()
    alert_total = sum(alert_counts.values())

    return {
        "overview": {
            "enterprises": db.scalar(select(func.count(Enterprise.id))) or 0,
            "new_enterprises": db.scalar(
                select(func.count(Enterprise.id)).where(Enterprise.created_at >= month_ago)
            )
            or 0,
            "today_sent": today_total,
            "today_success": today_success,
            "today_rate": round(today_success / today_total * 100, 1) if today_total else 0,
            "today_revenue": yuan(consume_cent + package_cent),
            "queue_campaigns": queue_campaigns,
            "queue_messages": queue_messages,
            "queue_total": queue_campaigns + queue_messages,
            "alerts": alert_total,
        },
        "trend": trend,
        "top_enterprises": [{"name": name, "count": int(count)} for name, count in top_rows],
        "channels": channels,
        "alerts": {
            "hours": 24,
            "info": alert_counts.get("info", 0),
            "warning": alert_counts.get("warning", 0),
            "critical": alert_counts.get("critical", 0),
            "total": alert_total,
            "recent": [
                {
                    "id": item.id,
                    "level": item.level,
                    "source": item.source,
                    "title": item.title,
                    "created_at": item.created_at.strftime("%Y-%m-%d %H:%M:%S")
                    if item.created_at
                    else "",
                }
                for item in recent_alerts
            ],
        },
        "updated_at": current.strftime("%Y-%m-%d %H:%M:%S"),
    }


@router.post("/notifications/broadcast")
def broadcast_notification(
    payload: BroadcastIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="公告标题不能为空")
    count = notify_all(db, "system", title, payload.content.strip(), "/console/notifications")
    log(db, admin, "推送平台公告", target=title, detail=f"覆盖 {count} 家企业")
    db.commit()
    return {"message": f"已推送给 {count} 家企业", "count": count}


# ---------------- 平台告警 ----------------
@router.get("/alerts")
def list_alerts(
    level: str = "",
    source: str = "",
    page: int = 1,
    size: int = 20,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    query = select(AlertLog)
    if level:
        query = query.where(AlertLog.level == level)
    if source:
        query = query.where(AlertLog.source == source)
    items, total, page, size = paginate(query.order_by(AlertLog.id.desc()), page, size, db)
    return {"items": [alert_dict(i) for i in items], "total": total, "page": page, "size": size}


@router.post("/alerts/test")
def test_alert(admin: User = Depends(get_admin), db: Session = Depends(get_db)):
    send_alert(
        db,
        "info",
        "平台告警测试",
        "这是一条测试告警，用于验证告警开关与 Webhook 地址是否可用，请忽略。",
        source="system",
    )
    log(db, admin, "发送测试告警")
    db.commit()
    return {"message": "测试告警已生成，推送结果请查看告警中心"}


@router.get("/alerts/channels-test")
def test_alert_channels(admin: User = Depends(get_admin), db: Session = Depends(get_db)):
    """外部告警通道自检（仅超级管理员）：立即推送一条测试告警并返回各通道结果。

    上线时用它确认 ALERT_ENABLED / ALERT_WEBHOOK_URL / ALERT_SMTP_* 是否真的通，
    返回值里每个通道给出 sent（成功）/ skipped（未配置）/ failed（含失败原因）。
    """
    if admin_role_of(admin) != "owner":
        raise HTTPException(status_code=403, detail="仅超级管理员可执行外部告警通道自检")
    channels = deliver_alert(
        "info",
        "外部告警通道自检",
        "这是一条来自「告警通道自检」接口的测试告警，收到即表示通道配置可用，请忽略。",
        extra={"来源": "管理端自检", "时间": now().strftime("%Y-%m-%d %H:%M:%S")},
    )
    log(
        db,
        admin,
        "外部告警通道自检",
        detail="；".join(f"{name}:{item.get('status')}" for name, item in channels.items()),
    )
    db.commit()
    return {
        "enabled": alert_config()["enabled"],
        "message": "自检完成，请按各通道结果确认配置（sent 成功 / skipped 未配置 / failed 失败）",
        "channels": channels,
    }


@router.delete("/alerts/{item_id}")
def delete_alert(item_id: int, admin: User = Depends(get_admin), db: Session = Depends(get_db)):
    """删除单条告警记录（仅超级管理员），用于清理演练与测试产生的历史告警。"""
    if admin_role_of(admin) != "owner":
        raise HTTPException(status_code=403, detail="仅超级管理员可删除告警记录")
    item = db.get(AlertLog, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="告警记录不存在")
    title, level = item.title, item.level
    db.delete(item)
    log(db, admin, "删除告警记录", target=f"#{item_id} {title}", detail=f"级别 {level}")
    db.commit()
    return {"message": "告警已删除", "id": item_id, "title": title}


@router.delete("/alerts")
def clear_alerts(admin: User = Depends(get_admin), db: Session = Depends(get_db)):
    count = db.scalar(select(func.count(AlertLog.id))) or 0
    db.query(AlertLog).delete()
    log(db, admin, "清空告警记录", detail=f"共 {count} 条")
    db.commit()
    return {"message": f"已清空 {count} 条告警记录", "deleted": count}


# ---------------- 运营日志 / 全局数据 ----------------
def _parse_day(text: str) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.strptime(text.strip(), "%Y-%m-%d")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD") from exc


def _log_query(keyword: str, role: str, start: str, end: str):
    query = select(OperationLog)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.where(
            or_(
                OperationLog.actor.like(like),
                OperationLog.action.like(like),
                OperationLog.target.like(like),
            )
        )
    if role:
        query = query.where(OperationLog.role == role)
    start_at = _parse_day(start)
    end_at = _parse_day(end)
    if start_at:
        query = query.where(OperationLog.created_at >= start_at)
    if end_at:
        query = query.where(OperationLog.created_at < end_at + timedelta(days=1))
    return query


@router.get("/logs")
def list_logs(
    page: int = 1,
    size: int = 20,
    keyword: str = "",
    role: str = "",
    start: str = "",
    end: str = "",
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    query = _log_query(keyword, role, start, end)
    items, total, page, size = paginate(query.order_by(OperationLog.id.desc()), page, size, db)
    rows = [
        {
            "id": item.id,
            "actor": item.actor,
            "role": item.role,
            "enterprise_id": item.enterprise_id,
            "action": item.action,
            "target": item.target,
            "detail": item.detail,
            "ip": item.ip,
            "created_at": item.created_at.strftime("%Y-%m-%d %H:%M:%S") if item.created_at else None,
        }
        for item in items
    ]
    return {"items": rows, "total": total, "page": page, "size": size}


@router.get("/logs/export")
def export_logs(
    keyword: str = "",
    role: str = "",
    start: str = "",
    end: str = "",
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """按当前筛选条件导出操作日志，最多 2 万条。"""
    items = db.scalars(
        _log_query(keyword, role, start, end).order_by(OperationLog.id.desc()).limit(20000)
    ).all()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "操作日志"
    sheet.append(["时间", "操作人", "角色", "企业ID", "操作", "操作对象", "详情", "IP"])
    fill = PatternFill("solid", fgColor="EAF3FF")
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.fill = fill
    for item in items:
        sheet.append(
            [
                item.created_at.strftime("%Y-%m-%d %H:%M:%S") if item.created_at else "",
                item.actor,
                "平台管理员" if item.role == "admin" else "企业用户",
                item.enterprise_id or "",
                item.action,
                item.target,
                item.detail,
                item.ip,
            ]
        )
    for index, width in enumerate([20, 16, 12, 10, 20, 24, 40, 16], start=1):
        sheet.column_dimensions[chr(64 + index)].width = width
    stream = io.BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=operation_logs.xlsx"},
    )


@router.get("/logs/verify")
def verify_logs(
    limit: int = 0,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """操作日志完整性校验：按 id 升序重算哈希链，仅超级管理员可用。

    发现断链时立即停止并返回首个断点（含上下文 5 条），同时生成 critical 告警。
    """
    if admin_role_of(admin) != "owner":
        raise HTTPException(status_code=403, detail="仅超级管理员可校验操作日志完整性")
    # 先记录本次校验操作（自动入链），再执行校验，保证 checked 与日志总条数一致
    log(db, admin, "校验操作日志完整性", detail="手动触发全量哈希链校验")
    result = audit.verify(db, limit=limit or None)
    if result["ok"]:
        summary = f"共校验 {result['checked']} 条日志，哈希链完整"
    else:
        first = result["broken"][0]
        summary = (
            f"共校验 {result['checked']} 条日志，在 id={first['id']} 处发现异常：{first['reason']}"
        )
        send_alert(db, "critical", "操作日志完整性校验失败", summary[:400], source="system")
    db.commit()
    result["message"] = summary
    return result


@router.get("/messages")
def list_all_messages(
    page: int = 1,
    size: int = 20,
    status: str = "",
    keyword: str = "",
    enterprise_id: int | None = None,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    query = select(SmsMessage)
    if status:
        query = query.where(SmsMessage.status == status)
    if enterprise_id:
        query = query.where(SmsMessage.enterprise_id == enterprise_id)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.where(or_(SmsMessage.phone.like(like), SmsMessage.content.like(like)))
    items, total, page, size = paginate(query.order_by(SmsMessage.id.desc()), page, size, db)
    names = {
        e.id: e.name for e in db.scalars(select(Enterprise).where(Enterprise.id.in_({i.enterprise_id for i in items} or {0})))
    }
    rows = []
    for item in items:
        row = message_dict(item)
        row["enterprise_name"] = names.get(item.enterprise_id, "")
        row["enterprise_id"] = item.enterprise_id
        rows.append(row)
    return {"items": rows, "total": total, "page": page, "size": size}


@router.get("/campaigns")
def list_all_campaigns(
    page: int = 1,
    size: int = 20,
    status: str = "",
    keyword: str = "",
    enterprise_id: int | None = None,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    query = select(Campaign, Enterprise.name).join(Enterprise, Enterprise.id == Campaign.enterprise_id)
    if status:
        query = query.where(Campaign.status == status)
    if enterprise_id:
        query = query.where(Campaign.enterprise_id == enterprise_id)
    if keyword:
        query = query.where(Campaign.title.like(f"%{keyword.strip()}%"))
    items, total, page, size = paginate(query.order_by(Campaign.id.desc()), page, size, db)
    return {
        "items": [campaign_dict(item, name) for item, name in items],
        "total": total,
        "page": page,
        "size": size,
    }


@router.post("/campaigns/{campaign_id}/pause")
def pause_campaign(
    campaign_id: int,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    campaign = db.get(Campaign, campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="任务不存在")
    if campaign.status not in ("queued", "sending", "pending_review"):
        raise HTTPException(status_code=400, detail="当前状态不能暂停")
    campaign.status = "paused"
    campaign.pause_reason = "管理员手动暂停"
    log(db, admin, "暂停短信任务", target=campaign.title)
    db.commit()
    return campaign_dict(campaign)


@router.post("/campaigns/{campaign_id}/resume")
def resume_campaign(
    campaign_id: int,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    campaign = db.get(Campaign, campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="任务不存在")
    if campaign.status != "paused":
        raise HTTPException(status_code=400, detail="只有暂停中的任务可以继续")
    campaign.status = "queued"
    campaign.pause_reason = ""
    log(db, admin, "恢复短信任务", target=campaign.title)
    db.commit()
    return campaign_dict(campaign)


@router.get("/transactions")
def list_all_transactions(
    page: int = 1,
    size: int = 20,
    type: str = "",
    enterprise_id: int | None = None,
    _: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    query = select(Transaction)
    if type:
        query = query.where(Transaction.type == type)
    if enterprise_id:
        query = query.where(Transaction.enterprise_id == enterprise_id)
    items, total, page, size = paginate(query.order_by(Transaction.id.desc()), page, size, db)
    names = {e.id: e.name for e in db.scalars(select(Enterprise))}
    rows = []
    for item in items:
        row = transaction_dict(item)
        row["enterprise_name"] = names.get(item.enterprise_id, "")
        rows.append(row)
    return {"items": rows, "total": total, "page": page, "size": size}


# ---------------- 管理员账号 ----------------
@router.get("/users")
def list_admins(_: User = Depends(get_admin), db: Session = Depends(get_db)):
    items = db.scalars(select(User).where(User.role == "admin").order_by(User.id)).all()
    return [user_dict(i) for i in items]


@router.post("/users")
def create_admin(
    payload: AdminIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    error = validate_password(payload.password)
    if error:
        raise HTTPException(status_code=400, detail=error)
    if payload.admin_role not in ADMIN_ROLE_LABELS:
        raise HTTPException(status_code=400, detail="管理员角色不存在")
    if db.scalar(select(User).where(User.username == payload.username.strip())):
        raise HTTPException(status_code=400, detail="账号已存在")
    item = User(
        username=payload.username.strip(),
        password_hash=hash_password(payload.password),
        name=payload.name or payload.username,
        role="admin",
        sub_role="admin",
        admin_role=payload.admin_role,
    )
    db.add(item)
    log(db, admin, "新增平台管理员", target=item.username, detail=f"角色：{ADMIN_ROLE_LABELS[payload.admin_role]}")
    db.commit()
    return user_dict(item)


@router.put("/users/{user_id}")
def update_admin(
    user_id: int,
    payload: AdminUpdateIn,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    item = db.get(User, user_id)
    if not item or item.role != "admin":
        raise HTTPException(status_code=404, detail="管理员不存在")
    if payload.name is not None:
        item.name = payload.name
    if payload.status:
        if item.id == admin.id and payload.status != "active":
            raise HTTPException(status_code=400, detail="不能停用当前登录账号")
        item.status = payload.status
    if payload.admin_role:
        if payload.admin_role not in ADMIN_ROLE_LABELS:
            raise HTTPException(status_code=400, detail="管理员角色不存在")
        if admin_role_of(item) == "owner" and payload.admin_role != "owner":
            owners = db.scalar(
                select(func.count(User.id)).where(
                    User.role == "admin",
                    User.admin_role == "owner",
                    User.status == "active",
                    User.id != item.id,
                )
            )
            if not owners:
                raise HTTPException(status_code=400, detail="至少需要保留一个超级管理员，无法降级最后一个 owner")
        item.admin_role = payload.admin_role
    if payload.password:
        error = validate_password(payload.password)
        if error:
            raise HTTPException(status_code=400, detail=error)
        item.password_hash = hash_password(payload.password)
        item.token_version = (item.token_version or 0) + 1
    if payload.status and payload.status != "active":
        item.token_version = (item.token_version or 0) + 1
    log(db, admin, "修改管理员账号", target=item.username)
    db.commit()
    return user_dict(item)


@router.post("/users/{user_id}/force-logout")
def force_logout_admin(
    user_id: int,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    item = db.get(User, user_id)
    if not item or item.role != "admin":
        raise HTTPException(status_code=404, detail="管理员不存在")
    if item.id == admin.id:
        raise HTTPException(status_code=400, detail="不能强制下线当前登录账号")
    item.token_version = (item.token_version or 0) + 1
    log(db, admin, "强制管理员下线", target=item.username)
    db.commit()
    return {"message": "该账号已被强制下线"}


@router.delete("/users/{user_id}")
def delete_admin(
    user_id: int,
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    item = db.get(User, user_id)
    if not item or item.role != "admin":
        raise HTTPException(status_code=404, detail="管理员不存在")
    if item.id == admin.id:
        raise HTTPException(status_code=400, detail="不能删除当前登录账号")
    db.delete(item)
    log(db, admin, "删除管理员账号", target=item.username)
    db.commit()
    return {"message": "已删除"}

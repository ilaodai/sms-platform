"""通知模板中心：按场景 × 渠道维护通知主题与正文。

- 未配置或已停用的模板回退内置默认文案，保证通知主流程始终有内容可发；
- 正文支持 {title} / {content} / {time} / {enterprise} 四个占位符，
  渲染时未知占位符原样保留，不抛异常，也不做 ''.format 的隐式求值。
"""

import logging
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import now
from ..models import NotifyTemplate

logger = logging.getLogger("sms.notify_templates")

# 场景与渠道的展示名，顺序即前端展示顺序
SCENE_LABELS = {
    "alert": "平台告警",
    "report": "报表订阅",
    "ticket": "工单处理",
    "recharge": "自动充值",
}
CHANNEL_LABELS = {
    "email": "邮件",
    "wecom": "企业微信",
    "dingtalk": "钉钉",
    "webhook": "Webhook",
}
# 模板允许的占位符及其说明
PLACEHOLDERS = [
    ("title", "通知标题"),
    ("content", "通知正文"),
    ("time", "发生时间"),
    ("enterprise", "企业名称"),
]
PLACEHOLDER_KEYS = tuple(key for key, _ in PLACEHOLDERS)
PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")

# 内置默认模板：seed 与「恢复默认」共用，未配置/停用时也按此回退
DEFAULT_TEMPLATES: dict[tuple[str, str], dict[str, str]] = {
    ("alert", "email"): {
        "subject": "【平台告警】{title}",
        "body": "{content}\n\n时间：{time}",
    },
    ("alert", "wecom"): {
        "subject": "【平台告警】{title}",
        "body": "{content}\n时间：{time}",
    },
    ("alert", "dingtalk"): {
        "subject": "【平台告警】{title}",
        "body": "{content}\n时间：{time}",
    },
    ("alert", "webhook"): {
        "subject": "{title}",
        "body": "{content}",
    },
    ("report", "email"): {
        "subject": "【报表订阅】{title}",
        "body": "{title}\n\n{content}\n\n企业：{enterprise}\n时间：{time}",
    },
    ("report", "wecom"): {
        "subject": "{title}",
        "body": "{content}\n企业：{enterprise}\n时间：{time}",
    },
    ("report", "dingtalk"): {
        "subject": "{title}",
        "body": "{content}\n企业：{enterprise}\n时间：{time}",
    },
    ("report", "webhook"): {
        "subject": "{title}",
        "body": "{content}",
    },
    ("ticket", "email"): {
        "subject": "工单回复提醒：{title}",
        "body": "您好，平台客服已回复工单：\n\n{content}\n\n企业：{enterprise}\n"
        "时间：{time}\n请登录控制台工单中心查看完整对话。",
    },
    ("ticket", "wecom"): {
        "subject": "工单回复提醒",
        "body": "{content}\n企业：{enterprise}\n时间：{time}",
    },
    ("ticket", "dingtalk"): {
        "subject": "工单回复提醒",
        "body": "{content}\n企业：{enterprise}\n时间：{time}",
    },
    ("ticket", "webhook"): {
        "subject": "{title}",
        "body": "{content}",
    },
    ("recharge", "email"): {
        "subject": "【自动充值】{title}",
        "body": "{content}\n\n企业：{enterprise}\n时间：{time}",
    },
    ("recharge", "wecom"): {
        "subject": "【自动充值】{title}",
        "body": "{content}\n企业：{enterprise}\n时间：{time}",
    },
    ("recharge", "dingtalk"): {
        "subject": "【自动充值】{title}",
        "body": "{content}\n企业：{enterprise}\n时间：{time}",
    },
    ("recharge", "webhook"): {
        "subject": "{title}",
        "body": "{content}",
    },
}


def builtin_template(scene: str, channel: str) -> dict[str, str]:
    """内置默认文案；未登记的渠道组合按最小可用内容兜底。"""
    default = DEFAULT_TEMPLATES.get((scene, channel))
    if default:
        return dict(default)
    return {"subject": "{title}", "body": "{content}"}


def get_record(db: Session, scene: str, channel: str) -> NotifyTemplate | None:
    """读取指定场景与渠道的模板记录，不存在时返回 None。"""
    return db.scalar(
        select(NotifyTemplate).where(
            NotifyTemplate.scene == scene, NotifyTemplate.channel == channel
        )
    )


def template_dict(row: NotifyTemplate | None, scene: str, channel: str) -> dict:
    """把模板记录转成接口结构；无记录或已停用时内容取内置默认值。"""
    builtin = builtin_template(scene, channel)
    subject = (row.subject if row and row.subject else "") or builtin["subject"]
    body = (row.body if row and row.body else "") or builtin["body"]
    return {
        "id": row.id if row else None,
        "scene": scene,
        "scene_label": SCENE_LABELS.get(scene, scene),
        "channel": channel,
        "channel_label": CHANNEL_LABELS.get(channel, channel),
        "subject": subject,
        "body": body,
        "enabled": bool(row.enabled) if row else True,
        "is_default": subject == builtin["subject"] and body == builtin["body"],
        "updated_at": row.updated_at.strftime("%Y-%m-%d %H:%M:%S") if row and row.updated_at else None,
    }


def get_template(db: Session, scene: str, channel: str) -> dict:
    """读取生效模板；未配置或已停用时回退内置默认文案（enabled=False 供调用方判断）。"""
    row = get_record(db, scene, channel)
    data = template_dict(row, scene, channel)
    if row is None:
        data["enabled"] = True
        data["is_default"] = True
    elif not row.enabled:
        # 停用视为未配置：内容回退默认文案，调用方据此按默认逻辑发送
        builtin = builtin_template(scene, channel)
        data.update(subject=builtin["subject"], body=builtin["body"], is_default=True)
    return data


def list_templates(db: Session) -> dict:
    """按场景分组返回全部场景 × 渠道模板。"""
    rows = {(row.scene, row.channel): row for row in db.scalars(select(NotifyTemplate)).all()}
    scenes = []
    for scene, scene_label in SCENE_LABELS.items():
        channels = [
            template_dict(rows.get((scene, channel)), scene, channel)
            for channel in CHANNEL_LABELS
        ]
        scenes.append({"scene": scene, "label": scene_label, "channels": channels})
    return {
        "scenes": scenes,
        "placeholders": [{"key": key, "label": label} for key, label in PLACEHOLDERS],
    }


def invalid_placeholders(text: str) -> list[str]:
    """列出不合法的占位符：未闭合的 { 或未登记的 {name}。"""
    invalid: list[str] = []
    content = text or ""
    index = 0
    while True:
        start = content.find("{", index)
        if start < 0:
            break
        end = content.find("}", start + 1)
        if end < 0:
            invalid.append(content[start : start + 20])
            break
        name = content[start + 1 : end].strip()
        if name not in PLACEHOLDER_KEYS:
            invalid.append("{" + name + "}")
        index = end + 1
    # 去重但保留出现顺序
    return list(dict.fromkeys(invalid))


def _substitute(text: str, context: dict) -> str:
    """只替换已知占位符，未知占位符（含 {{ }} 之外的写法）原样保留。"""

    def replace(match: re.Match) -> str:
        key = match.group(1)
        value = context.get(key) if key in PLACEHOLDER_KEYS else None
        return match.group(0) if value is None else str(value)

    return PLACEHOLDER_RE.sub(replace, text or "")


def render(template: dict, context: dict) -> dict:
    """渲染模板的 subject / body，返回渲染结果。"""
    return {
        "subject": _substitute((template or {}).get("subject", ""), context or {}),
        "body": _substitute((template or {}).get("body", ""), context or {}),
    }


def render_scene(
    db: Session,
    scene: str,
    channel: str,
    context: dict,
    fallback_subject: str,
    fallback_body: str,
) -> tuple[str, str]:
    """按场景渲染主题与正文；模板读取或渲染异常时回退调用方传入的默认文案。"""
    try:
        data = render(get_template(db, scene, channel), context)
        return data["subject"] or fallback_subject, data["body"] or fallback_body
    except Exception:  # noqa: BLE001  模板异常不影响主流程
        logger.warning("通知模板渲染失败（%s/%s），使用默认文案", scene, channel, exc_info=True)
        return fallback_subject, fallback_body


def update_template(
    db: Session,
    template_id: int,
    subject: str | None = None,
    body: str | None = None,
    enabled: bool | None = None,
) -> NotifyTemplate | None:
    """更新模板内容，仅允许修改 subject / body / enabled。"""
    row = db.get(NotifyTemplate, template_id)
    if not row:
        return None
    if subject is not None:
        row.subject = (subject or "").strip()[:120]
    if body is not None:
        row.body = (body or "").strip()
    if enabled is not None:
        row.enabled = bool(enabled)
    row.updated_at = now()
    db.flush()
    return row


def reset_template(db: Session, template_id: int) -> NotifyTemplate | None:
    """把模板恢复为内置默认文案并重新启用。"""
    row = db.get(NotifyTemplate, template_id)
    if not row:
        return None
    builtin = builtin_template(row.scene, row.channel)
    row.subject = builtin["subject"]
    row.body = builtin["body"]
    row.enabled = True
    row.updated_at = now()
    db.flush()
    return row


def sample_context(scene: str = "", enterprise: str = "") -> dict:
    """预览用示例上下文，缺省按场景给一个贴近真实的通知样例。"""
    titles = {
        "alert": "企业余额低于预警线：优鲜生活商贸有限公司",
        "report": "日报订阅：短信发送概览",
        "ticket": "T20261229001 短信发送失败咨询",
        "recharge": "企业自动充值：优鲜生活商贸有限公司",
    }
    contents = {
        "alert": "企业当前余额 68.00 元，已低于预警线 100.00 元，请提醒客户及时充值。",
        "report": "统计周期 2026-12-28 至 2026-12-28：发送总量 1200 条，成功 1186 条，"
        "失败 14 条，到达率 98.8%，消费金额 59.30 元。",
        "ticket": "您好，已为您核查发送记录，失败原因为号码停机，建议更新会员手机号后重试。",
        "recharge": "余额低于自动充值阈值 100.00 元，系统已自动充值 500.00 元，当前余额 568.00 元。",
    }
    return {
        "title": titles.get(scene, "通知标题示例"),
        "content": contents.get(scene, "通知正文示例"),
        "time": now().strftime("%Y-%m-%d %H:%M:%S"),
        "enterprise": enterprise or "优鲜生活商贸有限公司",
    }

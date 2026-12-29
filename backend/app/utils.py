import math
import re

from sqlalchemy import func, select

PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
VAR_RE = re.compile(r"\{(\w+)\}")


def normalize_phone(raw: str) -> str:
    phone = re.sub(r"[\s\-()+]", "", str(raw or ""))
    if phone.startswith("0086"):
        phone = phone[4:]
    elif phone.startswith("86") and len(phone) == 13:
        phone = phone[2:]
    return phone


def is_valid_phone(phone: str) -> bool:
    return bool(PHONE_RE.match(phone))


def strip_signature_prefix(content: str, signature: str = "") -> str:
    """去掉内容开头与签名重复的【xxx】，签名统一由系统添加。"""
    text = (content or "").lstrip()
    if signature:
        text = re.sub(rf"^【{re.escape(signature)}】\s*", "", text)
    return text


def sms_parts(content: str) -> int:
    """按 70 字一条计算长短信条数（长短信按 67 字分段）。"""
    length = len(content)
    if length <= 70:
        return 1
    return math.ceil(length / 67)


def extract_variables(content: str) -> list[str]:
    seen: list[str] = []
    for name in VAR_RE.findall(content or ""):
        if name not in seen:
            seen.append(name)
    return seen


def render_content(content: str, member=None, defaults: dict | None = None) -> str:
    """把模板变量替换为会员字段，找不到时用默认值。"""
    defaults = defaults or {}
    extra = (getattr(member, "extra", None) or {}) if member else {}
    builtin = {
        "name": getattr(member, "name", "") if member else "",
        "phone": getattr(member, "phone", "") if member else "",
        "gender": getattr(member, "gender", "") if member else "",
        "birthday": getattr(member, "birthday", "") if member else "",
        "remark": getattr(member, "remark", "") if member else "",
        "tags": "、".join(getattr(member, "tags", []) or []) if member else "",
    }

    def repl(match: re.Match) -> str:
        key = match.group(1)
        value = builtin.get(key) or extra.get(key) or defaults.get(key, "")
        return str(value) if value not in (None, "") else ""

    return VAR_RE.sub(repl, content or "").strip()


def render_preview(content: str, values: dict | None = None) -> str:
    """预览渲染：只替换已提供示例值的变量，未提供的保留 {name} 占位。"""
    values = values or {}

    def repl(match: re.Match) -> str:
        key = match.group(1)
        value = values.get(key)
        if value is None or str(value).strip() == "":
            return match.group(0)
        return str(value)

    return VAR_RE.sub(repl, content or "")


def yuan(cent: int) -> float:
    return round((cent or 0) / 100, 2)


def to_cent(value) -> int:
    try:
        return int(round(float(value) * 100))
    except (TypeError, ValueError):
        return 0


def paginate(query, page: int, size: int, db):
    page = max(1, page or 1)
    size = min(max(1, size or 20), 200)
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = db.execute(query.offset((page - 1) * size).limit(size)).all()
    items = [row[0] if len(row) == 1 else row for row in rows]
    return items, total, page, size



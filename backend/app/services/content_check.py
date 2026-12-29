"""内容合规校验：统一按敏感词级别（block / warn）返回分级命中结果。

调用方（模板创建/更新/预览、群发任务创建/提交、签名、开放接口）共用同一份规则：
- block 级命中：ok=False，调用方应拒绝提交并在 400 提示中列出命中词；
- warn 级命中：ok=True，仅在响应中附带 warned 供前端「提醒级敏感词」提示，不阻断。
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import SensitiveWord

# 敏感词级别：block 拦截 / warn 提醒
LEVEL_BLOCK = "block"
LEVEL_WARN = "warn"
# 命中提示文案
BLOCK_ADVICE = "请删除或替换以下词语后再提交"
WARN_ADVICE = "以下词语为提醒级敏感词，建议调整文案以提升审核通过率"


def _normalize_level(level: str | None) -> str:
    """未知级别按 block 处理，保证存量数据与历史行为一致（宁可拦截不可放过）。"""
    return LEVEL_WARN if (level or "").strip() == LEVEL_WARN else LEVEL_BLOCK


def _hit(word: str, level: str, category: str) -> dict:
    return {"word": word, "category": category or "", "level": level}


def check_content(db: Session, content: str | None) -> dict:
    """返回 {ok, blocked, warned, hits}，blocked/warned 元素为 {word, category}。"""
    text = content or ""
    blocked: list[dict] = []
    warned: list[dict] = []
    hits: list[dict] = []
    if text:
        rows = db.scalars(
            select(SensitiveWord)
            .where(SensitiveWord.enabled.is_(True))
            .order_by(SensitiveWord.id)
        ).all()
        for row in rows:
            if not row.word or row.word not in text:
                continue
            level = _normalize_level(row.level)
            item = _hit(row.word, level, row.category or "")
            hits.append(item)
            (blocked if level == LEVEL_BLOCK else warned).append(
                {"word": item["word"], "category": item["category"]}
            )
    return {"ok": not blocked, "blocked": blocked, "warned": warned, "hits": hits}


def advice_of(result: dict) -> str:
    """按命中结果给出处理建议：有拦截词优先提示删除/替换。"""
    blocked = [item["word"] for item in result.get("blocked") or []]
    warned = [item["word"] for item in result.get("warned") or []]
    tips: list[str] = []
    if blocked:
        tips.append(f"{BLOCK_ADVICE}：{'、'.join(blocked)}")
    if warned:
        tips.append(f"{WARN_ADVICE}：{'、'.join(warned)}")
    return "；".join(tips)


def blocked_words(result: dict) -> list[str]:
    """拦截词列表（兼容旧接口中的字符串数组字段）。"""
    return [item["word"] for item in result.get("blocked") or []]


def warned_items(result: dict) -> list[dict]:
    """提醒级命中词：[{word, category}]，用于响应中的 warnings 字段。"""
    return [{"word": item["word"], "category": item.get("category", "")} for item in result.get("warned") or []]

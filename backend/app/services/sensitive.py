from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import SensitiveWord
from .content_check import blocked_words, check_content, warned_items

DEFAULT_WORDS = [
    ("赌博", "block", "违法"),
    ("博彩", "block", "违法"),
    ("六合彩", "block", "违法"),
    ("发票", "block", "其他"),
    ("代开发票", "block", "其他"),
    ("贷款", "block", "金融"),
    ("高利贷", "block", "金融"),
    ("套现", "block", "金融"),
    ("洗钱", "block", "金融"),
    ("枪支", "block", "违法"),
    ("毒品", "block", "违法"),
    ("色情", "block", "违法"),
    ("裸聊", "block", "违法"),
    ("刷单", "block", "广告"),
    ("兼职日结", "block", "广告"),
    ("返利", "warn", "广告"),
    ("中奖", "warn", "广告"),
    ("免费领取", "warn", "广告"),
    ("限时秒杀", "warn", "广告"),
    ("最低价", "warn", "广告"),
    ("稳赚", "warn", "金融"),
    ("加微信", "warn", "广告"),
]


def seed_words(db: Session) -> None:
    if db.scalar(select(SensitiveWord).limit(1)):
        return
    for word, level, category in DEFAULT_WORDS:
        db.add(SensitiveWord(word=word, level=level, category=category, enabled=True))
    db.commit()


def check_text(db: Session, text: str) -> tuple[list[str], list[str]]:
    """返回 (拦截词, 提醒词) 字符串列表（保留原有调用方签名）。"""
    result = check_content(db, text)
    return blocked_words(result), [item["word"] for item in warned_items(result)]

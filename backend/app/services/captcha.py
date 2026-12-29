"""图形验证码：验证码写入 captcha_codes 表，多 worker / 多实例下校验一致。

历史实现把验证码放在进程内存 dict 里，起第二个 worker 后「A 进程发码、B 进程校验」
必然失败；改为落库后不再依赖进程状态，接口与前端行为保持不变（一次性、5 分钟过期）。
"""

import base64
import random
import secrets
import string
from datetime import timedelta

from sqlalchemy import delete, select, update

from ..db import SessionLocal, now
from ..models import CaptchaCode

CAPTCHA_TTL = 300

CHARS = "".join(ch for ch in string.ascii_uppercase + string.digits if ch not in "O0I1")


def _svg(code: str) -> str:
    width, height = 120, 40
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">']
    parts.append('<rect width="100%" height="100%" fill="#f4f8ff"/>')
    for _ in range(6):
        x1, y1 = random.randint(0, width), random.randint(0, height)
        x2, y2 = random.randint(0, width), random.randint(0, height)
        parts.append(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#c9d8f2" stroke-width="1"/>'
        )
    for index, char in enumerate(code):
        x = 12 + index * 26
        y = random.randint(26, 33)
        rotate = random.randint(-18, 18)
        parts.append(
            f'<text x="{x}" y="{y}" font-size="24" font-family="monospace" fill="#2563eb" '
            f'transform="rotate({rotate} {x} {y})">{char}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def create_captcha() -> dict:
    """生成验证码并落库；顺带清理过期记录，避免表无限增长。"""
    code = "".join(secrets.choice(CHARS) for _ in range(4))
    captcha_id = secrets.token_hex(16)
    current = now()
    with SessionLocal() as db:
        db.execute(delete(CaptchaCode).where(CaptchaCode.expires_at < current))
        db.add(
            CaptchaCode(
                token=captcha_id,
                code=code,
                expires_at=current + timedelta(seconds=CAPTCHA_TTL),
                used=False,
                created_at=current,
            )
        )
        db.commit()
    svg = _svg(code)
    return {
        "captcha_id": captcha_id,
        "image": "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode(),
        "expire_seconds": CAPTCHA_TTL,
    }


def verify_captcha(captcha_id: str, code: str) -> bool:
    """一次性校验：无论成功与否，验证码都会被消费（与内存版行为一致）。

    先用一条条件 UPDATE 原子地把 used 置为 True（WHERE token / used=0 / 未过期），
    只有更新到行的请求才有权比对答案，避免两个实例同时校验同一验证码都通过。
    """
    if not captcha_id or not code:
        return False
    with SessionLocal() as db:
        claimed = db.execute(
            update(CaptchaCode)
            .where(
                CaptchaCode.token == captcha_id,
                CaptchaCode.used.is_(False),
                CaptchaCode.expires_at >= now(),
            )
            .values(used=True)
        ).rowcount
        if not claimed:
            db.commit()
            return False
        answer = db.scalar(select(CaptchaCode.code).where(CaptchaCode.token == captcha_id))
        db.commit()
    return (answer or "").upper() == code.strip().upper()

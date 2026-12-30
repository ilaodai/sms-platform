import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime, timedelta

from .config import SECRET_KEY, TOKEN_EXPIRE_HOURS


def hash_password(password: str) -> str:
    salt = secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def verify_password(password: str, hashed: str) -> bool:
    try:
        _, salt, digest = hashed.split("$")
    except ValueError:
        return False
    calc = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()
    return hmac.compare_digest(calc, digest)


# 常见弱口令黑名单：用户自助设置密码（注册、改密、新建子账号/管理员）时直接拒绝。
# 只作用于接口层的校验函数，种子数据与测试夹具直接写库不受影响。
WEAK_PASSWORDS = frozenset(
    {
        "12345678",
        "123456789",
        "1234567890",
        "password",
        "password1",
        "password123",
        "admin123",
        "admin888",
        "demo123",
        "11111111",
        "00000000",
        "abc12345",
        "qwerty123",
        "a1234567",
        "sms123456",
    }
)


def validate_password(password: str) -> str | None:
    """校验密码强度，通过返回 None，否则返回错误提示。"""
    if len(password or "") < 8:
        return "密码至少 8 位"
    if not any(ch.isdigit() for ch in password):
        return "密码需同时包含字母和数字"
    if not any(ch.isalpha() for ch in password):
        return "密码需同时包含字母和数字"
    if (password or "").strip().lower() in WEAK_PASSWORDS:
        return "密码过于简单，属于常见弱口令，请更换更复杂的密码"
    return None


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def create_token(user_id: int, role: str, version: int = 0) -> str:
    payload = {
        "uid": user_id,
        "role": role,
        "ver": version,
        "exp": int((datetime.now() + timedelta(hours=TOKEN_EXPIRE_HOURS)).timestamp()),
    }
    body = _b64encode(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(SECRET_KEY.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{_b64encode(sig)}"


def parse_token(token: str) -> dict | None:
    try:
        body, sig = token.split(".")
        expected = _b64encode(hmac.new(SECRET_KEY.encode(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_b64decode(body))
        if payload.get("exp", 0) < int(time.time()):
            return None
        return payload
    except Exception:
        return None

import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime, timedelta

from .config import SECRET_KEY, TOKEN_EXPIRE_HOURS

# TOTP 二次验证一次性登录票据的有效期（秒）
TOTP_TICKET_SECONDS = 300
# 管理员代企业账号登录：一次性票据 60 秒，换到的代登录令牌仅 30 分钟
IMPERSONATION_TICKET_SECONDS = 60
IMPERSONATION_TOKEN_SECONDS = 30 * 60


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


# 开放接口密钥（X-Api-Key）只哈希存储：前缀长度 8，用于界面展示与人工核对
API_KEY_PREFIX_LENGTH = 8


def hash_api_key(raw: str) -> str:
    """开放接口密钥的落库摘要（sha256 十六进制）：明文绝不落库，也不可反推。"""
    return hashlib.sha256((raw or "").strip().encode("utf-8")).hexdigest()


def api_key_prefix(raw: str) -> str:
    """明文前 8 位作为展示前缀（不足 8 位时原样返回）。"""
    return (raw or "").strip()[:API_KEY_PREFIX_LENGTH]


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


def _sign(payload: dict) -> str:
    """统一的 HMAC-SHA256 签名格式：base64url(payload).base64url(signature)。"""
    body = _b64encode(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(SECRET_KEY.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{_b64encode(sig)}"


def create_token(
    user_id: int,
    role: str,
    version: int = 0,
    *,
    impersonator_id: int | None = None,
    expire_seconds: int | None = None,
) -> str:
    """签发 access token。

    impersonator_id 非空表示管理员代登录令牌：有效期缩短为 30 分钟，
    载荷额外带 act（发起代登录的管理员 user_id）与 typ="imp"，供鉴权层与受限操作校验。
    """
    ttl = expire_seconds if expire_seconds is not None else TOKEN_EXPIRE_HOURS * 3600
    payload = {
        "uid": user_id,
        "role": role,
        "ver": version,
        "exp": int((datetime.now() + timedelta(seconds=ttl)).timestamp()),
    }
    if impersonator_id is not None:
        payload["act"] = impersonator_id
        payload["typ"] = "imp"
    return _sign(payload)


def create_login_ticket(user_id: int, version: int, nonce: str) -> str:
    """TOTP 二次验证的一次性登录票据：5 分钟有效，签名算法与 access token 一致。

    载荷含 uid（用户）、ver（当时的 token_version，改密/强制下线后票据同时失效）；
    jti 为一次性随机数，服务端把它写入 users.totp_ticket_nonce，校验通过后立即清空，
    因此同一票据无法重放。票据不是 access token（typ=totp），不能用于访问业务接口。
    """
    return _sign(
        {
            "uid": user_id,
            "ver": version,
            "jti": nonce,
            "typ": "totp",
            "exp": int((datetime.now() + timedelta(seconds=TOTP_TICKET_SECONDS)).timestamp()),
        }
    )


def parse_login_ticket(ticket: str) -> dict | None:
    """校验并解析登录票据，签名不合法/过期/类型不符时返回 None。"""
    payload = parse_token(ticket or "")
    if not payload or payload.get("typ") != "totp":
        return None
    return payload


def create_impersonation_ticket(
    admin_id: int, user_id: int, enterprise_id: int, version: int, nonce: str
) -> str:
    """管理员代登录的一次性票据：60 秒有效，签名算法与 access token 一致。

    载荷含 uid（目标账号）、aid（发起代登录的管理员）、eid（目标企业）、
    ver（目标账号当时的 token_version）与 jti（一次性随机数）。
    jti 落库到 impersonation_tickets，兑换成功后标记已用，因此同一票据无法重放；
    票据 typ=imp，但缺少 act 字段，不能当作 access token 使用。
    """
    return _sign(
        {
            "uid": user_id,
            "aid": admin_id,
            "eid": enterprise_id,
            "ver": version,
            "jti": nonce,
            "typ": "imp",
            "exp": int((datetime.now() + timedelta(seconds=IMPERSONATION_TICKET_SECONDS)).timestamp()),
        }
    )


def parse_impersonation_ticket(ticket: str) -> dict | None:
    """校验并解析代登录票据；签名不合法/过期/类型不符/不是票据时返回 None。"""
    payload = parse_token(ticket or "")
    if not payload or payload.get("typ") != "imp":
        return None
    # 代登录令牌带 act 但没有 jti，避免令牌被当作票据重复兑换
    if not payload.get("jti") or "act" in payload:
        return None
    return payload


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

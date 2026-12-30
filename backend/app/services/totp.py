"""TOTP 二次验证：密钥生成、动态码校验与 otpauth 绑定链接。

约定：
1. setup 只把密钥暂存到 users.totp_secret，users.totp_enabled 仍为 False，
   用户用验证器扫码并成功提交一次动态码后才真正开启；
2. 校验统一使用 pyotp 的 valid_window=1（允许前后各 30 秒），避免客户端时钟偏差；
3. 密钥只在 setup 接口返回一次，开启后不再回显。
"""

import logging

import pyotp

from ..config import APP_NAME

logger = logging.getLogger("sms.totp")

# 校验窗口：1 表示允许上一周期/下一周期，共 ±30 秒
VALID_WINDOW = 1
# 动态码固定 6 位
CODE_LENGTH = 6


def generate_secret() -> str:
    """生成 base32 密钥（16 位，兼容 Google Authenticator / 微软验证器等）。"""
    return pyotp.random_base32()


def provisioning_url(secret: str, username: str) -> str:
    """生成 otpauth:// 绑定链接，issuer 使用平台名，账号使用登录用户名。"""
    return pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name=APP_NAME)


def verify_code(secret: str, code: str) -> bool:
    """校验 6 位动态码；密钥为空或格式非法一律判失败。"""
    text = (code or "").strip().replace(" ", "")
    if not secret or not text.isdigit() or len(text) != CODE_LENGTH:
        return False
    try:
        return bool(pyotp.TOTP(secret).verify(text, valid_window=VALID_WINDOW))
    except Exception:  # noqa: BLE001  密钥损坏等异常按校验失败处理
        logger.warning("TOTP 动态码校验异常", exc_info=True)
        return False

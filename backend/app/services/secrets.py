"""通道凭据加密存储。

通道 config 里的密钥类字段（secret_key / password / token / api_secret）落库前加密，
发送、测试、查看配置时解密；管理端只返回掩码。

密钥派生：SECRET_KEY 经 hashlib.sha256 派生 32 字节密钥。
优先使用 AES-GCM（若环境已安装 cryptography）；未安装时退化为 HMAC-SHA256 计数器模式
的流加密 + HMAC 校验标签的可逆混淆方案。两者强度差异：
- AES-GCM 是标准 AEAD，具备机密性与完整性保护，可抵抗选择密文攻击；
- 降级方案只是「密钥流异或 + HMAC 标签」，能防止直接读出明文与低级篡改，
  但不具备 AEAD 的安全证明，属于可逆混淆。
因此生产环境建议安装 cryptography 以获得 AES-GCM 强度。
"""

import base64
import hashlib
import hmac
import logging
import os

from ..config import SECRET_KEY

logger = logging.getLogger("sms.secrets")

# 需要加密的配置键
SENSITIVE_KEYS = ("secret_key", "password", "token", "api_secret")
# 密文前缀：便于识别已加密值与兼容存量明文
PREFIX = "enc:v1:"
# 掩码值：前端回传掩码时表示「保持原值不变」
MASK = "******"
# AES-GCM 附加认证数据，避免密文被挪用为其他用途
AAD = b"sms-channel-config"

try:  # 优先 AES-GCM
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    HAS_AES_GCM = True
except ImportError:  # 未安装 cryptography 时走降级方案（不新增依赖）
    HAS_AES_GCM = False


def _derive_key() -> bytes:
    """SECRET_KEY -> 32 字节密钥。"""
    return hashlib.sha256((SECRET_KEY or "").encode("utf-8")).digest()


def is_encrypted(value) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    """降级方案的密钥流：逐块 HMAC-SHA256(key, nonce + 块序号)。"""
    blocks = []
    counter = 0
    while sum(len(block) for block in blocks) < length:
        blocks.append(hmac.new(key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest())
        counter += 1
    return b"".join(blocks)[:length]


def _encrypt_aes(plain: str) -> str:
    key = _derive_key()
    nonce = os.urandom(12)
    cipher = AESGCM(key).encrypt(nonce, plain.encode("utf-8"), AAD)
    return PREFIX + base64.urlsafe_b64encode(b"aes" + nonce + cipher).decode()


def _decrypt_aes(raw: bytes) -> str:
    # raw = b"aes" + nonce(12) + 密文与标签
    key = _derive_key()
    nonce, cipher = raw[3:15], raw[15:]
    return AESGCM(key).decrypt(nonce, cipher, AAD).decode("utf-8")


def _encrypt_hmac(plain: str) -> str:
    """降级方案：随机 nonce + HMAC 密钥流异或 + HMAC-SHA256 标签（可逆混淆）。"""
    key = _derive_key()
    nonce = os.urandom(16)
    data = plain.encode("utf-8")
    stream = _keystream(key, nonce, len(data))
    cipher = bytes(a ^ b for a, b in zip(data, stream, strict=True))
    tag = hmac.new(key, nonce + cipher, hashlib.sha256).digest()[:16]
    return PREFIX + base64.urlsafe_b64encode(b"hmac" + nonce + tag + cipher).decode()


def _decrypt_hmac(raw: bytes) -> str:
    # raw = b"hmac" + nonce(16) + 标签(16) + 密文
    key = _derive_key()
    nonce, tag, cipher = raw[4:20], raw[20:36], raw[36:]
    expected = hmac.new(key, nonce + cipher, hashlib.sha256).digest()[:16]
    if not hmac.compare_digest(tag, expected):
        raise ValueError("密文校验失败")
    stream = _keystream(key, nonce, len(cipher))
    return bytes(a ^ b for a, b in zip(cipher, stream, strict=True)).decode("utf-8")


def encrypt_value(plain: str) -> str:
    """加密单个字符串；同一明文每次加密结果不同（随机 nonce）。失败时降级为明文。"""
    if not isinstance(plain, str) or not plain or is_encrypted(plain):
        return plain
    try:
        return _encrypt_aes(plain) if HAS_AES_GCM else _encrypt_hmac(plain)
    except Exception:  # noqa: BLE001  加密失败不能影响业务：降级为不加密并记 warning
        logger.warning("通道凭据加密失败，已降级为明文存储", exc_info=True)
        return plain


def decrypt_value(value: str) -> str:
    """解密单个字符串；存量明文、掩码与未知格式原样返回。"""
    if not isinstance(value, str) or not is_encrypted(value):
        return value
    try:
        raw = base64.urlsafe_b64decode(value[len(PREFIX) :].encode())
        if raw[:3] == b"aes":
            return _decrypt_aes(raw)
        if raw[:4] == b"hmac":
            return _decrypt_hmac(raw)
        logger.warning("未知的通道凭据密文格式，按原值返回")
        return value
    except Exception:  # noqa: BLE001  密钥更换或密文损坏时按原值返回，交由通道鉴权报错
        logger.warning("通道凭据解密失败（可能更换过 SECRET_KEY）", exc_info=True)
        return value


def encrypt_config(config: dict | None) -> dict:
    """加密 config 中所有密钥类字段，返回新字典（不修改入参）。"""
    data = dict(config or {})
    for key in SENSITIVE_KEYS:
        value = data.get(key)
        if isinstance(value, str) and value and not is_encrypted(value):
            data[key] = encrypt_value(value)
    return data


def decrypt_config(config: dict | None) -> dict:
    """解密 config 中所有密钥类字段，返回新字典（不修改入参）。"""
    data = dict(config or {})
    for key in SENSITIVE_KEYS:
        value = data.get(key)
        if is_encrypted(value):
            data[key] = decrypt_value(value)
    return data


def mask_config(config: dict | None) -> dict:
    """返回脱敏后的 config：密钥类字段统一显示为 ******。"""
    data = dict(config or {})
    for key in SENSITIVE_KEYS:
        if isinstance(data.get(key), str) and data[key]:
            data[key] = MASK
    return data


def merge_masked_config(new_config: dict | None, old_config: dict | None) -> dict:
    """合并前端回传的配置：密钥字段仍为掩码时保留原明文值。"""
    merged = dict(new_config or {})
    old = decrypt_config(old_config)
    for key in SENSITIVE_KEYS:
        if merged.get(key) == MASK:
            merged[key] = old.get(key) or ""
    return merged

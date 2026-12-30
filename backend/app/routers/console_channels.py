"""企业端通道绑定：企业把自有短信通道商凭据绑定到自己名下，发送时优先使用本企业通道。

权限沿用计费模块（billing:read / billing:write），不新增权限体系；
密钥类配置落库前经 services/secrets 加密，接口只返回掩码。
"""

import ipaddress
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_enterprise_context, log
from ..models import Channel, Enterprise, Signature, User
from ..providers import get_provider, list_providers
from ..services.secrets import (
    decrypt_config,
    encrypt_config,
    mask_config,
    merge_masked_config,
)
from ..utils import is_valid_phone, normalize_phone

router = APIRouter(prefix="/api/console", tags=["企业-通道绑定"])

# 企业端可绑定的通道商：过滤本地模拟通道
EXCLUDED_PROVIDERS = {"mock"}
# 需要做 SSRF 校验的地址类配置字段
URL_FIELDS = {"base_url", "url"}
# 内网/本机域名后缀
PRIVATE_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home")
# 测试短信默认正文（签名由系统自动补齐）
DEFAULT_TEST_CONTENT = "通道连通性测试，请忽略。"


class ChannelBindIn(BaseModel):
    provider: str
    name: str = ""
    config: dict = Field(default_factory=dict)
    remark: str = ""


class ChannelUpdateIn(BaseModel):
    name: str | None = None
    config: dict | None = None
    status: str | None = None
    is_default: bool | None = None
    remark: str | None = None


class ChannelTestIn(BaseModel):
    phone: str = ""
    content: str = ""


def _provider_map() -> dict[str, dict]:
    return {item["code"]: item for item in list_providers()}


def _ensure_public_url(value: str, label: str) -> None:
    """校验地址必须是 http(s) 且不指向本机 / 内网 / 保留地址（防 SSRF）。"""
    url = str(value or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(status_code=400, detail=f"{label} 必须是 http:// 或 https:// 开头的地址")
    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith(PRIVATE_HOST_SUFFIXES):
        raise HTTPException(status_code=400, detail=f"{label} 不能指向本机或内网地址")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # 域名交由供应商侧解析，这里只拦截明显的本机/内网主机名
        return
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    ):
        raise HTTPException(status_code=400, detail=f"{label} 不能指向内网或保留地址（如 127.0.0.1、192.168.x）")


def _clean_config(meta: dict, raw: dict) -> dict:
    """按通道商 fields 元数据校验并规整配置：必填校验 + 未知字段丢弃 + 地址防 SSRF。"""
    fields = meta.get("fields") or []
    if not fields:
        # 适配器已下线等场景拿不到字段定义，原样保留配置避免误清空
        return dict(raw or {})
    config: dict = {}
    for item in fields:
        key = item["key"]
        value = raw.get(key)
        if value is None:
            value = item.get("default", "")
        if isinstance(value, str):
            value = value.strip()
        if item.get("required") and not str(value or "").strip():
            raise HTTPException(status_code=400, detail=f"请填写{item.get('label') or key}")
        if key in URL_FIELDS and str(value or "").strip():
            _ensure_public_url(value, item.get("label") or key)
        config[key] = value
    return config


def _own_channel(db: Session, enterprise_id: int, channel_id: int) -> Channel:
    item = db.get(Channel, channel_id)
    if not item or item.enterprise_id != enterprise_id:
        raise HTTPException(status_code=404, detail="通道不存在")
    return item


def _default_signature(db: Session, enterprise_id: int) -> Signature | None:
    """企业默认签名：取最早一条已审核通过的签名。"""
    return db.scalars(
        select(Signature)
        .where(Signature.enterprise_id == enterprise_id, Signature.status == "approved")
        .order_by(Signature.id)
    ).first()


def _channel_dict(item: Channel, provider_name: str) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "provider": item.provider,
        "provider_name": provider_name,
        "status": item.status,
        "is_default": bool(item.is_default),
        "remark": item.remark or "",
        # 密钥类字段统一掩码，不返回明文
        "config": mask_config(item.config),
        "created_at": item.created_at.strftime("%Y-%m-%d %H:%M:%S") if item.created_at else None,
    }


@router.get("/channels")
def list_channels(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    providers = _provider_map()
    items = db.scalars(
        select(Channel)
        .where(Channel.enterprise_id == enterprise.id)
        .order_by(Channel.is_default.desc(), Channel.id)
    ).all()
    return [
        _channel_dict(item, providers.get(item.provider, {}).get("name") or item.provider)
        for item in items
    ]


@router.get("/channels/providers")
def list_channel_providers(_: tuple[User, Enterprise] = Depends(get_enterprise_context)):
    """可绑定的通道商及其字段元数据，供前端动态渲染表单。"""
    return [item for item in list_providers() if item["code"] not in EXCLUDED_PROVIDERS]


@router.post("/channels")
def bind_channel(
    payload: ChannelBindIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    meta = _provider_map().get(payload.provider)
    if not meta or payload.provider in EXCLUDED_PROVIDERS:
        raise HTTPException(status_code=400, detail="通道商不存在或不支持自助绑定")
    config = _clean_config(meta, payload.config or {})

    exists = db.scalar(select(Channel.id).where(Channel.enterprise_id == enterprise.id))
    name = (payload.name or "").strip() or f"{meta['name']}通道"
    item = Channel(
        name=name[:50],
        provider=payload.provider,
        enterprise_id=enterprise.id,
        # 企业第一条通道直接设为默认，保证绑定后即可用于发送
        config=encrypt_config(config),
        status="enabled",
        is_default=exists is None,
        remark=(payload.remark or "").strip()[:200],
    )
    db.add(item)
    log(db, user, "绑定短信通道", target=item.name, detail=payload.provider, enterprise_id=enterprise.id)
    db.commit()
    return _channel_dict(item, meta["name"])


@router.put("/channels/{channel_id}")
def update_channel(
    channel_id: int,
    payload: ChannelUpdateIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = _own_channel(db, enterprise.id, channel_id)
    meta = _provider_map().get(item.provider) or {"code": item.provider, "name": item.provider, "fields": []}

    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="通道名称不能为空")
        item.name = name[:50]
    if payload.config is not None:
        # 前端回传的密钥字段仍是掩码时保留原值，避免把已存密钥覆盖成 ******
        merged = merge_masked_config(payload.config, item.config)
        item.config = encrypt_config(_clean_config(meta, merged))
    if payload.remark is not None:
        item.remark = payload.remark.strip()[:200]
    if payload.status in ("enabled", "disabled"):
        item.status = payload.status
        if payload.status == "enabled":
            # 手动重新启用时清除熔断状态
            item.fail_streak = 0
            item.disabled_reason = ""
    if payload.is_default:
        db.query(Channel).filter(
            Channel.enterprise_id == enterprise.id, Channel.id != item.id
        ).update({Channel.is_default: False})
        item.is_default = True

    log(db, user, "修改短信通道", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    return _channel_dict(item, meta["name"])


@router.delete("/channels/{channel_id}")
def delete_channel(
    channel_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = _own_channel(db, enterprise.id, channel_id)
    was_default = bool(item.is_default)
    name = item.name
    db.delete(item)
    db.flush()
    if was_default:
        # 默认通道被删后由剩余第一条顶上，避免企业没有默认通道
        fallback = db.scalars(
            select(Channel)
            .where(Channel.enterprise_id == enterprise.id)
            .order_by(Channel.id)
        ).first()
        if fallback:
            fallback.is_default = True
    log(db, user, "删除短信通道", target=name, enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}


@router.post("/channels/{channel_id}/test")
async def test_channel(
    channel_id: int,
    payload: ChannelTestIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """用本企业通道给指定号码发一条测试短信：只能发给请求方自己填写的号码。"""
    user, enterprise = ctx
    item = _own_channel(db, enterprise.id, channel_id)
    phone = normalize_phone(payload.phone)
    if not is_valid_phone(phone):
        raise HTTPException(status_code=400, detail="请填写正确的手机号")

    signature = _default_signature(db, enterprise.id)
    if not signature:
        raise HTTPException(
            status_code=400, detail="企业还没有已审核通过的短信签名，请先在「短信签名」中申请并通过审核"
        )

    content = f"【{signature.content}】{(payload.content or '').strip() or DEFAULT_TEST_CONTENT}"
    # 落库的配置已加密，测试发送前解密
    provider = get_provider(item.provider)
    try:
        result = await provider.send(phone, content, decrypt_config(item.config))
    except Exception as exc:  # noqa: BLE001  适配器异常按失败返回，不向前端抛 500
        log(db, user, "测试短信通道", target=item.name, detail=f"异常：{exc}"[:300], enterprise_id=enterprise.id)
        db.commit()
        return {"success": False, "provider_msg_id": "", "error_code": "PROVIDER_EXCEPTION", "error_msg": str(exc)[:180]}

    log(
        db,
        user,
        "测试短信通道",
        target=item.name,
        detail="成功" if result.success else f"失败：{result.error_msg}"[:300],
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {
        "success": result.success,
        "provider_msg_id": result.provider_msg_id,
        "error_code": result.error_code,
        "error_msg": result.error_msg,
    }

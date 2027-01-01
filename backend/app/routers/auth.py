import logging
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import admin_role_of, block_impersonation, get_current_user, log, permissions_for
from ..models import Enterprise, ImpersonationTicket, SmsMessage, User
from ..schemas import ChangePasswordIn, LoginIn, RegisterIn, TotpCodeIn, TotpDisableIn, TotpLoginIn
from ..security import (
    IMPERSONATION_TOKEN_SECONDS,
    TOTP_TICKET_SECONDS,
    create_login_ticket,
    create_token,
    hash_password,
    parse_impersonation_ticket,
    parse_login_ticket,
    validate_password,
    verify_password,
)
from ..serializers import enterprise_dict, user_dict
from ..seed import DEFAULT_ADMIN_PASSWORD as seed_default_admin_password
from ..services import login_audit, totp
from ..services.captcha import create_captcha, verify_captcha
from ..services.settings import default_price_cent, get_setting, int_setting
from .. import config as app_config

router = APIRouter(prefix="/api/auth", tags=["认证"])
logger = logging.getLogger("sms.auth")

# ---- 账号维度风控：同一账号连续密码错误 5 次锁定 15 分钟 ----
MAX_LOGIN_FAIL = 5
LOCK_MINUTES = 15

# ---- IP 维度风控：三层滑动窗口，任一命中即返回 429 ----
# 1) 60 秒内同一 IP 的登录尝试次数上限（挡高频爆破）
IP_ATTEMPT_WINDOW_SECONDS = 60
IP_MAX_ATTEMPTS = 20
# 2) 60 秒内同一 IP 的失败次数上限（挡连续试错）
IP_FAIL_SHORT_WINDOW_SECONDS = 60
IP_MAX_FAILS_SHORT = 5
# 3) 10 分钟内同一 IP 的累计失败次数上限（挡「每分钟只试错几次」的低速慢速爆破）
IP_FAIL_WINDOW_SECONDS = 10 * 60
IP_MAX_FAILS = 20

_login_lock = threading.Lock()
_login_attempts: dict[str, deque[float]] = defaultdict(deque)
_login_fails: dict[str, deque[float]] = defaultdict(deque)

# 内置默认口令（与 seed 里 admin 账号的初始口令同一来源）：生产环境仍在使用时，
# 登录响应会带上 must_change_password 强制改密
DEFAULT_ADMIN_PASSWORD = seed_default_admin_password


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def _clock() -> float:
    """限流用的单调时钟（单独抽出便于测试模拟长时间窗口）。"""
    return time.monotonic()


def _prune_window(bucket: deque[float], current: float, window: float) -> None:
    while bucket and current - bucket[0] > window:
        bucket.popleft()


def _count_recent(bucket: deque[float], current: float, window: float) -> int:
    """窗口内的事件数（bucket 按时间升序，从尾部往前数即可）。"""
    return sum(1 for stamp in reversed(bucket) if current - stamp <= window)


def _check_login_rate(ip: str) -> None:
    """IP 维度滑动窗口限流：尝试过密、短时连续失败、10 分钟累计失败过多都返回 429。"""
    if not ip:
        return
    current = _clock()
    with _login_lock:
        _prune_window(_login_attempts[ip], current, IP_ATTEMPT_WINDOW_SECONDS)
        # 失败记录保留最长窗口，短窗口计数从同一份数据里筛
        _prune_window(_login_fails[ip], current, IP_FAIL_WINDOW_SECONDS)
        # 清理窗口过期后的空记录，避免长期占用内存
        for store in (_login_attempts, _login_fails):
            for key in [k for k, v in store.items() if not v]:
                del store[key]
        blocked = (
            len(_login_attempts[ip]) >= IP_MAX_ATTEMPTS
            or _count_recent(_login_fails[ip], current, IP_FAIL_SHORT_WINDOW_SECONDS)
            >= IP_MAX_FAILS_SHORT
            or len(_login_fails[ip]) >= IP_MAX_FAILS
        )
        if not blocked:
            _login_attempts[ip].append(current)
    if blocked:
        raise HTTPException(status_code=429, detail="登录尝试过于频繁，请稍后再试")


def _record_login_failure(ip: str) -> None:
    if not ip:
        return
    current = _clock()
    with _login_lock:
        _prune_window(_login_fails[ip], current, IP_FAIL_WINDOW_SECONDS)
        _login_fails[ip].append(current)


def must_change_password(user: User) -> bool:
    """生产环境下平台超管仍使用内置默认口令时返回 True。

    只针对 role=admin 且 admin_role=owner 的平台超管；企业演示账号（demo/demo123 等）
    不受影响，演示流程保持可复现。
    """
    if not app_config.IS_PRODUCTION:
        return False
    if user.role != "admin" or admin_role_of(user) != "owner":
        return False
    return verify_password(DEFAULT_ADMIN_PASSWORD, user.password_hash)


@router.get("/captcha")
def captcha():
    """图形验证码：返回 SVG base64 图片与一次性校验标识。"""
    return create_captcha()


def _user_agent(request: Request) -> str:
    """请求 UA，统一截断到 255 字符（与 login_audits.user_agent 列宽一致）。"""
    return (request.headers.get("user-agent") or "")[:255]


def _login_response(user: User, enterprise: Enterprise | None) -> dict:
    """登录成功响应：账号密码直登与 TOTP 第二步共用，保证前端处理完全一致。

    生产环境下平台超管仍在用内置默认口令时，额外返回 must_change_password=true，
    前端会强制跳到「账号设置」改密，改完该字段自然消失。
    """
    data = {
        "token": create_token(user.id, user.role, user.token_version or 0),
        "user": user_dict(user),
        "permissions": permissions_for(user),
        "enterprise": enterprise_dict(enterprise) if enterprise else None,
    }
    if must_change_password(user):
        data["must_change_password"] = True
    return data


def _block_error(db: Session, user: User) -> tuple[str, str] | None:
    """账号/企业状态拦截，返回 (审计原因, 错误提示)；可正常登录时返回 None。"""
    if user.status != "active":
        return "账号停用", "账号已被停用，请联系管理员"
    if user.role != "enterprise":
        return None
    enterprise = db.get(Enterprise, user.enterprise_id) if user.enterprise_id else None
    if not enterprise:
        return "企业信息不存在", "企业信息不存在"
    if enterprise.status == "disabled":
        return "企业停用", "企业账号已停用，请联系平台客服"
    if enterprise.status == "rejected":
        return "企业停用", "企业入驻申请未通过，请联系平台客服"
    return None


def _finish_login(
    db: Session,
    user: User,
    enterprise: Enterprise | None,
    ip: str,
    user_agent: str,
    detail: str = "PC 端登录",
) -> dict:
    """登录成功收尾：刷新登录时间、清零失败计数、写操作日志与登录审计、推送新 IP 提醒。"""
    first_login = user.last_login_at is None
    user.last_login_at = now()
    user.login_fail_count = 0
    user.locked_until = None
    # 一次性登录票据用完即失效
    user.totp_ticket_nonce = None
    db.commit()
    log(db, user, "登录系统", detail=detail, ip=ip)
    db.commit()
    # 先按历史记录判断是否新 IP（本次成功审计尚未写入），再补写成功审计
    login_audit.maybe_alert_new_ip(db, user, ip, first_login=first_login)
    try:
        db.commit()
    except Exception:  # noqa: BLE001  提醒写入失败不影响登录
        db.rollback()
        logger.warning("异常登录提醒提交失败（已忽略）", exc_info=True)
    login_audit.record(
        username=user.username,
        user_id=user.id,
        enterprise_id=user.enterprise_id,
        ip=ip,
        user_agent=user_agent,
        success=True,
    )
    return _login_response(user, enterprise)


@router.post("/login")
def login(payload: LoginIn, request: Request, db: Session = Depends(get_db)):
    """账号密码登录。

    请求体：{"username", "password", "captcha_id", "captcha"}（后两项仅在要求图形验证码时需要）。
    未开启二次验证时响应（与历史版本一致）：
    {"token", "user", "permissions", "enterprise"}
    已开启二次验证时响应（不返回 token，需再调 POST /api/auth/login/totp）：
    {"totp_required": true, "ticket": str, "expire_seconds": 300}
    """
    ip = client_ip(request)
    user_agent = _user_agent(request)
    username = payload.username.strip()
    _check_login_rate(ip)

    def fail(reason: str, detail: str, status: int = 400, user: User | None = None):
        """统一失败出口：先写登录审计再抛错，保证每类失败都留痕。"""
        login_audit.record(
            username=username,
            user_id=user.id if user else None,
            enterprise_id=user.enterprise_id if user else None,
            ip=ip,
            user_agent=user_agent,
            success=False,
            reason=reason,
        )
        raise HTTPException(status_code=status, detail=detail)

    user = db.scalar(select(User).where(User.username == username))
    if user and user.locked_until and user.locked_until > now():
        minutes = max(1, int(((user.locked_until - now()).total_seconds() + 59) // 60))
        fail("账号锁定", f"账号已锁定，请在 {minutes} 分钟后重试", user=user)
    # 连续密码错误达到阈值后，登录需先通过图形验证码
    captcha_after = int_setting(db, "login_captcha_after", 3)
    captcha_on = get_setting(db, "login_captcha_enabled") == "1"
    if (
        user
        and captcha_on
        and captcha_after > 0
        and (user.login_fail_count or 0) >= captcha_after
        and not verify_captcha(payload.captcha_id, payload.captcha)
    ):
        fail("验证码错误", "密码错误次数较多，请输入正确的图形验证码", user=user)
    if not user or not verify_password(payload.password, user.password_hash):
        _record_login_failure(ip)
        if user:
            user.login_fail_count = (user.login_fail_count or 0) + 1
            if user.login_fail_count >= MAX_LOGIN_FAIL:
                user.login_fail_count = 0
                user.locked_until = now() + timedelta(minutes=LOCK_MINUTES)
                log(db, user, "账号锁定", detail=f"连续密码错误 {MAX_LOGIN_FAIL} 次，锁定 {LOCK_MINUTES} 分钟", ip=ip)
                db.commit()
                fail(
                    "账号锁定",
                    f"密码连续错误 {MAX_LOGIN_FAIL} 次，账号已锁定 {LOCK_MINUTES} 分钟",
                    user=user,
                )
            db.commit()
            fail("密码错误", "账号或密码错误", user=user)
        fail("账号不存在", "账号或密码错误")

    block = _block_error(db, user)
    if block:
        fail(block[0], block[1], status=403, user=user)

    if user.totp_enabled:
        # 密码已校验通过：签发 5 分钟一次性票据，等第二步动态码校验后再发令牌
        nonce = secrets.token_hex(16)
        user.totp_ticket_nonce = nonce
        # 密码正确，先清空历史失败计数，避免第一步的历史失败把第二步正常操作锁死
        user.login_fail_count = 0
        user.locked_until = None
        db.commit()
        return {
            "totp_required": True,
            "ticket": create_login_ticket(user.id, user.token_version or 0, nonce),
            "expire_seconds": TOTP_TICKET_SECONDS,
        }

    enterprise = db.get(Enterprise, user.enterprise_id) if user.enterprise_id else None
    return _finish_login(db, user, enterprise, ip, user_agent)


@router.post("/login/totp")
def login_totp(payload: TotpLoginIn, request: Request, db: Session = Depends(get_db)):
    """二次验证第二步：校验一次性票据与动态码，成功后返回与账号密码登录一致的响应。

    请求体：{"ticket": 第一步返回的票据, "code": 6 位动态码}
    成功响应：{"token", "user", "permissions", "enterprise"}（与账号密码直登完全一致）
    失败响应：400 + detail（动态验证码错误 / 验证已过期，请重新登录 / 账号已锁定…）
    """
    ip = client_ip(request)
    user_agent = _user_agent(request)
    _check_login_rate(ip)
    ticket = parse_login_ticket(payload.ticket)
    user = db.get(User, ticket.get("uid")) if ticket else None

    def reject(reason: str) -> None:
        login_audit.record(
            username=user.username if user else "",
            user_id=user.id if user else None,
            enterprise_id=user.enterprise_id if user else None,
            ip=ip,
            user_agent=user_agent,
            success=False,
            reason=reason,
        )
        raise HTTPException(status_code=400, detail="验证已过期，请重新登录")

    if not user or not user.totp_enabled or not user.totp_secret:
        reject("TOTP 票据无效")
    # 一次性 + 绑定当前 token_version：改密/强制下线后票据同时失效，也无法重放
    if (
        int(ticket.get("ver", 0)) != int(user.token_version or 0)
        or not user.totp_ticket_nonce
        or not secrets.compare_digest(str(ticket.get("jti", "")), user.totp_ticket_nonce)
    ):
        reject("TOTP 票据无效")
    if user.locked_until and user.locked_until > now():
        minutes = max(1, int(((user.locked_until - now()).total_seconds() + 59) // 60))
        login_audit.record(
            username=user.username,
            user_id=user.id,
            enterprise_id=user.enterprise_id,
            ip=ip,
            user_agent=user_agent,
            success=False,
            reason="账号锁定",
        )
        raise HTTPException(status_code=400, detail=f"账号已锁定，请在 {minutes} 分钟后重试")

    if not totp.verify_code(user.totp_secret, payload.code):
        # 动态码错误计入既有失败次数与锁定逻辑，避免被暴力猜码
        _record_login_failure(ip)
        user.login_fail_count = (user.login_fail_count or 0) + 1
        locked = user.login_fail_count >= MAX_LOGIN_FAIL
        if locked:
            user.login_fail_count = 0
            user.locked_until = now() + timedelta(minutes=LOCK_MINUTES)
            user.totp_ticket_nonce = None
            log(
                db,
                user,
                "账号锁定",
                detail=f"动态码连续错误 {MAX_LOGIN_FAIL} 次，锁定 {LOCK_MINUTES} 分钟",
                ip=ip,
            )
        db.commit()
        login_audit.record(
            username=user.username,
            user_id=user.id,
            enterprise_id=user.enterprise_id,
            ip=ip,
            user_agent=user_agent,
            success=False,
            reason="TOTP 错误",
        )
        if locked:
            raise HTTPException(
                status_code=400,
                detail=f"动态码连续错误 {MAX_LOGIN_FAIL} 次，账号已锁定 {LOCK_MINUTES} 分钟",
            )
        raise HTTPException(status_code=400, detail="动态验证码错误")

    block = _block_error(db, user)
    if block:
        login_audit.record(
            username=user.username,
            user_id=user.id,
            enterprise_id=user.enterprise_id,
            ip=ip,
            user_agent=user_agent,
            success=False,
            reason=block[0],
        )
        raise HTTPException(status_code=403, detail=block[1])

    enterprise = db.get(Enterprise, user.enterprise_id) if user.enterprise_id else None
    return _finish_login(db, user, enterprise, ip, user_agent, detail="TOTP 二次验证登录")


@router.post("/totp/setup")
def totp_setup(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """生成 TOTP 密钥：只暂存到 totp_secret，验证一次动态码后才真正开启。

    请求体：无（需登录）。响应：{"secret": base32 密钥, "otpauth_url": otpauth:// 链接}
    """
    if user.totp_enabled:
        raise HTTPException(status_code=400, detail="二次验证已开启，如需更换请先关闭")
    secret = totp.generate_secret()
    user.totp_secret = secret
    db.commit()
    return {"secret": secret, "otpauth_url": totp.provisioning_url(secret, user.username)}


@router.post("/totp/enable")
def totp_enable(
    payload: TotpCodeIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """开启 TOTP：校验一次动态码通过后置 totp_enabled=True。

    请求体：{"code": 6 位动态码}；响应：{"message": str, "enabled": true}
    """
    if user.totp_enabled:
        return {"message": "二次验证已开启", "enabled": True}
    if not user.totp_secret:
        raise HTTPException(status_code=400, detail="请先生成二次验证密钥")
    if not totp.verify_code(user.totp_secret, payload.code):
        raise HTTPException(status_code=400, detail="动态验证码错误，请确认验证器时间是否准确")
    user.totp_enabled = True
    log(db, user, "开启二次验证", detail="已开启 TOTP 动态口令", ip=client_ip(request))
    db.commit()
    return {"message": "二次验证已开启", "enabled": True}


@router.post("/totp/disable")
def totp_disable(
    payload: TotpDisableIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """关闭 TOTP：登录密码与动态码都对才关闭，并清空密钥。

    请求体：{"password": 登录密码, "code": 6 位动态码}；响应：{"message": str, "enabled": false}
    """
    if not user.totp_enabled:
        raise HTTPException(status_code=400, detail="当前未开启二次验证")
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=400, detail="登录密码不正确")
    if not totp.verify_code(user.totp_secret or "", payload.code):
        raise HTTPException(status_code=400, detail="动态验证码错误")
    user.totp_enabled = False
    user.totp_secret = None
    user.totp_ticket_nonce = None
    log(db, user, "关闭二次验证", detail="已关闭 TOTP 动态口令", ip=client_ip(request))
    db.commit()
    return {"message": "二次验证已关闭", "enabled": False}


@router.get("/totp/status")
def totp_status(user: User = Depends(get_current_user)):
    """当前登录账号的二次验证状态：{"enabled": bool}。"""
    return {"enabled": bool(user.totp_enabled)}


class ImpersonateTicketIn(BaseModel):
    ticket: str = ""


@router.post("/impersonate")
def impersonate(payload: ImpersonateTicketIn, request: Request, db: Session = Depends(get_db)):
    """管理员代登录兑换：用一次性票据换取 30 分钟代登录令牌（无需登录）。

    请求体：{"ticket": 管理端 /admin/enterprises/{id}/impersonate 返回的票据}
    响应与普通登录完全一致，额外返回：
    {"impersonation": {"admin_id", "admin_username", "expires_at"}}
    票据签名不合法 / 过期 / 已使用 / 发起人或目标账号失效均返回 400。
    """
    ip = client_ip(request)
    user_agent = _user_agent(request)
    invalid = HTTPException(status_code=400, detail="代登录票据无效或已过期，请重新发起")

    ticket = parse_impersonation_ticket(payload.ticket)
    if not ticket:
        raise invalid
    record = db.scalar(
        select(ImpersonationTicket).where(
            ImpersonationTicket.nonce == str(ticket.get("jti", ""))
        )
    )
    if not record or record.used or record.expires_at <= now():
        raise invalid

    target = db.get(User, record.target_user_id)
    admin = db.get(User, record.admin_id)
    if (
        not target
        or target.role != "enterprise"
        or target.status != "active"
        or int(ticket.get("ver", 0)) != int(target.token_version or 0)
    ):
        raise invalid
    # 发起人必须仍是启用中的平台超管，否则票据作废
    if not admin or admin.status != "active" or admin.role != "admin" or admin_role_of(admin) != "owner":
        raise invalid
    enterprise = db.get(Enterprise, target.enterprise_id) if target.enterprise_id else None
    if (
        not enterprise
        or enterprise.id != record.enterprise_id
        or enterprise.status != "active"
    ):
        raise HTTPException(status_code=400, detail="企业已停用或不存在，无法代登录")

    # 一次性消费：条件更新保证并发兑换下也只有一次成功
    consumed = db.execute(
        update(ImpersonationTicket)
        .where(ImpersonationTicket.id == record.id, ImpersonationTicket.used.is_(False))
        .values(used=True, used_at=now())
    ).rowcount
    db.commit()
    if not consumed:
        raise invalid

    expires_at = now() + timedelta(seconds=IMPERSONATION_TOKEN_SECONDS)
    token = create_token(
        target.id,
        target.role,
        target.token_version or 0,
        impersonator_id=admin.id,
        expire_seconds=IMPERSONATION_TOKEN_SECONDS,
    )
    log(
        db,
        admin,
        "代登录进入企业账号",
        target=f"{enterprise.name} / {target.username}",
        detail=f"来源 IP {ip}",
        ip=ip,
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {
        "token": token,
        "user": user_dict(target),
        # 代登录会话只拿目标企业账号的权限，不继承平台管理员权限
        "permissions": permissions_for(target),
        "enterprise": enterprise_dict(enterprise),
        "impersonation": {
            "admin_id": admin.id,
            "admin_username": admin.username,
            "expires_at": expires_at.strftime("%Y-%m-%d %H:%M:%S"),
        },
    }


@router.post("/register")
def register(payload: RegisterIn, request: Request, db: Session = Depends(get_db)):
    if get_setting(db, "register_enabled") != "1":
        raise HTTPException(status_code=400, detail="平台暂未开放自助注册，请联系客服开通")
    error = validate_password(payload.password)
    if error:
        raise HTTPException(status_code=400, detail=error)
    if db.scalar(select(User).where(User.username == payload.username.strip())):
        raise HTTPException(status_code=400, detail="登录账号已存在")

    enterprise = Enterprise(
        name=payload.company_name.strip(),
        code=f"E{uuid.uuid4().hex[:8].upper()}",
        contact_name=payload.contact_name.strip(),
        contact_phone=payload.contact_phone.strip(),
        email=payload.email.strip(),
        industry=payload.industry.strip(),
        status="pending",
        price_cent=default_price_cent(db),
        remark="自助注册，待审核",
    )
    db.add(enterprise)
    db.flush()
    user = User(
        username=payload.username.strip(),
        password_hash=hash_password(payload.password),
        name=payload.contact_name.strip() or payload.username.strip(),
        phone=payload.contact_phone.strip(),
        role="enterprise",
        sub_role="owner",
        enterprise_id=enterprise.id,
    )
    db.add(user)
    db.flush()
    log(db, user, "提交企业入驻申请", target=enterprise.name, ip=client_ip(request))
    db.commit()
    return {"message": "入驻申请已提交，平台将在 1 个工作日内完成审核", "enterprise": enterprise_dict(enterprise)}


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enterprise = db.get(Enterprise, user.enterprise_id) if user.enterprise_id else None
    data = {
        "user": user_dict(user),
        "permissions": permissions_for(user),
        "enterprise": enterprise_dict(enterprise) if enterprise else None,
        "settings": {
            "platform_name": get_setting(db, "platform_name"),
            "notice": get_setting(db, "notice"),
            "service_phone": get_setting(db, "service_phone"),
            "audit_required": get_setting(db, "audit_required"),
            "freq_limit_hours": get_setting(db, "freq_limit_hours"),
            "balance_alert_cent": get_setting(db, "balance_alert_cent"),
            "payment_enabled": get_setting(db, "payment_enabled"),
        },
    }
    if enterprise:
        data["today_sent"] = db.scalar(
            select(func.count(SmsMessage.id)).where(
                SmsMessage.enterprise_id == enterprise.id,
                SmsMessage.sent_at >= now().replace(hour=0, minute=0, second=0, microsecond=0),
            )
        )
    # 刷新页面后仍能保持「强制改密」状态：前端据此继续锁死到账号设置页
    if must_change_password(user):
        data["must_change_password"] = True
    return data


@router.post("/password")
def change_password(
    payload: ChangePasswordIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    _: None = Depends(block_impersonation),
):
    if not verify_password(payload.old_password, user.password_hash):
        raise HTTPException(status_code=400, detail="原密码不正确")
    error = validate_password(payload.new_password)
    if error:
        raise HTTPException(status_code=400, detail=error)
    user.password_hash = hash_password(payload.new_password)
    # 密码变更后旧令牌立即失效，并返回新令牌供前端续用
    user.token_version = (user.token_version or 0) + 1
    log(db, user, "修改登录密码", detail="密码已更新，其他设备登录状态失效")
    db.commit()
    return {
        "message": "密码修改成功，其他设备需重新登录",
        "token": create_token(user.id, user.role, user.token_version),
    }

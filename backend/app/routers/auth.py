import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import get_current_user, log, permissions_for
from ..models import Enterprise, SmsMessage, User
from ..schemas import ChangePasswordIn, LoginIn, RegisterIn
from ..security import create_token, hash_password, validate_password, verify_password
from ..serializers import enterprise_dict, user_dict
from ..services.captcha import create_captcha, verify_captcha
from ..services.settings import default_price_cent, get_setting, int_setting

router = APIRouter(prefix="/api/auth", tags=["认证"])

MAX_LOGIN_FAIL = 5
LOCK_MINUTES = 15

# 登录防爆破：按 IP 的 60 秒滑动窗口
LOGIN_WINDOW_SECONDS = 60
LOGIN_MAX_ATTEMPTS = 20
LOGIN_MAX_FAILS = 5

_login_lock = threading.Lock()
_login_attempts: dict[str, deque[float]] = defaultdict(deque)
_login_fails: dict[str, deque[float]] = defaultdict(deque)


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def _prune_window(bucket: deque[float], current: float) -> None:
    while bucket and current - bucket[0] > LOGIN_WINDOW_SECONDS:
        bucket.popleft()


def _check_login_rate(ip: str) -> None:
    """滑动窗口限流：同一 IP 每分钟最多 20 次尝试，失败满 5 次即返回 429。"""
    if not ip:
        return
    current = time.monotonic()
    with _login_lock:
        for store in (_login_attempts, _login_fails):
            _prune_window(store[ip], current)
        # 清理窗口过期后的空记录，避免长期占用内存
        for store in (_login_attempts, _login_fails):
            for key in [k for k, v in store.items() if not v]:
                del store[key]
        blocked = (
            len(_login_attempts[ip]) >= LOGIN_MAX_ATTEMPTS
            or len(_login_fails[ip]) >= LOGIN_MAX_FAILS
        )
        if not blocked:
            _login_attempts[ip].append(current)
    if blocked:
        raise HTTPException(status_code=429, detail="登录尝试过于频繁，请稍后再试")


def _record_login_failure(ip: str) -> None:
    if not ip:
        return
    current = time.monotonic()
    with _login_lock:
        _prune_window(_login_fails[ip], current)
        _login_fails[ip].append(current)


@router.get("/captcha")
def captcha():
    """图形验证码：返回 SVG base64 图片与一次性校验标识。"""
    return create_captcha()


@router.post("/login")
def login(payload: LoginIn, request: Request, db: Session = Depends(get_db)):
    ip = client_ip(request)
    _check_login_rate(ip)
    user = db.scalar(select(User).where(User.username == payload.username.strip()))
    if user and user.locked_until and user.locked_until > now():
        minutes = max(1, int(((user.locked_until - now()).total_seconds() + 59) // 60))
        raise HTTPException(status_code=400, detail=f"账号已锁定，请在 {minutes} 分钟后重试")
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
        raise HTTPException(status_code=400, detail="密码错误次数较多，请输入正确的图形验证码")
    if not user or not verify_password(payload.password, user.password_hash):
        _record_login_failure(ip)
        if user:
            user.login_fail_count = (user.login_fail_count or 0) + 1
            if user.login_fail_count >= MAX_LOGIN_FAIL:
                user.login_fail_count = 0
                user.locked_until = now() + timedelta(minutes=LOCK_MINUTES)
                log(db, user, "账号锁定", detail=f"连续密码错误 {MAX_LOGIN_FAIL} 次，锁定 {LOCK_MINUTES} 分钟", ip=client_ip(request))
                db.commit()
                raise HTTPException(
                    status_code=400,
                    detail=f"密码连续错误 {MAX_LOGIN_FAIL} 次，账号已锁定 {LOCK_MINUTES} 分钟",
                )
            db.commit()
        raise HTTPException(status_code=400, detail="账号或密码错误")
    if user.status != "active":
        raise HTTPException(status_code=403, detail="账号已被停用，请联系管理员")

    enterprise = db.get(Enterprise, user.enterprise_id) if user.enterprise_id else None
    if user.role == "enterprise":
        if not enterprise:
            raise HTTPException(status_code=403, detail="企业信息不存在")
        if enterprise.status in ("disabled", "rejected"):
            note = "企业账号已停用" if enterprise.status == "disabled" else "企业入驻申请未通过"
            raise HTTPException(status_code=403, detail=f"{note}，请联系平台客服")

    user.last_login_at = now()
    user.login_fail_count = 0
    user.locked_until = None
    db.commit()
    log(db, user, "登录系统", detail="PC 端登录", ip=client_ip(request))
    db.commit()
    return {
        "token": create_token(user.id, user.role, user.token_version or 0),
        "user": user_dict(user),
        "permissions": permissions_for(user),
        "enterprise": enterprise_dict(enterprise) if enterprise else None,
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
    return data


@router.post("/password")
def change_password(
    payload: ChangePasswordIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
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

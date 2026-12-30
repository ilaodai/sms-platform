from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .db import get_db
from .models import Enterprise, User
from .security import parse_token
from .services import audit
from .services.settings import get_setting

bearer = HTTPBearer(auto_error=False)

# 子账号角色与权限矩阵
ROLE_LABELS = {"owner": "企业主账号", "operator": "运营", "finance": "财务", "viewer": "只读"}
ROLE_ALIASES = {"staff": "operator", "admin": "operator"}
PERM_MODULES = [
    "member",
    "template",
    "signature",
    "campaign",
    "blacklist",
    "apikey",
    "billing",
    "invoice",
    "report",
    "inbound",
    "team",
    "log",
    "ticket",
]
WRITE_MODULES = {
    "owner": set(PERM_MODULES) - {"log"},
    "operator": {"member", "template", "signature", "campaign", "blacklist", "apikey", "inbound", "ticket"},
    "finance": {"billing", "invoice"},
    "viewer": set(),
}
# 控制台接口首段路径对应的权限模块
PATH_MODULES = {
    "members": "member",
    "member-groups": "member",
    "member-tags": "member",
    "tag-rules": "member",
    "signatures": "signature",
    "templates": "template",
    "materials": "template",
    # 内容合规助手：检测与模板报备清单复用模板读写权限
    "compliance": "template",
    "campaigns": "campaign",
    "estimate": "campaign",
    "messages": "campaign",
    "blacklist": "blacklist",
    "inbound": "inbound",
    "auto-replies": "inbound",
    "api-keys": "apikey",
    "api-docs": "apikey",
    "billing": "billing",
    "packages": "billing",
    # 企业自助绑定短信通道：复用计费权限（读看列表、写做绑定/改配置/测发送）
    "channels": "billing",
    "invoices": "invoice",
    "reports": "report",
    "schedules": "campaign",
    "subscriptions": "report",
    "exports": "report",
    "links": "campaign",
    "team": "team",
    "logs": "log",
    "api-logs": "apikey",
    "recycle": "campaign",
    "tickets": "ticket",
}


def team_role(user: User) -> str:
    """把历史 staff/admin 子角色统一映射为 operator。"""
    if user.role == "admin" or user.sub_role == "owner":
        return "owner"
    role = ROLE_ALIASES.get(user.sub_role, user.sub_role)
    return role if role in ROLE_LABELS else "operator"


# ---------------- 平台管理员角色与模块权限 ----------------
ADMIN_ROLE_LABELS = {"owner": "超级管理员", "ops": "运营", "support": "客服", "finance": "财务"}
ADMIN_MODULES = [
    "enterprise",
    "audit",
    "channel",
    "word",
    "message",
    "inbound",
    "finance",
    "invoice",
    "payment",
    "monitor",
    "dashboard",
    "alert",
    "log",
    "setting",
    "admin_account",
    "ticket",
]
ADMIN_ROLE_MODULES = {
    "owner": set(ADMIN_MODULES),
    "ops": {
        "enterprise",
        "audit",
        "channel",
        "word",
        "message",
        "inbound",
        "monitor",
        "dashboard",
        "alert",
        "ticket",
    },
    "support": {"inbound", "message", "dashboard", "alert", "ticket"},
    "finance": {"finance", "invoice", "payment", "dashboard", "monitor", "alert"},
}
# 管理端接口首段路径对应的权限模块
ADMIN_PATH_MODULES = {
    "enterprises": "enterprise",
    "audits": "audit",
    "channels": "channel",
    "words": "word",
    "sensitive-words": "word",
    "finance": "finance",
    "packages": "finance",
    "transactions": "finance",
    "payments": "payment",
    "payment-orders": "payment",
    "invoices": "invoice",
    "messages": "message",
    "inbound": "inbound",
    "logs": "log",
    "settings": "setting",
    "email": "setting",
    "notify": "setting",
    "notify-templates": "setting",
    "maintenance": "setting",
    "backups": "setting",
    "admins": "admin_account",
    "users": "admin_account",
    "alerts": "alert",
    "monitor": "monitor",
    "client-errors": "monitor",
    "health": "monitor",
    "reconcile": "monitor",
    "observability": "monitor",
    "dashboard": "dashboard",
    "screen": "dashboard",
    "tickets": "ticket",
    # 登录审计：归入监控模块，具备 monitor 权限的管理员角色可查看全平台登录记录
    "security": "monitor",
}


def admin_role_of(user: User) -> str:
    role = (user.admin_role or "owner").strip()
    return role if role in ADMIN_ROLE_LABELS else "owner"


def admin_modules_of(user: User) -> list[str]:
    """平台管理员拥有的模块列表，按 ADMIN_MODULES 顺序返回。"""
    allowed = ADMIN_ROLE_MODULES.get(admin_role_of(user), ADMIN_ROLE_MODULES["owner"])
    return [module for module in ADMIN_MODULES if module in allowed]


def admin_module_of_path(path: str) -> str | None:
    """管理端接口首段路径对应的模块：None 表示非管理端接口，"" 表示未登记模块（仅 owner 可访问）。"""
    prefix = "/api/admin/"
    if not path.startswith(prefix):
        return None
    segment = path[len(prefix) :].split("/", 1)[0]
    return ADMIN_PATH_MODULES.get(segment, "")


def permissions_for(user: User) -> list[str]:
    if user.role == "admin":
        # owner 保持通配符，避免破坏既有前端权限判断
        return ["*"] if admin_role_of(user) == "owner" else admin_modules_of(user)
    role = team_role(user)
    perms: list[str] = []
    for module in PERM_MODULES:
        if module == "team":
            if role == "owner":
                perms += ["team:read", "team:write"]
            continue
        if module == "log":
            if role == "owner":
                perms.append("log:read")
            continue
        perms.append(f"{module}:read")
        if module in WRITE_MODULES[role]:
            perms.append(f"{module}:write")
    return perms


def has_perm(user: User, perm: str) -> bool:
    return user.role == "admin" or perm in permissions_for(user)


def module_of_path(path: str) -> str | None:
    if not path.startswith("/api/console/"):
        return None
    segment = path[len("/api/console/") :].split("/", 1)[0]
    return PATH_MODULES.get(segment)


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def ensure_admin_ip(request: Request, user: User, db: Session) -> None:
    """管理员 IP 白名单：配置非空时仅允许白名单地址访问管理端接口。"""
    if user.role != "admin":
        return
    raw = (get_setting(db, "admin_ip_whitelist", "") or "").replace("，", ",")
    whitelist = [item.strip() for item in raw.split(",") if item.strip()]
    if whitelist and client_ip(request) not in whitelist:
        raise HTTPException(status_code=403, detail="当前 IP 不在管理员白名单内，请联系运维")


def ensure_admin_module(request: Request, user: User) -> None:
    """按管理员角色校验可访问的业务模块：owner 全放行，未登记路径仅 owner 可访问。"""
    if user.role != "admin" or admin_role_of(user) == "owner":
        return
    module = admin_module_of_path(request.url.path)
    if module is None:
        return
    if module and module in admin_modules_of(user):
        return
    raise HTTPException(status_code=403, detail="当前管理员角色无权访问该模块")


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=401, detail="请先登录")
    payload = parse_token(credentials.credentials)
    if not payload:
        raise HTTPException(status_code=401, detail="登录已过期，请重新登录")
    user = db.get(User, payload.get("uid"))
    if not user or user.status != "active":
        raise HTTPException(status_code=401, detail="账号不存在或已被停用")
    if int(payload.get("ver", 0)) != int(user.token_version or 0):
        raise HTTPException(status_code=401, detail="登录状态已失效，请重新登录")
    impersonator = _check_impersonator(payload, db)
    ensure_admin_ip(request, user, db)
    ensure_admin_module(request, user)
    request.state.user = user
    request.state.impersonator = impersonator
    request.state.impersonated_by = impersonator.username if impersonator else ""
    return user


def _check_impersonator(payload: dict, db: Session) -> User | None:
    """代登录令牌（带 act）额外校验：发起人必须仍是启用中的平台超级管理员。

    校验失败统一按登录失效处理，代登录会话立即作废，不会退回成普通企业会话。
    """
    admin_id = payload.get("act")
    if admin_id is None:
        return None
    if payload.get("typ") != "imp":
        raise HTTPException(status_code=401, detail="登录状态已失效，请重新登录")
    admin = db.get(User, admin_id)
    if (
        not admin
        or admin.status != "active"
        or admin.role != "admin"
        or admin_role_of(admin) != "owner"
    ):
        raise HTTPException(status_code=401, detail="代登录已失效，请重新登录")
    return admin


def block_impersonation(
    request: Request,
    _: User = Depends(get_current_user),
) -> None:
    """受限操作拦截：代登录会话下禁止改密、删除成员等高风险动作。

    依赖 get_current_user 保证代登录信息已解析（同一请求内结果复用，不会重复查库）；
    未登录时由 get_current_user 先抛 401，这里只处理已登录的代登录态。
    """
    if getattr(request.state, "impersonator", None):
        raise HTTPException(status_code=403, detail="代登录状态下不允许执行该操作")


def get_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="需要平台管理员权限")
    return user


def get_enterprise_context(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> tuple[User, Enterprise]:
    if user.role != "enterprise" or not user.enterprise_id:
        raise HTTPException(status_code=403, detail="需要企业账号")
    module = module_of_path(request.url.path)
    if module:
        action = "read" if request.method in ("GET", "HEAD") else "write"
        if not has_perm(user, f"{module}:{action}"):
            raise HTTPException(status_code=403, detail="当前角色无权执行该操作，请联系企业主账号")
    enterprise = db.get(Enterprise, user.enterprise_id)
    if not enterprise:
        raise HTTPException(status_code=404, detail="企业信息不存在")
    if enterprise.status == "pending":
        raise HTTPException(status_code=403, detail="企业资料审核中，暂无法使用该功能")
    if enterprise.status != "active":
        raise HTTPException(status_code=403, detail="企业账号已停用，请联系平台客服")
    return user, enterprise


def log(
    db: Session,
    user: User | None,
    action: str,
    target: str = "",
    detail: str = "",
    ip: str = "",
    enterprise_id: int | None = None,
):
    # 统一走审计哈希链：自动取上一条 entry_hash 作为 prev_hash 并写入本行哈希
    audit.append(
        db,
        actor=user.username if user else "system",
        role=user.role if user else "system",
        enterprise_id=enterprise_id if enterprise_id is not None else (user.enterprise_id if user else None),
        action=action,
        target=target,
        detail=detail,
        ip=ip,
    )

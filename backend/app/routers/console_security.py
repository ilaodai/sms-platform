"""企业端登录安全：登录审计查询与强制下线。

权限口径：
- 查询：企业主账号可看本企业全部账号的登录记录，普通子账号只能看自己的；
- 强制下线：仅企业主账号可调用，且只能踢本企业成员（实现为 token_version 自增，
  旧 token 立即失效，与该账号改密后的失效逻辑一致）。

租户隔离统一走 deps.get_enterprise_context（含账号/企业状态校验与角色权限校验）。
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_enterprise_context, log
from ..models import Enterprise, LoginAudit, User
from ..serializers import fmt
from ..utils import paginate

router = APIRouter(prefix="/api/console/security", tags=["企业-登录安全"])


def _require_owner(user: User) -> None:
    if user.sub_role != "owner":
        raise HTTPException(status_code=403, detail="仅企业主账号可执行该操作")


def _audit_dict(item: LoginAudit) -> dict:
    return {
        "id": item.id,
        "user_id": item.user_id,
        "username": item.username,
        "ip": item.ip,
        "user_agent": item.user_agent,
        "success": bool(item.success),
        "reason": item.reason,
        "created_at": fmt(item.created_at),
    }


@router.get("/login-audits")
def list_login_audits(
    page: int = 1,
    size: int = 20,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """登录记录：企业主账号看全企业，普通成员只看自己，按时间倒序分页。

    响应结构：
    {"items": [{"id", "user_id", "username", "ip", "user_agent", "success",
                "reason", "created_at"}], "total": int, "page": int, "size": int}
    """
    user, enterprise = ctx
    query = select(LoginAudit).where(LoginAudit.enterprise_id == enterprise.id)
    if user.sub_role != "owner":
        query = query.where(LoginAudit.user_id == user.id)
    items, total, page, size = paginate(query.order_by(LoginAudit.id.desc()), page, size, db)
    return {
        "items": [_audit_dict(item) for item in items],
        "total": total,
        "page": page,
        "size": size,
    }


@router.post("/kick/{user_id}")
def kick_user(
    user_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """强制下线：把目标账号的 token_version 自增，旧令牌立即失效。

    请求：路径参数 user_id（本企业成员 id），无请求体。
    响应：{"message": str, "user_id": int, "token_version": int}
    """
    user, enterprise = ctx
    _require_owner(user)
    if user_id == user.id:
        raise HTTPException(status_code=400, detail="不能强制下线自己")
    target = db.get(User, user_id)
    if not target or target.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="成员不存在或不属于当前企业")
    target.token_version = (target.token_version or 0) + 1
    log(db, user, "强制下线账号", target=target.username, enterprise_id=enterprise.id)
    db.commit()
    return {
        "message": f"已强制下线账号 {target.username}",
        "user_id": target.id,
        "token_version": target.token_version,
    }

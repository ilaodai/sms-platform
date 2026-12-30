"""平台端登录安全：全平台登录审计查询。

仅平台管理员可访问，按用户名模糊筛选，按时间倒序分页。
"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_admin
from ..models import LoginAudit, User
from ..serializers import fmt
from ..utils import paginate

router = APIRouter(prefix="/api/admin/security", tags=["管理后台-登录安全"])


def _audit_dict(item: LoginAudit) -> dict:
    return {
        "id": item.id,
        "user_id": item.user_id,
        "username": item.username,
        "enterprise_id": item.enterprise_id,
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
    username: str = "",
    admin: User = Depends(get_admin),
    db: Session = Depends(get_db),
):
    """全平台登录记录：支持按用户名模糊筛选，按时间倒序分页。

    查询参数：page（默认 1）、size（默认 20，最大 200）、username（模糊匹配，可空）。
    响应结构：
    {"items": [{"id", "user_id", "username", "enterprise_id", "ip", "user_agent",
                "success", "reason", "created_at"}], "total": int, "page": int, "size": int}
    """
    query = select(LoginAudit)
    keyword = (username or "").strip()
    if keyword:
        query = query.where(LoginAudit.username.like(f"%{keyword}%"))
    items, total, page, size = paginate(query.order_by(LoginAudit.id.desc()), page, size, db)
    return {
        "items": [_audit_dict(item) for item in items],
        "total": total,
        "page": page,
        "size": size,
    }

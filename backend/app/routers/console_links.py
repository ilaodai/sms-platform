import secrets
import string

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_enterprise_context, log
from ..models import Enterprise, ShortLink, User
from ..schemas import ShortLinkIn
from ..utils import paginate

router = APIRouter(prefix="/api/console", tags=["企业-短链"])

CODE_CHARS = string.ascii_lowercase + string.digits


def _code(db: Session) -> str:
    while True:
        code = "".join(secrets.choice(CODE_CHARS) for _ in range(7))
        if not db.scalar(select(ShortLink.id).where(ShortLink.code == code)):
            return code


def link_dict(item: ShortLink) -> dict:
    return {
        "id": item.id,
        "code": item.code,
        "path": f"/s/{item.code}",
        "title": item.title,
        "target_url": item.target_url,
        "clicks": item.clicks,
        "last_click_at": item.last_click_at.strftime("%Y-%m-%d %H:%M:%S") if item.last_click_at else None,
        "created_at": item.created_at.strftime("%Y-%m-%d %H:%M") if item.created_at else None,
    }


@router.get("/links")
def list_links(
    page: int = 1,
    size: int = 20,
    keyword: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(ShortLink).where(ShortLink.enterprise_id == enterprise.id)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.where(or_(ShortLink.title.like(like), ShortLink.target_url.like(like)))
    items, total, page, size = paginate(query.order_by(ShortLink.id.desc()), page, size, db)
    total_clicks = db.scalar(
        select(func.coalesce(func.sum(ShortLink.clicks), 0)).where(ShortLink.enterprise_id == enterprise.id)
    )
    return {
        "items": [link_dict(i) for i in items],
        "total": total,
        "page": page,
        "size": size,
        "total_clicks": total_clicks or 0,
    }


@router.post("/links")
def create_link(
    payload: ShortLinkIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    url = (payload.target_url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="目标地址需以 http:// 或 https:// 开头")
    if len(url) > 500:
        raise HTTPException(status_code=400, detail="目标地址过长")
    item = ShortLink(
        enterprise_id=enterprise.id,
        code=_code(db),
        title=(payload.title or url)[:60],
        target_url=url,
    )
    db.add(item)
    log(db, user, "创建短信短链", target=item.title, enterprise_id=enterprise.id)
    db.commit()
    return link_dict(item)


@router.delete("/links/{link_id}")
def delete_link(
    link_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = db.get(ShortLink, link_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="短链不存在")
    db.delete(item)
    log(db, user, "删除短信短链", target=item.title, enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}

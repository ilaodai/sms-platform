from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..models import ShortLink

# 公开跳转路由，需在 SPA 兜底路由之前注册
router = APIRouter(tags=["短链跳转"])


@router.get("/s/{code}")
def redirect(code: str, db: Session = Depends(get_db)):
    item = db.scalar(select(ShortLink).where(ShortLink.code == code))
    if not item:
        raise HTTPException(status_code=404, detail="短链不存在或已失效")
    item.clicks = (item.clicks or 0) + 1
    item.last_click_at = now()
    db.commit()
    return RedirectResponse(item.target_url, status_code=302)

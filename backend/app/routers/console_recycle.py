"""企业端回收站：分页查看软删除记录，支持恢复与彻底删除。"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_enterprise_context, log
from ..models import Campaign, Enterprise, Member, SmsMessage, SmsTemplate, User
from ..serializers import fmt
from ..utils import paginate, yuan

router = APIRouter(prefix="/api/console", tags=["企业-回收站"])

TYPE_MODELS = {"campaign": Campaign, "member": Member, "template": SmsTemplate}
TYPE_LABELS = {"campaign": "短信任务", "member": "会员", "template": "短信模板"}


def _model_of(type_: str):
    model = TYPE_MODELS.get(type_)
    if not model:
        raise HTTPException(status_code=400, detail="回收站类型不支持")
    return model


def _recycle_row(item) -> dict:
    """统一回收站列表结构：id、名称/手机号、删除时间与关键摘要。"""
    if isinstance(item, Campaign):
        name = item.title
        phone = ""
        summary = f"收件人 {item.total_count} 人 · 已消费 {yuan(item.total_cost_cent)} 元"
    elif isinstance(item, Member):
        name = item.name or item.phone
        phone = item.phone
        summary = f"{item.level or '普通会员'} · {'黑名单' if item.status == 'blacklist' else '正常'}"
    else:
        name = item.title
        phone = ""
        content = (item.content or "").replace("\n", " ")
        summary = f"{item.category or '模板'} · {content[:30]}"
    type_name = "campaign" if isinstance(item, Campaign) else "member" if isinstance(item, Member) else "template"
    return {
        "id": item.id,
        "type": type_name,
        "name": name,
        "phone": phone,
        "deleted_at": fmt(item.deleted_at),
        "summary": summary,
    }


@router.get("/recycle")
def list_recycle(
    type: str = "campaign",
    page: int = 1,
    size: int = 20,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    model = _model_of(type)
    query = select(model).where(
        model.enterprise_id == enterprise.id, model.deleted_at.is_not(None)
    )
    items, total, page, size = paginate(
        query.order_by(model.deleted_at.desc(), model.id.desc()), page, size, db
    )
    return {"items": [_recycle_row(i) for i in items], "total": total, "page": page, "size": size}


@router.post("/recycle/{type}/{item_id}/restore")
def restore_recycle(
    type: str,
    item_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    model = _model_of(type)
    item = db.get(model, item_id)
    if not item or item.enterprise_id != enterprise.id or not item.deleted_at:
        raise HTTPException(status_code=404, detail="记录不存在或不在回收站中")
    row = _recycle_row(item)
    item.deleted_at = None
    log(
        db,
        user,
        "恢复回收站记录",
        target=f"{TYPE_LABELS[type]}：{row['name']}",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {"message": "已恢复"}


@router.delete("/recycle/{type}/{item_id}")
def purge_recycle(
    type: str,
    item_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """彻底删除：物理清除记录，任务同时清除其发送明细。"""
    user, enterprise = ctx
    model = _model_of(type)
    item = db.get(model, item_id)
    if not item or item.enterprise_id != enterprise.id or not item.deleted_at:
        raise HTTPException(status_code=404, detail="记录不存在或不在回收站中")
    row = _recycle_row(item)
    if type == "campaign":
        db.query(SmsMessage).filter(SmsMessage.campaign_id == item.id).delete()
    db.delete(item)
    log(
        db,
        user,
        "彻底删除回收站记录",
        target=f"{TYPE_LABELS[type]}：{row['name']}",
        detail="回收站彻底删除，不可恢复",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {"message": "已彻底删除"}

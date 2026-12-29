"""会员自动标签规则接口：规则维护与手动执行。"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_enterprise_context, log
from ..models import Enterprise, TagRule, User
from ..schemas import TagRuleIn
from ..services.members import ACTIVITY_LABELS
from ..services.tag_rules import (
    RESERVED_TAGS,
    apply_rule,
    has_condition,
    normalize_conditions,
)

router = APIRouter(prefix="/api/console", tags=["企业-会员标签规则"])


def condition_summary(cond: dict) -> str:
    """条件摘要：列表页直接展示，避免前端重复拼接。"""
    parts = []
    if cond["activity"]:
        parts.append("活跃度 " + "/".join(ACTIVITY_LABELS[a] for a in cond["activity"]))
    if cond["levels"]:
        parts.append("等级 " + "/".join(cond["levels"]))
    if cond["min_sent"]:
        parts.append(f"近 30 天发送 ≥ {cond['min_sent']} 条")
    if cond["min_cost"]:
        parts.append(f"近 30 天消费 ≥ {cond['min_cost'] / 100:.2f} 元")
    if cond["has_inbound"] is not None:
        parts.append("近 30 天有上行回复" if cond["has_inbound"] else "近 30 天无上行回复")
    return "；".join(parts)


def tag_rule_dict(item: TagRule) -> dict:
    conditions = normalize_conditions(item.conditions)
    return {
        "id": item.id,
        "name": item.name,
        "tag": item.tag,
        "conditions": conditions,
        "condition_summary": condition_summary(conditions),
        "enabled": bool(item.enabled),
        "matched_count": item.matched_count or 0,
        "last_run_at": item.last_run_at.strftime("%Y-%m-%d %H:%M") if item.last_run_at else None,
        "created_at": item.created_at.strftime("%Y-%m-%d %H:%M") if item.created_at else None,
    }


def _clean(payload: TagRuleIn) -> tuple[str, str, dict]:
    """校验并整理入参：名称/标签必填，标签不能与系统保留标签冲突。"""
    name = (payload.name or "").strip()
    tag = (payload.tag or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="请填写规则名称")
    if not tag:
        raise HTTPException(status_code=400, detail="请填写要追加的标签")
    if len(name) > 60:
        raise HTTPException(status_code=400, detail="规则名称不能超过 60 个字符")
    if len(tag) > 30:
        raise HTTPException(status_code=400, detail="标签不能超过 30 个字符")
    if tag in RESERVED_TAGS:
        raise HTTPException(status_code=400, detail=f"「{tag}」是系统保留标签，请换一个标签名")
    conditions = normalize_conditions(payload.conditions)
    if not has_condition(conditions):
        raise HTTPException(status_code=400, detail="请至少选择一个筛选条件")
    return name, tag, conditions


def _get_rule(db: Session, enterprise_id: int, rule_id: int) -> TagRule:
    item = db.get(TagRule, rule_id)
    if not item or item.enterprise_id != enterprise_id:
        raise HTTPException(status_code=404, detail="标签规则不存在")
    return item


@router.get("/tag-rules")
def list_tag_rules(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    items = db.scalars(
        select(TagRule)
        .where(TagRule.enterprise_id == enterprise.id)
        .order_by(TagRule.id.desc())
    ).all()
    return {"items": [tag_rule_dict(item) for item in items]}


@router.post("/tag-rules")
def create_tag_rule(
    payload: TagRuleIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    name, tag, conditions = _clean(payload)
    # 同名标签允许复用：规则只是给会员追加已有标签，不新建标签体系
    item = TagRule(
        enterprise_id=enterprise.id,
        name=name,
        tag=tag,
        conditions=conditions,
        enabled=payload.enabled,
    )
    db.add(item)
    log(db, user, "新建会员标签规则", target=item.name, detail=f"标签 {tag}", enterprise_id=enterprise.id)
    db.commit()
    return tag_rule_dict(item)


@router.put("/tag-rules/{rule_id}")
def update_tag_rule(
    rule_id: int,
    payload: TagRuleIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = _get_rule(db, enterprise.id, rule_id)
    name, tag, conditions = _clean(payload)
    item.name = name
    item.tag = tag
    item.conditions = conditions
    item.enabled = payload.enabled
    log(db, user, "修改会员标签规则", target=item.name, detail=f"标签 {tag}", enterprise_id=enterprise.id)
    db.commit()
    return tag_rule_dict(item)


@router.delete("/tag-rules/{rule_id}")
def delete_tag_rule(
    rule_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = _get_rule(db, enterprise.id, rule_id)
    # 仅删除规则，已打上的标签保留，避免误删人工标签
    db.delete(item)
    log(db, user, "删除会员标签规则", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}


@router.post("/tag-rules/{rule_id}/apply")
def apply_tag_rule(
    rule_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = _get_rule(db, enterprise.id, rule_id)
    result = apply_rule(db, item)
    log(
        db,
        user,
        "执行会员标签规则",
        target=item.name,
        detail=f"命中 {result['matched']} 位会员，新增标签 {result['tagged']} 位",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {
        "rule_id": item.id,
        "tag": item.tag,
        "matched": result["matched"],
        "tagged": result["tagged"],
        "last_run_at": tag_rule_dict(item)["last_run_at"],
    }


@router.post("/tag-rules/apply-all")
def apply_all_tag_rules(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """执行全部启用规则，返回汇总结果；单条失败不影响其他规则。"""
    user, enterprise = ctx
    items = db.scalars(
        select(TagRule).where(TagRule.enterprise_id == enterprise.id, TagRule.enabled.is_(True))
    ).all()
    details = []
    matched_total = tagged_total = 0
    for item in items:
        try:
            result = apply_rule(db, item)
            log(
                db,
                user,
                "批量执行会员标签规则",
                target=item.name,
                detail=f"命中 {result['matched']} 位会员，新增标签 {result['tagged']} 位",
                enterprise_id=enterprise.id,
            )
            db.commit()
        except Exception:  # noqa: BLE001  单条规则失败不影响其他规则
            db.rollback()
            details.append({"rule_id": item.id, "name": item.name, "failed": True})
            continue
        matched_total += result["matched"]
        tagged_total += result["tagged"]
        details.append(
            {
                "rule_id": item.id,
                "name": item.name,
                "tag": item.tag,
                "matched": result["matched"],
                "tagged": result["tagged"],
            }
        )
    return {
        "rules": len(items),
        "matched": matched_total,
        "tagged": tagged_total,
        "items": details,
    }

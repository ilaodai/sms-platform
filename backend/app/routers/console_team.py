from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import block_impersonation, get_enterprise_context, log
from ..models import Enterprise, Member, MemberGroup, User
from ..schemas import TeamUserIn
from ..security import hash_password, validate_password
from ..serializers import user_dict

router = APIRouter(prefix="/api/console", tags=["企业-团队"])

ALLOWED_ROLES = {"operator", "finance", "viewer"}


def _require_owner(user: User) -> None:
    if user.sub_role != "owner":
        raise HTTPException(status_code=403, detail="仅企业主账号可管理子账号")


def _check_role(role: str) -> str:
    if role not in ALLOWED_ROLES:
        raise HTTPException(status_code=400, detail="角色不合法，仅支持运营、财务、只读")
    return role


def _check_scope(
    db: Session, enterprise_id: int, group_ids: list[int] | None, tags: list[str] | None
) -> tuple[list[int], list[str]]:
    """校验并归一化数据范围：分组必须属于本企业，标签去空去重。"""
    normalized_groups: list[int] = []
    for value in group_ids or []:
        group_id = int(value)
        if group_id in normalized_groups:
            continue
        group = db.get(MemberGroup, group_id)
        if not group or group.enterprise_id != enterprise_id:
            raise HTTPException(status_code=400, detail="数据范围中的会员分组不存在")
        normalized_groups.append(group_id)
    normalized_tags: list[str] = []
    for value in tags or []:
        tag = str(value).strip()[:30]
        if tag and tag not in normalized_tags:
            normalized_tags.append(tag)
    return normalized_groups, normalized_tags


@router.get("/team")
def list_team(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    items = db.scalars(select(User).where(User.enterprise_id == enterprise.id).order_by(User.id)).all()
    return [user_dict(i) for i in items]


@router.get("/team/scope-options")
def team_scope_options(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """子账号数据范围可选项：本企业会员分组与会员标签。"""
    _, enterprise = ctx
    groups = db.scalars(
        select(MemberGroup).where(MemberGroup.enterprise_id == enterprise.id).order_by(MemberGroup.id)
    ).all()
    counter: dict[str, int] = {}
    for tags in db.scalars(
        select(Member.tags).where(Member.enterprise_id == enterprise.id, Member.deleted_at.is_(None))
    ).all():
        for tag in tags or []:
            counter[tag] = counter.get(tag, 0) + 1
    return {
        "groups": [{"id": group.id, "name": group.name} for group in groups],
        "tags": [{"tag": key, "count": value} for key, value in sorted(counter.items(), key=lambda x: -x[1])],
    }


@router.post("/team")
def create_team_user(
    payload: TeamUserIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    _require_owner(user)
    error = validate_password(payload.password)
    if error:
        raise HTTPException(status_code=400, detail=error)
    if db.scalar(select(User).where(User.username == payload.username.strip())):
        raise HTTPException(status_code=400, detail="登录账号已存在")
    scope_group_ids, scope_tags = _check_scope(
        db, enterprise.id, payload.scope_group_ids, payload.scope_tags
    )
    member = User(
        username=payload.username.strip(),
        password_hash=hash_password(payload.password),
        name=payload.name or payload.username,
        phone=payload.phone,
        role="enterprise",
        sub_role=_check_role(payload.role),
        enterprise_id=enterprise.id,
        scope_group_ids=scope_group_ids,
        scope_tags=scope_tags,
    )
    db.add(member)
    log(db, user, "新增企业子账号", target=member.username, enterprise_id=enterprise.id)
    db.commit()
    return user_dict(member)


@router.put("/team/{user_id}")
def update_team_user(
    user_id: int,
    payload: TeamUserIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    _require_owner(user)
    target = db.get(User, user_id)
    if not target or target.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="子账号不存在")
    if target.sub_role == "owner":
        raise HTTPException(status_code=400, detail="不能修改企业主账号")
    target.name = payload.name or target.name
    target.phone = payload.phone
    target.status = payload.status
    target.sub_role = _check_role(payload.role)
    # 数据范围按字段是否传入更新，未传的字段保持原值（兼容只改状态等部分更新）
    if "scope_group_ids" in payload.model_fields_set:
        target.scope_group_ids, _ = _check_scope(db, enterprise.id, payload.scope_group_ids, [])
    if "scope_tags" in payload.model_fields_set:
        _, target.scope_tags = _check_scope(db, enterprise.id, [], payload.scope_tags)
    if payload.password:
        error = validate_password(payload.password)
        if error:
            raise HTTPException(status_code=400, detail=error)
        target.password_hash = hash_password(payload.password)
        # 重置密码后让该子账号的旧登录状态立即失效
        target.token_version = (target.token_version or 0) + 1
    if payload.status != "active":
        target.token_version = (target.token_version or 0) + 1
    log(db, user, "修改企业子账号", target=target.username, enterprise_id=enterprise.id)
    db.commit()
    return user_dict(target)


@router.post("/team/{user_id}/force-logout")
def force_logout_team_user(
    user_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    _require_owner(user)
    target = db.get(User, user_id)
    if not target or target.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="子账号不存在")
    if target.sub_role == "owner":
        raise HTTPException(status_code=400, detail="不能强制下线企业主账号")
    target.token_version = (target.token_version or 0) + 1
    log(db, user, "强制子账号下线", target=target.username, enterprise_id=enterprise.id)
    db.commit()
    return {"message": "该子账号已被强制下线"}


@router.delete("/team/{user_id}")
def delete_team_user(
    user_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
    _: None = Depends(block_impersonation),
):
    user, enterprise = ctx
    _require_owner(user)
    target = db.get(User, user_id)
    if not target or target.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="子账号不存在")
    if target.sub_role == "owner":
        raise HTTPException(status_code=400, detail="不能删除企业主账号")
    db.delete(target)
    log(db, user, "删除企业子账号", target=target.username, enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}

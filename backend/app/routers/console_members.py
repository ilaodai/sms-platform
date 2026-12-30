import io
import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import Text, and_, cast, func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import block_impersonation, get_enterprise_context, log
from ..models import Enterprise, Member, MemberGroup, User
from ..schemas import (
    BatchDeleteIn,
    GroupIn,
    MemberGroupMoveIn,
    MemberIn,
    MemberLevelIn,
    MemberTagsIn,
    TagRenameIn,
)
from ..serializers import group_dict, member_dict
from ..services.importer import parse_import_file
from ..services.members import (
    ACTIVITY_LABELS,
    MEMBER_LEVELS,
    activity_dict,
    apply_activity_filter,
    last_active_map,
    member_segments,
)
from ..services.scope import apply_member_scope, member_scope_clause
from ..utils import is_valid_phone, normalize_phone, paginate

router = APIRouter(prefix="/api/console", tags=["企业-会员"])


def _ensure_group(db: Session, enterprise_id: int, group_id: int | None) -> None:
    if group_id is None:
        return
    group = db.get(MemberGroup, group_id)
    if not group or group.enterprise_id != enterprise_id:
        raise HTTPException(status_code=400, detail="会员分组不存在")


def _trim(value: str, limit: int) -> str:
    """按列宽截断：会员资料来自人工输入，超长内容在 MySQL 下会直接写库失败。"""
    return (value or "")[:limit]


@router.get("/members")
def list_members(
    page: int = 1,
    size: int = 20,
    keyword: str = "",
    group_id: int | None = None,
    tag: str = "",
    status: str = "",
    level: str = "",
    activity: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    query = select(Member).where(Member.enterprise_id == enterprise.id, Member.deleted_at.is_(None))
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.where(or_(Member.name.like(like), Member.phone.like(like), Member.remark.like(like)))
    if group_id == 0:
        query = query.where(Member.group_id.is_(None))
    elif group_id:
        query = query.where(Member.group_id == group_id)
    if status:
        query = query.where(Member.status == status)
    if tag:
        # 标签以 JSON 存储，中文可能被转义为 \uXXXX，两种编码都要匹配。
        # JSON 列在 PostgreSQL 下不能直接 LIKE，先 CAST 成 TEXT（SQLite 下也是同一语义）
        tags_text = cast(Member.tags, Text)
        escaped = json.dumps(tag, ensure_ascii=True)[1:-1]
        raw = json.dumps(tag, ensure_ascii=False)[1:-1]
        query = query.where(
            or_(tags_text.like(f'%{escaped}%'), tags_text.like(f'%{raw}%'))
        )
    if level:
        query = query.where(Member.level == level)
    if activity:
        query = apply_activity_filter(query, enterprise.id, [activity])
    # 子账号数据范围：仅返回可见分组/标签内的会员
    query = apply_member_scope(query, user)
    query = query.order_by(Member.id.desc())
    items, total, page, size = paginate(query, page, size, db)

    groups = {g.id: g.name for g in db.scalars(select(MemberGroup).where(MemberGroup.enterprise_id == enterprise.id))}
    active_map = last_active_map(db, enterprise.id, [item.phone for item in items])
    data = []
    for item in items:
        row = member_dict(item)
        row["group_name"] = groups.get(item.group_id, "")
        row.update(activity_dict(active_map.get(item.phone)))
        data.append(row)
    return {"items": data, "total": total, "page": page, "size": size}


@router.get("/members/segments")
def member_segment_stats(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """页面顶部统计卡：各等级/活跃度人数、近 30 天新增与流失总数。"""
    user, enterprise = ctx
    data = member_segments(db, enterprise.id, member_scope_clause(user))
    data["all_levels"] = MEMBER_LEVELS
    data["all_activities"] = [{"name": label, "value": value} for value, label in ACTIVITY_LABELS.items()]
    return data


@router.post("/members")
def create_member(
    payload: MemberIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    phone = normalize_phone(payload.phone)
    if not is_valid_phone(phone):
        raise HTTPException(status_code=400, detail="手机号格式不正确")
    if db.scalar(
        select(Member).where(
            Member.enterprise_id == enterprise.id, Member.phone == phone, Member.deleted_at.is_(None)
        )
    ):
        raise HTTPException(status_code=400, detail="该手机号已存在")
    _ensure_group(db, enterprise.id, payload.group_id)
    member = Member(
        enterprise_id=enterprise.id,
        name=_trim(payload.name, 50),
        phone=phone,
        gender=_trim(payload.gender, 10),
        birthday=_trim(payload.birthday, 20),
        tags=payload.tags,
        group_id=payload.group_id,
        level=(payload.level or "普通会员").strip()[:20],
        remark=_trim(payload.remark, 200),
        extra=payload.extra,
        source="manual",
    )
    db.add(member)
    log(db, user, "新增会员", target=phone, enterprise_id=enterprise.id)
    db.commit()
    return member_dict(member)


@router.put("/members/{member_id}")
def update_member(
    member_id: int,
    payload: MemberIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    member = db.get(Member, member_id)
    if not member or member.enterprise_id != enterprise.id or member.deleted_at:
        raise HTTPException(status_code=404, detail="会员不存在")
    phone = normalize_phone(payload.phone)
    if not is_valid_phone(phone):
        raise HTTPException(status_code=400, detail="手机号格式不正确")
    exists = db.scalar(
        select(Member).where(
            Member.enterprise_id == enterprise.id,
            Member.phone == phone,
            Member.id != member.id,
            Member.deleted_at.is_(None),
        )
    )
    if exists:
        raise HTTPException(status_code=400, detail="该手机号已被其他会员使用")
    _ensure_group(db, enterprise.id, payload.group_id)
    member.name = _trim(payload.name, 50)
    member.phone = phone
    member.gender = _trim(payload.gender, 10)
    member.birthday = _trim(payload.birthday, 20)
    member.tags = payload.tags
    member.group_id = payload.group_id
    member.level = (payload.level or "普通会员").strip()[:20]
    member.remark = _trim(payload.remark, 200)
    member.extra = payload.extra
    log(db, user, "修改会员资料", target=phone, enterprise_id=enterprise.id)
    db.commit()
    return member_dict(member)


@router.delete("/members/{member_id}")
def delete_member(
    member_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
    _: None = Depends(block_impersonation),
):
    user, enterprise = ctx
    member = db.get(Member, member_id)
    if not member or member.enterprise_id != enterprise.id or member.deleted_at:
        raise HTTPException(status_code=404, detail="会员不存在")
    # 软删除：移入回收站，可恢复
    member.deleted_at = now()
    log(db, user, "删除会员", target=member.phone, detail="已移入回收站", enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}


@router.post("/members/batch-delete")
def batch_delete(
    payload: BatchDeleteIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
    _: None = Depends(block_impersonation),
):
    user, enterprise = ctx
    if not payload.ids:
        return {"deleted": 0}
    # 仅删除可见范围内的会员，范围外的 id 直接忽略
    items = db.scalars(
        apply_member_scope(
            select(Member).where(
                Member.enterprise_id == enterprise.id,
                Member.id.in_(payload.ids),
                Member.deleted_at.is_(None),
            ),
            user,
        )
    ).all()
    for item in items:
        # 软删除：批量移入回收站
        item.deleted_at = now()
    log(db, user, "批量删除会员", detail=f"共 {len(items)} 条，已移入回收站", enterprise_id=enterprise.id)
    db.commit()
    return {"deleted": len(items)}


@router.post("/members/batch-group")
def batch_move_group(
    payload: MemberGroupMoveIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    if not payload.ids:
        return {"updated": 0}
    _ensure_group(db, enterprise.id, payload.group_id)
    # 仅移动可见范围内的会员，避免子账号借批量接口改动范围外数据
    items = db.scalars(
        apply_member_scope(
            select(Member).where(
                Member.enterprise_id == enterprise.id,
                Member.id.in_(payload.ids),
                Member.deleted_at.is_(None),
            ),
            user,
        )
    ).all()
    for member in items:
        member.group_id = payload.group_id
    target = "未分组"
    if payload.group_id:
        group = db.get(MemberGroup, payload.group_id)
        target = group.name if group else ""
    log(
        db,
        user,
        "批量移动会员分组",
        target=target,
        detail=f"共 {len(items)} 位会员",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {"updated": len(items)}


@router.post("/members/batch-level")
def batch_set_level(
    payload: MemberLevelIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """批量设置会员等级，用于分层运营。"""
    user, enterprise = ctx
    level = (payload.level or "").strip()[:20]
    if not level:
        raise HTTPException(status_code=400, detail="请选择会员等级")
    if not payload.ids:
        return {"updated": 0}
    items = db.scalars(
        apply_member_scope(
            select(Member).where(
                Member.enterprise_id == enterprise.id,
                Member.id.in_(payload.ids),
                Member.deleted_at.is_(None),
            ),
            user,
        )
    ).all()
    for member in items:
        member.level = level
    log(
        db,
        user,
        "批量设置会员等级",
        target=level,
        detail=f"共 {len(items)} 位会员",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {"updated": len(items)}


@router.post("/members/import")
async def import_members(
    file: UploadFile = File(...),
    group_id: int | None = Form(None),
    duplicate_strategy: str = Form("skip"),
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="文件不能超过 10MB")
    if duplicate_strategy not in ("skip", "update", "import"):
        raise HTTPException(status_code=400, detail="重复号码策略不合法")
    _ensure_group(db, enterprise.id, group_id)
    try:
        rows, errors = parse_import_file(content, file.filename or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    existing = {
        member.phone: member
        for member in db.scalars(
            select(Member).where(Member.enterprise_id == enterprise.id, Member.deleted_at.is_(None))
        ).all()
    }
    imported = updated = duplicated = 0
    for row in rows:
        existed = existing.get(row["phone"])
        if existed:
            duplicated += 1
            if duplicate_strategy == "skip":
                continue
            if duplicate_strategy == "update":
                # 覆盖更新：仅用文件中的非空字段覆盖，避免清空已有资料
                existed.name = row["name"] or existed.name
                existed.gender = row["gender"] or existed.gender
                existed.birthday = row["birthday"] or existed.birthday
                existed.tags = row["tags"] or existed.tags
                existed.remark = row["remark"] or existed.remark
                existed.extra = row["extra"] or existed.extra
                if group_id:
                    existed.group_id = group_id
                updated += 1
                continue
        member = Member(
            enterprise_id=enterprise.id,
            group_id=group_id,
            name=row["name"],
            phone=row["phone"],
            gender=row["gender"],
            birthday=row["birthday"],
            tags=row["tags"],
            remark=row["remark"],
            extra=row["extra"],
            source="import",
        )
        db.add(member)
        existing[row["phone"]] = member
        imported += 1
    log(db, user, "导入会员资料", detail=f"文件 {file.filename}，导入 {imported} 条，更新 {updated} 条", enterprise_id=enterprise.id)
    db.commit()
    return {
        "total": len(rows) + len(errors),
        "valid": len(rows),
        "imported": imported,
        "updated": updated,
        "duplicated": duplicated,
        "invalid": len(errors),
        "errors": errors[:50],
    }


@router.get("/members/template")
def download_template(ctx: tuple[User, Enterprise] = Depends(get_enterprise_context)):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "会员导入模板"
    headers = ["姓名", "手机号", "性别", "生日", "标签", "备注", "会员等级"]
    sheet.append(headers)
    fill = PatternFill("solid", fgColor="EAF3FF")
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.fill = fill
    sheet.append(["张三", "13800001111", "男", "1990-05-12", "VIP,老客户", "示例数据，导入前请删除", "黄金会员"])
    widths = [12, 16, 10, 14, 20, 26, 14]
    for index, width in enumerate(widths):
        sheet.column_dimensions[chr(65 + index)].width = width
    stream = io.BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=member_import_template.xlsx"},
    )


@router.get("/members/export")
def export_members(
    keyword: str = "",
    group_id: int | None = None,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    query = select(Member).where(Member.enterprise_id == enterprise.id, Member.deleted_at.is_(None))
    if keyword:
        like = f"%{keyword}%"
        query = query.where(or_(Member.name.like(like), Member.phone.like(like)))
    if group_id:
        query = query.where(Member.group_id == group_id)
    # 导出同样受子账号数据范围限制，避免绕过列表直接导出全部会员
    query = apply_member_scope(query, user)
    items = db.scalars(query.order_by(Member.id.desc())).all()
    groups = {g.id: g.name for g in db.scalars(select(MemberGroup).where(MemberGroup.enterprise_id == enterprise.id))}

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "会员资料"
    sheet.append(["姓名", "手机号", "性别", "生日", "分组", "标签", "备注", "来源", "创建时间"])
    for item in items:
        sheet.append(
            [
                item.name,
                item.phone,
                item.gender,
                item.birthday,
                groups.get(item.group_id, ""),
                "、".join(item.tags or []),
                item.remark,
                item.source,
                item.created_at.strftime("%Y-%m-%d %H:%M") if item.created_at else "",
            ]
        )
    for index in range(1, 10):
        sheet.column_dimensions[chr(64 + index)].width = 18
    stream = io.BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=members.xlsx"},
    )


@router.get("/members/tags")
def list_tags(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    counter: dict[str, int] = {}
    for member in db.scalars(
        select(Member).where(Member.enterprise_id == enterprise.id, Member.deleted_at.is_(None))
    ).all():
        for tag in member.tags or []:
            counter[tag] = counter.get(tag, 0) + 1
    return [{"tag": k, "count": v} for k, v in sorted(counter.items(), key=lambda x: -x[1])]


@router.put("/member-tags/rename")
def rename_tag(
    payload: TagRenameIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    old, new = payload.old.strip(), payload.new.strip()
    if not old or not new:
        raise HTTPException(status_code=400, detail="标签名称不能为空")
    if old == new:
        return {"updated": 0}
    updated = 0
    for member in db.scalars(
        select(Member).where(Member.enterprise_id == enterprise.id, Member.deleted_at.is_(None))
    ).all():
        tags = list(member.tags or [])
        if old not in tags:
            continue
        replaced: list[str] = []
        for tag in tags:
            value = new if tag == old else tag
            if value not in replaced:
                replaced.append(value)
        member.tags = replaced
        updated += 1
    log(db, user, "重命名会员标签", target=f"{old} → {new}", detail=f"影响 {updated} 位会员", enterprise_id=enterprise.id)
    db.commit()
    return {"updated": updated}


@router.delete("/member-tags")
def delete_tag(
    tag: str,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    name = tag.strip()
    if not name:
        raise HTTPException(status_code=400, detail="请指定要删除的标签")
    updated = 0
    for member in db.scalars(
        select(Member).where(Member.enterprise_id == enterprise.id, Member.deleted_at.is_(None))
    ).all():
        tags = list(member.tags or [])
        if name not in tags:
            continue
        member.tags = [t for t in tags if t != name]
        updated += 1
    log(db, user, "删除会员标签", target=name, detail=f"影响 {updated} 位会员", enterprise_id=enterprise.id)
    db.commit()
    return {"updated": updated}


@router.post("/member-tags/batch")
def batch_tags(
    payload: MemberTagsIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    if not payload.ids:
        return {"updated": 0}
    add = [t.strip() for t in payload.add if t.strip()]
    remove = {t.strip() for t in payload.remove if t.strip()}
    items = db.scalars(
        apply_member_scope(
            select(Member).where(
                Member.enterprise_id == enterprise.id,
                Member.id.in_(payload.ids),
                Member.deleted_at.is_(None),
            ),
            user,
        )
    ).all()
    for member in items:
        tags = [t for t in (member.tags or []) if t not in remove]
        for tag in add:
            if tag not in tags:
                tags.append(tag)
        member.tags = tags
    log(
        db,
        user,
        "批量调整会员标签",
        detail=f"共 {len(items)} 位会员，新增 {len(add)} 个标签，移除 {len(remove)} 个标签",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {"updated": len(items)}


@router.get("/member-groups")
def list_groups(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    rows = db.execute(
        select(MemberGroup, func.count(Member.id))
        .outerjoin(
            Member, and_(Member.group_id == MemberGroup.id, Member.deleted_at.is_(None))
        )
        .where(MemberGroup.enterprise_id == enterprise.id)
        .group_by(MemberGroup.id)
        .order_by(MemberGroup.id)
    ).all()
    total = db.scalar(
        select(func.count(Member.id)).where(
            Member.enterprise_id == enterprise.id, Member.deleted_at.is_(None)
        )
    )
    ungrouped = db.scalar(
        select(func.count(Member.id)).where(
            Member.enterprise_id == enterprise.id,
            Member.group_id.is_(None),
            Member.deleted_at.is_(None),
        )
    )
    data = [group_dict(group, count) for group, count in rows]
    return {
        "items": data,
        "total_members": total or 0,
        "ungrouped": ungrouped or 0,
    }


@router.post("/member-groups")
def create_group(
    payload: GroupIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="分组名称不能为空")
    group = MemberGroup(enterprise_id=enterprise.id, name=payload.name.strip(), remark=payload.remark)
    db.add(group)
    log(db, user, "新建会员分组", target=group.name, enterprise_id=enterprise.id)
    db.commit()
    return group_dict(group)


@router.put("/member-groups/{group_id}")
def update_group(
    group_id: int,
    payload: GroupIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    group = db.get(MemberGroup, group_id)
    if not group or group.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="分组不存在")
    group.name = payload.name.strip()
    group.remark = payload.remark
    log(db, user, "修改会员分组", target=group.name, enterprise_id=enterprise.id)
    db.commit()
    return group_dict(group)


@router.delete("/member-groups/{group_id}")
def delete_group(
    group_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    group = db.get(MemberGroup, group_id)
    if not group or group.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="分组不存在")
    db.query(Member).filter(
        Member.enterprise_id == enterprise.id,
        Member.group_id == group_id,
        Member.deleted_at.is_(None),
    ).update({Member.group_id: None})
    db.delete(group)
    log(db, user, "删除会员分组", target=group.name, enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}

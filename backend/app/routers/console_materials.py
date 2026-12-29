"""素材库接口：文案片段、链接与图片的统一维护，供群发内容快速插入。

图片存放在 backend/data/materials/{enterprise_id}/ 下，数据库只保存相对路径，
读取时按 enterprise_id 归属校验并限制在素材目录内，避免路径穿越。
"""

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import BASE_DIR
from ..db import get_db, now
from ..deps import get_enterprise_context, log
from ..models import Enterprise, Material, User
from ..schemas import MaterialIn
from ..utils import paginate

router = APIRouter(prefix="/api/console", tags=["企业-素材库"])

MATERIAL_DIR = BASE_DIR / "data" / "materials"
MAX_IMAGE_BYTES = 2 * 1024 * 1024
# 仅允许图片类素材，扩展名与 Content-Type 双向兜底
EXT_BY_CONTENT_TYPE = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
}
ALLOWED_EXTS = set(EXT_BY_CONTENT_TYPE.values())
MEDIA_BY_EXT = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "webp": "image/webp",
}
TYPE_LABELS = {"text": "文案", "link": "链接", "image": "图片"}


def material_dict(item: Material) -> dict:
    data = {
        "id": item.id,
        "type": item.type,
        "name": item.name,
        "content": item.content,
        "size_bytes": item.size_bytes or 0,
        "created_by": item.created_by,
        "created_at": item.created_at.strftime("%Y-%m-%d %H:%M") if item.created_at else None,
    }
    # 图片额外返回可访问地址，前端以带鉴权的请求读取后渲染缩略图
    data["url"] = f"/api/console/materials/{item.id}/file" if item.type == "image" else ""
    return data


def _get_material(db: Session, enterprise_id: int, material_id: int) -> Material:
    item = db.get(Material, material_id)
    if not item or item.enterprise_id != enterprise_id or item.deleted_at:
        raise HTTPException(status_code=404, detail="素材不存在")
    return item


def _clean_name(raw: str) -> str:
    name = (raw or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="请填写素材名称")
    if len(name) > 60:
        raise HTTPException(status_code=400, detail="素材名称不能超过 60 个字符")
    return name


@router.get("/materials")
def list_materials(
    page: int = 1,
    size: int = 24,
    material_type: str = Query("", alias="type"),
    keyword: str = "",
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(Material).where(
        Material.enterprise_id == enterprise.id, Material.deleted_at.is_(None)
    )
    if material_type:
        if material_type not in TYPE_LABELS:
            raise HTTPException(status_code=400, detail="素材类型不合法")
        query = query.where(Material.type == material_type)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.where(or_(Material.name.like(like), Material.content.like(like)))
    items, total, page, size = paginate(query.order_by(Material.id.desc()), page, size, db)
    return {"items": [material_dict(i) for i in items], "total": total, "page": page, "size": size}


@router.post("/materials/text")
def create_text_material(
    payload: MaterialIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    name = _clean_name(payload.name)
    content = (payload.content or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="请填写文案内容")
    item = Material(
        enterprise_id=enterprise.id,
        type="text",
        name=name,
        content=content,
        created_by=user.username,
    )
    db.add(item)
    log(db, user, "新建文案素材", target=name, enterprise_id=enterprise.id)
    db.commit()
    return material_dict(item)


@router.post("/materials/link")
def create_link_material(
    payload: MaterialIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    name = _clean_name(payload.name)
    content = (payload.content or "").strip()
    if not content.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="链接需以 http:// 或 https:// 开头")
    if len(content) > 500:
        raise HTTPException(status_code=400, detail="链接过长")
    item = Material(
        enterprise_id=enterprise.id,
        type="link",
        name=name,
        content=content,
        created_by=user.username,
    )
    db.add(item)
    log(db, user, "新建链接素材", target=name, enterprise_id=enterprise.id)
    db.commit()
    return material_dict(item)


@router.post("/materials/image")
async def create_image_material(
    file: UploadFile = File(...),
    name: str = Form(""),
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    filename = (file.filename or "").strip()
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext == "jpeg":
        ext = "jpg"
    if ext not in ALLOWED_EXTS:
        ext = EXT_BY_CONTENT_TYPE.get((file.content_type or "").lower(), "")
    if ext not in ALLOWED_EXTS:
        raise HTTPException(status_code=400, detail="仅支持 jpg、png、gif、webp 格式的图片")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=400, detail="图片不能超过 2MB")

    # 企业目录隔离：同一企业的图片统一落在 data/materials/{enterprise_id}/ 下
    folder = MATERIAL_DIR / str(enterprise.id)
    folder.mkdir(parents=True, exist_ok=True)
    stored = f"{uuid.uuid4().hex}.{ext}"
    (folder / stored).write_bytes(data)

    display_name = (name or Path(filename).stem or "图片素材").strip()[:60]
    item = Material(
        enterprise_id=enterprise.id,
        type="image",
        name=display_name,
        content=f"{enterprise.id}/{stored}",
        size_bytes=len(data),
        created_by=user.username,
    )
    db.add(item)
    log(
        db,
        user,
        "上传图片素材",
        target=display_name,
        detail=f"{stored}（{len(data)} 字节）",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return material_dict(item)


@router.get("/materials/{material_id}/file")
def get_material_file(
    material_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    item = _get_material(db, enterprise.id, material_id)
    if item.type != "image":
        raise HTTPException(status_code=404, detail="素材不是图片")
    # 相对路径拼接后必须落在素材根目录内，防止 ../ 之类的路径穿越
    root = MATERIAL_DIR.resolve()
    path = (MATERIAL_DIR / item.content).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(status_code=404, detail="图片文件不存在")
    media_type = MEDIA_BY_EXT.get(path.suffix.lower().lstrip("."), "application/octet-stream")
    return FileResponse(path, media_type=media_type)


@router.put("/materials/{material_id}")
def update_material(
    material_id: int,
    payload: MaterialIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = _get_material(db, enterprise.id, material_id)
    item.name = _clean_name(payload.name)
    # 图片的内容是磁盘路径，只允许改名，避免破坏文件引用
    if item.type != "image":
        content = (payload.content or "").strip()
        if not content:
            raise HTTPException(status_code=400, detail="请填写素材内容")
        if item.type == "link" and not content.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="链接需以 http:// 或 https:// 开头")
        if item.type == "link" and len(content) > 500:
            raise HTTPException(status_code=400, detail="链接过长")
        item.content = content
    log(
        db,
        user,
        "修改素材",
        target=item.name,
        detail=TYPE_LABELS.get(item.type, item.type),
        enterprise_id=enterprise.id,
    )
    db.commit()
    return material_dict(item)


@router.delete("/materials/{material_id}")
def delete_material(
    material_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = _get_material(db, enterprise.id, material_id)
    # 软删除：列表不再展示，图片文件保留在磁盘上便于追溯
    item.deleted_at = now()
    log(
        db,
        user,
        "删除素材",
        target=item.name,
        detail=f"{TYPE_LABELS.get(item.type, item.type)}已移入回收站",
        enterprise_id=enterprise.id,
    )
    db.commit()
    return {"message": "已删除"}

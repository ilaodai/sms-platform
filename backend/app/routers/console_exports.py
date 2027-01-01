import logging
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_enterprise_context, log
from ..models import Enterprise, ExportTask, User
from ..schemas import ExportIn
from ..services import exports as export_service
from ..services.exports import KIND_LABELS
from ..services.storage import StorageError, StorageMissing
from ..utils import paginate

router = APIRouter(prefix="/api/console", tags=["企业-导出中心"])
logger = logging.getLogger("sms.exports.http")

MEDIA_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def task_dict(item: ExportTask) -> dict:
    return {
        "id": item.id,
        "kind": item.kind,
        "kind_label": KIND_LABELS.get(item.kind, item.kind),
        "params": item.params or {},
        "status": item.status,
        "rows": item.rows,
        "error": item.error,
        "creator": item.creator,
        "created_at": item.created_at.strftime("%Y-%m-%d %H:%M") if item.created_at else None,
        "finished_at": item.finished_at.strftime("%Y-%m-%d %H:%M") if item.finished_at else None,
    }


@router.post("/exports")
def create_export(
    payload: ExportIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    if payload.kind not in KIND_LABELS:
        raise HTTPException(status_code=400, detail="导出类型不支持")
    task = ExportTask(
        enterprise_id=enterprise.id,
        kind=payload.kind,
        params=payload.params or {},
        creator=user.name or user.username,
    )
    db.add(task)
    log(db, user, "创建导出任务", detail=KIND_LABELS.get(payload.kind, payload.kind), enterprise_id=enterprise.id)
    db.commit()
    return task_dict(task)


@router.get("/exports")
def list_exports(
    page: int = 1,
    size: int = 20,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    query = select(ExportTask).where(ExportTask.enterprise_id == enterprise.id).order_by(ExportTask.id.desc())
    items, total, page, size = paginate(query, page, size, db)
    return {"items": [task_dict(i) for i in items], "total": total, "page": page, "size": size}


@router.get("/exports/{task_id}/download")
def download_export(
    task_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    task = db.get(ExportTask, task_id)
    if not task or task.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="导出任务不存在")
    if task.status != "done" or not task.filename:
        raise HTTPException(status_code=400, detail="文件尚未生成，请稍后刷新")
    try:
        data = export_service.export_storage().load(task.filename)
    except StorageMissing:
        raise HTTPException(status_code=404, detail="导出文件已过期，请重新生成") from None
    except StorageError as exc:
        # 存储层细节（桶名、内网域名等）只写日志，不回显给前端
        logger.error("导出文件读取失败：task_id=%s key=%s", task_id, task.filename, exc_info=exc)
        raise HTTPException(status_code=500, detail="导出文件读取失败，请稍后重试") from exc
    label = KIND_LABELS.get(task.kind, "导出数据")
    filename = quote(f"{label}-{task.id}.xlsx")
    return Response(
        content=data,
        media_type=MEDIA_XLSX,
        headers={"Content-Disposition": f"attachment; filename*=utf-8''{filename}"},
    )


@router.delete("/exports/{task_id}")
def delete_export(
    task_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    task = db.get(ExportTask, task_id)
    if not task or task.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="导出任务不存在")
    if task.filename:
        try:
            export_service.export_storage().delete(task.filename)
        except StorageError as exc:
            # 存储层删除失败不阻断任务记录清理，仅记录日志由运维跟进
            log(db, user, "删除导出文件失败", detail=str(exc)[:180], enterprise_id=enterprise.id)
    db.delete(task)
    log(db, user, "删除导出任务", detail=KIND_LABELS.get(task.kind, task.kind), enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}

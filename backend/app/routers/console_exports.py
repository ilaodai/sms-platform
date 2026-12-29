from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_enterprise_context, log
from ..models import Enterprise, ExportTask, User
from ..schemas import ExportIn
from ..services.exports import EXPORT_DIR, KIND_LABELS
from ..utils import paginate

router = APIRouter(prefix="/api/console", tags=["企业-导出中心"])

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
    path = EXPORT_DIR / task.filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="导出文件已过期，请重新生成")
    label = KIND_LABELS.get(task.kind, "导出数据")
    return FileResponse(path, media_type=MEDIA_XLSX, filename=f"{label}-{task.id}.xlsx")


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
        path = EXPORT_DIR / task.filename
        if path.exists():
            path.unlink(missing_ok=True)
    db.delete(task)
    log(db, user, "删除导出任务", detail=KIND_LABELS.get(task.kind, task.kind), enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}

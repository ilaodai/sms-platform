"""管理端备份与灾备演练接口：列表、立即备份、校验、恢复演练与删除。"""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_admin, log
from ..models import User
from ..services import backup

router = APIRouter(prefix="/api/admin", tags=["管理后台-备份与恢复"])


def _backup_path(name: str) -> Path:
    """严格校验文件名并确认文件位于备份目录内（防路径穿越）。"""
    if not backup.valid_name(name):
        raise HTTPException(status_code=400, detail="备份文件名不合法")
    path = backup.BACKUP_DIR / name
    try:
        if path.resolve().parent != backup.BACKUP_DIR.resolve():
            raise HTTPException(status_code=400, detail="备份文件名不合法")
    except OSError:
        raise HTTPException(status_code=400, detail="备份文件名不合法")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="备份文件不存在")
    return path


@router.get("/backups")
def list_backups(_: User = Depends(get_admin)):
    """备份文件列表：名称、大小、时间、行数摘要，并标注是否已校验。"""
    return backup.overview()


@router.post("/backups/run")
def run_backup(admin: User = Depends(get_admin), db: Session = Depends(get_db)):
    """立即执行一次备份，返回备份文件与核心表行数。"""
    result = backup.create_backup("manual")
    cleanup = backup.cleanup_keep()
    detail = (
        f"核心表 {result['rows']} 行，耗时 {result['duration_ms']}ms，"
        f"清理历史备份 {cleanup['count']} 个"
        if result["ok"]
        else f"失败：{result['error']}"
    )
    log(db, admin, "手动备份数据库", target=result["name"], detail=detail)
    db.commit()
    if not result["ok"]:
        raise HTTPException(status_code=500, detail=result["error"] or "备份失败")
    result["cleanup"] = cleanup
    return result


@router.post("/backups/{name}/verify")
def verify_backup(name: str, admin: User = Depends(get_admin), db: Session = Depends(get_db)):
    """校验指定备份：quick_check + 核心表行数。"""
    path = _backup_path(name)
    result = backup.verify_backup(path)
    log(
        db,
        admin,
        "校验数据库备份",
        target=name,
        detail=(
            f"quick_check={result['integrity'] or '无法执行'}，核心表 {result['rows']} 行，"
            f"耗时 {result['duration_ms']}ms"
            if result["ok"]
            else f"失败：{result['error'] or result['integrity']}"
        ),
    )
    db.commit()
    if not result["ok"]:
        raise HTTPException(
            status_code=400, detail=result["error"] or f"校验未通过：{result['integrity']}"
        )
    return result


@router.post("/backups/{name}/restore-drill")
def restore_drill(name: str, admin: User = Depends(get_admin), db: Session = Depends(get_db)):
    """恢复演练：在临时库上恢复并校验，生产库不受影响。"""
    path = _backup_path(name)
    result = backup.restore_drill(path)
    log(
        db,
        admin,
        "备份恢复演练",
        target=name,
        detail=(
            f"quick_check={result['integrity'] or '无法执行'}，核心表 {result['rows']} 行，"
            f"耗时 {result['duration_ms']}ms"
            if result["ok"]
            else f"失败：{result['error']}"
        ),
    )
    db.commit()
    if not result["ok"]:
        raise HTTPException(status_code=500, detail=result["error"] or "恢复演练失败")
    return result


@router.delete("/backups/{name}")
def delete_backup(name: str, admin: User = Depends(get_admin), db: Session = Depends(get_db)):
    """删除指定备份文件（文件名严格校验，防止路径穿越）。"""
    _backup_path(name)
    try:
        removed = backup.delete_backup(name)
    except ValueError:
        raise HTTPException(status_code=400, detail="备份文件名不合法")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="备份文件不存在")
    log(db, admin, "删除数据库备份", target=name, detail=f"释放 {removed['size']} 字节")
    db.commit()
    return {"message": f"备份文件 {name} 已删除", **removed}

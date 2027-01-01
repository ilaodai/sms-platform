"""异步导出：后台线程生成 Excel，完成后写站内消息。

文件统一走 app/services/storage.py 的存储抽象：local 模式落到
backend/data/exports/（与历史行为一致），oss 模式上传到阿里云对象存储。
"""

import asyncio
import io
import logging
from datetime import datetime, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select

from ..config import BASE_DIR
from ..db import SessionLocal, now
from ..models import ExportTask, Member, OperationLog, SmsMessage, Transaction
from . import locks, storage
from .notifications import notify

logger = logging.getLogger("sms.exports")

EXPORT_DIR = BASE_DIR / "data" / "exports"
EXPORT_DIR.mkdir(parents=True, exist_ok=True)
MAX_ROWS = 50000
# 单个导出任务的构建锁：多 worker 时只允许一个进程构建同一个任务，避免重复生成/覆盖文件
EXPORT_LOCK_TTL = 30


def export_storage():
    """每次调用都重新读 EXPORT_DIR / 存储配置：测试里 monkeypatch 模块变量后依然生效。"""
    return storage.get_storage(EXPORT_DIR, storage.EXPORTS_NAMESPACE)


# 表头样式：浅蓝底 + 加粗，导出与报表订阅附件共用
HEADER_FILL = PatternFill("solid", fgColor="EAF3FF")
TITLE_FONT = Font(bold=True, size=14)


def write_title(sheet, row_index: int, title: str, columns: int) -> None:
    """在指定行写加粗大标题并横向合并，供导出/报表复用。"""
    cell = sheet.cell(row=row_index, column=1, value=title)
    cell.font = TITLE_FONT
    if columns > 1:
        sheet.merge_cells(start_row=row_index, start_column=1, end_row=row_index, end_column=columns)


def write_header(sheet, row_index: int, headers: list[str]) -> None:
    """在指定行写加粗表头（浅蓝底）。"""
    for index, text in enumerate(headers, start=1):
        cell = sheet.cell(row=row_index, column=index, value=text)
        cell.font = Font(bold=True)
        cell.fill = HEADER_FILL


def apply_widths(sheet, columns: int, width: int | None = None) -> None:
    """按列数设置列宽：列少时窄一些，列多时放宽，避免内容被截断。"""
    size = width or (20 if columns <= 6 else 26)
    for index in range(1, columns + 1):
        sheet.column_dimensions[get_column_letter(index)].width = size


def export_lock_name(task_id: int) -> str:
    return f"export:{task_id}"

KIND_LABELS = {
    "messages": "发送明细",
    "logs": "操作日志",
    "members": "会员资料",
    "transactions": "交易流水",
}


def _day(text: str) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d")
    except ValueError:
        return None


def _range_filter(params: dict, column):
    start = _day(params.get("start", ""))
    end = _day(params.get("end", ""))
    clauses = []
    if start:
        clauses.append(column >= start)
    if end:
        clauses.append(column < end + timedelta(days=1))
    return clauses


def _messages(db, task: ExportTask) -> tuple[list[str], list[list]]:
    params = task.params or {}
    query = select(SmsMessage).where(SmsMessage.enterprise_id == task.enterprise_id)
    for clause in _range_filter(params, SmsMessage.sent_at):
        query = query.where(clause)
    if params.get("status"):
        query = query.where(SmsMessage.status == params["status"])
    items = db.scalars(query.order_by(SmsMessage.id.desc()).limit(MAX_ROWS)).all()
    headers = ["发送时间", "手机号", "内容", "状态", "通道", "计费(元)", "任务ID", "失败原因"]
    rows = [
        [
            item.sent_at.strftime("%Y-%m-%d %H:%M:%S") if item.sent_at else "",
            item.phone,
            item.content,
            item.status,
            item.provider,
            round((item.cost_cent or 0) / 100, 4),
            item.campaign_id,
            item.error_msg,
        ]
        for item in items
    ]
    return headers, rows


def _logs(db, task: ExportTask) -> tuple[list[str], list[list]]:
    query = select(OperationLog).where(OperationLog.enterprise_id == task.enterprise_id)
    for clause in _range_filter(task.params or {}, OperationLog.created_at):
        query = query.where(clause)
    items = db.scalars(query.order_by(OperationLog.id.desc()).limit(MAX_ROWS)).all()
    headers = ["时间", "操作人", "角色", "操作", "对象", "详情", "IP"]
    rows = [
        [
            item.created_at.strftime("%Y-%m-%d %H:%M:%S") if item.created_at else "",
            item.actor,
            item.role,
            item.action,
            item.target,
            item.detail,
            item.ip,
        ]
        for item in items
    ]
    return headers, rows


def _members(db, task: ExportTask) -> tuple[list[str], list[list]]:
    items = db.scalars(
        select(Member)
        .where(Member.enterprise_id == task.enterprise_id, Member.deleted_at.is_(None))
        .order_by(Member.id.desc())
        .limit(MAX_ROWS)
    ).all()
    headers = ["姓名", "手机号", "性别", "生日", "标签", "状态", "来源", "创建时间"]
    rows = [
        [
            item.name,
            item.phone,
            item.gender,
            item.birthday,
            "、".join(item.tags or []),
            item.status,
            item.source,
            item.created_at.strftime("%Y-%m-%d %H:%M") if item.created_at else "",
        ]
        for item in items
    ]
    return headers, rows


def _transactions(db, task: ExportTask) -> tuple[list[str], list[list]]:
    query = select(Transaction).where(Transaction.enterprise_id == task.enterprise_id)
    for clause in _range_filter(task.params or {}, Transaction.created_at):
        query = query.where(clause)
    items = db.scalars(query.order_by(Transaction.id.desc()).limit(MAX_ROWS)).all()
    headers = ["时间", "类型", "金额(元)", "余额(元)", "备注", "操作人"]
    rows = [
        [
            item.created_at.strftime("%Y-%m-%d %H:%M:%S") if item.created_at else "",
            item.type,
            round((item.amount_cent or 0) / 100, 2),
            round((item.balance_after or 0) / 100, 2),
            item.remark,
            item.operator,
        ]
        for item in items
    ]
    return headers, rows


BUILDERS = {
    "messages": _messages,
    "logs": _logs,
    "members": _members,
    "transactions": _transactions,
}


def build_file(db, task: ExportTask) -> tuple[Path, int]:
    """生成 Excel 并写入存储，返回 (本地路径, 行数)。

    local 模式下返回的文件真实存在（调用方据此下载）；oss 模式下文件已上传，
    返回的路径只用于取文件名（即对象键），不代表本地有文件。
    """
    headers, rows = BUILDERS.get(task.kind, _messages)(db, task)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = KIND_LABELS.get(task.kind, "导出数据")
    write_header(sheet, 1, headers)
    for row in rows:
        sheet.append(row)
    apply_widths(sheet, len(headers))
    # 先在内存生成再交给存储层：OSS 模式不需要落本地临时文件
    buffer = io.BytesIO()
    workbook.save(buffer)
    filename = f"{task.kind}-{task.id}-{int(now().timestamp())}.xlsx"
    export_storage().save(filename, buffer.getvalue())
    return EXPORT_DIR / filename, len(rows)


class ExportWorker:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._running = False

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info("异步导出工作线程已启动")

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        while self._running:
            try:
                await self._tick()
            except Exception:  # noqa: BLE001
                logger.exception("异步导出异常")
            await asyncio.sleep(3)

    async def _tick(self) -> None:
        # 先结束取任务 ID 的只读事务，再抢锁：SQLite 下跨连接写入后再升级本事务会快照冲突
        with SessionLocal() as db:
            task_id = db.scalar(
                select(ExportTask.id).where(ExportTask.status == "pending").order_by(ExportTask.id).limit(1)
            )
        if not task_id:
            return
        # 跨进程互斥：抢不到说明别的 worker 正在构建这个任务，本轮跳过
        owner = locks.new_owner()
        if not locks.acquire(None, export_lock_name(task_id), EXPORT_LOCK_TTL, owner):
            logger.debug("导出任务 %s 正被其他进程处理，跳过", task_id)
            return
        try:
            with SessionLocal() as db:
                task = db.get(ExportTask, task_id)
                if not task or task.status != "pending":
                    return
                task.status = "running"
                db.commit()
            await asyncio.to_thread(self._build, task_id)
        finally:
            locks.release(None, export_lock_name(task_id), owner)

    def _build(self, task_id: int) -> None:
        with SessionLocal() as db:
            task = db.get(ExportTask, task_id)
            if not task:
                return
            try:
                path, count = build_file(db, task)
                task.status = "done"
                task.rows = count
                task.filename = path.name
                task.finished_at = now()
                notify(
                    db,
                    task.enterprise_id,
                    "system",
                    "导出完成",
                    f"{KIND_LABELS.get(task.kind, '数据')}导出完成，共 {count} 行，可前往下载中心下载",
                    "/console/downloads",
                )
                db.commit()
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                task = db.get(ExportTask, task_id)
                if task:
                    task.status = "failed"
                    task.error = str(exc)[:180]
                    task.finished_at = now()
                    db.commit()
                logger.exception("导出任务 %s 失败", task_id)


worker = ExportWorker()

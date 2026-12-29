"""周期群发与报表订阅调度：到点自动展开群发任务、生成报表摘要。"""

import asyncio
import json
import logging
import re
import threading
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import func, select

from ..config import BASE_DIR
from ..db import SessionLocal, day_expr, now
from ..models import (
    Campaign,
    CampaignSchedule,
    Enterprise,
    Member,
    ReconcileReport,
    ReportSubscription,
    Signature,
    SmsMessage,
    TagRule,
    Transaction,
)
from . import locks
from .backup import cleanup_keep, create_backup
from .exports import apply_widths, write_header, write_title
from .health import snapshot_all as run_health_snapshot
from .mailer import queue_email
from .notifications import notify
from .notify_channels import send_dingtalk, send_wecom
from .notify_templates import render_scene
from .reconcile import run_and_save as run_reconcile_report
from .reminders import check_expiring
from .settings import get_setting, set_setting
from .sla import refresh as refresh_ticket_sla
from .tag_rules import apply_rule

logger = logging.getLogger("sms.scheduler")

TICK_SECONDS = 30
# 工单 SLA 刷新间隔：复用调度循环，每 5 分钟执行一次
SLA_INTERVAL_SECONDS = 300
# SLA 上次执行时间记录在 settings 中，键名与时间格式
SLA_LAST_RUN_KEY = "sla_last_run"
SLA_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
# 跨进程锁：略小于 tick 间隔，进程异常退出后最多 25 秒即可被其他实例接管
TICK_LOCK_NAME = "scheduler:tick"
TICK_LOCK_TTL = 25
MAX_CATCH_UP = 5
WEBHOOK_TIMEOUT = 5
# 报表 Excel 附件目录与保留数量：只保留每家企业最近 30 个文件，更早的自动清理
REPORT_DIR = BASE_DIR / "data" / "reports"
REPORT_DIR.mkdir(parents=True, exist_ok=True)
REPORT_KEEP_FILES = 30
REPORT_FILE_RE = re.compile(r"^report_(\d+)_(\d{12})\.xlsx$")
# 报表周期：统计窗口天数与标题前缀
REPORT_FREQUENCIES = {
    "daily": ("日报", 1),
    "weekly": ("周报", 7),
    "monthly": ("月报", 30),
}
# 报表订阅可选的推送通道
REPORT_CHANNELS = {
    "station": "站内消息",
    "email": "邮件",
    "webhook": "Webhook",
    "wecom": "企业微信",
    "dingtalk": "钉钉",
}


def subscription_channels(sub: ReportSubscription) -> list[str]:
    """解析订阅的推送通道；旧数据未记录通道时按 email、webhook_url 是否填写推导。"""
    try:
        chosen = json.loads(sub.channels or "[]")
    except ValueError:
        chosen = []
    items = [str(c) for c in chosen if str(c) in REPORT_CHANNELS] if isinstance(chosen, list) else []
    if items:
        return list(dict.fromkeys(items))
    # 兼容旧数据：默认站内消息，另按已填写的邮箱 / Webhook 地址补充对应通道
    legacy = ["station"]
    if (sub.webhook_url or "").strip():
        legacy.append("webhook")
    if (sub.email or "").strip():
        legacy.append("email")
    return legacy


def _parse_time(text: str) -> tuple[int, int]:
    try:
        hour, minute = (text or "09:00").split(":")
        hour, minute = int(hour), int(minute)
    except (ValueError, AttributeError):
        return 9, 0
    return min(max(hour, 0), 23), min(max(minute, 0), 59)


def _next_run(
    cycle: str,
    run_time: str,
    weekday: int,
    month_day: int,
    base: datetime | None = None,
) -> datetime:
    """计算下一次执行时间（本地时间，精确到分钟）。"""
    base = (base or now()).replace(second=0, microsecond=0)
    hour, minute = _parse_time(run_time)
    if cycle == "weekly":
        target = min(max(weekday or 1, 1), 7)
        candidate = base.replace(hour=hour, minute=minute)
        candidate += timedelta(days=(target - candidate.isoweekday()) % 7)
        if candidate <= base:
            candidate += timedelta(days=7)
        return candidate
    if cycle == "monthly":
        day = min(max(month_day or 1, 1), 28)
        candidate = base.replace(day=day, hour=hour, minute=minute)
        if candidate <= base:
            year, month = (base.year + 1, 1) if base.month == 12 else (base.year, base.month + 1)
            candidate = candidate.replace(year=year, month=month)
        return candidate
    # daily / birthday：按天触发
    candidate = base.replace(hour=hour, minute=minute)
    if candidate <= base:
        candidate += timedelta(days=1)
    return candidate


def compute_next(schedule: CampaignSchedule, base: datetime | None = None) -> datetime:
    return _next_run(schedule.cycle, schedule.run_time, schedule.weekday, schedule.month_day, base)


def compute_next_report(sub: ReportSubscription, base: datetime | None = None) -> datetime:
    return _next_run(sub.frequency, sub.run_time, sub.weekday, sub.month_day, base)


def _birthday_members(db, schedule: CampaignSchedule, today: datetime) -> list[int]:
    """会员生日计划：筛出今天生日的会员，可叠加分组/标签范围。"""
    recipient = schedule.recipient or {}
    query = select(Member).where(
        Member.enterprise_id == schedule.enterprise_id,
        Member.birthday.like(f"%-{today.strftime('%m-%d')}"),
        Member.deleted_at.is_(None),
    )
    group_ids = [int(g) for g in recipient.get("group_ids") or [] if str(g).isdigit()]
    if group_ids:
        query = query.where(Member.group_id.in_(group_ids))
    tags = [t for t in recipient.get("tags") or [] if t]
    members = db.scalars(query).all()
    if tags:
        members = [m for m in members if set(tags) & set(m.tags or [])]
    return [m.id for m in members]


def _signature_text(db, schedule: CampaignSchedule) -> str:
    if not schedule.signature_id:
        return ""
    signature = db.get(Signature, schedule.signature_id)
    return signature.content if signature else ""


def run_schedule(db, schedule: CampaignSchedule, manual: bool = False) -> Campaign | None:
    """把计划展开成一条群发任务，返回创建的任务（无人可发时为 None）。"""
    enterprise = db.get(Enterprise, schedule.enterprise_id)
    if not enterprise:
        return None
    recipient = dict(schedule.recipient or {})
    if schedule.cycle == "birthday":
        member_ids = _birthday_members(db, schedule, now())
        if not member_ids:
            notify(db, enterprise.id, "system", "生日关怀未执行", f"「{schedule.name}」今日没有过生日的会员", "/console/schedules")
            schedule.last_run_at = now()
            schedule.next_run_at = compute_next(schedule, now())
            return None
        recipient = {"member_ids": member_ids}
    campaign = Campaign(
        enterprise_id=enterprise.id,
        title=schedule.title or schedule.name,
        signature_id=schedule.signature_id,
        signature_text=_signature_text(db, schedule),
        template_id=schedule.template_id,
        content=schedule.content,
        recipient=recipient,
        send_type="now",
        status="queued",
        unit_price_cent=enterprise.price_cent,
        schedule_id=schedule.id,
    )
    db.add(campaign)
    db.flush()
    schedule.last_run_at = now()
    schedule.run_count = (schedule.run_count or 0) + 1
    schedule.last_campaign_id = campaign.id
    schedule.next_run_at = compute_next(schedule, now())
    notify(
        db,
        enterprise.id,
        "system",
        "周期任务已生成",
        f"「{schedule.name}」已自动创建群发任务，任务编号 {campaign.id}",
        f"/console/campaigns/{campaign.id}",
    )
    logger.info("周期计划 %s 生成任务 %s（手动=%s）", schedule.id, campaign.id, manual)
    return campaign


def _push_report_webhook(url: str, payload: dict) -> None:
    """后台线程推送报表摘要，失败仅记录日志。"""
    try:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": "YunXinTong-Report/1.0"},
        )
        with urllib.request.urlopen(request, timeout=WEBHOOK_TIMEOUT) as response:
            logger.info("报表订阅 Webhook 推送完成 %s：HTTP %s", url, response.status)
    except Exception as exc:  # noqa: BLE001
        logger.warning("报表订阅 Webhook 推送失败 %s: %s", url, exc)


def build_report_summary(db, sub: ReportSubscription) -> dict:
    """按订阅周期聚合发送概览：总量、成功、失败、到达率与消费金额。"""
    label, days = REPORT_FREQUENCIES.get(sub.frequency, REPORT_FREQUENCIES["daily"])
    finish = now().replace(hour=0, minute=0, second=0, microsecond=0)
    begin = finish - timedelta(days=days)
    conditions = (
        SmsMessage.enterprise_id == sub.enterprise_id,
        SmsMessage.sent_at >= begin,
        SmsMessage.sent_at < finish,
    )
    total = db.scalar(select(func.count(SmsMessage.id)).where(*conditions)) or 0
    success = (
        db.scalar(
            select(func.count(SmsMessage.id)).where(
                *conditions, SmsMessage.status.in_(["success", "delivered"])
            )
        )
        or 0
    )
    fail = total - success
    cost_cent = abs(
        int(
            db.scalar(
                select(func.coalesce(func.sum(Transaction.amount_cent), 0)).where(
                    Transaction.enterprise_id == sub.enterprise_id,
                    Transaction.type == "consume",
                    Transaction.created_at >= begin,
                    Transaction.created_at < finish,
                )
            )
            or 0
        )
    )
    rate = round(success / total * 100, 1) if total else 0
    period_start = begin.strftime("%Y-%m-%d")
    period_end = (finish - timedelta(days=1)).strftime("%Y-%m-%d")
    title = f"{label}订阅：短信发送概览"
    content = (
        f"统计周期 {period_start} 至 {period_end}：发送总量 {total} 条，成功 {success} 条，"
        f"失败 {fail} 条，到达率 {rate:.1f}%，消费金额 {cost_cent / 100:.2f} 元。"
    )
    return {
        "title": title,
        "content": content,
        "frequency": sub.frequency,
        "period": {
            "start": period_start,
            "end": period_end,
            "days": days,
            "label": label,
        },
        "total": total,
        "success": success,
        "fail": fail,
        "rate": rate,
        "cost": round(cost_cent / 100, 2),
    }


def _period_day(value) -> datetime:
    """把 period_start / period_end 归一成当天 0 点（支持 str、date、datetime）。"""
    if isinstance(value, datetime):
        return value.replace(hour=0, minute=0, second=0, microsecond=0)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    return datetime.strptime(str(value)[:10], "%Y-%m-%d")


def _day_key(value) -> str:
    """按天分组结果在 SQLite 下是字符串、在 PostgreSQL 下是 date，统一转 'YYYY-MM-DD'。"""
    return str(value)[:10]


def build_report_excel(db, enterprise_id: int, period_start, period_end) -> Path:
    """生成报表订阅的 Excel 明细（概览 + 按天明细），样式复用导出中心的标题/表头/列宽。

    明细按天给出：日期、发送、成功、失败、消费；文件写到 data/reports 下，
    命名 report_{企业 id}_{yyyyMMddHHmm}.xlsx，文件名中的企业 id 用于下载归属校验。
    """
    begin = _period_day(period_start)
    finish = _period_day(period_end) + timedelta(days=1)
    days = max((finish - begin).days, 0)

    message_day = day_expr(SmsMessage.sent_at)
    message_scope = (
        SmsMessage.enterprise_id == enterprise_id,
        SmsMessage.sent_at >= begin,
        SmsMessage.sent_at < finish,
    )
    sent_map = {
        _day_key(day): int(count or 0)
        for day, count in db.execute(
            select(message_day, func.count(SmsMessage.id)).where(*message_scope).group_by(message_day)
        ).all()
    }
    success_map = {
        _day_key(day): int(count or 0)
        for day, count in db.execute(
            select(message_day, func.count(SmsMessage.id))
            .where(*message_scope, SmsMessage.status.in_(["success", "delivered"]))
            .group_by(message_day)
        ).all()
    }
    transaction_day = day_expr(Transaction.created_at)
    cost_map = {
        _day_key(day): abs(int(amount or 0))
        for day, amount in db.execute(
            select(transaction_day, func.coalesce(func.sum(Transaction.amount_cent), 0))
            .where(
                Transaction.enterprise_id == enterprise_id,
                Transaction.type == "consume",
                Transaction.created_at >= begin,
                Transaction.created_at < finish,
            )
            .group_by(transaction_day)
        ).all()
    }

    total = sum(sent_map.values())
    success = sum(success_map.values())
    fail = total - success
    cost_cent = sum(cost_map.values())
    rate = round(success / total * 100, 1) if total else 0
    span = f"{begin:%Y-%m-%d} 至 {(finish - timedelta(days=1)):%Y-%m-%d}"

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "发送报表"
    write_title(sheet, 1, f"短信发送报表（{span}）", 5)
    sheet.cell(row=3, column=1, value="一、概览").font = Font(bold=True)
    overview = [
        ("统计周期", span),
        ("发送量", total),
        ("成功", success),
        ("失败", fail),
        ("到达率", f"{rate:.1f}%"),
        ("消费(元)", round(cost_cent / 100, 2)),
    ]
    for offset, (label, value) in enumerate(overview):
        row = 4 + offset
        sheet.cell(row=row, column=1, value=label).font = Font(bold=True)
        sheet.cell(row=row, column=2, value=value)
    detail_title_row = 4 + len(overview) + 1
    sheet.cell(row=detail_title_row, column=1, value="二、按天明细").font = Font(bold=True)
    header_row = detail_title_row + 1
    write_header(sheet, header_row, ["日期", "发送", "成功", "失败", "消费(元)"])
    for offset in range(days):
        day = begin + timedelta(days=offset)
        key = f"{day:%Y-%m-%d}"
        sent = sent_map.get(key, 0)
        ok = success_map.get(key, 0)
        sheet.append([key, sent, ok, sent - ok, round(cost_map.get(key, 0) / 100, 2)])
    apply_widths(sheet, 5, 22)

    path = REPORT_DIR / f"report_{enterprise_id}_{now():%Y%m%d%H%M}.xlsx"
    workbook.save(path)
    logger.info("报表订阅 Excel 已生成：%s（%s 天明细）", path.name, days)
    return path


def report_enterprise_of(filename: str) -> int | None:
    """从报表文件名解析企业 id：不符合命名规则返回 None，供下载接口做归属校验。"""
    matched = REPORT_FILE_RE.match(filename or "")
    return int(matched.group(1)) if matched else None


def cleanup_report_files(enterprise_id: int, keep: int = REPORT_KEEP_FILES) -> int:
    """只保留该企业最近 keep 个报表 Excel（按修改时间倒序），返回删除数量。"""
    files = [
        path
        for path in REPORT_DIR.glob(f"report_{enterprise_id}_*.xlsx")
        if report_enterprise_of(path.name) == enterprise_id
    ]
    files.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    removed = 0
    for path in files[keep:]:
        try:
            path.unlink()
            removed += 1
        except OSError:
            logger.warning("清理报表 Excel 失败：%s", path)
    if removed:
        logger.info("报表订阅 Excel 已清理 %s 个历史文件（保留最近 %s 个）", removed, keep)
    return removed


def _push_report_im(title: str, content: str, use_wecom: bool, use_dingtalk: bool) -> None:
    """后台线程推送企业微信 / 钉钉机器人，使用平台设置中的机器人地址，失败仅记录日志。"""
    with SessionLocal() as db:
        wecom_url = (get_setting(db, "wecom_webhook_url", "") or "").strip()
        dingtalk_url = (get_setting(db, "dingtalk_webhook_url", "") or "").strip()
        dingtalk_secret = get_setting(db, "dingtalk_secret", "") or ""
    if use_wecom:
        if not wecom_url:
            logger.info("报表订阅 企业微信 skipped：未配置企业微信机器人地址")
        else:
            ok, detail = send_wecom(wecom_url, title, content)
            logger.info("报表订阅 企业微信推送%s：%s", "成功" if ok else "失败", detail)
    if use_dingtalk:
        if not dingtalk_url:
            logger.info("报表订阅 钉钉 skipped：未配置钉钉机器人地址")
        else:
            ok, detail = send_dingtalk(dingtalk_url, dingtalk_secret, title, content)
            logger.info("报表订阅 钉钉推送%s：%s", "成功" if ok else "失败", detail)


def run_subscription(db, sub: ReportSubscription, manual: bool = False) -> dict:
    """生成一次报表摘要：按订阅选择的通道推送，自动执行时推进下次时间。

    邮件与机器人通知按 report 场景模板渲染，渲染异常时回退摘要原文。
    订阅开启「Excel 附件」时额外生成明细文件：邮件作为附件发送，
    未选邮件时在站内消息中给出受保护的下载链接。
    """
    summary = build_report_summary(db, sub)
    channels = subscription_channels(sub)
    enterprise = db.get(Enterprise, sub.enterprise_id)
    context = {
        "title": summary["title"],
        "content": summary["content"],
        "time": now().strftime("%Y-%m-%d %H:%M:%S"),
        "enterprise": enterprise.name if enterprise else "",
    }
    excel_path: Path | None = None
    excel_bytes: bytes | None = None
    if sub.attach_excel:
        try:
            excel_path = build_report_excel(
                db,
                sub.enterprise_id,
                summary["period"]["start"],
                summary["period"]["end"],
            )
            # 先读入内存再清理历史文件，避免并发清理把刚生成的文件删掉
            excel_bytes = excel_path.read_bytes()
            summary["excel_file"] = excel_path.name
            summary["excel_rows"] = summary["period"]["days"]
            cleanup_report_files(sub.enterprise_id)
        except Exception:  # noqa: BLE001  附件生成失败不影响摘要推送
            db.rollback()
            excel_path = None
            excel_bytes = None
            logger.exception("报表订阅 %s 生成 Excel 附件失败", sub.id)
    if "station" in channels:
        content = summary["content"]
        link = "/console/reports"
        if excel_path:
            content = (
                f"{content}\nExcel 明细附件 {excel_path.name} 已生成，"
                f"可前往下载中心下载（每家企业保留最近 {REPORT_KEEP_FILES} 个文件）。"
            )
            link = f"/console/downloads?report_file={excel_path.name}"
        notify(db, sub.enterprise_id, "report", summary["title"], content, link)
    if "webhook" in channels:
        webhook_url = (sub.webhook_url or "").strip()
        if webhook_url:
            threading.Thread(
                target=_push_report_webhook,
                args=(webhook_url, summary),
                daemon=True,
            ).start()
    if "email" in channels:
        email = (sub.email or "").strip()
        if email:
            subject, content = render_scene(
                db, "report", "email", context, summary["title"], summary["content"]
            )
            attachments = None
            if excel_path and excel_bytes:
                attachments = [(excel_path.name, excel_bytes)]
            queue_email(email, subject, content, attachments)
    if "wecom" in channels or "dingtalk" in channels:
        im_channel = "wecom" if "wecom" in channels else "dingtalk"
        im_title, im_content = render_scene(
            db, "report", im_channel, context, summary["title"], summary["content"]
        )
        threading.Thread(
            target=_push_report_im,
            args=(im_title, im_content, "wecom" in channels, "dingtalk" in channels),
            daemon=True,
        ).start()
    if not manual:
        # 手动测试不改变调度时间；自动执行（含失败重试）都要推进，避免每分钟重复触发
        sub.last_run_at = now()
        sub.next_run_at = compute_next_report(sub, now())
    logger.info(
        "报表订阅 %s 已生成%s（通道：%s）：%s",
        sub.id,
        "（手动推送）" if manual else "",
        " + ".join(REPORT_CHANNELS[c] for c in channels),
        summary["content"],
    )
    return summary


def _sla_refresh_due(last: str) -> bool:
    """按上次执行时间判断是否到了 5 分钟的 SLA 刷新点（无记录或格式非法时执行）。"""
    if not last:
        return True
    try:
        last_at = datetime.strptime(last, SLA_TIME_FORMAT)
    except ValueError:
        return True
    return (now() - last_at).total_seconds() >= SLA_INTERVAL_SECONDS


class SchedulerService:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._running = False

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info("周期群发调度器已启动")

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
                logger.exception("周期群发调度异常")
            await asyncio.sleep(TICK_SECONDS)

    async def _tick(self) -> None:
        # 多实例互斥：抢不到锁说明其他进程正在执行本轮，直接跳过，避免周期群发/报表重复触发
        with locks.lock(TICK_LOCK_NAME, TICK_LOCK_TTL) as acquired:
            if not acquired:
                logger.debug("调度锁被其他进程持有，跳过本轮")
                return
            await self._tick_locked()

    async def _tick_locked(self) -> None:
        def step() -> None:
            with SessionLocal() as db:
                # 每日自动备份：按 settings 中的日期去重，跨进程互斥由 tick 锁保证，
                # 因此多实例部署与「重启后再 tick」都不会在同一天重复备份
                today_key = now().strftime("%Y-%m-%d")
                if get_setting(db, "backup_last_run", "") != today_key:
                    result = create_backup("daily")
                    # 无论成败都记下日期与日志，避免失败时每 30 秒重试造成告警风暴
                    set_setting(db, "backup_last_run", today_key)
                    db.commit()
                    if result["ok"]:
                        cleanup = cleanup_keep()
                        logger.info(
                            "每日自动备份完成：%s（核心表 %s 行，耗时 %sms，清理历史备份 %s 个）",
                            result["name"],
                            result["rows"],
                            result["duration_ms"],
                            cleanup["count"],
                        )
                    else:
                        logger.error("每日自动备份失败：%s", result["error"])

                # 套餐/余额到期提醒：每天执行一次，按 settings 中的日期去重，
                # 多实例互斥由 tick 锁保证；失败也记下日期，避免每 30 秒重试造成提醒风暴
                if get_setting(db, "reminder_last_run", "") != today_key:
                    try:
                        reminder = check_expiring(db)
                        db.commit()
                        logger.info(
                            "套餐/余额提醒完成：套餐到期 %s 条、余量不足 %s 条、余额偏低 %s 家",
                            reminder["expire"],
                            reminder["low_quota"],
                            reminder["balance"],
                        )
                    except Exception:  # noqa: BLE001
                        db.rollback()
                        logger.exception("套餐/余额提醒检查失败")
                    set_setting(db, "reminder_last_run", today_key)
                    db.commit()

                # 企业健康度快照：每天执行一次，按 settings 中的日期去重（多实例互斥由 tick 锁保证），
                # 失败也记下日期，避免每 30 秒重试造成告警风暴
                if get_setting(db, "health_last_run", "") != today_key:
                    try:
                        stats = run_health_snapshot(db)
                        db.commit()
                        logger.info(
                            "企业健康度快照完成：%s 家企业，健康 %s / 关注 %s / 风险 %s，告警 %s 条",
                            stats["total"],
                            stats["healthy"],
                            stats["watch"],
                            stats["risk"],
                            stats["alerted"],
                        )
                    except Exception:  # noqa: BLE001
                        db.rollback()
                        logger.exception("企业健康度快照失败")
                    set_setting(db, "health_last_run", today_key)
                    db.commit()

                # 工单 SLA：每 5 分钟刷新一次状态并生成超时告警，复用 tick 锁保证多实例不重复，
                # 告警本身按 sla_alert_at 24 小时去重，失败也记下执行时间避免 30 秒重试告警风暴
                if _sla_refresh_due(get_setting(db, SLA_LAST_RUN_KEY, "")):
                    try:
                        sla_stats = refresh_ticket_sla(db)
                        db.commit()
                        logger.info(
                            "工单 SLA 刷新完成：检查 %s 条，状态变化 %s 条，超时告警 %s 条",
                            sla_stats["total"],
                            sla_stats["changed"],
                            sla_stats["alerted"],
                        )
                    except Exception:  # noqa: BLE001
                        db.rollback()
                        logger.exception("工单 SLA 刷新失败")
                    set_setting(db, SLA_LAST_RUN_KEY, now().strftime(SLA_TIME_FORMAT))
                    db.commit()

                due = db.scalars(
                    select(CampaignSchedule)
                    .where(
                        CampaignSchedule.enabled.is_(True),
                        CampaignSchedule.next_run_at.is_not(None),
                        CampaignSchedule.next_run_at <= now(),
                    )
                    .order_by(CampaignSchedule.next_run_at)
                    .limit(MAX_CATCH_UP)
                ).all()
                for schedule in due:
                    try:
                        run_schedule(db, schedule)
                        db.commit()
                    except Exception:  # noqa: BLE001
                        db.rollback()
                        logger.exception("周期计划 %s 执行失败", schedule.id)
                        fresh = db.get(CampaignSchedule, schedule.id)
                        if fresh:
                            # 执行失败也推进下次时间，避免每 30 秒重复触发
                            fresh.next_run_at = compute_next(fresh, now())
                            db.commit()

                due_reports = db.scalars(
                    select(ReportSubscription)
                    .where(
                        ReportSubscription.enabled.is_(True),
                        ReportSubscription.next_run_at.is_not(None),
                        ReportSubscription.next_run_at <= now(),
                    )
                    .order_by(ReportSubscription.next_run_at)
                    .limit(MAX_CATCH_UP)
                ).all()
                for sub in due_reports:
                    try:
                        run_subscription(db, sub)
                        db.commit()
                    except Exception:  # noqa: BLE001
                        db.rollback()
                        logger.exception("报表订阅 %s 执行失败", sub.id)
                        fresh = db.get(ReportSubscription, sub.id)
                        if fresh:
                            # 执行失败也推进下次时间，避免每 30 秒重复触发
                            fresh.next_run_at = compute_next_report(fresh, now())
                            db.commit()

                # 会员自动标签规则：每天执行一次，按 last_run_at 判断今天是否已经跑过
                day_start = now().replace(hour=0, minute=0, second=0, microsecond=0)
                rules = db.scalars(select(TagRule).where(TagRule.enabled.is_(True))).all()
                for rule in rules:
                    if rule.last_run_at and rule.last_run_at >= day_start:
                        continue
                    try:
                        result = apply_rule(db, rule)
                        db.commit()
                        logger.info(
                            "标签规则 %s 自动执行：命中 %s 位，新增标签 %s 位",
                            rule.id,
                            result["matched"],
                            result["tagged"],
                        )
                    except Exception:  # noqa: BLE001
                        db.rollback()
                        logger.exception("标签规则 %s 执行失败", rule.id)
                        fresh = db.get(TagRule, rule.id)
                        if fresh:
                            # 失败也记录执行时间，避免每 30 秒重复触发
                            fresh.last_run_at = now()
                            db.commit()

                # 数据对账：每天凌晨 0 点档执行一次，当天已有报告则跳过；
                # 多实例重复执行由 tick 锁规避，与周期群发、报表共用同一把锁
                last_report_at = db.scalar(select(func.max(ReconcileReport.created_at)))
                if now().hour == 0 and (not last_report_at or last_report_at < day_start):
                    try:
                        report = run_reconcile_report(db)
                        db.commit()
                        logger.info(
                            "每日数据对账完成：校验 %s 项，问题 %s 个",
                            report.checked,
                            report.issues,
                        )
                    except Exception:  # noqa: BLE001
                        db.rollback()
                        logger.exception("每日数据对账执行失败")

        await asyncio.to_thread(step)


scheduler = SchedulerService()

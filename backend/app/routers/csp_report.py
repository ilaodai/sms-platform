"""CSP 违规上报：浏览器按 Content-Security-Policy 的 report-uri 自动提交，免登录。

接口对脏数据完全静默（一律 204），并做两层保护：
1. 同 IP 每分钟最多 60 条，超出直接丢弃；
2. 相同 fingerprint 在 5 分钟内新增达到 5 次时生成一次 warning 告警（每个窗口仅一次）。

写入复用 ClientError 表，因此上报结果会出现在「前端错误」列表，并按 fingerprint 聚合。
"""

import hashlib
import json
import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import client_ip
from ..models import ClientError
from ..services.alerts import send_alert

# 上报限流窗口与阈值
REPORT_WINDOW_SECONDS = 60
REPORT_MAX_PER_MINUTE = 60
# 同一违规的突增判定窗口与阈值
BURST_WINDOW_SECONDS = 300
BURST_ALERT_THRESHOLD = 5
# 与 ClientError 字段长度保持一致，避免超长脏数据写库失败
PAGE_MAX_LENGTH = 200
MESSAGE_MAX_LENGTH = 300
STACK_MAX_LENGTH = 500

_lock = threading.Lock()
_ip_hits: dict[str, deque[float]] = defaultdict(deque)
_burst_hits: dict[str, deque[float]] = defaultdict(deque)

router = APIRouter(tags=["CSP 违规上报"])


def _rate_limited(ip: str) -> bool:
    """滑动窗口限流：同 IP 每分钟最多 60 条，返回 True 表示应丢弃。"""
    if not ip:
        return False
    current = time.monotonic()
    with _lock:
        # 顺带清理窗口已空的记录，避免内存随来源持续增长
        for key in [k for k, v in _ip_hits.items() if not v]:
            del _ip_hits[key]
        window = _ip_hits[ip]
        while window and current - window[0] > REPORT_WINDOW_SECONDS:
            window.popleft()
        if len(window) >= REPORT_MAX_PER_MINUTE:
            return True
        window.append(current)
        return False


def _burst_count(fingerprint: str) -> int:
    """记录一次上报并返回该 fingerprint 近 5 分钟内的新增次数。"""
    current = time.monotonic()
    with _lock:
        for key in [
            k for k, v in _burst_hits.items() if not v or current - v[-1] > BURST_WINDOW_SECONDS
        ]:
            del _burst_hits[key]
        window = _burst_hits[fingerprint]
        window.append(current)
        return len(window)


def _report_of(raw: bytes) -> dict:
    """解析上报体：兼容 report-uri 的 {"csp-report": {...}} 与扁平 JSON，解析失败返回空字典。"""
    try:
        data = json.loads(raw.decode("utf-8", "ignore"))
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    report = data.get("csp-report")
    if isinstance(report, dict):
        return report
    return data


def _text(report: dict, key: str, limit: int) -> str:
    """取单个字段：仅接受字符串/数字，其它类型（数组、对象）一律当作空值丢弃。"""
    value = report.get(key)
    if not isinstance(value, (str, int, float)):
        return ""
    return str(value).strip()[:limit]


def _fingerprint(message: str, page: str) -> str:
    """违规指纹：仅按 message + page 生成，同一条违规的多次上报聚合到一行。"""
    return hashlib.sha256(f"{message}{page}".encode("utf-8")).hexdigest()


@router.post("/api/csp-report", status_code=204)
async def report_csp_violation(request: Request, db: Session = Depends(get_db)):
    """接收 CSP 违规报告：限流、脏数据、无法识别的内容统一静默返回 204。"""
    if _rate_limited(client_ip(request)):
        return Response(status_code=204)
    report = _report_of(await request.body())
    violated = _text(report, "violated-directive", 120) or _text(
        report, "effective-directive", 120
    )
    blocked = _text(report, "blocked-uri", 120)
    document_uri = _text(report, "document-uri", PAGE_MAX_LENGTH - len("CSP: "))
    source_file = _text(report, "source-file", 300)
    line_number = _text(report, "line-number", 10)
    if not (violated or blocked or document_uri):
        return Response(status_code=204)

    message = f"{violated or '未知指令'} 拦截 {blocked or '未知资源'}"[:MESSAGE_MAX_LENGTH]
    page = f"CSP: {document_uri}".strip()[:PAGE_MAX_LENGTH]
    fingerprint = _fingerprint(message, page)

    item = db.scalar(select(ClientError).where(ClientError.fingerprint == fingerprint))
    if item:
        item.count = (item.count or 0) + 1
        item.last_at = now()
    else:
        db.add(
            ClientError(
                fingerprint=fingerprint,
                message=message,
                # 复用 stack 字段记录来源文件与行号，管理端详情页可直接看到定位信息
                stack=f"来源文件：{source_file or '-'}\n行号：{line_number or '-'}"[
                    :STACK_MAX_LENGTH
                ],
                page=page,
                browser=(request.headers.get("user-agent") or "")[:120],
                count=1,
                first_at=now(),
                last_at=now(),
                status="open",
            )
        )
    # 首次达到阈值时告警：同一窗口内后续上报不再重复触发
    hits = _burst_count(fingerprint)
    if hits == BURST_ALERT_THRESHOLD:
        send_alert(
            db,
            "warning",
            "CSP 违规突增",
            (
                f"指令：{violated or '-'}　拦截：{blocked or '-'}\n"
                f"页面：{document_uri or '-'}\n"
                f"近 5 分钟新增 {hits} 次，请核查是否被注入外部脚本或样式"
            )[:400],
            source="system",
        )
    db.commit()
    return Response(status_code=204)

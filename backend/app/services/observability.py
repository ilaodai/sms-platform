"""可观测性：请求上下文、访问日志与内存指标（仅使用标准库，不引入 Prometheus 客户端）。"""

import json
import logging
import re
import threading
import time
import uuid
from collections import deque
from datetime import datetime

from sqlalchemy import func, select

from ..models import Campaign, ExportTask, SmsMessage

logger = logging.getLogger("sms.access")

REQUEST_ID_HEADER = "X-Request-Id"
SAMPLE_SIZE = 200  # 每个路径保留的最近耗时采样数
WINDOW_SECONDS = 3600  # 明细事件保留窗口：近 1 小时
MAX_EVENTS = 20000  # 明细事件上限，避免长时间运行后内存膨胀
QUANTILES = (("p50", 0.5), ("p95", 0.95), ("p99", 0.99))

# 纯数字路径段（/api/channels/12/test）替换为 :id，避免路径指标高基数
_NUMBER_SEGMENT = re.compile(r"/\d+(?=/|$)")

GAUGE_HELP = {
    "sms_engine_running": "短信发送引擎运行状态（1 运行中 / 0 已停止）",
    "sms_pending_messages": "待发送短信条数",
    "sms_pending_tasks": "待处理发送任务数（排队与发送中）",
    "sms_export_queue": "导出任务排队数",
}


def new_request_id() -> str:
    """请求标识：uuid4 前 8 位，足以区分同一秒内的并发请求。"""
    return uuid.uuid4().hex[:8]


def path_template(path: str) -> str:
    """把纯数字路径段替换为 :id，用于指标聚合。"""
    return _NUMBER_SEGMENT.sub("/:id", path)


def client_ip(request) -> str:
    """真实客户端 IP：优先取 X-Forwarded-For 首个地址。"""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def percentile(values: list[float], ratio: float) -> float:
    """线性插值分位数，样本量较小时同样平滑。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * ratio
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return float(ordered[low] + (ordered[high] - ordered[low]) * (position - low))


class MetricsStore:
    """线程安全的内存指标集合：计数器、耗时采样与近 1 小时明细事件。"""

    def __init__(
        self,
        sample_size: int = SAMPLE_SIZE,
        window_seconds: int = WINDOW_SECONDS,
        max_events: int = MAX_EVENTS,
    ) -> None:
        self.sample_size = sample_size
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, str, int], int] = {}
        self._durations: dict[str, deque] = {}
        self._events: deque = deque(maxlen=max_events)

    def record(self, method: str, path: str, status: int, duration_ms: float) -> None:
        template = path_template(path)
        key = (method, template, int(status))
        timestamp = time.time()
        with self._lock:
            self._counters[key] = self._counters.get(key, 0) + 1
            samples = self._durations.get(template)
            if samples is None:
                samples = deque(maxlen=self.sample_size)
                self._durations[template] = samples
            samples.append(float(duration_ms))
            self._events.append((timestamp, template, int(status), float(duration_ms)))
            self._prune(timestamp)

    def _prune(self, timestamp: float) -> None:
        """丢弃窗口外的明细事件（调用方需持有锁）。"""
        deadline = timestamp - self.window_seconds
        while self._events and self._events[0][0] < deadline:
            self._events.popleft()

    def snapshot(self) -> tuple[dict, dict]:
        with self._lock:
            counters = dict(self._counters)
            durations = {path: list(samples) for path, samples in self._durations.items()}
        return counters, durations

    def window_events(self) -> list[tuple]:
        with self._lock:
            self._prune(time.time())
            return list(self._events)


metrics = MetricsStore()


def record_request(request, status: int, duration_ms: float) -> None:
    """记录一次 /api/ 请求：单行 JSON 访问日志 + 内存指标（健康检查不计）。"""
    path = request.url.path
    if not path.startswith("/api/") or path == "/api/health":
        return
    metrics.record(request.method, path, status, duration_ms)
    user = getattr(request.state, "user", None)
    # 访问日志在响应结束后记录，此时依赖已清理、会话已关闭：只读已加载属性，避免触发懒加载
    user_id = user.__dict__.get("id", "") if user is not None else ""
    entry = {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "request_id": getattr(request.state, "request_id", ""),
        "method": request.method,
        "path": path,
        "status": status,
        "duration_ms": round(duration_ms, 2),
        "ip": client_ip(request),
        "user_id": user_id,
    }
    logger.info(json.dumps(entry, ensure_ascii=False))


def business_gauges(db) -> dict[str, int]:
    """业务 gauge 在采集时实时读取：引擎状态与各类排队数量。"""
    from .engine import engine as sms_engine

    def count(model, *conditions) -> int:
        return int(db.scalar(select(func.count(model.id)).where(*conditions)) or 0)

    return {
        "sms_engine_running": 1 if sms_engine.running else 0,
        "sms_pending_messages": count(SmsMessage, SmsMessage.status == "pending"),
        "sms_pending_tasks": count(Campaign, Campaign.status.in_(("queued", "sending"))),
        "sms_export_queue": count(ExportTask, ExportTask.status == "pending"),
    }


def render_prometheus(counters: dict, durations: dict, gauges: dict[str, int]) -> str:
    """拼装 Prometheus 文本格式，仅包含聚合指标，不含任何业务明细。"""
    lines = [
        "# HELP http_requests_total 接口请求总数（按方法、路径模板与状态码统计）",
        "# TYPE http_requests_total counter",
    ]
    for (method, path, status), value in sorted(counters.items()):
        lines.append(
            f'http_requests_total{{method="{method}",path="{path}",status="{status}"}} {value}'
        )
    lines += [
        "# HELP http_request_duration_ms 接口耗时毫秒分位（每个路径最近 200 次采样）",
        "# TYPE http_request_duration_ms gauge",
    ]
    for path, samples in sorted(durations.items()):
        if not samples:
            continue
        for label, ratio in QUANTILES:
            value = round(percentile(samples, ratio), 2)
            lines.append(f'http_request_duration_ms{{path="{path}",quantile="{label}"}} {value}')
    for name, help_text in GAUGE_HELP.items():
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} gauge")
        lines.append(f"{name} {gauges.get(name, 0)}")
    return "\n".join(lines) + "\n"


def _duration_stats(samples: list[float]) -> dict:
    total = sum(samples)
    return {
        "count": len(samples),
        "avg_ms": round(total / len(samples), 1) if samples else 0,
        "p95_ms": round(percentile(samples, 0.95), 1),
        "max_ms": round(max(samples), 1) if samples else 0,
    }


def window_report() -> dict:
    """近 1 小时接口报表：请求总量、错误率、慢接口 Top10 与状态码分布。"""
    events = metrics.window_events()
    by_path: dict[str, list[float]] = {}
    by_status: dict[int, int] = {}
    for _, path, status, duration_ms in events:
        by_path.setdefault(path, []).append(duration_ms)
        by_status[status] = by_status.get(status, 0) + 1

    total = len(events)
    errors = sum(count for status, count in by_status.items() if status >= 500)
    slow_paths = [{"path": path, **_duration_stats(samples)} for path, samples in by_path.items()]
    slow_paths.sort(key=lambda item: (item["avg_ms"], item["count"]), reverse=True)
    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "window_minutes": metrics.window_seconds // 60,
        "summary": {
            "total": total,
            "errors": errors,
            "error_rate": round(errors / total * 100, 1) if total else 0,
        },
        "slow_paths": slow_paths[:10],
        "status_codes": [
            {"status": status, "count": count}
            for status, count in sorted(by_status.items(), key=lambda item: item[1], reverse=True)
        ],
    }

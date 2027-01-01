import hmac
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.requests import Request as ASGIRequest

from .config import APP_NAME, BASE_DIR, CORS_ORIGINS, IS_PRODUCTION, METRICS_TOKEN
from .db import SessionLocal, get_db, init_db
from .deps import bearer, get_current_user
from .routers import (
    auth,
    admin_audits,
    admin_backups,
    admin_client_errors,
    admin_commerce,
    admin_dashboard,
    admin_enterprises,
    admin_health,
    admin_invoices,
    admin_platform,
    admin_security,
    admin_tickets,
    console_api,
    console_channels,
    console_compliance,
    console_finance,
    console_inbound,
    console_invoices,
    console_links,
    console_materials,
    console_members,
    console_ops,
    console_recycle,
    console_exports,
    console_schedules,
    console_security,
    console_sms,
    console_subscriptions,
    console_tag_rules,
    console_team,
    console_tickets,
    csp_report,
    open_api,
    public,
    short,
)
from .models import ApiCallLog, ApiKey, User
from .security import hash_api_key, verify_password
from .seed import DEFAULT_ADMIN_PASSWORD, seed_if_empty
from .services import locks, observability
from .services.engine import engine as sms_engine
from .services.exports import worker as export_worker
from .services.scheduler import scheduler
from .services.sensitive import seed_words

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("sms")

FRONTEND_DIST = BASE_DIR.parent / "frontend" / "dist"


def warn_default_admin_password() -> None:
    """生产环境启动自检：平台超管仍是内置默认口令时打一条 CRITICAL 中文告警。

    只提示不阻断启动（改密顺序不当会把运维锁在门外），登录后前端会强制跳转账号设置改密。
    """
    if not IS_PRODUCTION:
        return
    try:
        with SessionLocal() as db:
            admin = db.scalar(select(User).where(User.username == "admin"))
            if admin and verify_password(DEFAULT_ADMIN_PASSWORD, admin.password_hash):
                logger.critical(
                    "【安全告警】平台超级管理员 admin 仍在使用内置默认口令，生产环境禁止使用默认口令上线："
                    "请立即登录并按提示修改为强口令（也可用 ADMIN_PASSWORD 环境变量指定初始口令后重新初始化）。"
                )
    except Exception:  # noqa: BLE001  自检失败不阻断启动
        logger.warning("启动口令自检失败（已忽略）", exc_info=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    # 种子数据同样需要跨进程互斥：两个 worker 同时往空库写 admin 用户会撞 UNIQUE 约束
    with locks.lock("db:seed", 60) as acquired:
        if acquired:
            try:
                with SessionLocal() as db:
                    seed_if_empty(db)
                    seed_words(db)
            except Exception:  # noqa: BLE001  另一进程可能已完成初始化，失败只记录警告不阻断启动
                logger.warning("种子数据初始化失败（可能已由其他进程完成），继续启动", exc_info=True)
        else:
            logger.info("其他进程正在初始化种子数据，本进程跳过")
    warn_default_admin_password()
    await sms_engine.start()
    await scheduler.start()
    await export_worker.start()
    yield
    await export_worker.stop()
    await scheduler.stop()
    await sms_engine.stop()


# 生产环境不再对外暴露接口文档与 OpenAPI 描述，避免向未认证访问者泄露完整接口面
DOCS_KWARGS = (
    {"docs_url": None, "redoc_url": None, "openapi_url": None}
    if IS_PRODUCTION
    else {"docs_url": "/api/docs", "openapi_url": "/api/openapi.json"}
)

app = FastAPI(title=APP_NAME, version="1.0.0", lifespan=lifespan, **DOCS_KWARGS)

# 跨域收紧：只放行 CORS_ORIGINS 里显式登记的来源（留空即只允许同源），不再使用通配符；
# 不使用 Cookie 凭证（令牌走 Authorization 头），因此 allow_credentials 关闭。
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
# 静态资源与 JSON 响应统一 gzip，前端 vendor 分包体积可压缩约 60%
app.add_middleware(GZipMiddleware, minimum_size=1024)

for module in (
    auth,
    console_members,
    console_sms,
    console_channels,
    console_finance,
    console_compliance,
    console_inbound,
    console_invoices,
    console_api,
    console_links,
    console_exports,
    console_materials,
    console_schedules,
    console_subscriptions,
    console_ops,
    console_recycle,
    console_team,
    console_security,
    console_tickets,
    console_tag_rules,
    admin_dashboard,
    admin_enterprises,
    admin_audits,
    admin_health,
    admin_platform,
    admin_commerce,
    admin_backups,
    admin_invoices,
    admin_security,
    admin_tickets,
    admin_client_errors,
    open_api,
    public,
    short,
):
    app.include_router(module.router)

# 前端错误上报无需登录，单独挂载（管理端接口见 admin_client_errors.router）
app.include_router(admin_client_errors.report_router)
# CSP 违规上报：浏览器按 Content-Security-Policy 的 report-uri 自动提交
app.include_router(csp_report.router)


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
}
# CSP 违规上报地址由本服务自己接收（见 routers/csp_report.py），免登录
CSP_REPORT_URI = "/api/csp-report"
CSP_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; connect-src 'self'; font-src 'self' data:; "
    "object-src 'none'; base-uri 'self'; frame-ancestors 'self'; "
    f"report-uri {CSP_REPORT_URI};"
)
# 设为 1 时改用 Content-Security-Policy-Report-Only：只上报不拦截，便于先观察再收紧
CSP_REPORT_ONLY_ENV = "CSP_REPORT_ONLY"
HSTS_HEADER = ("Strict-Transport-Security", "max-age=31536000; includeSubDomains")


# 全局并发上限：超出后立即返回 503，避免请求在事件循环/线程池里无限排队导致进程僵死
MAX_CONCURRENT_REQUESTS = 64
BUSY_BODY = json.dumps({"detail": "服务繁忙，请稍后重试"}, ensure_ascii=False).encode("utf-8")


def _write_api_call_log(scope: dict, status_code: int) -> None:
    """用独立会话写开放接口调用日志：任何异常只记日志，绝不影响主请求。"""
    try:
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers") or []
        }
        access_key = headers.get("x-api-key", "").strip()
        with SessionLocal() as db:
            key = (
                # 密钥只存哈希：按摘要查询，同时兼容尚未迁移的历史明文记录
                db.scalar(
                    select(ApiKey).where(
                        ApiKey.key_hash.in_([hash_api_key(access_key), access_key])
                    )
                )
                if access_key
                else None
            )
            forwarded = headers.get("x-forwarded-for", "")
            client = scope.get("client")
            ip = forwarded.split(",")[0].strip() or (client[0] if client else "")
            db.add(
                ApiCallLog(
                    enterprise_id=key.enterprise_id if key else None,
                    api_key_id=key.id if key else None,
                    path=scope.get("path", ""),
                    method=scope.get("method", ""),
                    ip=ip,
                    status_code=status_code,
                )
            )
            db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("开放接口调用日志写入失败")


class OpenApiAuditMiddleware:
    """开放接口审计：只在响应结束后用独立 SessionLocal 落库，异常不外抛。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/open/"):
            await self.app(scope, receive, send)
            return

        status = 0

        async def send_wrapper(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message.get("status", 0))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            # 响应已结束（含 400/404/500）再落库；放到线程池，避免阻塞事件循环
            await run_in_threadpool(_write_api_call_log, scope, status or 500)


class ObservabilityMiddleware:
    """可观测性：生成 request_id、回写 X-Request-Id、记录耗时/状态码与单行 JSON 日志。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = ASGIRequest(scope)
        request_id = observability.new_request_id()
        request.state.request_id = request_id
        started = time.perf_counter()
        status = 0

        async def send_wrapper(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message.get("status", 0))
                headers = MutableHeaders(scope=message)
                headers[observability.REQUEST_ID_HEADER] = request_id
                # 代登录会话标明发起人：鉴权层解析 act 后写入 request.state，供排查与前端识别
                impersonated_by = getattr(request.state, "impersonated_by", "")
                if impersonated_by:
                    headers["X-Impersonated-By"] = impersonated_by
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:  # noqa: BLE001  异常请求同样计入指标后继续抛出
            observability.record_request(request, 500, (time.perf_counter() - started) * 1000)
            raise
        observability.record_request(request, status, (time.perf_counter() - started) * 1000)


class ConcurrencyGuardMiddleware:
    """轻量并发保护：全局并发超过上限立即返回 503 JSON，不再排队等连接池。"""

    def __init__(self, app, limit: int = MAX_CONCURRENT_REQUESTS) -> None:
        self.app = app
        self.limit = limit
        self._active = 0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # 判断与自增之间没有 await，单事件循环内即为原子操作
        if self._active >= self.limit:
            await send(
                {
                    "type": "http.response.start",
                    "status": 503,
                    "headers": [
                        (b"content-type", b"application/json; charset=utf-8"),
                        (b"content-length", str(len(BUSY_BODY)).encode("latin-1")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": BUSY_BODY})
            return
        self._active += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self._active -= 1


def csp_header() -> dict[str, str]:
    """按 CSP_REPORT_ONLY 开关返回 CSP 头：只报告模式下浏览器仅上报不拦截。"""
    name = (
        "Content-Security-Policy-Report-Only"
        if os.getenv(CSP_REPORT_ONLY_ENV, "").strip() == "1"
        else "Content-Security-Policy"
    )
    return {name: CSP_POLICY}


class SecurityHeadersMiddleware:
    """为所有响应补充浏览器侧安全响应头（含静态资源与接口）。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers") or []
        }
        headers = {**SECURITY_HEADERS, **csp_header()}
        proto = incoming.get("x-forwarded-proto", "").split(",")[0].strip()
        if proto == "https" or scope.get("scheme") == "https":
            headers[HSTS_HEADER[0]] = HSTS_HEADER[1]

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                target = MutableHeaders(scope=message)
                for name, value in headers.items():
                    target[name] = value
            await send(message)

        await self.app(scope, receive, send_wrapper)


# 注册顺序即洋葱模型顺序（后注册的更外层）：安全头 → 可观测性 → 并发保护 → 开放接口审计
app.add_middleware(OpenApiAuditMiddleware)
app.add_middleware(ConcurrencyGuardMiddleware)
app.add_middleware(ObservabilityMiddleware)
app.add_middleware(SecurityHeadersMiddleware)


@app.exception_handler(OverflowError)
def handle_int_overflow(request: ASGIRequest, exc: OverflowError):
    """超范围整数（如 id=10^22）在数据库绑定阶段会抛 OverflowError，按参数错误返回 400。"""
    logger.warning("请求参数整数溢出：%s %s", request.method, request.url.path)
    return JSONResponse({"detail": "参数超出允许范围"}, status_code=400)


@app.get("/api/health")
def health():
    return {"status": "ok", "service": APP_NAME}


METRICS_AUTH_ERROR = "指标接口需要鉴权：请携带平台管理员令牌，或配置 METRICS_TOKEN 后使用 X-Metrics-Token 请求头"


def require_metrics_access(
    request: ASGIRequest,
    credentials=Depends(bearer),
    db: Session = Depends(get_db),
) -> None:
    """指标出口鉴权：X-Metrics-Token 与平台管理员令牌满足其一即可。

    METRICS_TOKEN 为空时采集器令牌通道关闭；两种方式都不满足统一返回 401，
    不区分"没带令牌"与"令牌无效"，避免给爆破者额外信息。
    """
    access_token = (request.headers.get("X-Metrics-Token") or "").strip()
    if METRICS_TOKEN and access_token and hmac.compare_digest(
        access_token.encode(), METRICS_TOKEN.encode()
    ):
        return
    try:
        user = get_current_user(request, credentials, db)
    except HTTPException as exc:
        raise HTTPException(status_code=401, detail=METRICS_AUTH_ERROR) from exc
    if user.role != "admin":
        raise HTTPException(status_code=401, detail=METRICS_AUTH_ERROR)


@app.get("/api/metrics")
def metrics(db: Session = Depends(get_db), _: None = Depends(require_metrics_access)):
    """对外指标出口：Prometheus 文本格式，仅暴露聚合指标与业务队列口径。"""
    counters, durations = observability.metrics.snapshot()
    gauges = observability.business_gauges(db)
    text = observability.render_prometheus(counters, durations, gauges)
    return PlainTextResponse(text, media_type="text/plain; version=0.0.4; charset=utf-8")


if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="接口不存在")
        if full_path and (FRONTEND_DIST / full_path).is_file():
            return FileResponse(FRONTEND_DIST / full_path)
        return FileResponse(FRONTEND_DIST / "index.html")

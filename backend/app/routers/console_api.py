import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, now
from ..deps import get_enterprise_context, log
from ..models import ApiCallLog, ApiKey, Enterprise, User
from ..schemas import ApiKeyIn, ApiKeyUpdateIn
from ..security import api_key_prefix, hash_api_key
from ..serializers import api_key_dict
from ..services.webhook import send_webhook

router = APIRouter(prefix="/api/console", tags=["企业-开放接口"])

# 企业还没有可用密钥时，文档中的鉴权示例使用占位值
PLACEHOLDER_ACCESS_KEY = "access_key_here"

COMMON_ERRORS = [
    {"status": 401, "detail": "缺少 X-Api-Key 请求头", "desc": "请求未携带鉴权头"},
    {"status": 401, "detail": "API Key 无效或已停用", "desc": "access_key 不存在，或密钥被停用 / 删除"},
    {"status": 403, "detail": "企业账号不可用，请联系平台", "desc": "企业已停用或入驻资料未通过审核"},
    {"status": 403, "detail": "调用 IP 不在白名单内", "desc": "密钥配置了 IP 白名单，来源 IP 不在名单中"},
    {"status": 429, "detail": "已超出该密钥的每日调用配额（N 次），请明日再试或联系企业管理员调整", "desc": "当日调用次数达到 daily_quota"},
    {"status": 503, "detail": "服务繁忙，请稍后重试", "desc": "平台并发达到上限，稍后重试即可"},
]


def _new_credentials() -> tuple[str, str]:
    return f"ak_{secrets.token_hex(10)}", f"sk_{secrets.token_hex(16)}"


def _endpoint_docs() -> list[dict]:
    """开放接口文档正文：字段与 open_api.py 的实际返回保持一致。"""
    return [
        {
            "key": "send",
            "method": "POST",
            "path": "/send",
            "title": "发送短信",
            "description": (
                "创建短信发送任务。content 必填且不超过 500 字；phones / group_ids / tags 至少提供一个，"
                "三者是并集关系。signature_id 留空时自动取该企业第一条审核通过的签名。"
                "任务创建后返回 campaign_id，随后可用状态接口追踪进度。"
            ),
            "request_example": {
                "title": "会员积分提醒",
                "content": "尊敬的会员，您本月的积分即将到账，请留意查收。",
                "signature_id": None,
                "phones": ["13800001111", "13800002222"],
                "group_ids": [],
                "tags": [],
                "send_type": "now",
                "scheduled_at": None,
            },
            "response_example": {
                "code": 0,
                "message": "success",
                "data": {
                    "campaign_id": 1024,
                    "status": "queued",
                    "total_count": 2,
                    "parts": 2,
                    "cost": 0.1,
                    "excluded_blacklist": 0,
                    "excluded_freq": 0,
                },
            },
            "fields": [
                {"name": "content", "type": "string", "required": True, "desc": "短信正文，≤500 字，不能为空"},
                {"name": "title", "type": "string", "required": False, "desc": "任务名称，留空自动生成「API 任务 月日时分秒」"},
                {"name": "signature_id", "type": "int", "required": False, "desc": "签名 ID，留空取第一条审核通过的签名"},
                {"name": "phones", "type": "string[]", "required": False, "desc": "手机号列表"},
                {"name": "group_ids", "type": "int[]", "required": False, "desc": "会员分组 ID 列表"},
                {"name": "tags", "type": "string[]", "required": False, "desc": "会员标签列表"},
                {"name": "send_type", "type": "string", "required": False, "desc": "now 立即发送（默认）/ schedule 定时发送"},
                {"name": "scheduled_at", "type": "string", "required": False, "desc": "定时发送时间，ISO 格式，必须晚于当前时间"},
            ],
            "response_fields": [
                {"name": "data.campaign_id", "desc": "任务 ID，用于状态查询"},
                {"name": "data.status", "desc": "queued 已入队 / pending_review 待人工审核"},
                {"name": "data.total_count", "desc": "实际入队的收件人数量（已剔除黑名单与频控）"},
                {"name": "data.parts", "desc": "计费条数，长短信按 70 字/条自动分条累加"},
                {"name": "data.cost", "desc": "预计消费金额（元）"},
                {"name": "data.excluded_blacklist", "desc": "被黑名单剔除的数量"},
                {"name": "data.excluded_freq", "desc": "被频控剔除的数量"},
            ],
            "errors": [
                {"status": 400, "detail": "短信内容不能为空", "desc": "content 为空或只有空格"},
                {"status": 400, "detail": "短信内容不能超过 500 字", "desc": "正文超长"},
                {"status": 400, "detail": "短信内容包含违规词：xxx", "desc": "命中平台敏感词库"},
                {"status": 400, "detail": "短信签名不存在", "desc": "signature_id 不属于当前企业"},
                {"status": 400, "detail": "短信签名尚未通过审核", "desc": "所选签名状态不是 approved"},
                {"status": 400, "detail": "请先在控制台申请并审核通过短信签名", "desc": "企业没有可用签名且未指定 signature_id"},
                {"status": 400, "detail": "没有可发送的收件人（黑名单排除 N 个，频控排除 M 个）", "desc": "筛选后无可发送手机号"},
                {"status": 400, "detail": "账户余额不足，预计消费 X 元，当前余额 Y 元", "desc": "余额低于本次预计费用"},
                {"status": 400, "detail": "定时发送必须提供 scheduled_at", "desc": "send_type=schedule 但未传时间"},
                {"status": 400, "detail": "定时发送时间必须晚于当前时间", "desc": "scheduled_at 早于或等于当前时间"},
                {"status": 422, "detail": "请求体字段校验失败", "desc": "类型不匹配或缺少必填字段，detail 为数组"},
            ],
        },
        {
            "key": "balance",
            "method": "GET",
            "path": "/balance",
            "title": "余额查询",
            "description": "返回企业名称、账户余额、单价以及企业级每日 / 每分钟发送上限，可用于发送前预估剩余可发条数。",
            "request_example": None,
            "response_example": {
                "code": 0,
                "data": {
                    "enterprise": "云信通示例科技",
                    "balance": 100.0,
                    "price": 0.05,
                    "daily_limit": 5000,
                    "minute_limit": 60,
                },
            },
            "fields": [],
            "response_fields": [
                {"name": "data.enterprise", "desc": "企业名称"},
                {"name": "data.balance", "desc": "账户余额（元）"},
                {"name": "data.price", "desc": "短信单价（元/条）"},
                {"name": "data.daily_limit", "desc": "企业每日发送上限（条）"},
                {"name": "data.minute_limit", "desc": "企业每分钟发送上限（条）"},
            ],
            "errors": [],
        },
        {
            "key": "signatures",
            "method": "GET",
            "path": "/signatures",
            "title": "签名查询",
            "description": "列出当前企业审核通过（approved）的短信签名，可用于发送时指定 signature_id。",
            "request_example": None,
            "response_example": {"code": 0, "data": [{"id": 1, "content": "优鲜生活"}]},
            "fields": [],
            "response_fields": [
                {"name": "data[].id", "desc": "签名 ID，作为发送接口的 signature_id"},
                {"name": "data[].content", "desc": "签名内容（不含【】），平台发送时自动拼接为【签名】正文"},
            ],
            "errors": [],
        },
        {
            "key": "status",
            "method": "GET",
            "path": "/status/{campaign_id}",
            "title": "任务状态查询",
            "description": "按任务 ID 查询发送进度，detail 为各短信状态的数量分布（pending 待发 / success 已提交 / delivered 已送达 / failed 失败）。",
            "request_example": None,
            "response_example": {
                "code": 0,
                "data": {
                    "campaign_id": 1024,
                    "title": "会员积分提醒",
                    "status": "finished",
                    "total_count": 2,
                    "success_count": 2,
                    "fail_count": 0,
                    "deliver_count": 2,
                    "cost": 0.1,
                    "created_at": "2026-12-29 10:20:30",
                    "finished_at": "2026-12-29 10:21:05",
                    "detail": {"delivered": 2},
                },
            },
            "fields": [],
            "response_fields": [
                {"name": "data.status", "desc": "pending_review 待审核 / queued 排队中 / sending 发送中 / paused 已暂停 / finished 已完成"},
                {"name": "data.success_count", "desc": "提交成功条数"},
                {"name": "data.fail_count", "desc": "发送失败条数"},
                {"name": "data.deliver_count", "desc": "运营商回执确认送达条数"},
                {"name": "data.cost", "desc": "实际消费金额（元）"},
                {"name": "data.detail", "desc": "各短信状态的数量分布，状态不存在时该键不出现"},
            ],
            "errors": [{"status": 404, "detail": "任务不存在", "desc": "campaign_id 不存在或不属于当前企业"}],
        },
    ]


@router.get("/api-docs")
def api_docs(
    request: Request,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    """开放接口文档：内容按真实实现整理，供控制台「接口文档」页展示。"""
    _, enterprise = ctx
    keys = db.scalars(
        select(ApiKey).where(ApiKey.enterprise_id == enterprise.id).order_by(ApiKey.id)
    ).all()
    sample_key = next((item for item in keys if item.status == "enabled"), keys[0] if keys else None)

    used_today = 0
    if sample_key:
        day_start = now().replace(hour=0, minute=0, second=0, microsecond=0)
        used_today = db.scalar(
            select(func.count(ApiCallLog.id)).where(
                ApiCallLog.api_key_id == sample_key.id,
                ApiCallLog.created_at >= day_start,
            )
        ) or 0

    quota = sample_key.daily_quota if sample_key else 0
    base_url = f"{str(request.base_url).rstrip('/')}/api/open/v1"
    return {
        "base_url": base_url,
        "auth": {
            "header": "X-Api-Key",
            # 明文密钥不再落库，文档示例只能给「前缀 + 掩码」，用户需替换为创建时保存的完整密钥
            "example": f"{sample_key.key_prefix}********" if sample_key and sample_key.key_prefix else PLACEHOLDER_ACCESS_KEY,
            "is_placeholder": sample_key is None,
            "key_name": sample_key.name if sample_key else "",
            "ip_whitelist": sample_key.ip_whitelist if sample_key else "",
            "description": (
                "所有接口在请求头携带 X-Api-Key 即可，无需签名。"
                "Secret Key 仅用于校验平台推送的 Webhook 回调签名（X-Sms-Signature，HMAC-SHA256）。"
            ),
        },
        "endpoints": _endpoint_docs(),
        "notes": {
            "base_url": "接口前缀 /api/open/v1，所有请求与响应均为 JSON，时间字段格式为 YYYY-MM-DD HH:MM:SS。",
            "quota": {
                "daily_quota": quota,
                "unlimited": quota <= 0,
                "used_today": used_today,
                "description": (
                    "daily_quota 为该密钥的每日调用上限，0 表示不限制；"
                    "当日调用次数达到上限后该密钥的所有接口返回 429，次日 00:00 重新计数。"
                    "使用该密钥的每次请求（包括返回 400 / 404 等失败结果的请求）都会计入配额。"
                ),
            },
            "retry": [
                "429：配额已用尽，不要立即重试，次日自动恢复或联系企业管理员调整 daily_quota。",
                "503：平台并发繁忙，建议 1s / 3s / 5s 退避后重试。",
                "401 / 403：检查 X-Api-Key、密钥状态与 IP 白名单，重试无意义。",
                "400 / 422：修正请求内容后再提交，原样重试会持续失败。",
                "发送接口没有幂等键，重试可能产生重复短信；超时后请先用 /status/{campaign_id} 确认任务是否已创建。",
            ],
            "error_codes": COMMON_ERRORS,
            "tips": [
                "接口发送同样受签名审核、敏感词、黑名单、频控与企业级每日 / 每分钟上限约束。",
                "开启平台人工审核时，任务状态为 pending_review，审核通过后才会进入发送队列。",
                "短信正文不要重复携带签名内容，正文与签名会按「签名 + 正文」拼接发送。",
            ],
        },
    }


@router.get("/api-keys")
def list_api_keys(
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    items = db.scalars(
        select(ApiKey).where(ApiKey.enterprise_id == enterprise.id).order_by(ApiKey.id.desc())
    ).all()
    return [api_key_dict(i) for i in items]


@router.post("/api-keys")
def create_api_key(
    payload: ApiKeyIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="密钥名称不能为空")
    if len(name) > 50:
        raise HTTPException(status_code=400, detail="密钥名称不能超过 50 字")
    access_key, secret_key = _new_credentials()
    item = ApiKey(
        enterprise_id=enterprise.id,
        name=name,
        # 明文只返回一次给用户，库里只留 sha256 摘要与展示前缀
        key_hash=hash_api_key(access_key),
        key_prefix=api_key_prefix(access_key),
        secret_key=secret_key,
        ip_whitelist=payload.ip_whitelist.strip()[:300],
        webhook_url=payload.webhook_url.strip()[:300],
        daily_quota=max(payload.daily_quota, 0),
        remark=payload.remark.strip()[:200],
    )
    db.add(item)
    log(db, user, "创建开放接口密钥", target=name, enterprise_id=enterprise.id)
    db.commit()
    return api_key_dict(item, include_secret=True, plain_access_key=access_key)


@router.put("/api-keys/{key_id}")
def update_api_key(
    key_id: int,
    payload: ApiKeyUpdateIn,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = db.get(ApiKey, key_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="密钥不存在")
    if payload.name is not None:
        item.name = payload.name.strip()[:50]
    if payload.ip_whitelist is not None:
        item.ip_whitelist = payload.ip_whitelist.strip()[:300]
    if payload.webhook_url is not None:
        item.webhook_url = payload.webhook_url.strip()[:300]
    if payload.daily_quota is not None:
        if payload.daily_quota < 0:
            raise HTTPException(status_code=400, detail="每日调用配额不能为负数")
        item.daily_quota = payload.daily_quota
    if payload.remark is not None:
        item.remark = payload.remark.strip()[:200]
    if payload.status in ("enabled", "disabled"):
        item.status = payload.status
    log(db, user, "修改开放接口密钥", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    return api_key_dict(item)


@router.post("/api-keys/{key_id}/reset")
def reset_api_key(
    key_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = db.get(ApiKey, key_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="密钥不存在")
    access_key, secret_key = _new_credentials()
    item.key_hash = hash_api_key(access_key)
    item.key_prefix = api_key_prefix(access_key)
    item.secret_key = secret_key
    log(db, user, "重置开放接口密钥", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    return api_key_dict(item, include_secret=True, plain_access_key=access_key)


@router.post("/api-keys/{key_id}/test-webhook")
def test_webhook(
    key_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    _, enterprise = ctx
    item = db.get(ApiKey, key_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="密钥不存在")
    if not item.webhook_url:
        raise HTTPException(status_code=400, detail="请先配置回调地址")
    ok, message = send_webhook(
        item.webhook_url,
        item.secret_key,
        {
            "event": "webhook.test",
            "message": "这是一条来自云信通短信平台的测试回调",
            "enterprise_id": enterprise.id,
        },
    )
    return {"success": ok, "message": "测试回调已送达" if ok else f"投递失败：{message}"}


@router.delete("/api-keys/{key_id}")
def delete_api_key(
    key_id: int,
    ctx: tuple[User, Enterprise] = Depends(get_enterprise_context),
    db: Session = Depends(get_db),
):
    user, enterprise = ctx
    item = db.get(ApiKey, key_id)
    if not item or item.enterprise_id != enterprise.id:
        raise HTTPException(status_code=404, detail="密钥不存在")
    db.delete(item)
    log(db, user, "删除开放接口密钥", target=item.name, enterprise_id=enterprise.id)
    db.commit()
    return {"message": "已删除"}

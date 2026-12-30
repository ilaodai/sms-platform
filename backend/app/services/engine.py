import asyncio
import logging
import random
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select

from ..db import SessionLocal, now
from ..models import Campaign, Channel, Enterprise, SmsMessage, Transaction
from ..providers import get_provider
from ..utils import sms_parts
from .alerts import send_alert
from .billing import pick_active_package
from .compliance import freq_limit_hours, recently_sent_phones
from .maintenance import cleanup_history
from .notifications import maybe_auto_recharge, maybe_low_balance
from .recipients import build_content, resolve_members
from .secrets import decrypt_config
from .settings import get_setting, int_setting, send_window_status

logger = logging.getLogger("sms.engine")

BATCH_SIZE = 20
CONCURRENCY = 8

# 这些失败属于业务性拒绝，重试无意义，直接计入最终失败
NON_RETRYABLE_CODES = {
    "INSUFFICIENT_BALANCE",
    "FREQUENCY_LIMIT",
    "BLACKLIST",
    "INVALID_PHONE",
    "SENSITIVE_WORD",
    "INVALID_CONTENT",
}

# 通道级错误（网关异常/网络问题/配置错误）连续出现时触发熔断
CHANNEL_FAIL_THRESHOLD = 10
CHANNEL_ERROR_CODES = {"PROVIDER_EXCEPTION", "NETWORK_ERROR", "BAD_RESPONSE", "CONFIG_ERROR"}
CHANNEL_ERROR_PREFIXES = ("HTTP_", "PROVIDER_", "MOCK_GATEWAY")


def is_channel_error(code: str | None) -> bool:
    text = code or ""
    return text in CHANNEL_ERROR_CODES or text.startswith(CHANNEL_ERROR_PREFIXES)


class SmsEngine:
    """发送引擎：轮询待发送任务 -> 调用通道适配器 -> 写回执与扣费。"""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._running = False
        self._last_delivery_check = datetime.min
        self._last_cleanup = None

    @property
    def running(self) -> bool:
        """只读运行状态，供运维监控读取。"""
        return self._running

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info("短信发送引擎已启动")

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
                logger.exception("发送引擎执行异常")
            await asyncio.sleep(1.5)

    async def _tick(self) -> None:
        with SessionLocal() as db:
            allowed, reason = send_window_status(db)
            campaign_ids = (
                db.scalars(
                    select(Campaign.id)
                    .where(
                        Campaign.status.in_(["queued", "sending"]),
                        Campaign.deleted_at.is_(None),
                        or_(
                            Campaign.send_type == "now",
                            Campaign.scheduled_at.is_(None),
                            Campaign.scheduled_at <= now(),
                        ),
                    )
                    .order_by(Campaign.id)
                    .limit(2)
                ).all()
                if allowed
                else []
            )
            if not allowed and reason:
                logger.debug("发送窗口未开启：%s", reason)
        for campaign_id in campaign_ids:
            await self._process_campaign(campaign_id)
        await self._simulate_delivery()
        await self._maybe_cleanup()

    async def _maybe_cleanup(self) -> None:
        """每天按保留策略清理一次历史明细，避免数据无限增长。"""
        today = datetime.now().date()
        if self._last_cleanup == today:
            return
        self._last_cleanup = today
        with SessionLocal() as db:
            if get_setting(db, "auto_cleanup_enabled") != "1":
                return
            result = cleanup_history(db)
            if any(result.values()):
                logger.info("自动清理历史数据：%s", result)
            db.commit()

    def _channel_candidates(self, db, campaign: Campaign) -> list[Channel]:
        """返回可用通道列表，任务指定通道优先，其余用于故障切换。

        通道范围：本企业专属通道 + 平台级通道（enterprise_id 为空），
        企业级通道不会串到其他企业；排序仍为默认通道优先。
        """
        candidates = list(
            db.scalars(
                select(Channel)
                .where(
                    Channel.status == "enabled",
                    or_(
                        Channel.enterprise_id == campaign.enterprise_id,
                        Channel.enterprise_id.is_(None),
                    ),
                )
                .order_by(Channel.is_default.desc(), Channel.id)
            ).all()
        )
        if campaign.channel_id:
            preferred = next((c for c in candidates if c.id == campaign.channel_id), None)
            if preferred:
                candidates = [preferred] + [c for c in candidates if c.id != preferred.id]
        return candidates

    def _apply_failure(
        self,
        campaign: Campaign,
        message: SmsMessage,
        result,
        retry_enabled: bool,
        retry_max: int,
        retry_interval: int,
        immediate: bool = False,
    ) -> bool:
        """处理单条失败：可重试则回退待发送队列，返回 True；否则记为最终失败。"""
        code = result.error_code or ""
        if retry_enabled and message.retry_count < retry_max and code not in NON_RETRYABLE_CODES:
            message.retry_count = (message.retry_count or 0) + 1
            message.status = "pending"
            message.error_code = code
            message.error_msg = (result.error_msg or "")[:200]
            message.sent_at = None
            message.next_retry_at = None if immediate else now() + timedelta(seconds=retry_interval)
            return True
        message.status = "failed"
        message.error_code = code
        message.error_msg = result.error_msg
        message.sent_at = now()
        message.next_retry_at = None
        campaign.fail_count += 1
        return False

    async def _process_campaign(self, campaign_id: int) -> None:
        with SessionLocal() as db:
            campaign = db.get(Campaign, campaign_id)
            if not campaign or campaign.deleted_at or campaign.status not in ("queued", "sending"):
                return
            enterprise = db.get(Enterprise, campaign.enterprise_id)
            if not enterprise or enterprise.status != "active":
                campaign.status = "paused"
                campaign.pause_reason = "企业账号状态异常，任务已暂停"
                db.commit()
                return
            channels = self._channel_candidates(db, campaign)
            if not channels:
                campaign.status = "paused"
                campaign.pause_reason = "平台暂无可用短信通道"
                send_alert(
                    db,
                    "warning",
                    "任务暂停：平台无可用通道",
                    f"任务「{campaign.title}」（ID {campaign.id}）因平台暂无可用短信通道已暂停，请检查通道配置。",
                    source="campaign",
                )
                db.commit()
                return
            channel = channels[0]
            if campaign.channel_id != channel.id:
                campaign.channel_id = channel.id

            if campaign.status == "queued":
                campaign.status = "sending"
                campaign.started_at = campaign.started_at or now()
                db.commit()

            # 首次进入发送时，把收件人快照展开为短信明细
            if not db.scalar(select(func.count(SmsMessage.id)).where(SmsMessage.campaign_id == campaign.id)):
                members = resolve_members(db, enterprise.id, campaign.recipient or {})
                # A/B 测试：按顺序把前 ab_split% 的收件人划为 A 版，其余为 B 版
                ab_enabled = bool(campaign.ab_enabled) and bool((campaign.content_b or "").strip())
                a_count = round(len(members) * (campaign.ab_split or 50) / 100) if ab_enabled else 0
                for index, member in enumerate(members):
                    variant = ""
                    source = None
                    if ab_enabled:
                        variant = "A" if index < a_count else "B"
                        source = campaign.content if variant == "A" else campaign.content_b
                    content = build_content(campaign, member, source)
                    db.add(
                        SmsMessage(
                            campaign_id=campaign.id,
                            enterprise_id=enterprise.id,
                            member_id=member.id,
                            phone=member.phone,
                            content=content,
                            variant=variant,
                            parts=sms_parts(content),
                            status="pending",
                            provider=channel.provider,
                        )
                    )
                db.commit()

            retry_enabled = get_setting(db, "auto_retry_enabled") == "1"
            retry_max = max(int_setting(db, "auto_retry_max", 3), 1)
            retry_interval = max(int_setting(db, "auto_retry_interval", 60), 5)
            channel_index = 0
            today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            freq_hours = freq_limit_hours(db)
            recent_phones = recently_sent_phones(db, enterprise.id, freq_hours) if freq_hours else set()
            # 当前正在消耗的套餐，为空表示按余额扣费
            current_package = None

            while True:
                db.refresh(campaign)
                if campaign.status != "sending":
                    return
                allowed, reason = send_window_status(db)
                if not allowed:
                    logger.info("任务 %s 暂停下发：%s", campaign.id, reason)
                    return
                channel = channels[channel_index]
                provider = get_provider(channel.provider)
                # 通道密钥落库时已加密，发送前解密为本轮配置（每批解密一次）
                channel_config = decrypt_config(channel.config or {})
                batch = db.scalars(
                    select(SmsMessage)
                    .where(
                        SmsMessage.campaign_id == campaign.id,
                        SmsMessage.status == "pending",
                        or_(SmsMessage.next_retry_at.is_(None), SmsMessage.next_retry_at <= now()),
                    )
                    .order_by(SmsMessage.id)
                    .limit(BATCH_SIZE)
                ).all()
                if not batch:
                    break

                # 同号频控：窗口内已成功发送的号码不再重复下发，计入失败明细
                if freq_hours:
                    blocked = [m for m in batch if m.phone in recent_phones]
                    for message in blocked:
                        message.status = "failed"
                        message.error_code = "FREQUENCY_LIMIT"
                        message.error_msg = f"频控拦截：该号码 {freq_hours} 小时内已发送过短信"
                        message.sent_at = now()
                        campaign.fail_count += 1
                    if blocked:
                        db.commit()
                    batch = [m for m in batch if m.phone not in recent_phones]
                    if not batch:
                        continue

                sent_today = db.scalar(
                    select(func.count(SmsMessage.id)).where(
                        SmsMessage.enterprise_id == enterprise.id,
                        SmsMessage.sent_at >= today_start,
                    )
                )
                if sent_today >= enterprise.daily_limit:
                    campaign.status = "paused"
                    campaign.pause_reason = f"已达企业每日发送上限 {enterprise.daily_limit} 条"
                    send_alert(
                        db,
                        "warning",
                        "任务暂停：达到每日发送上限",
                        f"企业「{enterprise.name}」的任务「{campaign.title}」已达每日上限 "
                        f"{enterprise.daily_limit} 条，任务已暂停。",
                        source="campaign",
                    )
                    db.commit()
                    return

                # 每分钟速率控制：按最近 60 秒已下发条数动态收缩本批大小
                minute_limit = enterprise.minute_limit or 0
                if minute_limit > 0:
                    minute_start = datetime.now() - timedelta(seconds=60)
                    sent_last_minute = db.scalar(
                        select(func.count(SmsMessage.id)).where(
                            SmsMessage.enterprise_id == enterprise.id,
                            SmsMessage.sent_at >= minute_start,
                        )
                    ) or 0
                    if sent_last_minute >= minute_limit:
                        logger.info(
                            "企业 %s 触发每分钟上限 %s 条，等待下一个时间窗", enterprise.id, minute_limit
                        )
                        return
                    batch = batch[: max(minute_limit - sent_last_minute, 1)]

                # 明细记录实际下发通道，便于统计与回执匹配
                for message in batch:
                    message.provider = channel.provider

                # 部分通道商（如漫道）要求正文自带【签名】前缀，而任务内容入库时签名已被剥离，
                # 这里按通道能力决定是否补回，避免真实通道因缺签名被拒
                content_prefix = ""
                if getattr(provider, "needs_signature_prefix", False):
                    sign_text = (campaign.signature_text or "").strip()
                    if sign_text:
                        content_prefix = f"【{sign_text}】"

                async def send_one(message: SmsMessage):
                    content = message.content
                    if content_prefix and not content.startswith("【"):
                        content = content_prefix + content
                    try:
                        return await provider.send(message.phone, content, channel_config)
                    except Exception as exc:  # noqa: BLE001
                        from ..providers.base import SendResult

                        logger.exception("通道发送异常")
                        return SendResult(False, error_code="PROVIDER_EXCEPTION", error_msg=str(exc)[:180])

                sem = asyncio.Semaphore(CONCURRENCY)

                async def guarded(message: SmsMessage):
                    async with sem:
                        return await send_one(message)

                results = await asyncio.gather(*(guarded(m) for m in batch))
                db.refresh(enterprise)

                channel_error = False
                channel_fails = 0
                batch_success = 0
                for message, result in zip(batch, results):
                    if result.success:
                        batch_success += 1
                        cost = campaign.unit_price_cent * message.parts
                        # 计费优先级：有效期内的套餐额度优先，其次才从余额扣费
                        if current_package is None or current_package.status != "active":
                            current_package = pick_active_package(db, enterprise.id)
                        if current_package is not None:
                            current_package.used = (current_package.used or 0) + 1
                            if current_package.used >= (current_package.total or 0):
                                current_package.status = "used_up"
                                # 立即落库，避免同批下一条重复命中已用尽的套餐
                                db.flush()
                            message.status = "success"
                            message.provider_msg_id = result.provider_msg_id
                            message.cost_cent = 0
                            message.package_used = True
                            message.sent_at = now()
                            campaign.success_count += 1
                            recent_phones.add(message.phone)
                            continue
                        if enterprise.balance_cent < cost:
                            message.status = "failed"
                            message.error_code = "INSUFFICIENT_BALANCE"
                            message.error_msg = "企业余额不足"
                            message.sent_at = now()
                            campaign.fail_count += 1
                            continue
                        enterprise.balance_cent -= cost
                        message.status = "success"
                        message.provider_msg_id = result.provider_msg_id
                        message.cost_cent = cost
                        message.sent_at = now()
                        campaign.success_count += 1
                        # 实际费用在任务完成时按明细汇总，避免与创建时写入的预估值重复累加
                        recent_phones.add(message.phone)
                    else:
                        if is_channel_error(result.error_code):
                            channel_error = True
                            channel_fails += 1
                        self._apply_failure(
                            campaign, message, result, retry_enabled, retry_max, retry_interval
                        )

                # 通道健康度：有成功则清零，连续通道级失败达到阈值自动熔断
                if batch_success:
                    channel.fail_streak = 0
                elif channel_fails:
                    channel.fail_streak = (channel.fail_streak or 0) + channel_fails
                db.commit()

                if channel.fail_streak >= CHANNEL_FAIL_THRESHOLD and channel.status == "enabled":
                    channel.status = "disabled"
                    channel.disabled_reason = (
                        f"连续 {channel.fail_streak} 次通道级失败，已自动熔断，请检查配置后重新启用"
                    )
                    logger.warning("通道 %s 连续失败 %s 次，已自动熔断", channel.name, channel.fail_streak)
                    send_alert(
                        db,
                        "critical",
                        f"通道自动熔断：{channel.name}",
                        f"通道「{channel.name}」（provider={channel.provider}）连续 {channel.fail_streak} 次"
                        f"通道级失败，已自动熔断停用，请检查网关配置后重新启用。",
                        source="channel",
                    )
                    db.commit()

                if channel.status != "enabled":
                    if len(channels) > 1:
                        channels = [c for c in channels if c.id != channel.id]
                        channel_index = 0
                        campaign.channel_id = channels[0].id
                        for message in batch:
                            if message.status == "pending":
                                message.next_retry_at = None
                        db.commit()
                    else:
                        campaign.status = "paused"
                        campaign.pause_reason = "短信通道连续异常已自动熔断，请联系平台管理员检查通道"
                        db.commit()
                        return
                # 整批都因通道异常失败时，切换备用通道并让这批消息立即重发
                elif channel_error and len(channels) > 1 and all(not item.success for item in results):
                    channel_index = (channel_index + 1) % len(channels)
                    fallback = channels[channel_index]
                    logger.warning(
                        "任务 %s 通道 %s 异常，切换备用通道 %s", campaign.id, channel.name, fallback.name
                    )
                    campaign.channel_id = fallback.id
                    for message in batch:
                        if message.status == "pending":
                            message.next_retry_at = None
                    db.commit()

                # 扣费后先尝试按规则自动充值，再判断是否需要余额预警
                maybe_auto_recharge(db, enterprise)
                maybe_low_balance(db, enterprise)
                db.commit()

                db.refresh(enterprise)
                if enterprise.balance_cent < campaign.unit_price_cent:
                    # 仍有可用套餐额度时不因余额不足暂停，套餐耗尽后才会暂停
                    if pick_active_package(db, enterprise.id) is None:
                        campaign.status = "paused"
                        campaign.pause_reason = "企业余额不足，请充值后继续发送"
                        send_alert(
                            db,
                            "warning",
                            "任务暂停：企业余额不足",
                            f"企业「{enterprise.name}」余额 {enterprise.balance_cent / 100:.2f} 元不足，"
                            f"任务「{campaign.title}」已暂停，请通知客户充值。",
                            source="balance",
                        )
                        db.commit()
                        return

            db.refresh(campaign)
            remaining = db.scalar(
                select(func.count(SmsMessage.id)).where(
                    SmsMessage.campaign_id == campaign.id, SmsMessage.status == "pending"
                )
            )
            if remaining == 0:
                campaign.status = "finished"
                campaign.finished_at = now()
                # 实际消费按明细汇总：创建时写入的 total_cost_cent 只是预估，
                # 套餐额度支付的明细 cost_cent 为 0，直接用它记账会与余额变动不一致
                actual_cost_cent = int(
                    db.scalar(
                        select(func.coalesce(func.sum(SmsMessage.cost_cent), 0)).where(
                            SmsMessage.campaign_id == campaign.id
                        )
                    )
                    or 0
                )
                campaign.total_cost_cent = actual_cost_cent
                if actual_cost_cent > 0:
                    db.add(
                        Transaction(
                            enterprise_id=enterprise.id,
                            type="consume",
                            amount_cent=-actual_cost_cent,
                            balance_after=enterprise.balance_cent,
                            remark=f"短信群发消费：{campaign.title}",
                            operator="system",
                            campaign_id=campaign.id,
                        )
                    )
                db.commit()
                logger.info("任务 %s 发送完成：成功 %s 条", campaign.id, campaign.success_count)

    async def _simulate_delivery(self) -> None:
        """模拟运营商回执：mock 通道发送成功的短信，数秒后回写送达状态。"""
        if (datetime.now() - self._last_delivery_check).total_seconds() < 3:
            return
        self._last_delivery_check = datetime.now()
        with SessionLocal() as db:
            rows = db.scalars(
                select(SmsMessage)
                .where(
                    SmsMessage.status == "success",
                    SmsMessage.provider == "mock",
                    SmsMessage.delivered_at.is_(None),
                    SmsMessage.sent_at.is_not(None),
                )
                .order_by(SmsMessage.id.desc())
                .limit(80)
            ).all()
            changed: dict[int, int] = {}
            for message in rows:
                if message.sent_at and (datetime.now() - message.sent_at).total_seconds() < 4:
                    continue
                if random.random() < 0.9:
                    message.status = "delivered"
                    message.delivered_at = now()
                    changed[message.campaign_id] = changed.get(message.campaign_id, 0) + 1
            for campaign_id, count in changed.items():
                campaign = db.get(Campaign, campaign_id)
                if campaign:
                    campaign.deliver_count += count
            db.commit()


engine = SmsEngine()

import asyncio
import random
import uuid

from .base import BaseProvider, SendResult, field, register


@register
class MockProvider(BaseProvider):
    """本地模拟通道：无需任何账号即可完整跑通发送、回执与计费流程。"""

    code = "mock"
    name = "模拟通道（演示）"
    description = "模拟运营商网关，可配置成功率与固定失败号码，用于本地演示与联调。"
    fields = [
        field("success_rate", "模拟成功率", "number", False, default=95, help="0-100，默认 95"),
        field("latency_ms", "模拟耗时(毫秒)", "number", False, default=60),
        field("fail_phones", "必失败号码", "textarea", False, default="", help="多个号码用逗号或换行分隔"),
    ]

    async def send(self, phone: str, content: str, config: dict) -> SendResult:
        latency = int(config.get("latency_ms") or 60)
        if latency:
            await asyncio.sleep(min(latency, 500) / 1000)
        fail_phones = str(config.get("fail_phones") or "").replace("\n", ",").split(",")
        fail_phones = [p.strip() for p in fail_phones if p.strip()]
        if phone in fail_phones:
            return SendResult(False, error_code="MOCK_BLACKLIST", error_msg="号码在通道黑名单中")
        if phone.endswith("0000"):
            return SendResult(False, error_code="MOCK_UNREACHABLE", error_msg="空号或停机")
        rate = float(config.get("success_rate", 95))
        if random.uniform(0, 100) > rate:
            return SendResult(False, error_code="MOCK_GATEWAY_BUSY", error_msg="通道拥塞，请稍后重试")
        return SendResult(True, provider_msg_id=f"MOCK{uuid.uuid4().hex[:18].upper()}")

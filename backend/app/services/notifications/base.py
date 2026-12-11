"""通知渠道推送抽象基类、标准化告警事件模型与 SSRF 安全 HTTP 客户端（工程规范 §3 / §4.2 表5/表6 / §9.3）。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.exceptions import SSRFBlockedError
from app.core.logging import scrub_sensitive_text
from app.core.ssrf import validate_target_ssrf

DEFAULT_NOTIFY_TIMEOUT_SEC = 10.0


class NotificationDeliveryError(Exception):
    """通知渠道上游拒绝或网络异常（消息自动经敏感词过滤，严禁泄露 Webhook Token 或密码）。"""

    def __init__(self, message: str) -> None:
        cleaned = scrub_sensitive_text(message)
        super().__init__(cleaned)
        self.message = cleaned


@dataclass(frozen=True, slots=True)
class AlertEvent:
    """统一跨渠道告警事件载荷。"""

    event_key: str
    event_type: str  # "sub_expiring" | "trial_expiring" | "low_balance" | "budget_exceeded" | "usage_spike" | "infra_expiring" | "probe_failed" | "test"
    level: str  # "info" | "warning" | "critical"
    title: str
    content: str


class NotificationAdapter(ABC):
    """三类通知渠道（飞书 / 钉钉 / SMTP）统一抽象基类。"""

    channel_type: str

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    def create_http_client(self, timeout_sec: float = DEFAULT_NOTIFY_TIMEOUT_SEC) -> httpx.AsyncClient:
        """创建无自动重定向的异步客户端，防止恶意 Webhook 302 跳转探测宿主机内网。"""
        return httpx.AsyncClient(
            follow_redirects=False,
            timeout=httpx.Timeout(timeout_sec),
            transport=self._transport,
            headers={"User-Agent": "PingVault-Notifier/1.0"},
        )

    async def ensure_safe_webhook(self, webhook_url: str) -> None:
        """发送 Webhook 前强制执行 SSRF 门禁校验。"""
        try:
            await validate_target_ssrf(
                webhook_url,
                allow_local=False,
                default_port=443,
                field="webhook_url",
            )
        except SSRFBlockedError:
            raise

    @abstractmethod
    async def send(self, event: AlertEvent, config: dict[str, Any]) -> None:
        """向目标渠道推送一条结构化告警消息；失败统一抛出 `NotificationDeliveryError` 或 `SSRFBlockedError`。"""

"""非阻塞 SMTP 邮件通知适配器：通过 `asyncio.to_thread` 托管标准库 `smtplib` 防止阻塞主事件循环（工程规范 §3 / §4.2 表5）。"""

from __future__ import annotations

import asyncio
import smtplib
import ssl
from collections.abc import Callable
from email.message import EmailMessage
from typing import Any

from app.core.ssrf import validate_target_ssrf
from app.services.notifications.base import (
    DEFAULT_NOTIFY_TIMEOUT_SEC,
    AlertEvent,
    NotificationAdapter,
    NotificationDeliveryError,
)

SmtpSyncSender = Callable[[EmailMessage, dict[str, Any], float], None]


def build_smtp_email_message(event: AlertEvent, config: dict[str, Any]) -> EmailMessage:
    """构造带 `【PingVault】` 标题前缀的 UTF-8 纯文本告警邮件。"""
    from_addr = str(config.get("from_addr") or config.get("username") or "").strip()
    to_addr = str(config.get("to_addr") or "").strip()
    if not from_addr or not to_addr:
        raise NotificationDeliveryError("SMTP 邮件配置缺少发件人 (from_addr) 或收件人 (to_addr)")

    clean_title = (
        event.title if event.title.startswith("【PingVault】") else f"【PingVault】{event.title}"
    )

    msg = EmailMessage()
    msg["Subject"] = clean_title
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg.set_content(
        f"{clean_title}\n"
        f"{'=' * 44}\n\n"
        f"{event.content}\n\n"
        f"告警级别：{event.level.upper()}\n"
        f"事件标识：{event.event_key}\n"
        f"\n—— 由 PingVault 本地数字资产与配额金库自动发送"
    )
    return msg


def _default_sync_smtp_send(
    message: EmailMessage,
    config: dict[str, Any],
    timeout_sec: float,
) -> None:
    """在工作线程中执行同步 SMTP_SSL（默认 465）或 STARTTLS（如 587）认证与投递。"""
    host = str(config.get("host") or "").strip()
    port = int(config.get("port") or 465)
    username = str(config.get("username") or "").strip()
    password = str(config.get("password") or "")
    use_tls = bool(config.get("use_tls", True))

    tls_ctx = ssl.create_default_context()

    if use_tls and port == 465:
        with smtplib.SMTP_SSL(host=host, port=port, timeout=timeout_sec, context=tls_ctx) as server:
            if username:
                server.login(username, password)
            server.send_message(message)
    else:
        with smtplib.SMTP(host=host, port=port, timeout=timeout_sec) as server:
            server.ehlo()
            if use_tls:
                server.starttls(context=tls_ctx)
                server.ehlo()
            if username:
                server.login(username, password)
            server.send_message(message)


class SmtpEmailNotificationAdapter(NotificationAdapter):
    """异步 SMTP 邮件推送实现：前置 SSRF 主机校验 + `asyncio.to_thread` 线程池隔离。"""

    channel_type = "smtp"

    def __init__(self, *, sync_sender: SmtpSyncSender | None = None) -> None:
        super().__init__()
        self._sync_sender = sync_sender or _default_sync_smtp_send

    async def send(self, event: AlertEvent, config: dict[str, Any]) -> None:
        host = str(config.get("host") or "").strip()
        if not host:
            raise NotificationDeliveryError("SMTP 邮件渠道缺少服务器主机地址 (host)")

        try:
            port = int(config.get("port") or 465)
        except (TypeError, ValueError) as exc:
            raise NotificationDeliveryError("SMTP 端口格式不合法") from exc

        # 同样对 SMTP 服务器地址执行 SSRF 防护，禁止通过邮件渠道探测宿主机本地回环或内网服务
        await validate_target_ssrf(
            f"{host}:{port}",
            allow_local=False,
            default_port=port,
            field="host",
        )

        msg = build_smtp_email_message(event, config)

        try:
            await asyncio.to_thread(
                self._sync_sender,
                msg,
                config,
                DEFAULT_NOTIFY_TIMEOUT_SEC,
            )
        except smtplib.SMTPAuthenticationError as exc:
            raise NotificationDeliveryError(
                f"SMTP 邮箱认证失败（请检查授权码或密码）: {exc.smtp_code}"
            ) from exc
        except (smtplib.SMTPException, OSError) as exc:
            raise NotificationDeliveryError(f"SMTP 邮件发送失败: {exc}") from exc

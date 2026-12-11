"""钉钉自定义机器人 Markdown 推送适配器：支持可选 `SEC...` HMAC-SHA256 加签与关键词双兼容（工程规范 §12.5）。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
import urllib.parse
from typing import Any

import httpx

from app.services.notifications.base import (
    AlertEvent,
    NotificationAdapter,
    NotificationDeliveryError,
)


def compute_dingtalk_signature(secret: str, timestamp_ms: int | str | None = None) -> tuple[str, str]:
    """按工程规范 §12.5 钉钉官方规范计算 `(timestamp, sign)`：
    - `string_to_sign = f"{timestamp}\\n{secret}"`
    - `HMAC-SHA256` -> `base64.b64encode` -> `urllib.parse.quote_plus`
    """
    ts_str = str(round(time.time() * 1000)) if timestamp_ms is None else str(timestamp_ms)
    string_to_sign = f"{ts_str}\n{secret}"
    hmac_code = hmac.new(
        secret.encode("utf-8"),
        string_to_sign.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).digest()
    sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
    return ts_str, sign


def build_signed_dingtalk_url(
    webhook_url: str,
    secret: str | None,
    *,
    timestamp_ms: int | str | None = None,
) -> str:
    """若配置了非空加签密钥（如 `SECxxx`），将 `&timestamp={ts}&sign={sign}` 安全拼接到 Webhook URL。"""
    clean_secret = (secret or "").strip()
    if not clean_secret:
        return webhook_url.strip()

    ts_str, sign = compute_dingtalk_signature(clean_secret, timestamp_ms=timestamp_ms)
    sep = "&" if "?" in webhook_url else "?"
    return f"{webhook_url.strip()}{sep}timestamp={ts_str}&sign={sign}"


def build_dingtalk_markdown_payload(event: AlertEvent) -> dict[str, Any]:
    """构造钉钉 Markdown 消息体：标题与正文均强制携带 `【PingVault】` 前缀以同时兼容纯关键词安全模式。"""
    clean_title = (
        event.title if event.title.startswith("【PingVault】") else f"【PingVault】{event.title}"
    )
    level_badge = (
        "🚨 **紧急止损**"
        if event.level == "critical"
        else ("⚠️ **风险预警**" if event.level == "warning" else "✅ **系统通知**")
    )
    md_text = (
        f"### {clean_title}\n\n"
        f"- **级别**：{level_badge}\n"
        f"- **详情**：{event.content}\n"
        f"- **事件键**：`{event.event_key}`"
    )
    return {
        "msgtype": "markdown",
        "markdown": {
            "title": clean_title,
            "text": md_text,
        },
    }


class DingTalkNotificationAdapter(NotificationAdapter):
    """钉钉自定义机器人推送实现（校验 HTTP 响应及钉钉 `errcode == 0`）。"""

    channel_type = "dingtalk"

    async def send(self, event: AlertEvent, config: dict[str, Any]) -> None:
        raw_webhook = str(config.get("webhook_url") or "").strip()
        if not raw_webhook:
            raise NotificationDeliveryError("钉钉渠道缺少 Webhook URL 配置")

        await self.ensure_safe_webhook(raw_webhook)

        secret = str(config.get("secret") or "").strip()
        target_url = build_signed_dingtalk_url(raw_webhook, secret)
        payload = build_dingtalk_markdown_payload(event)

        try:
            async with self.create_http_client() as client:
                resp = await client.post(target_url, json=payload)
        except httpx.TimeoutException as exc:
            raise NotificationDeliveryError("钉钉 Webhook 请求超时（>10s）") from exc
        except httpx.RequestError as exc:
            raise NotificationDeliveryError(f"钉钉 Webhook 网络连接失败: {exc}") from exc

        if resp.status_code >= 400:
            raise NotificationDeliveryError(
                f"钉钉 Webhook 返回 HTTP {resp.status_code}: {resp.text[:160]}"
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise NotificationDeliveryError("钉钉 Webhook 返回非 JSON 响应") from exc

        errcode = body.get("errcode", -1) if isinstance(body, dict) else -1
        if errcode != 0:
            errmsg = body.get("errmsg") if isinstance(body, dict) else "未知错误"
            raise NotificationDeliveryError(f"钉钉机器人拒绝推送 (errcode={errcode}): {errmsg}")

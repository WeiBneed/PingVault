"""飞书自定义群机器人富文本交互卡片推送适配器（工程规范 §3 / §4.2 表5 / §5.5）。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from app.services.notifications.base import (
    AlertEvent,
    NotificationAdapter,
    NotificationDeliveryError,
)


def _feishu_header_template(level: str) -> str:
    if level == "critical":
        return "red"
    if level == "warning":
        return "orange"
    return "blue"


def build_feishu_card_payload(event: AlertEvent) -> dict[str, Any]:
    """构造飞书自定义机器人 `interactive` 结构化卡片报文（标题固定带 `【PingVault】` 兼容关键词安全策略）。"""
    clean_title = (
        event.title if event.title.startswith("【PingVault】") else f"【PingVault】{event.title}"
    )
    ts_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    return {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "template": _feishu_header_template(event.level),
                "title": {"tag": "plain_text", "content": clean_title},
            },
            "elements": [
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": f"{event.content}\n\n**事件标识**：`{event.event_key}`",
                    },
                },
                {
                    "tag": "note",
                    "elements": [
                        {
                            "tag": "plain_text",
                            "content": f"PingVault 本地数字资产与配额金库 · {ts_str}",
                        }
                    ],
                },
            ],
        },
    }


class FeishuNotificationAdapter(NotificationAdapter):
    """飞书 Webhook 机器人推送实现（校验 HTTP 状态码与飞书业务 `code == 0`）。"""

    channel_type = "feishu"

    async def send(self, event: AlertEvent, config: dict[str, Any]) -> None:
        webhook_url = str(config.get("webhook_url") or "").strip()
        if not webhook_url:
            raise NotificationDeliveryError("飞书渠道缺少 Webhook URL 配置")

        await self.ensure_safe_webhook(webhook_url)
        payload = build_feishu_card_payload(event)

        try:
            async with self.create_http_client() as client:
                resp = await client.post(webhook_url, json=payload)
        except httpx.TimeoutException as exc:
            raise NotificationDeliveryError("飞书 Webhook 请求超时（>10s）") from exc
        except httpx.RequestError as exc:
            raise NotificationDeliveryError(f"飞书 Webhook 网络连接失败: {exc}") from exc

        if resp.status_code >= 400:
            raise NotificationDeliveryError(
                f"飞书 Webhook 返回 HTTP {resp.status_code}: {resp.text[:160]}"
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise NotificationDeliveryError("飞书 Webhook 返回非 JSON 响应") from exc

        # 飞书自定义机器人成功返回 {"code": 0, "msg": "success"} 或旧版 {"StatusCode": 0}
        biz_code = body.get("code", body.get("StatusCode", 0)) if isinstance(body, dict) else -1
        if biz_code != 0:
            biz_msg = (
                body.get("msg") or body.get("StatusMessage") or f"code={biz_code}"
                if isinstance(body, dict)
                else "未知错误"
            )
            raise NotificationDeliveryError(f"飞书机器人拒绝推送 ({biz_code}): {biz_msg}")

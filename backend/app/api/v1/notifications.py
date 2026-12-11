"""通知渠道 CRUD 与测试消息发送 RESTful 路由（工程规范 §5.5）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, status

from app.api.deps import DBSessionDep, SettingsDep
from app.models.notification import NotificationChannel
from app.schemas.common import DeleteReceipt
from app.schemas.notification import (
    DesktopPopupDrainResponse,
    DesktopPopupItemRead,
    NotificationChannelCreate,
    NotificationChannelRead,
    NotificationChannelUpdate,
    NotificationTestResponse,
)
from app.services.notifications import (
    create_notification_channel,
    delete_notification_channel,
    desktop_popup_queue,
    list_notification_channels,
    send_test_notification,
    update_notification_channel,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _to_channel_read(
    channel: NotificationChannel,
    masked_fields: dict[str, Any],
) -> NotificationChannelRead:
    return NotificationChannelRead(
        id=channel.id,
        channel_type=channel.channel_type,
        name=channel.name,
        config_mask=channel.config_mask,
        masked_fields=masked_fields,
        is_enabled=channel.is_enabled,
        created_at=channel.created_at,
        updated_at=channel.updated_at,
    )


@router.get("", response_model=list[NotificationChannelRead])
async def get_notifications(
    session: DBSessionDep,
    settings: SettingsDep,
) -> list[NotificationChannelRead]:
    """查询全部通知渠道（仅返回脱敏摘要与非敏感配置字段，绝不泄露密文与明文令牌）。"""
    pairs = await list_notification_channels(session, settings=settings)
    return [_to_channel_read(ch, fields) for ch, fields in pairs]


@router.post("", response_model=NotificationChannelRead, status_code=status.HTTP_201_CREATED)
async def post_create_notification(
    payload: NotificationChannelCreate,
    session: DBSessionDep,
    settings: SettingsDep,
) -> NotificationChannelRead:
    """新建通知渠道（先对 Webhook / SMTP 主机做 SSRF 校验，再使用 AES-256-GCM 加密落库）。"""
    ch, fields = await create_notification_channel(
        session,
        channel_type=payload.channel_type,
        name=payload.name,
        config=payload.config,
        is_enabled=payload.is_enabled,
        settings=settings,
    )
    return _to_channel_read(ch, fields)


@router.patch("/{channel_id}", response_model=NotificationChannelRead)
async def patch_notification(
    channel_id: int,
    payload: NotificationChannelUpdate,
    session: DBSessionDep,
    settings: SettingsDep,
) -> NotificationChannelRead:
    """部分编辑通知渠道（敏感字段留空或传掩码保留库内原加密配置）。"""
    ch, fields = await update_notification_channel(
        session,
        channel_id,
        name=payload.name,
        config=payload.config,
        is_enabled=payload.is_enabled,
        settings=settings,
    )
    return _to_channel_read(ch, fields)


@router.delete("/{channel_id}", response_model=DeleteReceipt)
async def delete_notification(
    channel_id: int,
    session: DBSessionDep,
) -> DeleteReceipt:
    """删除通知渠道（已产生的 alert_logs 外键自动置为 SET NULL 保留审计记录）。"""
    deleted_id = await delete_notification_channel(session, channel_id)
    return DeleteReceipt(deleted=True, id=deleted_id)


@router.post("/desktop/drain", response_model=DesktopPopupDrainResponse)
async def post_drain_desktop_popups(
    limit: int = Query(default=10, ge=1, le=50),
) -> DesktopPopupDrainResponse:
    """原子取走待弹出的原生操作系统桌面通知队列（供 Tauri Rust 主进程本地回环消费）。"""
    messages = desktop_popup_queue.drain(limit=limit)
    return DesktopPopupDrainResponse(
        items=[
            DesktopPopupItemRead(
                seq_id=m.seq_id,
                event_key=m.event_key,
                event_type=m.event_type,
                level=m.level,
                title=m.title,
                body=m.body,
                sound=m.sound,
                created_at=m.created_at,
            )
            for m in messages
        ]
    )


@router.post("/{channel_id}/test", response_model=NotificationTestResponse)
async def post_test_notification(
    channel_id: int,
    session: DBSessionDep,
    settings: SettingsDep,
) -> NotificationTestResponse:
    """立即发送一条标题带 `【PingVault】连通性测试` 的测试通知，失败返 `400 NOTIFICATION_SEND_FAILED`。"""
    latency_ms = await send_test_notification(session, channel_id, settings=settings)
    return NotificationTestResponse(sent=True, latency_ms=latency_ms)

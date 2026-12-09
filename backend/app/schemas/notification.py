"""通知渠道配置与连通性测试 Pydantic 请求/响应契约模型（工程规范 §4.2 表5 / §5.5）。

安全红线：响应对象严禁包含 `encrypted_config` 以及明文 `webhook_url`、`secret`、`password`。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

ChannelTypeLiteral = Literal["desktop", "feishu", "dingtalk", "smtp"]


class NotificationChannelRead(BaseModel):
    """通知渠道安全回显模型（仅返回 `config_mask` 与非敏感表单回显项）。"""

    id: int
    channel_type: str
    name: str
    config_mask: str
    masked_fields: dict[str, Any] = Field(default_factory=dict)
    is_enabled: bool
    created_at: datetime
    updated_at: datetime


class NotificationChannelCreate(BaseModel):
    """新建通知渠道请求体。"""

    channel_type: ChannelTypeLiteral
    name: str = Field(..., min_length=1, max_length=64)
    config: dict[str, Any] = Field(default_factory=dict)
    is_enabled: bool = True

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value


class NotificationChannelUpdate(BaseModel):
    """部分编辑通知渠道请求体（`config` 内敏感字段留空或传掩码保留数据库既有密文不覆盖）。"""

    name: str | None = Field(default=None, min_length=1, max_length=64)
    config: dict[str, Any] | None = None
    is_enabled: bool | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _strip_optional_name(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value


class NotificationTestResponse(BaseModel):
    """通知渠道连通性测试成功回执。"""

    sent: bool = True
    latency_ms: int


class DesktopPopupItemRead(BaseModel):
    """Tauri 原生外壳拉取的单条操作系统桌面弹窗消息。"""

    seq_id: int
    event_key: str
    event_type: str
    level: str
    title: str
    body: str
    sound: bool
    created_at: datetime


class DesktopPopupDrainResponse(BaseModel):
    """桌面原生通知批量拉取响应包。"""

    items: list[DesktopPopupItemRead] = Field(default_factory=list)

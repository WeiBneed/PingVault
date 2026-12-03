"""通知渠道表（notification_channels）与告警推送去重日志表（alert_logs）ORM 模型。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    desc,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, utc_now


class NotificationChannel(Base):
    """飞书机器人、钉钉机器人（含可选 SEC 加签）与 SMTP 邮件推送渠道配置。"""

    __tablename__ = "notification_channels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_type: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    # AES-256-GCM 加密的渠道配置 JSON 串
    encrypted_config: Mapped[str] = mapped_column(Text, nullable=False)
    config_mask: Mapped[str] = mapped_column(String(128), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    alert_logs: Mapped[list[AlertLog]] = relationship(
        "AlertLog",
        back_populates="channel",
        passive_deletes=True,
    )


class AlertLog(Base):
    """告警发送审计与 24h/6h 冷却去重判定表（仅 status == 'sent' 触发冷却抑制）。"""

    __tablename__ = "alert_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_key: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    level: Mapped[str] = mapped_column(String(16), nullable=False, default="warning")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    channel_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("notification_channels.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="sent")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    channel: Mapped[NotificationChannel | None] = relationship(
        "NotificationChannel",
        back_populates="alert_logs",
    )

    __table_args__ = (
        Index("ix_alert_logs_event_key_sent_at", "event_key", desc("sent_at")),
        Index(
            "ix_alert_logs_channel_event_sent",
            "channel_id",
            "event_key",
            "status",
            desc("sent_at"),
        ),
    )

"""正式订阅账单表（subscriptions）ORM 模型。"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Date, DateTime, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, utc_now

if TYPE_CHECKING:
    from app.models.pending_item import PendingItem


class Subscription(Base):
    """正式生效/暂停/已退订的周期性订阅服务记录（所有金额采用 Numeric(12, 4) 定点精度）。"""

    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    icon_code: Mapped[str] = mapped_column(String(16), nullable=False, default="SR")
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="其他")
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    billing_cycle: Mapped[str] = mapped_column(String(16), nullable=False, default="monthly")
    next_billing_date: Mapped[date] = mapped_column(Date, nullable=False)
    # 免费试用标识：跨过试用截止扣费日自动滚动续期后将被自动清为 False
    is_trial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # 状态枚举：active（生效中，计入大盘与告警）/ paused（已暂停）/ cancelled（已退订）
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    cancel_guide: Mapped[str | None] = mapped_column(Text, nullable=True, default="")
    cancel_url: Mapped[str | None] = mapped_column(String(512), nullable=True, default="")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True, default="")
    template_key: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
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

    pending_items: Mapped[list[PendingItem]] = relationship(
        "PendingItem",
        back_populates="matched_subscription",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("ix_subscriptions_status_next_date", "status", "next_billing_date"),
        Index("ix_subscriptions_category", "category"),
    )

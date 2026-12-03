"""待确认导入草稿表（pending_items）ORM 模型。"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    desc,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, utc_now

if TYPE_CHECKING:
    from app.models.subscription import Subscription


class PendingItem(Base):
    """由 CSV 账单挖掘或截图 AI 识别生成的待人工审批草稿记录。"""

    __tablename__ = "pending_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 来源枚举：csv / screenshot
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[int] = mapped_column(Integer, nullable=False, default=85)
    service_name: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="其他")
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    billing_cycle: Mapped[str] = mapped_column(String(16), nullable=False, default="monthly")
    # 允许为空：截图未显示具体扣款日期时保留 None，由前端琥珀高亮引导用户补填
    next_billing_date: Mapped[date | None] = mapped_column(Date, nullable=True, default=None)
    is_trial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    raw_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_duplicate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # 关联命中的已有订阅；若原订阅被删除则自动置空（ON DELETE SET NULL），保留草稿本身
    matched_subscription_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("subscriptions.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    original_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 4),
        nullable=True,
        default=None,
    )
    # 审批状态：pending / confirmed / ignored
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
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

    matched_subscription: Mapped[Subscription | None] = relationship(
        "Subscription",
        back_populates="pending_items",
    )

    __table_args__ = (
        Index("ix_pending_items_status_created", "status", desc("created_at")),
    )

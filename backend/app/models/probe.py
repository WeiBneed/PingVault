"""资产探针主表（probes）与巡检时序记录表（probe_history）ORM 模型。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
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


class Probe(Base):
    """资产探针配置与最新巡检快照（支持 Mode A 余额、Mode B 消耗账单与 RDAP/TLS 到期探测）。"""

    __tablename__ = "probes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # 探针类型（如 deepseek / openrouter / moonshot / aliyun_billing / claude_code / custom_json 等）
    probe_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # 模式枚举：balance（Mode A）/ usage（Mode B）/ quota（燃料表剩余百分比）/ infra（域名与证书）
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    target: Mapped[str | None] = mapped_column(String(512), nullable=True, default="")
    # API Key / Admin Key 的 AES-256-GCM 密文（rdap/ssl 免凭证探针为 None）
    encrypted_secret: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    secret_mask: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    balance_type: Mapped[str] = mapped_column(String(16), nullable=False)
    threshold_value: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    monthly_budget: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 4),
        nullable=True,
        default=None,
    )
    hourly_spike_limit: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 4),
        nullable=True,
        default=None,
    )
    spike_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    check_interval_min: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    last_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    # 最近一次成功探测值（网络故障时保持原值不被覆盖）
    last_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True, default=None)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    meta_json: Mapped[str | None] = mapped_column(Text, nullable=True, default="{}")
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )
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

    history: Mapped[list[ProbeHistory]] = relationship(
        "ProbeHistory",
        back_populates="probe",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("ix_probes_mode_status", "mode", "last_status"),
        Index("ix_probes_enabled_checked", "is_enabled", "last_checked_at"),
    )


class ProbeHistory(Base):
    """探针历史采样时序表（删除父探针时级联清理 ON DELETE CASCADE）。"""

    __tablename__ = "probe_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    probe_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("probes.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    value: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True, default=None)
    # 剔除充值入账与跨月归零后的标准化正消耗增量
    delta_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True, default=None)
    is_recharged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    probe: Mapped[Probe] = relationship("Probe", back_populates="history")

    __table_args__ = (
        # 强制复合索引：支撑近 20 次心跳、微缩折线与 7 天大曲线的高速倒序窗口查询
        Index("ix_probe_history_probe_id_checked_at", "probe_id", desc("checked_at")),
    )

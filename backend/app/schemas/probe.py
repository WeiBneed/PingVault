"""资产探针与 API 监控 Pydantic 请求/响应契约模型（工程规范 §4.2 表3/表4 / §5.4 / §6）。

安全红线：所有对外输出模型严禁包含 `encrypted_secret` 字段，仅暴露脱敏后的 `secret_mask` 与 `has_secret`。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import DecimalNumber, ORMBaseSchema

ProbeModeLiteral = Literal["balance", "usage", "quota", "infra"]
ProbeCurrencyLiteral = Literal["CNY", "USD", "DAYS", "PCT"]


class ProbeCatalogFieldOptionSchema(BaseModel):
    """动态扩展下拉框选项。"""

    value: str
    label: str


class ProbeCatalogFieldSchema(BaseModel):
    """探针模板动态表单扩展字段契约。"""

    key: str
    label: str
    placeholder: str = ""
    input_type: str = "text"
    required: bool = False
    default_value: str = ""
    help_text: str = ""
    options: list[ProbeCatalogFieldOptionSchema] = Field(default_factory=list)


class ProbeCatalogItemSchema(BaseModel):
    """`GET /api/v1/probes/catalog` 单条探针模板元数据响应模型。"""

    probe_type: str
    label: str
    short_badge: str
    category: str
    category_label: str
    driver: str
    mode: ProbeModeLiteral
    balance_type: str
    default_currency: ProbeCurrencyLiteral
    requires_secret: bool
    requires_target: bool
    allow_target_override: bool = False
    default_interval_min: int
    default_threshold: DecimalNumber
    default_budget: DecimalNumber | None = None
    default_spike_limit: DecimalNumber | None = None
    target_label: str = ""
    target_placeholder: str = ""
    secret_label: str = "API Key / 访问凭证"
    secret_placeholder: str = ""
    dual_ak_sk: bool = False
    ak_label: str = "AccessKey ID"
    ak_placeholder: str = ""
    sk_label: str = "AccessKey Secret"
    sk_placeholder: str = ""
    hint: str = ""
    doc_url: str = ""
    ext_fields: list[ProbeCatalogFieldSchema] = Field(default_factory=list)


class ProbeHeartbeatItem(BaseModel):
    """探针卡片底部近 20 次心跳状态色块条目。"""

    status: str
    checked_at: datetime
    value: DecimalNumber | None = None


class ProbeTrendPoint(BaseModel):
    """探针详情抽屉 7 天大曲线采样点。"""

    checked_at: datetime
    value: DecimalNumber
    delta_cost: DecimalNumber | None = None


class ProbeHistoryLogItem(ORMBaseSchema):
    """探针详情抽屉最近 30 条巡检历史日志条目。"""

    id: int
    status: str
    value: DecimalNumber | None = None
    delta_cost: DecimalNumber | None = None
    is_recharged: bool = False
    latency_ms: int = 0
    error_message: str | None = None
    checked_at: datetime


class ProbeRead(BaseModel):
    """探针监控台卡片响应结构（内联最近 20 次心跳与最近 8 点微缩折线，绝不暴露密文）。"""

    id: int
    name: str
    probe_type: str
    mode: str
    target: str
    secret_mask: str
    has_secret: bool
    currency: str
    balance_type: str
    threshold_value: DecimalNumber
    monthly_budget: DecimalNumber | None = None
    hourly_spike_limit: DecimalNumber | None = None
    spike_enabled: bool
    is_enabled: bool
    check_interval_min: int
    last_status: str
    last_value: DecimalNumber | None = None
    last_error: str | None = None
    consecutive_failures: int
    meta: dict[str, Any] = Field(default_factory=dict)
    last_checked_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    recent_heartbeats: list[ProbeHeartbeatItem] = Field(default_factory=list)
    sparkline: list[DecimalNumber] = Field(default_factory=list)


class ProbeDetailRead(ProbeRead):
    """探针详情抽屉完整响应：继承卡片基础字段，扩展近 7 天曲线、日均消耗/可用天数估算与近 30 条日志。"""

    trend_7d: list[ProbeTrendPoint] = Field(default_factory=list)
    daily_avg_cost: DecimalNumber | None = None
    estimated_days_left: DecimalNumber | None = None
    history_logs: list[ProbeHistoryLogItem] = Field(default_factory=list)


class ProbeCreate(BaseModel):
    """新建探针请求体（工程规范 §5.4）。"""

    name: str = Field(..., min_length=1, max_length=100)
    probe_type: str = Field(..., min_length=2, max_length=32)
    target: str = Field(default="", max_length=512)
    secret: str | None = Field(default=None, max_length=2048)
    currency: ProbeCurrencyLiteral | None = None
    threshold_value: Decimal = Field(..., ge=Decimal("0"))
    monthly_budget: Decimal | None = Field(default=None, ge=Decimal("0"))
    hourly_spike_limit: Decimal | None = Field(default=None, ge=Decimal("0"))
    spike_enabled: bool = True
    is_enabled: bool = True
    check_interval_min: int | None = Field(default=None, ge=5, le=10080)
    ext_config: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name", "probe_type", "target", mode="before")
    @classmethod
    def _strip_strings(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip()
        return value


class ProbeUpdate(BaseModel):
    """部分更新探针请求体（`secret` 留空字符串或 `None` 表示保留原加密凭证不覆盖）。"""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    target: str | None = Field(default=None, max_length=512)
    secret: str | None = Field(default=None, max_length=2048)
    currency: ProbeCurrencyLiteral | None = None
    threshold_value: Decimal | None = Field(default=None, ge=Decimal("0"))
    monthly_budget: Decimal | None = Field(default=None, ge=Decimal("0"))
    hourly_spike_limit: Decimal | None = Field(default=None, ge=Decimal("0"))
    spike_enabled: bool | None = None
    is_enabled: bool | None = None
    check_interval_min: int | None = Field(default=None, ge=5, le=10080)
    ext_config: dict[str, Any] | None = None

    @field_validator("name", "target", mode="before")
    @classmethod
    def _strip_optional_strings(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip()
        return value


class ProbeCheckAllResponse(BaseModel):
    """批量立即检测已启用探针汇总回执。"""

    checked_count: int
    ok_count: int
    warning_count: int
    error_count: int

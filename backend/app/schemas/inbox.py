"""CSV / 截图导入回执与待确认收件箱（Inbox）审批合并 Schema（工程规范 §5.3）。"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import DecimalNumber, ORMBaseSchema
from app.schemas.subscription import (
    BillingCycleLiteral,
    CategoryLiteral,
    CurrencyLiteral,
    SubscriptionRead,
)


class PendingItemRead(ORMBaseSchema):
    """待确认导入草稿响应模型（包含与正式订阅动态比对后的查重与原价信息）。"""

    id: int
    source_type: Literal["csv", "screenshot"] | str
    confidence: int
    service_name: str
    category: str
    amount: DecimalNumber
    currency: str
    billing_cycle: str
    next_billing_date: date | None = None
    is_trial: bool
    raw_summary: str
    is_duplicate: bool
    matched_subscription_id: int | None = None
    original_amount: DecimalNumber | None = None
    status: str
    created_at: datetime
    updated_at: datetime


class CsvImportResponse(BaseModel):
    """POST /api/v1/imports/csv 响应模型。"""

    platform: Literal["wechat", "alipay"]
    scanned_rows: int
    created_count: int
    updated_count: int
    items: list[PendingItemRead]


class ScreenshotImportResponse(BaseModel):
    """POST /api/v1/imports/screenshot 响应模型。"""

    created_count: int
    updated_count: int
    items: list[PendingItemRead]


class InboxConfirmRequest(BaseModel):
    """POST /api/v1/inbox/{id}/confirm 确认入库请求体（next_billing_date 强制必填）。"""

    service_name: str = Field(..., min_length=1, max_length=100)
    category: CategoryLiteral = "其他"
    amount: Decimal = Field(..., gt=Decimal("0"), max_digits=12, decimal_places=4)
    currency: CurrencyLiteral = "CNY"
    billing_cycle: BillingCycleLiteral = "monthly"
    next_billing_date: date
    is_trial: bool = False
    save_as_new: bool = False

    @field_validator("service_name")
    @classmethod
    def _strip_service_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("服务名称不能为空")
        return cleaned


class InboxConfirmResponse(BaseModel):
    """单条草稿确认入库结果回执。"""

    confirmed: bool = True
    item_id: int
    action: Literal["updated", "created"]
    subscription: SubscriptionRead


class InboxIgnoreResponse(BaseModel):
    ignored: bool = True
    id: int


class InboxConfirmAllResponse(BaseModel):
    """POST /api/v1/inbox/confirm-all 批量确认回执。"""

    confirmed_count: int
    skipped_missing_date_count: int

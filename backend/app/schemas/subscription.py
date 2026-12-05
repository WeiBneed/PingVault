"""订阅管理与内置服务模板 Pydantic v2 请求/响应模型（工程规范 §5.2 / §6）。"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import DecimalNumber, ORMBaseSchema

CurrencyLiteral = Literal["CNY", "USD", "EUR", "HKD", "JPY", "GBP"]
BillingCycleLiteral = Literal["weekly", "monthly", "quarterly", "yearly"]
SubscriptionStatusLiteral = Literal["active", "paused", "cancelled"]
CategoryLiteral = Literal["AI 工具", "云服务", "影音娱乐", "效率工具", "开发服务", "其他"]


def _validate_safe_http_url(url: str | None) -> str:
    """校验退订直达外链：仅允许留空或以 http://、https:// 开头，严防 javascript: 等伪协议 XSS。"""
    if url is None:
        return ""
    cleaned = url.strip()
    if not cleaned:
        return ""
    if not cleaned.startswith(("http://", "https://")):
        raise ValueError("退订链接仅允许以 http:// 或 https:// 开头")
    return cleaned


class ServiceTemplateRead(BaseModel):
    """内置高频服务模板响应模型。"""

    key: str
    name: str
    icon_code: str
    category: str
    default_amount: DecimalNumber
    currency: str
    billing_cycle: str
    cancel_guide: str
    cancel_url: str
    aliases: list[str]


class SubscriptionCreate(BaseModel):
    """新建订阅请求体模型。"""

    name: str = Field(..., min_length=1, max_length=100)
    icon_code: str | None = Field(default=None, max_length=16)
    category: CategoryLiteral = "其他"
    amount: Decimal = Field(..., gt=Decimal("0"), max_digits=12, decimal_places=4)
    currency: CurrencyLiteral = "CNY"
    billing_cycle: BillingCycleLiteral = "monthly"
    next_billing_date: date
    is_trial: bool = False
    cancel_guide: str = ""
    cancel_url: str = Field(default="", max_length=512)
    notes: str = ""
    template_key: str | None = Field(default=None, max_length=64)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("服务名称不能为空")
        return stripped

    @field_validator("cancel_url")
    @classmethod
    def _check_cancel_url(cls, value: str) -> str:
        return _validate_safe_http_url(value)


class SubscriptionUpdate(BaseModel):
    """编辑/状态变更订阅部分更新请求体（PATCH）。"""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    icon_code: str | None = Field(default=None, max_length=16)
    category: CategoryLiteral | None = None
    amount: Decimal | None = Field(default=None, gt=Decimal("0"), max_digits=12, decimal_places=4)
    currency: CurrencyLiteral | None = None
    billing_cycle: BillingCycleLiteral | None = None
    next_billing_date: date | None = None
    is_trial: bool | None = None
    status: SubscriptionStatusLiteral | None = None
    cancel_guide: str | None = None
    cancel_url: str | None = Field(default=None, max_length=512)
    notes: str | None = None
    template_key: str | None = Field(default=None, max_length=64)

    @field_validator("name")
    @classmethod
    def _strip_optional_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("服务名称不能为空")
        return stripped

    @field_validator("cancel_url")
    @classmethod
    def _check_optional_cancel_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_safe_http_url(value)


class SubscriptionRead(ORMBaseSchema):
    """订阅详情响应模型（附带服务端按基准时区与当前汇率算好的倒计时与人民币折算金额）。"""

    id: int
    name: str
    icon_code: str
    category: str
    amount: DecimalNumber
    currency: str
    billing_cycle: str
    next_billing_date: date
    is_trial: bool
    status: str
    cancel_guide: str
    cancel_url: str
    notes: str
    template_key: str | None
    days_left: int
    equivalent_cny: DecimalNumber
    monthly_cny: DecimalNumber
    created_at: datetime
    updated_at: datetime

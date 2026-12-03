"""通用 Pydantic v2 序列化基类、高精度 Decimal 转换器与统一回执模型。"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, PlainSerializer

_FOUR_DP = Decimal("0.0001")


def _serialize_decimal_4dp(value: Decimal) -> float:
    """将内部 Decimal 定点数四舍五入至最多 4 位小数并输出为 JSON number。"""
    quantized = value.quantize(_FOUR_DP, rounding=ROUND_HALF_UP)
    return float(quantized)


# 所有对外输出金额/余额/增量的响应字段统一使用该注解类型
DecimalNumber = Annotated[
    Decimal,
    PlainSerializer(_serialize_decimal_4dp, return_type=float, when_used="json"),
]


class ORMBaseSchema(BaseModel):
    """支持直接从 SQLAlchemy ORM 实例属性读取序列化的基类。"""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class ErrorBody(BaseModel):
    code: str
    message: str
    detail: dict[str, Any] = {}


class ErrorResponse(BaseModel):
    error: ErrorBody


class DeleteReceipt(BaseModel):
    deleted: bool = True
    id: int

"""CSV 账单通用数据结构、双编码（UTF-8-SIG / GB18030）自适应解码与金额/时间清洗工具。"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Literal

from app.core.exceptions import AppException, ErrorCode

CsvPlatform = Literal["wechat", "alipay"]

_CURRENCY_NOISE_RE = re.compile(r"[¥￥,\s\t]+")
_REFUND_OR_CLOSED_KEYWORDS: tuple[str, ...] = ("退款", "关闭", "撤销", "失败")
_DATETIME_FORMATS: tuple[str, ...] = (
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y/%m/%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d",
)
_TWO_DP = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class NormalizedTransaction:
    """经平台解析器清洗后的标准化单笔支出流水。"""

    tx_date: date
    tx_time: datetime
    counterparty: str
    description: str
    amount: Decimal
    status: str
    remark: str
    platform: CsvPlatform


def decode_csv_bytes(raw_bytes: bytes) -> str:
    """自适应解码 CSV 原始字节流：优先尝试 utf-8-sig，失败回退 gb18030，仍非法抛 400 CSV_FORMAT_INVALID。"""
    if not raw_bytes or not raw_bytes.strip():
        raise AppException(
            code=ErrorCode.CSV_FORMAT_INVALID,
            message="上传的 CSV 文件为空",
            status_code=400,
        )

    # 拦截明显的二进制非文本文件（含空字节 NUL）
    if b"\x00" in raw_bytes[:4096]:
        raise AppException(
            code=ErrorCode.CSV_FORMAT_INVALID,
            message="文件包含二进制非文本字节，请上传微信或支付宝导出的原始 CSV 账单",
            status_code=400,
        )

    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue

    raise AppException(
        code=ErrorCode.CSV_FORMAT_INVALID,
        message="无法识别 CSV 文件编码（仅支持 UTF-8 / GB18030 / GBK）",
        status_code=400,
    )


def read_cleaned_csv_rows(text: str) -> list[list[str]]:
    """使用标准 csv.reader 读取全部行，并剥离支付宝/微信导出常见的单元格首尾空白与制表符。"""
    reader = csv.reader(io.StringIO(text))
    rows: list[list[str]] = []
    for raw_row in reader:
        cleaned_row = [cell.strip().strip("\t").strip() for cell in raw_row]
        if any(cleaned_row):
            rows.append(cleaned_row)
    return rows


def parse_cny_amount(raw_amount: str) -> Decimal | None:
    """清洗金额字符串（剥离 ¥、千分位逗号与空白）并转为正数 Decimal。"""
    cleaned = _CURRENCY_NOISE_RE.sub("", raw_amount.strip().strip('"').strip("'"))
    if not cleaned:
        return None
    try:
        val = Decimal(cleaned).quantize(_TWO_DP, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return None
    return val if val > Decimal("0") else None


def parse_tx_datetime(raw_time: str) -> datetime | None:
    """解析账单交易时间字符串，兼容 '-' 与 '/' 分隔符及有无秒数格式。"""
    candidate = raw_time.strip()
    if not candidate:
        return None
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(candidate, fmt)
        except ValueError:
            continue
    return None


def is_refund_or_closed(status_text: str, remark_text: str = "") -> bool:
    """判断交易状态或备注是否表明已退款、已关闭或失败（此类流水必须剔除防误判）。"""
    combined = f"{status_text} {remark_text}"
    return any(kw in combined for kw in _REFUND_OR_CLOSED_KEYWORDS)


def find_amount_col_index(header_row: list[str]) -> int | None:
    """定位表头中的金额列索引（兼容 '金额'、'金额(元)'、'金额（元）'）。"""
    for idx, col in enumerate(header_row):
        if col == "金额" or col.startswith("金额(") or col.startswith("金额（"):
            return idx
    return None

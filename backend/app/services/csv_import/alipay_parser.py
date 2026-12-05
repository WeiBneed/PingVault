"""支付宝账单 CSV 动态表头扫描与支出流水清洗器（工程规范 §12.2）。"""

from __future__ import annotations

from app.services.csv_import.base import (
    NormalizedTransaction,
    find_amount_col_index,
    is_refund_or_closed,
    parse_cny_amount,
    parse_tx_datetime,
)

MAX_HEADER_SCAN_LINES = 35


def locate_alipay_header(rows: list[list[str]]) -> tuple[int, dict[str, int]] | None:
    """在前 35 行内扫描支付宝账单表头。

    支付宝账单特征列：同时包含 '交易时间'、'交易对方'、'收/支'、'交易状态' 与 '金额/金额(元)'。
    """
    limit = min(len(rows), MAX_HEADER_SCAN_LINES)
    for row_idx in range(limit):
        row = rows[row_idx]
        col_map = {col: idx for idx, col in enumerate(row) if col}
        amt_idx = find_amount_col_index(row)
        if amt_idx is None:
            continue

        if all(k in col_map for k in ("交易时间", "交易对方", "收/支", "交易状态")):
            col_map["__amount__"] = amt_idx
            return row_idx, col_map
    return None


def parse_alipay_rows(
    rows: list[list[str]],
    header_idx: int,
    col_map: dict[str, int],
) -> tuple[list[NormalizedTransaction], int]:
    """从支付宝表头下一行起提取有效支出流水，自动过滤收入/不计收支、已退款与交易关闭项。"""
    time_idx = col_map["交易时间"]
    party_idx = col_map["交易对方"]
    io_idx = col_map["收/支"]
    status_idx = col_map["交易状态"]
    amt_idx = col_map["__amount__"]
    desc_idx = col_map["商品说明"] if "商品说明" in col_map else col_map.get("商品")
    remark_idx = col_map.get("备注")

    transactions: list[NormalizedTransaction] = []
    scanned_rows = 0

    for row in rows[header_idx + 1 :]:
        if len(row) <= max(time_idx, party_idx, io_idx, status_idx, amt_idx):
            continue

        tx_dt = parse_tx_datetime(row[time_idx])
        if tx_dt is None:
            # 跳过底部汇总说明行（如 '----交易记录明细列表----' 尾部统计）
            continue

        scanned_rows += 1
        direction = row[io_idx]
        if direction != "支出":
            continue

        status_val = row[status_idx]
        remark_val = row[remark_idx] if (remark_idx is not None and remark_idx < len(row)) else ""
        if is_refund_or_closed(status_val, remark_val):
            continue

        amount = parse_cny_amount(row[amt_idx])
        if amount is None:
            continue

        desc_val = row[desc_idx] if (desc_idx is not None and desc_idx < len(row)) else ""
        counterparty = row[party_idx].strip()
        if not counterparty and not desc_val:
            continue

        transactions.append(
            NormalizedTransaction(
                tx_date=tx_dt.date(),
                tx_time=tx_dt,
                counterparty=counterparty,
                description=desc_val.strip(),
                amount=amount,
                status=status_val.strip(),
                remark=remark_val.strip(),
                platform="alipay",
            )
        )

    return transactions, scanned_rows

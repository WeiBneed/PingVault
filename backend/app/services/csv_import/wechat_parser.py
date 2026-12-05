"""微信支付账单 CSV 动态表头扫描与支出流水清洗器（工程规范 §12.2）。"""

from __future__ import annotations

from app.services.csv_import.base import (
    NormalizedTransaction,
    find_amount_col_index,
    is_refund_or_closed,
    parse_cny_amount,
    parse_tx_datetime,
)

MAX_HEADER_SCAN_LINES = 35


def locate_wechat_header(rows: list[list[str]]) -> tuple[int, dict[str, int]] | None:
    """在前 35 行内扫描微信支付账单表头。

    微信账单特征列：同时包含 '交易时间'、'交易对方'、'收/支'、'金额(元)/金额'，
    且包含 '当前状态' 或 '商品'（区别于支付宝的 '交易状态' / '商品说明'）。
    """
    limit = min(len(rows), MAX_HEADER_SCAN_LINES)
    for row_idx in range(limit):
        row = rows[row_idx]
        col_map = {col: idx for idx, col in enumerate(row) if col}
        amt_idx = find_amount_col_index(row)
        if amt_idx is None:
            continue

        has_core = all(k in col_map for k in ("交易时间", "交易对方", "收/支"))
        has_wechat_marker = "当前状态" in col_map or (
            "商品" in col_map and "交易状态" not in col_map
        )
        if has_core and has_wechat_marker:
            col_map["__amount__"] = amt_idx
            return row_idx, col_map
    return None


def parse_wechat_rows(
    rows: list[list[str]],
    header_idx: int,
    col_map: dict[str, int],
) -> tuple[list[NormalizedTransaction], int]:
    """从微信表头下一行起提取有效支出流水，自动跳过非支出、退款/关闭项与尾部统计行。"""
    time_idx = col_map["交易时间"]
    party_idx = col_map["交易对方"]
    io_idx = col_map["收/支"]
    amt_idx = col_map["__amount__"]
    goods_idx = col_map.get("商品")
    status_idx = col_map.get("当前状态")
    remark_idx = col_map.get("备注")

    transactions: list[NormalizedTransaction] = []
    scanned_rows = 0

    for row in rows[header_idx + 1 :]:
        if len(row) <= max(time_idx, party_idx, io_idx, amt_idx):
            continue

        tx_dt = parse_tx_datetime(row[time_idx])
        if tx_dt is None:
            # 忽略底部统计或分隔说明行
            continue

        scanned_rows += 1
        direction = row[io_idx]
        if direction != "支出":
            continue

        status_val = row[status_idx] if (status_idx is not None and status_idx < len(row)) else ""
        remark_val = row[remark_idx] if (remark_idx is not None and remark_idx < len(row)) else ""
        if is_refund_or_closed(status_val, remark_val):
            continue

        amount = parse_cny_amount(row[amt_idx])
        if amount is None:
            continue

        goods_val = row[goods_idx] if (goods_idx is not None and goods_idx < len(row)) else ""
        counterparty = row[party_idx].strip()
        if not counterparty and not goods_val:
            continue

        transactions.append(
            NormalizedTransaction(
                tx_date=tx_dt.date(),
                tx_time=tx_dt,
                counterparty=counterparty,
                description=goods_val.strip(),
                amount=amount,
                status=status_val.strip(),
                remark=remark_val.strip(),
                platform="wechat",
            )
        )

    return transactions, scanned_rows

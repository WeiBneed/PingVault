"""CSV 账单周期扣费挖掘算法与草稿箱幂等防重入库引擎（工程规范 §9.2 / §12.2）。"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppException, ErrorCode
from app.models.pending_item import PendingItem
from app.models.subscription import Subscription
from app.services.csv_import.alipay_parser import locate_alipay_header, parse_alipay_rows
from app.services.csv_import.base import (
    CsvPlatform,
    NormalizedTransaction,
    decode_csv_bytes,
    read_cleaned_csv_rows,
)
from app.services.csv_import.wechat_parser import locate_wechat_header, parse_wechat_rows
from app.services.subscription_service import (
    add_months_clamped,
    compute_rolled_billing_date,
    get_local_today,
)
from app.services.templates_data import (
    ServiceTemplate,
    match_template_by_name,
    normalize_service_name,
)

# 单笔强特征关键词（工程规范 §12.2 规则 1：命中任意一个即使仅出现 1 次也提取）
STRONG_RECURRING_KEYWORDS: tuple[str, ...] = (
    "自动续费",
    "免密支付",
    "自动扣费",
    "周期扣款",
    "连续包月",
    "连续包年",
)


@dataclass(frozen=True, slots=True)
class DetectedCandidate:
    """从 CSV 流水或视觉模型提取出的标准化待确认订阅候选对象。"""

    service_name: str
    category: str
    amount: Decimal
    currency: str
    billing_cycle: str
    next_billing_date: date | None
    is_trial: bool
    confidence: int
    raw_summary: str
    template_key: str | None = None
    price_changed: bool = False
    previous_amount: Decimal | None = None


@dataclass(frozen=True, slots=True)
class CsvImportResult:
    """CSV 上传解析与草稿写入汇总结果。"""

    platform: CsvPlatform
    scanned_rows: int
    created_count: int
    updated_count: int
    items: list[PendingItem]


def parse_bill_csv(raw_bytes: bytes) -> tuple[CsvPlatform, int, list[NormalizedTransaction]]:
    """解码并自动识别微信支付或支付宝账单表头，返回平台标识、扫描总行数与有效支出流水。"""
    text = decode_csv_bytes(raw_bytes)
    rows = read_cleaned_csv_rows(text)
    if not rows:
        raise AppException(
            code=ErrorCode.CSV_FORMAT_INVALID,
            message="CSV 文件不包含有效数据行",
            status_code=400,
        )

    alipay_match = locate_alipay_header(rows)
    if alipay_match is not None:
        header_idx, col_map = alipay_match
        txs, scanned = parse_alipay_rows(rows, header_idx, col_map)
        return "alipay", scanned, txs

    wechat_match = locate_wechat_header(rows)
    if wechat_match is not None:
        header_idx, col_map = wechat_match
        txs, scanned = parse_wechat_rows(rows, header_idx, col_map)
        return "wechat", scanned, txs

    raise AppException(
        code=ErrorCode.CSV_FORMAT_INVALID,
        message="未在前 35 行内识别到有效的微信支付或支付宝账单表头",
        status_code=400,
    )


def _resolve_tx_template(tx: NormalizedTransaction) -> ServiceTemplate | None:
    """优先用商品说明匹配内置模板（避免“深圳市腾讯计算机”把腾讯视频与 QQ 音乐混为一组），其次用交易对方匹配。"""
    if tx.description:
        tpl = match_template_by_name(tx.description)
        if tpl is not None:
            return tpl
    return match_template_by_name(tx.counterparty)


def _has_strong_keyword(tx: NormalizedTransaction) -> str | None:
    combined = f"{tx.description} {tx.remark} {tx.counterparty}"
    for kw in STRONG_RECURRING_KEYWORDS:
        if kw in combined:
            return kw
    return None


def _infer_cycle_from_text(text: str, fallback_cycle: str = "monthly") -> str:
    if any(tok in text for tok in ("连续包年", "包年", "年卡", "年费", "按年")):
        return "yearly"
    if any(tok in text for tok in ("连续包季", "包季", "季卡", "按季")):
        return "quarterly"
    if any(tok in text for tok in ("连续包周", "包周", "周卡", "按周")):
        return "weekly"
    if any(tok in text for tok in ("连续包月", "包月", "月卡", "按月")):
        return "monthly"
    return fallback_cycle


def _project_next_billing_date(last_tx_date: date, cycle: str, today_local: date) -> date:
    """以最近一笔扣款日期 + 1 个识别周期推算下次扣费日；若已早于今日则按 §9.1 滚动至未来最近一期。"""
    if cycle == "weekly":
        projected = last_tx_date + timedelta(days=7)
    elif cycle == "quarterly":
        projected = add_months_clamped(last_tx_date, 3)
    elif cycle == "yearly":
        projected = add_months_clamped(last_tx_date, 12)
    else:
        projected = add_months_clamped(last_tx_date, 1)

    if projected < today_local:
        return compute_rolled_billing_date(projected, cycle, today_local)
    return projected


def _detect_interval_cycle(txs: list[NormalizedTransaction]) -> str | None:
    """规则 2（工程规范 §12.2）：按相邻扣款间隔天数序列挖掘月/季/年/周周期。

    特别防误报边界：周度扣费要求出现 >= 3 次、相邻间隔全部落在 [6, 8] 天内且每笔金额完全相等，
    严防每周点外卖、买咖啡等日常高频消费被误判为订阅服务。
    """
    if len(txs) < 2:
        return None

    deltas = [(txs[i].tx_date - txs[i - 1].tx_date).days for i in range(1, len(txs))]

    if all(27 <= d <= 33 for d in deltas):
        return "monthly"
    if all(87 <= d <= 94 for d in deltas):
        return "quarterly"
    if all(360 <= d <= 370 for d in deltas):
        return "yearly"

    if len(txs) >= 3 and all(6 <= d <= 8 for d in deltas):
        distinct_amounts = {t.amount for t in txs}
        if len(distinct_amounts) == 1:
            return "weekly"

    return None


def _platform_cn(platform: CsvPlatform) -> str:
    return "微信账单 CSV" if platform == "wechat" else "支付宝账单 CSV"


def _cycle_cn(cycle: str) -> str:
    return {
        "weekly": "每周",
        "monthly": "每月",
        "quarterly": "每季",
        "yearly": "每年",
    }.get(cycle, "每月")


def detect_recurring_candidates(
    transactions: list[NormalizedTransaction],
    *,
    today_local: date,
) -> list[DetectedCandidate]:
    """对清洗后的支出流水执行分组归一化与双规则订阅挖掘。"""
    grouped: dict[str, list[NormalizedTransaction]] = defaultdict(list)
    group_meta: dict[str, tuple[str, str, str | None, str]] = {}

    for tx in transactions:
        tpl = _resolve_tx_template(tx)
        if tpl is not None:
            g_key = f"tpl:{tpl.key}"
            group_meta[g_key] = (tpl.name, tpl.category, tpl.key, tpl.billing_cycle)
        else:
            raw_title = tx.counterparty or tx.description
            norm_key = normalize_service_name(raw_title)
            if not norm_key:
                continue
            g_key = f"raw:{norm_key}"
            if g_key not in group_meta:
                group_meta[g_key] = (raw_title, "其他", None, "monthly")
        grouped[g_key].append(tx)

    candidates: list[DetectedCandidate] = []

    for g_key, group_txs in grouped.items():
        # 按交易日期与精确时间升序排列；同一天同一商户若有重复噪声仅保留最新一笔参与间隔计算
        sorted_all = sorted(group_txs, key=lambda t: (t.tx_date, t.tx_time))
        by_day: dict[date, NormalizedTransaction] = {}
        for item in sorted_all:
            by_day[item.tx_date] = item
        dedup_day_txs = list(by_day.values())

        service_name, category, template_key, default_cycle = group_meta[g_key]
        matched_keywords = [kw for t in sorted_all if (kw := _has_strong_keyword(t)) is not None]
        interval_cycle = _detect_interval_cycle(dedup_day_txs)

        if interval_cycle is not None:
            latest_tx = dedup_day_txs[-1]
            prev_tx = dedup_day_txs[-2]
            count = len(dedup_day_txs)
            base_conf = 98 if count >= 4 else (95 if count == 3 else 92)
            confidence = max(base_conf, 96) if matched_keywords else base_conf

            price_changed = latest_tx.amount != prev_tx.amount
            previous_amount = prev_tx.amount if price_changed else None
            next_date = _project_next_billing_date(latest_tx.tx_date, interval_cycle, today_local)

            plat_label = _platform_cn(latest_tx.platform)
            cyc_label = _cycle_cn(interval_cycle)
            if price_changed:
                summary = (
                    f"{plat_label}：连续 {count} 期{cyc_label}规律扣款，"
                    f"金额由 ¥{prev_tx.amount:.2f} 变更为 ¥{latest_tx.amount:.2f}"
                )
            else:
                summary = (
                    f"{plat_label}：连续 {count} 期{cyc_label}固定扣款 ¥{latest_tx.amount:.2f}"
                )

            candidates.append(
                DetectedCandidate(
                    service_name=service_name,
                    category=category,
                    amount=latest_tx.amount,
                    currency="CNY",
                    billing_cycle=interval_cycle,
                    next_billing_date=next_date,
                    is_trial=False,
                    confidence=confidence,
                    raw_summary=summary,
                    template_key=template_key,
                    price_changed=price_changed,
                    previous_amount=previous_amount,
                )
            )
            continue

        # 规则 1：未凑够多笔间隔，但商品/备注命中“自动续费/免密支付”等强特征关键词 -> 单笔直提（78% 置信度）
        kw_txs = [t for t in sorted_all if _has_strong_keyword(t) is not None]
        if kw_txs:
            latest_kw_tx = kw_txs[-1]
            hit_kw = _has_strong_keyword(latest_kw_tx) or "自动续费"
            combined_text = f"{latest_kw_tx.description} {latest_kw_tx.remark}"
            inferred_cycle = _infer_cycle_from_text(combined_text, fallback_cycle=default_cycle)
            next_date = _project_next_billing_date(
                latest_kw_tx.tx_date,
                inferred_cycle,
                today_local,
            )
            plat_label = _platform_cn(latest_kw_tx.platform)
            summary = (
                f"{plat_label}：单笔命中「{hit_kw}」特征（{latest_kw_tx.tx_date} 扣款 ¥{latest_kw_tx.amount:.2f}）"
            )
            candidates.append(
                DetectedCandidate(
                    service_name=service_name,
                    category=category,
                    amount=latest_kw_tx.amount,
                    currency="CNY",
                    billing_cycle=inferred_cycle,
                    next_billing_date=next_date,
                    is_trial=False,
                    confidence=78,
                    raw_summary=summary,
                    template_key=template_key,
                )
            )

    # 按置信度降序、金额降序输出稳定顺序
    candidates.sort(key=lambda c: (c.confidence, c.amount), reverse=True)
    return candidates


def match_existing_subscription(
    service_name: str,
    template_key: str | None,
    existing_subs: list[Subscription],
) -> Subscription | None:
    """正式订阅表两级查重（工程规范 §9.2）：
    优先匹配非已退订（status != 'cancelled'）记录：
    ① template_key 非空且相等；② 归一化服务名称相等。
    """
    norm_target = normalize_service_name(service_name)
    ordered_subs = sorted(existing_subs, key=lambda s: (s.status == "cancelled", s.id))

    if template_key:
        for sub in ordered_subs:
            if sub.template_key and sub.template_key == template_key:
                return sub

    for sub in ordered_subs:
        if normalize_service_name(sub.name) == norm_target:
            return sub
        tpl = match_template_by_name(sub.name)
        if tpl is not None and template_key and tpl.key == template_key:
            return sub

    return None


async def upsert_candidates_to_inbox(
    session: AsyncSession,
    candidates: list[DetectedCandidate],
    *,
    source_type: str,
) -> tuple[int, int, list[PendingItem]]:
    """将识别出的候选订阅幂等写入 pending_items 草稿箱，并同步计算与正式表的两级查重结果。

    幂等防重规则（工程规范 §9.2）：
    若 pending_items 中已存在 status == 'pending'、同 source_type 且同归一化服务名的草稿，
    直接原位更新其金额、周期、下次扣费日与查重快照，绝不重复插入新草稿。
    """
    if not candidates:
        return 0, 0, []

    all_subs = list((await session.execute(select(Subscription))).scalars().all())
    existing_pending = list(
        (
            await session.execute(
                select(PendingItem).where(
                    PendingItem.status == "pending",
                    PendingItem.source_type == source_type,
                )
            )
        ).scalars().all()
    )
    pending_by_norm: dict[str, PendingItem] = {
        normalize_service_name(item.service_name): item for item in existing_pending
    }

    created_count = 0
    updated_count = 0
    touched_items: list[PendingItem] = []

    for cand in candidates:
        norm_name = normalize_service_name(cand.service_name)
        matched_sub = match_existing_subscription(cand.service_name, cand.template_key, all_subs)
        is_dup = matched_sub is not None
        matched_id = matched_sub.id if matched_sub else None
        orig_amount = matched_sub.amount if matched_sub else None

        existing_draft = pending_by_norm.get(norm_name)
        if existing_draft is not None:
            existing_draft.confidence = cand.confidence
            existing_draft.service_name = cand.service_name
            existing_draft.category = cand.category
            existing_draft.amount = cand.amount
            existing_draft.currency = cand.currency
            existing_draft.billing_cycle = cand.billing_cycle
            existing_draft.next_billing_date = cand.next_billing_date
            existing_draft.is_trial = cand.is_trial
            existing_draft.raw_summary = cand.raw_summary
            existing_draft.is_duplicate = is_dup
            existing_draft.matched_subscription_id = matched_id
            existing_draft.original_amount = orig_amount
            updated_count += 1
            touched_items.append(existing_draft)
        else:
            new_draft = PendingItem(
                source_type=source_type,
                confidence=cand.confidence,
                service_name=cand.service_name,
                category=cand.category,
                amount=cand.amount,
                currency=cand.currency,
                billing_cycle=cand.billing_cycle,
                next_billing_date=cand.next_billing_date,
                is_trial=cand.is_trial,
                raw_summary=cand.raw_summary,
                is_duplicate=is_dup,
                matched_subscription_id=matched_id,
                original_amount=orig_amount,
                status="pending",
            )
            session.add(new_draft)
            pending_by_norm[norm_name] = new_draft
            created_count += 1
            touched_items.append(new_draft)

    await session.commit()
    for item in touched_items:
        await session.refresh(item)
    return created_count, updated_count, touched_items


async def import_csv_bytes_to_inbox(
    session: AsyncSession,
    raw_bytes: bytes,
    *,
    today_local: date | None = None,
    settings: Settings | None = None,
) -> CsvImportResult:
    """执行完整 CSV 导入流水线：解码 -> 平台表头定位与清洗 -> 周期/关键词挖掘 -> 草稿幂等入库。"""
    platform, scanned_rows, txs = parse_bill_csv(raw_bytes)
    today = today_local or get_local_today(settings)
    candidates = detect_recurring_candidates(txs, today_local=today)
    created_count, updated_count, items = await upsert_candidates_to_inbox(
        session,
        candidates,
        source_type="csv",
    )
    return CsvImportResult(
        platform=platform,
        scanned_rows=scanned_rows,
        created_count=created_count,
        updated_count=updated_count,
        items=items,
    )

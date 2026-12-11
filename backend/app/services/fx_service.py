"""6 币种汇率本地缓存、后台异步更新与离线静态汇率兜底服务（工程规范 §3 / §4.2 表7）。

读写分离原则：
- 前台大盘与订阅列表查询（get_fx_snapshot）100% 仅读本地 SQLite app_settings 表与静态常量兜底，零外网阻塞；
- 外网汇率刷新（refresh_fx_rates_from_remote）仅由后台 APScheduler 定时任务或显式刷新调用，超时 5s 失败静默降级。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.setting import AppSetting

logger = logging.getLogger("pingvault.fx")

SUPPORTED_CURRENCIES: tuple[str, ...] = ("CNY", "USD", "EUR", "HKD", "JPY", "GBP")

# 内置离线兜底静态汇率（1 单位外币折合人民币 CNY 基准值，严格对齐规范 §4.2 表7）
STATIC_FALLBACK_RATES: dict[str, Decimal] = {
    "CNY": Decimal("1.0000"),
    "USD": Decimal("7.2500"),
    "EUR": Decimal("7.6500"),
    "HKD": Decimal("0.9300"),
    "JPY": Decimal("0.0480"),
    "GBP": Decimal("9.1500"),
}

FX_RATES_SETTING_KEY = "fx.rates_json"
FX_UPDATED_AT_SETTING_KEY = "fx.updated_at"
OPEN_ER_API_CNY_URL = "https://open.er-api.com/v6/latest/CNY"

_TWO_DP = Decimal("0.01")
_FOUR_DP = Decimal("0.0001")


@dataclass(frozen=True, slots=True)
class FxSnapshot:
    """当前生效的 6 币种对人民币折算率快照。"""

    rates: dict[str, Decimal]
    updated_at: str | None


def _parse_cached_rates(raw_json: str | None) -> dict[str, Decimal]:
    """解析库内缓存的汇率 JSON，缺失或脏字段平滑回退至内置静态汇率。"""
    merged = dict(STATIC_FALLBACK_RATES)
    if not raw_json:
        return merged

    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError:
        return merged

    if not isinstance(parsed, dict):
        return merged

    for code in SUPPORTED_CURRENCIES:
        if code == "CNY":
            merged["CNY"] = Decimal("1.0000")
            continue
        raw_val = parsed.get(code)
        if raw_val is None:
            continue
        try:
            dec_val = Decimal(str(raw_val))
            if dec_val > Decimal("0"):
                merged[code] = dec_val.quantize(_FOUR_DP, rounding=ROUND_HALF_UP)
        except (InvalidOperation, ValueError):
            continue

    return merged


async def get_fx_snapshot(session: AsyncSession) -> FxSnapshot:
    """毫秒级读取本地缓存汇率快照；若库内尚未缓存则无缝返回内置静态兜底汇率。"""
    rates_row = await session.get(AppSetting, FX_RATES_SETTING_KEY)
    updated_row = await session.get(AppSetting, FX_UPDATED_AT_SETTING_KEY)

    rates = _parse_cached_rates(rates_row.value if rates_row else None)
    updated_at = updated_row.value if (updated_row and updated_row.value) else None
    return FxSnapshot(rates=rates, updated_at=updated_at)


async def refresh_fx_rates_from_remote(
    session: AsyncSession,
    *,
    http_client: httpx.AsyncClient | None = None,
) -> FxSnapshot:
    """从免费公开汇率源异步拉取最新汇率并写入 app_settings；断网或超时静默回退本地缓存/静态兜底。"""
    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=5.0, follow_redirects=False)
    try:
        resp = await client.get(OPEN_ER_API_CNY_URL)
        resp.raise_for_status()
        payload = resp.json()
        remote_rates = payload.get("rates") if isinstance(payload, dict) else None
        if not isinstance(remote_rates, dict):
            raise ValueError("Missing 'rates' map in FX response")

        # open.er-api.com/v6/latest/CNY 返回 1 CNY 兑换多少外币，需取倒数得到 1 外币折合多少 CNY
        new_rates: dict[str, Decimal] = {"CNY": Decimal("1.0000")}
        for code in SUPPORTED_CURRENCIES:
            if code == "CNY":
                continue
            per_cny = remote_rates.get(code)
            if per_cny is None:
                new_rates[code] = STATIC_FALLBACK_RATES[code]
                continue
            per_cny_dec = Decimal(str(per_cny))
            if per_cny_dec <= Decimal("0"):
                new_rates[code] = STATIC_FALLBACK_RATES[code]
                continue
            cny_per_unit = (Decimal("1") / per_cny_dec).quantize(_FOUR_DP, rounding=ROUND_HALF_UP)
            new_rates[code] = cny_per_unit

        now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        serialized = json.dumps({k: float(v) for k, v in new_rates.items()}, ensure_ascii=False)

        await _upsert_setting(session, FX_RATES_SETTING_KEY, serialized)
        await _upsert_setting(session, FX_UPDATED_AT_SETTING_KEY, now_iso)
        await session.commit()
        return FxSnapshot(rates=new_rates, updated_at=now_iso)
    except Exception as exc:
        logger.warning("FX remote refresh failed, falling back to local/static rates: %s", exc)
        return await get_fx_snapshot(session)
    finally:
        if own_client:
            await client.aclose()


async def _upsert_setting(session: AsyncSession, key: str, value: str) -> None:
    existing = await session.get(AppSetting, key)
    if existing is None:
        session.add(AppSetting(key=key, value=value, is_encrypted=False))
    else:
        existing.value = value


def convert_to_cny(
    amount: Decimal,
    from_currency: str,
    rates: dict[str, Decimal] | None = None,
) -> Decimal:
    """使用全链路 Decimal 将原币种金额折算为人民币（保留 2 位小数四舍五入）。"""
    active_rates = rates or STATIC_FALLBACK_RATES
    code = from_currency.upper().strip()
    rate = active_rates.get(code, STATIC_FALLBACK_RATES.get(code, Decimal("1.0000")))
    return (amount * rate).quantize(_TWO_DP, rounding=ROUND_HALF_UP)


def compute_monthly_cny(
    amount: Decimal,
    currency: str,
    billing_cycle: str,
    rates: dict[str, Decimal] | None = None,
    *,
    quantize_2dp: bool = True,
) -> Decimal:
    """将任意周期、任意币种的单期订阅金额折算为等效人民币月均成本。"""
    active_rates = rates or STATIC_FALLBACK_RATES
    code = currency.upper().strip()
    rate = active_rates.get(code, STATIC_FALLBACK_RATES.get(code, Decimal("1.0000")))
    cny_per_period = amount * rate

    cycle = billing_cycle.lower().strip()
    if cycle == "weekly":
        monthly = cny_per_period * Decimal("52") / Decimal("12")
    elif cycle == "quarterly":
        monthly = cny_per_period / Decimal("3")
    elif cycle == "yearly":
        monthly = cny_per_period / Decimal("12")
    else:
        monthly = cny_per_period

    if quantize_2dp:
        return monthly.quantize(_TWO_DP, rounding=ROUND_HALF_UP)
    return monthly

"""统一有效消耗增量计算、Mode A 充值/Mode B 跨月剔除与异常暴涨双重止损判定器（工程规范 §3 / §9.3 / §11.2）。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

FOUR_DP = Decimal("0.0001")
TWO_DP = Decimal("0.01")

# 工程规范锁定的动态 3 倍暴涨前置防误报门槛
COLD_START_MIN_HOURS = 72.0
DEFAULT_SPIKE_MULTIPLIER = Decimal("3.0")
DAILY_NOISE_FLOOR_BY_CURRENCY: dict[str, Decimal] = {
    "CNY": Decimal("10.00"),
    "USD": Decimal("2.00"),
}


@dataclass(frozen=True, slots=True)
class HistoryPoint:
    """供暴涨判定与日均消耗估算使用的轻量历史采样点视图。"""

    checked_at: datetime
    status: str
    value: Decimal | None
    delta_cost: Decimal | None
    is_recharged: bool = False


@dataclass(frozen=True, slots=True)
class SpikeEvaluation:
    """单次成功采样后的增量归一化与暴涨判定产出。"""

    delta_cost: Decimal | None
    is_recharged: bool
    is_spike: bool
    spike_reason: str | None = None


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def get_daily_noise_floor(currency: str) -> Decimal:
    """获取对应计价币种的当日消耗最小底噪（`¥10` 或 `$2`），防止几毛钱波动触发 3 倍误报。"""
    return DAILY_NOISE_FLOOR_BY_CURRENCY.get((currency or "CNY").upper(), Decimal("2.00"))


def compute_normalized_delta(
    *,
    mode: str,
    current_value: Decimal,
    current_checked_at: datetime,
    prev_success_value: Decimal | None,
    prev_success_checked_at: datetime | None,
) -> tuple[Decimal | None, bool]:
    """计算相较上一次成功采样的标准化正消耗增量 `(delta_cost, is_recharged)`。

    核心防误报归一化规则（工程规范 §4.2 表4 / §11.2 第4条）：
    1. `infra`（域名/SSL 天数）：不计金额消耗，返回 `(None, False)`；
    2. 首次成功采样（无历史前值）：Mode A 无基准差值计 `0`；Mode B 当月累计消耗首次观测记 `0`（避免建探针首帧把整月历史存量当成这 1 小时的突增误报）；
    3. `balance`（Mode A 官方余额）：
       - 正常消耗：`current_value <= prev_value` -> `delta_cost = prev_value - current_value`；
       - 充值或赠金入账：`current_value > prev_value` -> 标记 `is_recharged = True`，且 `delta_cost = 0`（绝不产出负数拉低 7 日均值！）；
    4. `usage`（Mode B 当月消耗账单）：
       - 同月递增：`current_value >= prev_value` -> `delta_cost = current_value - prev_value`；
       - 跨月账单归零重置（当前 UTC 年月不同于上次采样，或数值回落 `current_value < prev_value`）：平滑取当月新值 `current_value` 作为新周期有效增量。
    """
    if mode == "infra":
        return None, False

    if prev_success_value is None or prev_success_checked_at is None:
        return Decimal("0.0000"), False

    cur_utc = _ensure_utc(current_checked_at)
    prev_utc = _ensure_utc(prev_success_checked_at)

    if mode == "balance":
        if current_value > prev_success_value:
            return Decimal("0.0000"), True
        delta = (prev_success_value - current_value).quantize(FOUR_DP, rounding=ROUND_HALF_UP)
        return max(Decimal("0.0000"), delta), False

    if mode == "usage":
        crossed_utc_month = (cur_utc.year, cur_utc.month) != (prev_utc.year, prev_utc.month)
        if crossed_utc_month or current_value < prev_success_value:
            return max(Decimal("0.0000"), current_value.quantize(FOUR_DP, rounding=ROUND_HALF_UP)), False
        delta = (current_value - prev_success_value).quantize(FOUR_DP, rounding=ROUND_HALF_UP)
        return max(Decimal("0.0000"), delta), False

    return None, False


def _currency_symbol(currency: str) -> str:
    return "¥" if (currency or "").upper() == "CNY" else "$"


def evaluate_usage_spike(
    *,
    mode: str,
    currency: str,
    current_value: Decimal,
    current_checked_at: datetime,
    history_points: list[HistoryPoint],
    spike_enabled: bool = True,
    hourly_spike_limit: Decimal | None = None,
    spike_multiplier: Decimal = DEFAULT_SPIKE_MULTIPLIER,
    tz: ZoneInfo | None = None,
) -> SpikeEvaluation:
    """执行统一增量计算与「绝对上限 + 动态 3 倍均值」双重暴涨止损判定。

    参数约定：
    - `history_points` 为**本次采样落库前**已存在的历史采样序列（顺序不限，函数内部按时间升序整理）；
    - 双重触发条件（满足任一即触发 `is_spike=True`）：
      ① 单次/折算单小时绝对上限：`hourly_spike_limit > 0` 且有效单小时消耗率 `> hourly_spike_limit`；
      ② 动态基线暴涨：累计采样跨度 `>= 72h` **且** 当日累计消耗 `> 最小底噪(¥10/$2)` **且** 当日累计消耗 `> 近 7 日日均消耗 × multiplier(默认 3.0)`。
    """
    cur_utc = _ensure_utc(current_checked_at)
    valid_prev_points = [
        pt
        for pt in history_points
        if pt.status in ("ok", "warning") and pt.value is not None
    ]
    valid_prev_points.sort(key=lambda p: _ensure_utc(p.checked_at))

    last_pt = valid_prev_points[-1] if valid_prev_points else None
    delta_cost, is_recharged = compute_normalized_delta(
        mode=mode,
        current_value=current_value,
        current_checked_at=cur_utc,
        prev_success_value=last_pt.value if last_pt else None,
        prev_success_checked_at=last_pt.checked_at if last_pt else None,
    )

    if mode not in ("balance", "usage") or not spike_enabled or delta_cost is None:
        return SpikeEvaluation(
            delta_cost=delta_cost,
            is_recharged=is_recharged,
            is_spike=False,
            spike_reason=None,
        )

    sym = _currency_symbol(currency)

    # 规则 ①：单小时绝对消耗上限止损（hourly_spike_limit > 0 时生效）
    # 计算自上次成功采样以来的单步增量及近 1 小时窗口累计消耗，防止高频手动点击拆分规避上限
    if hourly_spike_limit is not None and hourly_spike_limit > Decimal("0"):
        one_hour_cutoff = cur_utc - timedelta(hours=1)
        hourly_window_spend = delta_cost + sum(
            (
                pt.delta_cost
                for pt in valid_prev_points
                if pt.delta_cost is not None
                and not pt.is_recharged
                and _ensure_utc(pt.checked_at) > one_hour_cutoff
            ),
            Decimal("0"),
        )
        # 若两次采样间隔超过 1 小时（如停机重启后补采），按实际小时跨度折算单小时速率，同时保留单次直接突增兜底
        effective_hourly = hourly_window_spend
        if last_pt is not None:
            gap_hours = Decimal(
                str(max(1.0, (cur_utc - _ensure_utc(last_pt.checked_at)).total_seconds() / 3600.0))
            )
            if gap_hours > Decimal("1.2") and hourly_window_spend == delta_cost:
                effective_hourly = (delta_cost / gap_hours).quantize(FOUR_DP, rounding=ROUND_HALF_UP)

        if effective_hourly > hourly_spike_limit:
            return SpikeEvaluation(
                delta_cost=delta_cost,
                is_recharged=is_recharged,
                is_spike=True,
                spike_reason=(
                    f"单小时消耗 {sym}{effective_hourly.quantize(TWO_DP, rounding=ROUND_HALF_UP)} "
                    f"超过绝对止损上限 {sym}{hourly_spike_limit.quantize(TWO_DP, rounding=ROUND_HALF_UP)}"
                ),
            )

    # 规则 ②：满 72 小时冷启动保护 + 超最小底噪（¥10 / $2）+ 超近 7 日日均消耗 3 倍
    if not valid_prev_points:
        return SpikeEvaluation(delta_cost=delta_cost, is_recharged=is_recharged, is_spike=False)

    earliest_utc = _ensure_utc(valid_prev_points[0].checked_at)
    span_hours = (cur_utc - earliest_utc).total_seconds() / 3600.0
    if span_hours < COLD_START_MIN_HOURS:
        return SpikeEvaluation(delta_cost=delta_cost, is_recharged=is_recharged, is_spike=False)

    local_tz = tz or ZoneInfo("Asia/Shanghai")
    today_local = cur_utc.astimezone(local_tz).date()

    # 汇总包含本次采样在内的完整有效消耗点（充值点 delta_cost=0 且标记 is_recharged，不产生负拉低）
    all_points: list[HistoryPoint] = [
        *valid_prev_points,
        HistoryPoint(
            checked_at=cur_utc,
            status="ok",
            value=current_value,
            delta_cost=delta_cost,
            is_recharged=is_recharged,
        ),
    ]

    today_spend = sum(
        (
            pt.delta_cost
            for pt in all_points
            if pt.delta_cost is not None
            and not pt.is_recharged
            and _ensure_utc(pt.checked_at).astimezone(local_tz).date() == today_local
        ),
        Decimal("0"),
    )

    noise_floor = get_daily_noise_floor(currency)
    if today_spend <= noise_floor:
        return SpikeEvaluation(delta_cost=delta_cost, is_recharged=is_recharged, is_spike=False)

    # 计算过去 7 个自然日（不含今日，避免今日自身的盗刷暴涨反向污染抬高分母基线！）的日均消耗
    seven_days_ago_date = today_local - timedelta(days=7)
    baseline_points = [
        pt
        for pt in valid_prev_points
        if pt.delta_cost is not None
        and not pt.is_recharged
        and seven_days_ago_date <= _ensure_utc(pt.checked_at).astimezone(local_tz).date() < today_local
    ]
    baseline_total = sum((pt.delta_cost for pt in baseline_points if pt.delta_cost is not None), Decimal("0"))

    # 按实际覆盖的历史基准自然日跨度（最少按 3 天计，最多 7 天）折算稳健日均消耗
    earliest_local_date = earliest_utc.astimezone(local_tz).date()
    covered_prior_days = min(7, max(3, (today_local - earliest_local_date).days))
    daily_avg_baseline = (baseline_total / Decimal(covered_prior_days)).quantize(
        FOUR_DP, rounding=ROUND_HALF_UP
    )

    if daily_avg_baseline > Decimal("0") and today_spend > (daily_avg_baseline * spike_multiplier):
        return SpikeEvaluation(
            delta_cost=delta_cost,
            is_recharged=is_recharged,
            is_spike=True,
            spike_reason=(
                f"今日累计消耗 {sym}{today_spend.quantize(TWO_DP, rounding=ROUND_HALF_UP)} "
                f"超过近 7 日均值（{sym}{daily_avg_baseline.quantize(TWO_DP, rounding=ROUND_HALF_UP)}/天）"
                f"的 {spike_multiplier.quantize(Decimal('0.1'))} 倍"
            ),
        )

    return SpikeEvaluation(delta_cost=delta_cost, is_recharged=is_recharged, is_spike=False)


def estimate_daily_avg_and_days_left(
    *,
    mode: str,
    current_value: Decimal | None,
    history_points: list[HistoryPoint],
    now_utc: datetime | None = None,
) -> tuple[Decimal | None, Decimal | None]:
    """为探针详情抽屉动态计算近 7 天 `daily_avg_cost` 与 Mode A 剩余可用天数 `estimated_days_left`。"""
    if mode not in ("balance", "usage"):
        return None, None

    ref_utc = _ensure_utc(now_utc or datetime.now(UTC))
    cutoff = ref_utc - timedelta(days=7)
    recent_valid = [
        pt
        for pt in history_points
        if pt.status in ("ok", "warning") and _ensure_utc(pt.checked_at) >= cutoff
    ]
    if not recent_valid:
        return None, None

    recent_valid.sort(key=lambda p: _ensure_utc(p.checked_at))
    total_delta = sum(
        (
            pt.delta_cost
            for pt in recent_valid
            if pt.delta_cost is not None and not pt.is_recharged and pt.delta_cost > Decimal("0")
        ),
        Decimal("0"),
    )

    # 若历史点是通过 Demo 种子或单点导入且首尾差值可算，结合实际观测时长（至少按 1 天平滑）计算日均速度
    span_days_float = max(
        1.0,
        (ref_utc - _ensure_utc(recent_valid[0].checked_at)).total_seconds() / 86400.0,
    )
    daily_avg = (total_delta / Decimal(str(min(7.0, span_days_float)))).quantize(
        FOUR_DP, rounding=ROUND_HALF_UP
    )

    estimated_days_left: Decimal | None = None
    if mode == "balance" and current_value is not None and current_value > Decimal("0") and daily_avg > Decimal("0"):
        estimated_days_left = (current_value / daily_avg).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

    return daily_avg, estimated_days_left

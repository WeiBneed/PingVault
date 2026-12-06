"""M3.2 统一有效消耗增量计算、充值/月初归零剔除与双重异常暴涨判定器单元测试（工程规范 §11.2 第4条）。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.services.probes.spike_detector import (
    HistoryPoint,
    compute_normalized_delta,
    estimate_daily_avg_and_days_left,
    evaluate_usage_spike,
)

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def test_mode_a_recharge_marks_is_recharged_and_does_not_lower_daily_baseline() -> None:
    """Mode A 余额上升（充值/赠金入账）必须标记 is_recharged=True 且 delta_cost=0，绝不产生负消耗拉低 7 日均值。"""
    t0 = datetime(2026, 12, 1, 2, 0, tzinfo=UTC)
    t1 = t0 + timedelta(hours=1)

    delta, is_recharged = compute_normalized_delta(
        mode="balance",
        current_value=Decimal("150.00"),
        current_checked_at=t1,
        prev_success_value=Decimal("42.00"),
        prev_success_checked_at=t0,
    )
    assert is_recharged is True
    assert delta == Decimal("0.0000")

    # 构造过去 5 天每天正常消耗 ¥20，中间夹杂一次充值 +¥200；今日正常消耗 ¥25（未超过 20*3=60）
    now = datetime(2026, 12, 6, 4, 0, tzinfo=UTC)  # 北京时间 12月6日 12:00
    history: list[HistoryPoint] = []
    balance = Decimal("300.00")
    for day_back in range(5, 0, -1):
        ts = now - timedelta(days=day_back)
        balance -= Decimal("20.00")
        history.append(
            HistoryPoint(
                checked_at=ts,
                status="ok",
                value=balance,
                delta_cost=Decimal("20.00"),
                is_recharged=False,
            )
        )
        if day_back == 3:
            # 第 3 天前充值 ¥200，余额跃升但 delta_cost=0、is_recharged=True
            balance += Decimal("200.00")
            history.append(
                HistoryPoint(
                    checked_at=ts + timedelta(hours=2),
                    status="ok",
                    value=balance,
                    delta_cost=Decimal("0.00"),
                    is_recharged=True,
                )
            )

    # 今日再消耗 ¥25（余额从 400 -> 375），由于 7 日基线未被充值负值拉低（仍为 ¥20/天），25 < 60 绝不误报！
    eval_normal = evaluate_usage_spike(
        mode="balance",
        currency="CNY",
        current_value=balance - Decimal("25.00"),
        current_checked_at=now,
        history_points=history,
        spike_enabled=True,
        hourly_spike_limit=None,
        tz=SHANGHAI_TZ,
    )
    assert eval_normal.delta_cost == Decimal("25.0000")
    assert eval_normal.is_recharged is False
    assert eval_normal.is_spike is False


def test_mode_b_month_rollover_takes_new_month_value_smoothly() -> None:
    """Mode B 跨月账单清零重置（如 11 月末 $88.50 -> 12 月 1 日 $1.35）平滑取当月新值 $1.35。"""
    prev_ts = datetime(2026, 11, 30, 23, 30, tzinfo=UTC)
    cur_ts = datetime(2026, 12, 1, 0, 30, tzinfo=UTC)

    delta, is_recharged = compute_normalized_delta(
        mode="usage",
        current_value=Decimal("1.35"),
        current_checked_at=cur_ts,
        prev_success_value=Decimal("88.50"),
        prev_success_checked_at=prev_ts,
    )
    assert is_recharged is False
    assert delta == Decimal("1.3500")


def test_cold_start_under_72h_and_daily_noise_floor_prevent_false_positives() -> None:
    """新建探针不满 72h，或当日消耗未超过最小底噪（¥10 / $2），即使比例超 3 倍也绝不误报动态暴涨。"""
    now = datetime(2026, 12, 6, 6, 0, tzinfo=UTC)

    # 场景 1：仅运行 48 小时（< 72h），昨日消耗 ¥12，今日突增至 ¥50 -> 冷启动保护不触发动态 3x 暴涨
    short_history = [
        HistoryPoint(
            checked_at=now - timedelta(hours=48),
            status="ok",
            value=Decimal("200.00"),
            delta_cost=Decimal("0.00"),
        ),
        HistoryPoint(
            checked_at=now - timedelta(hours=24),
            status="ok",
            value=Decimal("188.00"),
            delta_cost=Decimal("12.00"),
        ),
    ]
    res_cold = evaluate_usage_spike(
        mode="balance",
        currency="CNY",
        current_value=Decimal("138.00"),  # 今日消耗 ¥50
        current_checked_at=now,
        history_points=short_history,
        hourly_spike_limit=None,
        tz=SHANGHAI_TZ,
    )
    assert res_cold.is_spike is False

    # 场景 2：已满 96 小时（>= 72h），过去每天仅花 $0.20，今日花 $1.80（9 倍！但 <= $2.00 美元底噪）-> 不误报
    tiny_usd_history = [
        HistoryPoint(
            checked_at=now - timedelta(days=4),
            status="ok",
            value=Decimal("0.20"),
            delta_cost=Decimal("0.20"),
        ),
        HistoryPoint(
            checked_at=now - timedelta(days=3),
            status="ok",
            value=Decimal("0.40"),
            delta_cost=Decimal("0.20"),
        ),
        HistoryPoint(
            checked_at=now - timedelta(days=2),
            status="ok",
            value=Decimal("0.60"),
            delta_cost=Decimal("0.20"),
        ),
        HistoryPoint(
            checked_at=now - timedelta(days=1),
            status="ok",
            value=Decimal("0.80"),
            delta_cost=Decimal("0.20"),
        ),
    ]
    res_below_floor = evaluate_usage_spike(
        mode="usage",
        currency="USD",
        current_value=Decimal("2.60"),  # 今日增量 $1.80 <= $2.00 底噪
        current_checked_at=now,
        history_points=tiny_usd_history,
        hourly_spike_limit=None,
        tz=SHANGHAI_TZ,
    )
    assert res_below_floor.delta_cost == Decimal("1.8000")
    assert res_below_floor.is_spike is False


def test_hourly_absolute_limit_and_dynamic_3x_spike_both_trigger_accurately() -> None:
    """验证：① 即使冷启动 < 72h，突破单小时绝对上限立即告警；② 满 72h + 超底噪 + 超 7 日均值 3 倍立即告警。"""
    now = datetime(2026, 12, 6, 6, 0, tzinfo=UTC)

    # ① 单小时绝对上限：1 小时内余额从 ¥100 掉到 ¥72（消耗 ¥28 > 上限 ¥20）
    recent_1h = [
        HistoryPoint(
            checked_at=now - timedelta(minutes=55),
            status="ok",
            value=Decimal("100.00"),
            delta_cost=Decimal("0.00"),
        )
    ]
    res_abs = evaluate_usage_spike(
        mode="balance",
        currency="CNY",
        current_value=Decimal("72.00"),
        current_checked_at=now,
        history_points=recent_1h,
        hourly_spike_limit=Decimal("20.00"),
        tz=SHANGHAI_TZ,
    )
    assert res_abs.is_spike is True
    assert res_abs.spike_reason is not None
    assert "绝对止损上限" in res_abs.spike_reason

    # ② 动态 3 倍均值：过去 4 天每天消耗 $3.00（日均 $3.00），今日消耗 $11.50（> $2 底噪 且 > $9.00）
    four_day_hist = [
        HistoryPoint(
            checked_at=now - timedelta(days=4),
            status="ok",
            value=Decimal("3.00"),
            delta_cost=Decimal("3.00"),
        ),
        HistoryPoint(
            checked_at=now - timedelta(days=3),
            status="ok",
            value=Decimal("6.00"),
            delta_cost=Decimal("3.00"),
        ),
        HistoryPoint(
            checked_at=now - timedelta(days=2),
            status="ok",
            value=Decimal("9.00"),
            delta_cost=Decimal("3.00"),
        ),
        HistoryPoint(
            checked_at=now - timedelta(days=1),
            status="ok",
            value=Decimal("12.00"),
            delta_cost=Decimal("3.00"),
        ),
    ]
    res_dyn = evaluate_usage_spike(
        mode="usage",
        currency="USD",
        current_value=Decimal("23.50"),  # 今日增量 $11.50
        current_checked_at=now,
        history_points=four_day_hist,
        hourly_spike_limit=None,
        tz=SHANGHAI_TZ,
    )
    assert res_dyn.is_spike is True
    assert res_dyn.spike_reason is not None
    assert "3.0 倍" in res_dyn.spike_reason


def test_estimate_daily_avg_and_days_left_for_balance_probe() -> None:
    """验证详情抽屉近 7 日日均消耗与预计可用天数计算。"""
    now = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)
    pts = [
        HistoryPoint(checked_at=now - timedelta(days=4), status="ok", value=Decimal("50.0"), delta_cost=Decimal("4.0")),
        HistoryPoint(checked_at=now - timedelta(days=2), status="ok", value=Decimal("42.0"), delta_cost=Decimal("8.0")),
        HistoryPoint(checked_at=now, status="ok", value=Decimal("34.0"), delta_cost=Decimal("8.0")),
    ]
    daily_avg, days_left = estimate_daily_avg_and_days_left(
        mode="balance",
        current_value=Decimal("35.0"),
        history_points=pts,
        now_utc=now,
    )
    # 4 天总计消耗 20.0 -> 日均 5.0 -> 35.0 / 5.0 = 7.0 天
    assert daily_avg == Decimal("5.0000")
    assert days_left == Decimal("7.0")

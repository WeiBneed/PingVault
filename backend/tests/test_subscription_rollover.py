"""订阅到期自动滚动续期与免费试用转正专项单元测试（工程规范 §9.1 / §11.2 第5条）。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.core.database import Base, build_async_engine
from app.models.subscription import Subscription
from app.services.subscription_service import (
    compute_rolled_billing_date,
    rollover_due_subscriptions,
)


def test_monthly_end_of_month_clamping_and_multi_month_anchor() -> None:
    # 平年 1月31日 -> 2月28日
    assert compute_rolled_billing_date(
        date(2026, 1, 31),
        "monthly",
        today_local=date(2026, 2, 1),
    ) == date(2026, 2, 28)

    # 闰年 1月31日 -> 2月29日
    assert compute_rolled_billing_date(
        date(2024, 1, 31),
        "monthly",
        today_local=date(2024, 2, 10),
    ) == date(2024, 2, 29)

    # 跨多月追赶时保留原日锚点（1月31日追赶至 3月 -> 3月31日，不漂移成 28 日）
    assert compute_rolled_billing_date(
        date(2026, 1, 31),
        "monthly",
        today_local=date(2026, 3, 15),
    ) == date(2026, 3, 31)


def test_yearly_leap_day_quarterly_and_weekly_rollover() -> None:
    # 闰年 2月29日 年付 -> 平年 2月28日
    assert compute_rolled_billing_date(
        date(2024, 2, 29),
        "yearly",
        today_local=date(2025, 2, 28),
    ) == date(2025, 2, 28)

    # 季付月末截断（11月30日 + 3 个月 -> 次年 2月28日）
    assert compute_rolled_billing_date(
        date(2025, 11, 30),
        "quarterly",
        today_local=date(2026, 2, 1),
    ) == date(2026, 2, 28)

    # 周付连续追赶至 >= today_local
    assert compute_rolled_billing_date(
        date(2026, 12, 1),
        "weekly",
        today_local=date(2026, 12, 16),
    ) == date(2026, 12, 22)


async def test_db_rollover_converts_trial_and_skips_inactive(tmp_path: Path) -> None:
    settings = Settings(pingvault_data_dir=tmp_path / "rollover_db")
    engine = build_async_engine(settings)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        trial_active = Subscription(
            name="Cursor Pro Trial",
            icon_code="CU",
            category="AI 工具",
            amount=Decimal("20.0000"),
            currency="USD",
            billing_cycle="monthly",
            next_billing_date=date(2026, 1, 31),
            is_trial=True,
            status="active",
        )
        paused_sub = Subscription(
            name="Paused Service",
            icon_code="PS",
            category="效率工具",
            amount=Decimal("15.0000"),
            currency="CNY",
            billing_cycle="monthly",
            next_billing_date=date(2026, 1, 10),
            is_trial=True,
            status="paused",
        )
        cancelled_sub = Subscription(
            name="Cancelled Service",
            icon_code="CS",
            category="影音娱乐",
            amount=Decimal("25.0000"),
            currency="CNY",
            billing_cycle="monthly",
            next_billing_date=date(2026, 1, 5),
            is_trial=False,
            status="cancelled",
        )
        session.add_all([trial_active, paused_sub, cancelled_sub])
        await session.commit()

        rolled_count = await rollover_due_subscriptions(
            session,
            today_local=date(2026, 2, 1),
            settings=settings,
        )
        assert rolled_count == 1

        await session.refresh(trial_active)
        await session.refresh(paused_sub)
        await session.refresh(cancelled_sub)

        # active 试用项自动顺延至 2026-02-28 且 is_trial 自动清为 False
        assert trial_active.next_billing_date == date(2026, 2, 28)
        assert trial_active.is_trial is False

        # paused 与 cancelled 保持原状不滚动
        assert paused_sub.next_billing_date == date(2026, 1, 10)
        assert paused_sub.is_trial is True
        assert cancelled_sub.next_billing_date == date(2026, 1, 5)

    await engine.dispose()

"""订阅账单 CRUD、扣费日到期自动滚动续期、免费试用转正与首页大盘聚合服务（工程规范 §5.1 / §5.2 / §9.1）。"""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import ResourceNotFoundError
from app.models.pending_item import PendingItem
from app.models.probe import Probe
from app.models.subscription import Subscription
from app.schemas.common import DeleteReceipt
from app.schemas.dashboard import (
    AbnormalProbeItem,
    CategoryBreakdownItem,
    DashboardBadges,
    DashboardFxRates,
    DashboardKpis,
    DashboardSummaryResponse,
    UpcomingSubscriptionItem,
)
from app.schemas.subscription import (
    ServiceTemplateRead,
    SubscriptionCreate,
    SubscriptionRead,
    SubscriptionUpdate,
)
from app.services.fx_service import (
    compute_monthly_cny,
    convert_to_cny,
    get_fx_snapshot,
)
from app.services.templates_data import get_all_templates, get_template_by_key

_TWO_DP = Decimal("0.01")


def get_local_today(settings: Settings | None = None) -> date:
    """获取业务配置时区（默认 Asia/Shanghai）下的当前日历日期。"""
    cfg = settings or get_settings()
    return datetime.now(cfg.tz).date()


def add_months_clamped(anchor_date: date, months_to_add: int) -> date:
    """按日历月份递增并执行月末安全截断（min(原日, 目标月最大天数)）。

    示例：
    - 2026-01-31 + 1 个月 -> 2026-02-28（平年）
    - 2024-01-31 + 1 个月 -> 2024-02-29（闰年）
    - 2024-02-29 + 12 个月 -> 2025-02-28（闰年转平年）
    """
    zero_based_month = (anchor_date.year * 12 + (anchor_date.month - 1)) + months_to_add
    target_year, rem_month = divmod(zero_based_month, 12)
    target_month = rem_month + 1
    max_day = calendar.monthrange(target_year, target_month)[1]
    return date(target_year, target_month, min(anchor_date.day, max_day))


def compute_rolled_billing_date(
    original_date: date,
    billing_cycle: str,
    today_local: date,
) -> date:
    """将已过期的扣费日按计费周期循环递增至 >= today_local。

    对于月/季/年周期，以 original_date 为锚点按步数累加月份，确保跨多月追赶时不会丢失月末 31 日锚点。
    """
    if original_date >= today_local:
        return original_date

    cycle = billing_cycle.lower().strip()
    if cycle == "weekly":
        days_behind = (today_local - original_date).days
        weeks = (days_behind + 6) // 7
        return original_date + timedelta(days=weeks * 7)

    months_step = 1
    if cycle == "quarterly":
        months_step = 3
    elif cycle == "yearly":
        months_step = 12

    step = 1
    candidate = add_months_clamped(original_date, step * months_step)
    while candidate < today_local:
        step += 1
        candidate = add_months_clamped(original_date, step * months_step)
    return candidate


async def rollover_due_subscriptions(
    session: AsyncSession,
    *,
    today_local: date | None = None,
    settings: Settings | None = None,
) -> int:
    """扫描所有已过扣费日的生效中（active）订阅，自动向后滚动续期并完成免费试用转正。

    关键规则（工程规范 §9.1）：
    1. 仅处理 status == 'active' 且 next_billing_date < today_local 的记录（暂停与已退订不滚动）；
    2. 若原记录 is_trial == True，跨过试用截止日滚动续期后同步将 is_trial 置为 False。
    """
    today = today_local or get_local_today(settings)
    stmt = select(Subscription).where(
        Subscription.status == "active",
        Subscription.next_billing_date < today,
    )
    due_items = (await session.execute(stmt)).scalars().all()
    if not due_items:
        return 0

    for sub in due_items:
        sub.next_billing_date = compute_rolled_billing_date(
            sub.next_billing_date,
            sub.billing_cycle,
            today,
        )
        if sub.is_trial:
            sub.is_trial = False

    await session.commit()
    return len(due_items)


def _derive_icon_code(name: str, explicit_code: str | None) -> str:
    if explicit_code and explicit_code.strip():
        return explicit_code.strip()[:16].upper()
    compact = "".join(ch for ch in name.strip() if not ch.isspace())
    return (compact[:2] if compact else "SR").upper()


def _to_subscription_read(
    sub: Subscription,
    *,
    today: date,
    rates: dict[str, Decimal],
) -> SubscriptionRead:
    days_left = (sub.next_billing_date - today).days
    equivalent_cny = convert_to_cny(sub.amount, sub.currency, rates)
    monthly_cny = compute_monthly_cny(sub.amount, sub.currency, sub.billing_cycle, rates)

    return SubscriptionRead(
        id=sub.id,
        name=sub.name,
        icon_code=sub.icon_code,
        category=sub.category,
        amount=sub.amount,
        currency=sub.currency,
        billing_cycle=sub.billing_cycle,
        next_billing_date=sub.next_billing_date,
        is_trial=sub.is_trial,
        status=sub.status,
        cancel_guide=sub.cancel_guide or "",
        cancel_url=sub.cancel_url or "",
        notes=sub.notes or "",
        template_key=sub.template_key,
        days_left=days_left,
        equivalent_cny=equivalent_cny,
        monthly_cny=monthly_cny,
        created_at=sub.created_at,
        updated_at=sub.updated_at,
    )


def list_builtin_templates() -> list[ServiceTemplateRead]:
    """返回全部 18 个内置高频服务退订模板。"""
    return [
        ServiceTemplateRead(
            key=tpl.key,
            name=tpl.name,
            icon_code=tpl.icon_code,
            category=tpl.category,
            default_amount=tpl.default_amount,
            currency=tpl.currency,
            billing_cycle=tpl.billing_cycle,
            cancel_guide=tpl.cancel_guide,
            cancel_url=tpl.cancel_url,
            aliases=list(tpl.aliases),
        )
        for tpl in get_all_templates()
    ]


async def list_subscriptions(
    session: AsyncSession,
    *,
    category: str | None = None,
    billing_cycle: str | None = None,
    status: str | None = None,
    q: str | None = None,
    settings: Settings | None = None,
) -> list[SubscriptionRead]:
    """查询订阅列表：查询前自动执行过期扣费日滚动校准，并按最近扣费日升序返回。"""
    today = get_local_today(settings)
    await rollover_due_subscriptions(session, today_local=today, settings=settings)
    fx = await get_fx_snapshot(session)

    stmt = select(Subscription)
    if category and category.strip():
        stmt = stmt.where(Subscription.category == category.strip())
    if billing_cycle and billing_cycle.strip():
        stmt = stmt.where(Subscription.billing_cycle == billing_cycle.strip())
    if status and status.strip() and status.strip() != "all":
        stmt = stmt.where(Subscription.status == status.strip())
    if q and q.strip():
        keyword = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Subscription.name.ilike(keyword),
                Subscription.notes.ilike(keyword),
            )
        )

    stmt = stmt.order_by(Subscription.next_billing_date.asc(), Subscription.id.asc())
    rows = (await session.execute(stmt)).scalars().all()
    return [_to_subscription_read(row, today=today, rates=fx.rates) for row in rows]


async def create_subscription(
    session: AsyncSession,
    payload: SubscriptionCreate,
    *,
    settings: Settings | None = None,
) -> SubscriptionRead:
    """创建正式订阅：若指定了内置 template_key 且未手动填写图标/退订指引，自动继承模板默认值。"""
    tpl = get_template_by_key(payload.template_key)
    icon_code = _derive_icon_code(
        payload.name,
        payload.icon_code or (tpl.icon_code if tpl else None),
    )
    cancel_guide = payload.cancel_guide or (tpl.cancel_guide if tpl else "")
    cancel_url = payload.cancel_url or (tpl.cancel_url if tpl else "")

    sub = Subscription(
        name=payload.name,
        icon_code=icon_code,
        category=payload.category,
        amount=payload.amount,
        currency=payload.currency,
        billing_cycle=payload.billing_cycle,
        next_billing_date=payload.next_billing_date,
        is_trial=payload.is_trial,
        status="active",
        cancel_guide=cancel_guide,
        cancel_url=cancel_url,
        notes=payload.notes,
        template_key=payload.template_key,
    )
    session.add(sub)
    await session.commit()
    await session.refresh(sub)

    today = get_local_today(settings)
    fx = await get_fx_snapshot(session)
    return _to_subscription_read(sub, today=today, rates=fx.rates)


async def update_subscription(
    session: AsyncSession,
    sub_id: int,
    payload: SubscriptionUpdate,
    *,
    settings: Settings | None = None,
) -> SubscriptionRead:
    """部分更新订阅属性（包括暂停与退订归档 status='cancelled'）。"""
    sub = await session.get(Subscription, sub_id)
    if sub is None:
        raise ResourceNotFoundError(f"订阅记录 #{sub_id} 不存在", detail={"id": sub_id})

    updates = payload.model_dump(exclude_unset=True)
    for field_name, value in updates.items():
        if field_name == "icon_code":
            sub.icon_code = _derive_icon_code(updates.get("name") or sub.name, value)
        else:
            setattr(sub, field_name, value)

    await session.commit()
    await session.refresh(sub)

    today = get_local_today(settings)
    fx = await get_fx_snapshot(session)
    return _to_subscription_read(sub, today=today, rates=fx.rates)


async def delete_subscription(session: AsyncSession, sub_id: int) -> DeleteReceipt:
    """物理删除指定订阅记录。"""
    sub = await session.get(Subscription, sub_id)
    if sub is None:
        raise ResourceNotFoundError(f"订阅记录 #{sub_id} 不存在", detail={"id": sub_id})

    await session.delete(sub)
    await session.commit()
    return DeleteReceipt(deleted=True, id=sub_id)


async def get_dashboard_summary(
    session: AsyncSession,
    *,
    settings: Settings | None = None,
) -> DashboardSummaryResponse:
    """一次查询返回首页全部聚合数据（仅 active 生效中订阅计入支出统计、30 天时间线与分类占比）。"""
    today = get_local_today(settings)
    await rollover_due_subscriptions(session, today_local=today, settings=settings)
    fx = await get_fx_snapshot(session)

    # 1. 查询全部生效中（active）订阅
    active_subs_stmt = (
        select(Subscription)
        .where(Subscription.status == "active")
        .order_by(Subscription.next_billing_date.asc(), Subscription.id.asc())
    )
    active_subs = (await session.execute(active_subs_stmt)).scalars().all()

    raw_monthly_total = Decimal("0")
    category_totals: dict[str, Decimal] = {}
    upcoming_30d: list[UpcomingSubscriptionItem] = []

    for sub in active_subs:
        monthly_unrounded = compute_monthly_cny(
            sub.amount,
            sub.currency,
            sub.billing_cycle,
            fx.rates,
            quantize_2dp=False,
        )
        raw_monthly_total += monthly_unrounded
        category_totals[sub.category] = (
            category_totals.get(sub.category, Decimal("0")) + monthly_unrounded
        )

        days_left = (sub.next_billing_date - today).days
        if 0 <= days_left <= 30:
            upcoming_30d.append(
                UpcomingSubscriptionItem(
                    id=sub.id,
                    name=sub.name,
                    icon_code=sub.icon_code,
                    category=sub.category,
                    amount=sub.amount,
                    currency=sub.currency,
                    amount_cny=convert_to_cny(sub.amount, sub.currency, fx.rates),
                    billing_cycle=sub.billing_cycle,
                    next_billing_date=sub.next_billing_date,
                    days_left=days_left,
                    is_trial=sub.is_trial,
                )
            )

    monthly_spend_cny = raw_monthly_total.quantize(_TWO_DP, rounding=ROUND_HALF_UP)
    yearly_spend_cny = (raw_monthly_total * Decimal("12")).quantize(
        _TWO_DP,
        rounding=ROUND_HALF_UP,
    )

    # 2. 按分类折算月均成本降序组装环形图数据
    sorted_cats = sorted(category_totals.items(), key=lambda kv: kv[1], reverse=True)
    category_breakdown: list[CategoryBreakdownItem] = []
    for cat_name, cat_val in sorted_cats:
        cat_monthly = cat_val.quantize(_TWO_DP, rounding=ROUND_HALF_UP)
        pct = (
            float((cat_val / raw_monthly_total * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
            if raw_monthly_total > Decimal("0")
            else 0.0
        )
        category_breakdown.append(
            CategoryBreakdownItem(
                category=cat_name,
                monthly_cny=cat_monthly,
                percentage=pct,
            )
        )

    # 3. 待确认收件箱计数
    pending_count_stmt = select(func.count(PendingItem.id)).where(PendingItem.status == "pending")
    pending_inbox_count = int((await session.execute(pending_count_stmt)).scalar_one() or 0)

    # 4. 资产探针健康度与异常探针列表
    probes_stmt = select(Probe).order_by(Probe.id.asc())
    all_probes = (await session.execute(probes_stmt)).scalars().all()
    probes_total_count = len(all_probes)
    probes_healthy_count = sum(1 for p in all_probes if p.last_status == "ok")
    abnormal_list = [p for p in all_probes if p.last_status in ("warning", "error")]

    abnormal_probes = [
        AbnormalProbeItem(
            id=p.id,
            name=p.name,
            probe_type=p.probe_type,
            mode=p.mode,
            last_status=p.last_status,
            last_value=p.last_value,
            threshold_value=p.threshold_value,
            currency=p.currency,
            last_error=p.last_error,
        )
        for p in abnormal_list
    ]

    return DashboardSummaryResponse(
        badges=DashboardBadges(
            active_subscriptions=len(active_subs),
            warning_probes=len(abnormal_list),
            pending_inbox=pending_inbox_count,
        ),
        kpis=DashboardKpis(
            monthly_spend_cny=monthly_spend_cny,
            yearly_spend_cny=yearly_spend_cny,
            pending_inbox_count=pending_inbox_count,
            probes_healthy_count=probes_healthy_count,
            probes_total_count=probes_total_count,
        ),
        fx_rates=DashboardFxRates(
            CNY=fx.rates["CNY"],
            USD=fx.rates["USD"],
            EUR=fx.rates["EUR"],
            HKD=fx.rates["HKD"],
            JPY=fx.rates["JPY"],
            GBP=fx.rates["GBP"],
            updated_at=fx.updated_at,
        ),
        upcoming_30d=upcoming_30d,
        abnormal_probes=abnormal_probes,
        category_breakdown=category_breakdown,
    )

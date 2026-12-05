"""待确认收件箱（Inbox）动态两级查重、单条合并/另存确认、忽略与批量确认事务服务（工程规范 §5.3 / §9.2）。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import ResourceNotFoundError
from app.models.pending_item import PendingItem
from app.models.subscription import Subscription
from app.schemas.inbox import (
    InboxConfirmAllResponse,
    InboxConfirmRequest,
    InboxConfirmResponse,
    InboxIgnoreResponse,
    PendingItemRead,
)
from app.services.csv_import.detector import match_existing_subscription
from app.services.fx_service import get_fx_snapshot
from app.services.subscription_service import (
    _derive_icon_code,
    _to_subscription_read,
    get_local_today,
)
from app.services.templates_data import match_template_by_name


async def _refresh_items_duplicate_state(
    session: AsyncSession,
    items: list[PendingItem],
) -> None:
    """返回收件箱列表前动态重算每条草稿与当前 subscriptions 表的查重关系与原价快照（§5.3）。"""
    if not items:
        return

    all_subs = list((await session.execute(select(Subscription))).scalars().all())
    dirty = False

    for item in items:
        tpl = match_template_by_name(item.service_name)
        tpl_key = tpl.key if tpl else None
        matched = match_existing_subscription(item.service_name, tpl_key, all_subs)

        new_dup = matched is not None
        new_id = matched.id if matched else None
        new_orig = matched.amount if matched else None

        if (
            item.is_duplicate != new_dup
            or item.matched_subscription_id != new_id
            or item.original_amount != new_orig
        ):
            item.is_duplicate = new_dup
            item.matched_subscription_id = new_id
            item.original_amount = new_orig
            dirty = True

    if dirty:
        await session.commit()


async def list_pending_items(
    session: AsyncSession,
    *,
    source_type: str | None = None,
) -> list[PendingItemRead]:
    """查询全部待确认（status == 'pending'）草稿，并动态同步最新查重状态。"""
    stmt = select(PendingItem).where(PendingItem.status == "pending")
    if source_type in ("csv", "screenshot"):
        stmt = stmt.where(PendingItem.source_type == source_type)

    stmt = stmt.order_by(PendingItem.created_at.desc(), PendingItem.id.desc())
    rows = list((await session.execute(stmt)).scalars().all())
    await _refresh_items_duplicate_state(session, rows)
    return [PendingItemRead.model_validate(row) for row in rows]


def _apply_confirm_to_subscription(
    *,
    service_name: str,
    category: str,
    amount: Decimal,
    currency: str,
    billing_cycle: str,
    next_billing_date: date,
    is_trial: bool,
    save_as_new: bool,
    matched_sub: Subscription | None,
) -> tuple[Literal["updated", "created"], Subscription]:
    """执行单条草稿入库决策（工程规范 §9.2 第2阶段）：
    - 当存在匹配原订阅且 save_as_new=False 时：更新价格/币种/周期/扣费日/试用标记并恢复 active，
      严格保留原订阅已有的分类、退订指引、退订外链与多账号备注；
    - 当无匹配项或用户勾选 save_as_new=True 时：新建独立订阅并自动回填内置模板退订指南。
    """
    if matched_sub is not None and not save_as_new:
        matched_sub.amount = amount
        matched_sub.currency = currency
        matched_sub.billing_cycle = billing_cycle
        matched_sub.next_billing_date = next_billing_date
        matched_sub.is_trial = is_trial
        matched_sub.status = "active"
        return "updated", matched_sub

    tpl = match_template_by_name(service_name)
    new_sub = Subscription(
        name=service_name,
        icon_code=tpl.icon_code if tpl else _derive_icon_code(service_name, None),
        category=category,
        amount=amount,
        currency=currency,
        billing_cycle=billing_cycle,
        next_billing_date=next_billing_date,
        is_trial=is_trial,
        status="active",
        cancel_guide=tpl.cancel_guide if tpl else "",
        cancel_url=tpl.cancel_url if tpl else "",
        notes="",
        template_key=tpl.key if tpl else None,
    )
    return "created", new_sub


async def confirm_pending_item(
    session: AsyncSession,
    item_id: int,
    payload: InboxConfirmRequest,
    *,
    settings: Settings | None = None,
) -> InboxConfirmResponse:
    """确认单条收件箱草稿入库（单事务完成原订阅合并或独立新建，并将草稿置为 confirmed）。"""
    item = await session.get(PendingItem, item_id)
    if item is None or item.status != "pending":
        raise ResourceNotFoundError(f"待确认草稿 #{item_id} 不存在或已处理", detail={"id": item_id})

    all_subs = list((await session.execute(select(Subscription))).scalars().all())
    subs_by_id = {s.id: s for s in all_subs}

    matched_sub: Subscription | None = None
    if item.matched_subscription_id and item.matched_subscription_id in subs_by_id:
        matched_sub = subs_by_id[item.matched_subscription_id]
    else:
        tpl = match_template_by_name(payload.service_name)
        matched_sub = match_existing_subscription(
            payload.service_name,
            tpl.key if tpl else None,
            all_subs,
        )

    action, target_sub = _apply_confirm_to_subscription(
        service_name=payload.service_name,
        category=payload.category,
        amount=payload.amount,
        currency=payload.currency,
        billing_cycle=payload.billing_cycle,
        next_billing_date=payload.next_billing_date,
        is_trial=payload.is_trial,
        save_as_new=payload.save_as_new,
        matched_sub=matched_sub,
    )
    if action == "created":
        session.add(target_sub)

    item.status = "confirmed"
    await session.commit()
    await session.refresh(target_sub)

    today = get_local_today(settings)
    fx = await get_fx_snapshot(session)
    sub_read = _to_subscription_read(target_sub, today=today, rates=fx.rates)

    return InboxConfirmResponse(
        confirmed=True,
        item_id=item.id,
        action=action,
        subscription=sub_read,
    )


async def ignore_pending_item(session: AsyncSession, item_id: int) -> InboxIgnoreResponse:
    """忽略单条待确认草稿（status 置为 ignored）。"""
    item = await session.get(PendingItem, item_id)
    if item is None or item.status != "pending":
        raise ResourceNotFoundError(f"待确认草稿 #{item_id} 不存在或已处理", detail={"id": item_id})

    item.status = "ignored"
    await session.commit()
    return InboxIgnoreResponse(ignored=True, id=item.id)


async def confirm_all_pending_items(session: AsyncSession) -> InboxConfirmAllResponse:
    """批量确认所有已具备 next_billing_date 的待审草稿（默认合并同名原订阅），自动跳过缺失日期草稿。"""
    stmt = (
        select(PendingItem)
        .where(PendingItem.status == "pending")
        .order_by(PendingItem.id.asc())
    )
    pending_rows = list((await session.execute(stmt)).scalars().all())
    if not pending_rows:
        return InboxConfirmAllResponse(confirmed_count=0, skipped_missing_date_count=0)

    all_subs = list((await session.execute(select(Subscription))).scalars().all())
    subs_by_id = {s.id: s for s in all_subs}

    confirmed_count = 0
    skipped_count = 0

    for item in pending_rows:
        if item.next_billing_date is None:
            skipped_count += 1
            continue

        matched_sub: Subscription | None = None
        if item.matched_subscription_id and item.matched_subscription_id in subs_by_id:
            matched_sub = subs_by_id[item.matched_subscription_id]
        else:
            tpl = match_template_by_name(item.service_name)
            matched_sub = match_existing_subscription(
                item.service_name,
                tpl.key if tpl else None,
                all_subs,
            )

        action, target_sub = _apply_confirm_to_subscription(
            service_name=item.service_name,
            category=item.category,
            amount=item.amount,
            currency=item.currency,
            billing_cycle=item.billing_cycle,
            next_billing_date=item.next_billing_date,
            is_trial=item.is_trial,
            save_as_new=False,
            matched_sub=matched_sub,
        )
        if action == "created":
            session.add(target_sub)
            await session.flush()
            all_subs.append(target_sub)
            subs_by_id[target_sub.id] = target_sub

        item.status = "confirmed"
        confirmed_count += 1

    await session.commit()
    return InboxConfirmAllResponse(
        confirmed_count=confirmed_count,
        skipped_missing_date_count=skipped_count,
    )

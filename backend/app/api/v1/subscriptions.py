"""订阅账单 CRUD 与内置退订模板查询路由（工程规范 §5.2）。"""

from __future__ import annotations

from fastapi import APIRouter, Query, status

from app.api.deps import DBSessionDep, SettingsDep
from app.schemas.common import DeleteReceipt
from app.schemas.subscription import (
    ServiceTemplateRead,
    SubscriptionCreate,
    SubscriptionRead,
    SubscriptionUpdate,
)
from app.services.subscription_service import (
    create_subscription,
    delete_subscription,
    list_builtin_templates,
    list_subscriptions,
    update_subscription,
)

router = APIRouter(tags=["subscriptions"])


@router.get("/templates", response_model=list[ServiceTemplateRead])
async def get_templates() -> list[ServiceTemplateRead]:
    """获取内置 18 个高频国内外服务退订模板。"""
    return list_builtin_templates()


@router.get("/subscriptions", response_model=list[SubscriptionRead])
async def get_subscriptions(
    session: DBSessionDep,
    settings: SettingsDep,
    category: str | None = Query(default=None),
    billing_cycle: str | None = Query(default=None),
    sub_status: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
) -> list[SubscriptionRead]:
    """查询订阅列表（支持分类、周期、三态 status 及名称/备注模糊搜索）。"""
    return await list_subscriptions(
        session,
        category=category,
        billing_cycle=billing_cycle,
        status=sub_status,
        q=q,
        settings=settings,
    )


@router.post(
    "/subscriptions",
    response_model=SubscriptionRead,
    status_code=status.HTTP_201_CREATED,
)
async def post_subscription(
    payload: SubscriptionCreate,
    session: DBSessionDep,
    settings: SettingsDep,
) -> SubscriptionRead:
    """新建正式订阅账单。"""
    return await create_subscription(session, payload, settings=settings)


@router.patch("/subscriptions/{sub_id}", response_model=SubscriptionRead)
async def patch_subscription(
    sub_id: int,
    payload: SubscriptionUpdate,
    session: DBSessionDep,
    settings: SettingsDep,
) -> SubscriptionRead:
    """部分更新订阅属性（含暂停与「我已完成退订」归档 status='cancelled'）。"""
    return await update_subscription(session, sub_id, payload, settings=settings)


@router.delete("/subscriptions/{sub_id}", response_model=DeleteReceipt)
async def remove_subscription(
    sub_id: int,
    session: DBSessionDep,
) -> DeleteReceipt:
    """物理删除指定订阅记录。"""
    return await delete_subscription(session, sub_id)

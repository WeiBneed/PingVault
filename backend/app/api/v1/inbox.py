"""待确认导入收件箱（Inbox）查询、单条确认/另存、忽略与批量确认路由（工程规范 §5.3）。"""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import DBSessionDep, SettingsDep
from app.schemas.inbox import (
    InboxConfirmAllResponse,
    InboxConfirmRequest,
    InboxConfirmResponse,
    InboxIgnoreResponse,
    PendingItemRead,
)
from app.services.inbox_service import (
    confirm_all_pending_items,
    confirm_pending_item,
    ignore_pending_item,
    list_pending_items,
)

router = APIRouter(tags=["inbox"])


@router.get("/inbox", response_model=list[PendingItemRead])
async def get_inbox_items(
    session: DBSessionDep,
    source_type: str | None = Query(default=None),
) -> list[PendingItemRead]:
    """查询全部待确认（pending）草稿，并实时刷新与正式订阅表的两级查重结果。"""
    return await list_pending_items(session, source_type=source_type)


@router.post("/inbox/confirm-all", response_model=InboxConfirmAllResponse)
async def post_inbox_confirm_all(
    session: DBSessionDep,
) -> InboxConfirmAllResponse:
    """批量确认所有已填妥下次扣费日期的待确认项（自动跳过缺失日期的草稿）。"""
    return await confirm_all_pending_items(session)


@router.post("/inbox/{item_id}/confirm", response_model=InboxConfirmResponse)
async def post_inbox_confirm_item(
    item_id: int,
    payload: InboxConfirmRequest,
    session: DBSessionDep,
    settings: SettingsDep,
) -> InboxConfirmResponse:
    """确认单条草稿正式入库（支持默认合并更新同名原订阅或 save_as_new=True 另存独立新订阅）。"""
    return await confirm_pending_item(session, item_id, payload, settings=settings)


@router.post("/inbox/{item_id}/ignore", response_model=InboxIgnoreResponse)
async def post_inbox_ignore_item(
    item_id: int,
    session: DBSessionDep,
) -> InboxIgnoreResponse:
    """忽略单条待确认草稿。"""
    return await ignore_pending_item(session, item_id)

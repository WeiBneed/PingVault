"""资产探针与 API 监控 RESTful 路由（工程规范 §5.4）。"""

from __future__ import annotations

from fastapi import APIRouter, Query, status

from app.api.deps import DBSessionDep, SettingsDep
from app.schemas.common import DeleteReceipt
from app.schemas.probe import (
    ProbeCatalogItemSchema,
    ProbeCheckAllResponse,
    ProbeCreate,
    ProbeDetailRead,
    ProbeRead,
    ProbeUpdate,
)
from app.services.probe_service import (
    check_all_enabled_probes,
    check_single_probe,
    create_probe,
    delete_probe,
    get_probe_detail,
    list_probe_catalog_schemas,
    list_probes,
    update_probe,
)

router = APIRouter(prefix="/probes", tags=["probes"])


@router.get("/catalog", response_model=list[ProbeCatalogItemSchema])
async def get_probe_catalog() -> list[ProbeCatalogItemSchema]:
    """获取系统内置的全部探针模板目录（含分类、动态表单扩展字段、默认阈值与操作指引）。"""
    return list_probe_catalog_schemas()


@router.get("", response_model=list[ProbeRead])
async def get_probes(
    session: DBSessionDep,
    mode: str | None = Query(default=None, description="可选筛选：balance / usage / quota / infra"),
) -> list[ProbeRead]:
    """查询资产探针卡片列表（单次窗口查询附带近 20 次心跳与近 8 点折线，绝不暴露密文）。"""
    return await list_probes(session, mode=mode)


@router.post("/check-all", response_model=ProbeCheckAllResponse)
async def post_check_all_probes(
    session: DBSessionDep,
    settings: SettingsDep,
) -> ProbeCheckAllResponse:
    """并发立即巡检所有已启用探针（Semaphore(5) 限流，重入时返回 409 DUPLICATE_RUNNING）。"""
    return await check_all_enabled_probes(session, settings=settings)


@router.post("", response_model=ProbeRead, status_code=status.HTTP_201_CREATED)
async def post_create_probe(
    payload: ProbeCreate,
    session: DBSessionDep,
    settings: SettingsDep,
) -> ProbeRead:
    """新建探针：先做 SSRF 校验并加密凭证落库，随后立即触发首次探测返回最新状态卡片。"""
    return await create_probe(session, payload, settings=settings)


@router.get("/{probe_id}/detail", response_model=ProbeDetailRead)
async def get_probe_detail_endpoint(
    probe_id: int,
    session: DBSessionDep,
) -> ProbeDetailRead:
    """获取单探针详情抽屉完整数据（近 7 天趋势点、日均消耗/可用天数估算与最近 30 条日志）。"""
    return await get_probe_detail(session, probe_id)


@router.patch("/{probe_id}", response_model=ProbeRead)
async def patch_probe(
    probe_id: int,
    payload: ProbeUpdate,
    session: DBSessionDep,
    settings: SettingsDep,
) -> ProbeRead:
    """部分更新探针配置（secret 留空保留原加密凭证不变，修改 target 重走 SSRF 校验）。"""
    return await update_probe(session, probe_id, payload, settings=settings)


@router.delete("/{probe_id}", response_model=DeleteReceipt)
async def delete_probe_endpoint(
    probe_id: int,
    session: DBSessionDep,
) -> DeleteReceipt:
    """删除探针并级联清理其全部历史时序记录。"""
    deleted_id = await delete_probe(session, probe_id)
    return DeleteReceipt(deleted=True, id=deleted_id)


@router.post("/{probe_id}/check", response_model=ProbeRead)
async def post_check_single_probe(
    probe_id: int,
    session: DBSessionDep,
    settings: SettingsDep,
) -> ProbeRead:
    """立即执行单条探针实时巡检（带进程内 probe:{id} 互斥锁，重复点击返 409 DUPLICATE_RUNNING）。"""
    return await check_single_probe(session, probe_id, settings=settings)

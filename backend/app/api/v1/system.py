"""系统健康探活与演示数据（Demo Seed / Reset）路由（工程规范 §5.1 / §5.5）。"""

from __future__ import annotations

from fastapi import APIRouter, Body, Query

from app.api.deps import DBSessionDep, SettingsDep
from app.schemas.system import (
    DemoResetRequest,
    DemoResetResponse,
    DemoSeedResponse,
    HealthResponse,
)
from app.services.backup_service import reset_business_data, seed_demo_data
from app.services.scheduler import scheduler_manager

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
async def get_health(settings: SettingsDep) -> HealthResponse:
    """容器存活探针与后台 APScheduler 运行状态查询。"""
    return HealthResponse(
        status="ok",
        scheduler_running=scheduler_manager.is_running,
        timezone=settings.subradar_timezone,
        version=settings.version,
    )


@router.post("/demo/seed", response_model=DemoSeedResponse)
async def post_demo_seed(
    session: DBSessionDep,
    settings: SettingsDep,
    force: bool = Query(default=False),
) -> DemoSeedResponse:
    """一键注入开箱即用演示数据；非空库未传 force=true 时返回 409 DATA_NOT_EMPTY。"""
    return await seed_demo_data(session, force=force, settings=settings)


@router.delete("/demo/reset", response_model=DemoResetResponse)
async def delete_demo_reset(
    session: DBSessionDep,
    payload: DemoResetRequest = Body(...),
) -> DemoResetResponse:
    """校验 confirm_text == 'RESET' 后清空全部业务记录（保留外观/AI/通知基础配置）。"""
    _ = payload  # 已由 Pydantic 强制校验 confirm_text == "RESET"
    return await reset_business_data(session)

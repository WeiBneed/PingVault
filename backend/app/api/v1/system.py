"""系统健康探活、全局设置、AI 连通测试与演示数据管理路由（工程规范 §5.1 / §5.5）。"""

from __future__ import annotations

from fastapi import APIRouter, Body, Query

from app.api.deps import DBSessionDep, SettingsDep
from app.schemas.system import (
    AiConnectivityTestRequest,
    AiConnectivityTestResponse,
    DemoResetRequest,
    DemoResetResponse,
    DemoSeedResponse,
    HealthResponse,
    SettingsRead,
    SettingsUpdate,
)
from app.services.backup_service import reset_business_data, seed_demo_data
from app.services.scheduler import scheduler_manager
from app.services.vision_import import (
    get_system_settings,
    test_ai_connectivity,
    update_system_settings,
)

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


@router.get("/settings", response_model=SettingsRead)
async def read_settings(
    session: DBSessionDep,
    settings: SettingsDep,
) -> SettingsRead:
    """获取系统全局配置（AI 掩码与已配置标记、全局告警策略、深海背景外观配置）。"""
    return await get_system_settings(session, settings=settings)


@router.put("/settings", response_model=SettingsRead)
async def put_settings(
    payload: SettingsUpdate,
    session: DBSessionDep,
    settings: SettingsDep,
) -> SettingsRead:
    """更新系统全局配置（ai_api_key 留空或传原掩码保留既有密文）。"""
    return await update_system_settings(session, payload, settings=settings)


@router.post("/settings/ai/test", response_model=AiConnectivityTestResponse)
async def post_ai_connectivity_test(
    session: DBSessionDep,
    settings: SettingsDep,
    payload: AiConnectivityTestRequest = Body(default_factory=AiConnectivityTestRequest),
) -> AiConnectivityTestResponse:
    """测试 AI 视觉模型接口连通性与响应延迟。"""
    return await test_ai_connectivity(session, payload, settings=settings)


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

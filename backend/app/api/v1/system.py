from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import SettingsDep
from app.schemas.system import HealthResponse
from app.services.scheduler import scheduler_manager

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
async def get_health(settings: SettingsDep) -> HealthResponse:
    return HealthResponse(
        status="ok",
        scheduler_running=scheduler_manager.is_running,
        timezone=settings.subradar_timezone,
        version=settings.version,
    )

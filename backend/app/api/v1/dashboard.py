"""首页总览大盘 API 路由（仅负责参数接收与调用业务服务层，严禁直接查库）。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DBSessionDep, SettingsDep
from app.schemas.dashboard import DashboardSummaryResponse
from app.services.subscription_service import get_dashboard_summary

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard/summary", response_model=DashboardSummaryResponse)
async def read_dashboard_summary(
    session: DBSessionDep,
    settings: SettingsDep,
) -> DashboardSummaryResponse:
    """聚合返回全局徽章、4 大 KPI、汇率基准、未来 30 天时间线、异常探针与分类支出占比。"""
    return await get_dashboard_summary(session, settings=settings)

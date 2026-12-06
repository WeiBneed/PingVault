"""聚合挂载 /api/v1 下所有业务子路由。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import dashboard, imports, inbox, notifications, probes, subscriptions, system

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(dashboard.router)
api_v1_router.include_router(subscriptions.router)
api_v1_router.include_router(imports.router)
api_v1_router.include_router(inbox.router)
api_v1_router.include_router(probes.router)
api_v1_router.include_router(notifications.router)
api_v1_router.include_router(system.router)

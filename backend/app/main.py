"""FastAPI 应用主入口：管理应用生命周期（日志/密钥/数据库/调度器）、静态文件托管与 SPA 路由回退。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.api.v1.router import api_v1_router
from app.core.config import REPO_ROOT, get_settings
from app.core.database import db_manager
from app.core.exceptions import ResourceNotFoundError, register_exception_handlers
from app.core.logging import setup_logging
from app.core.security import security_manager
from app.services.scheduler import scheduler_manager


def _resolve_static_dir() -> Path | None:
    """定位前端构建产物目录：优先查找容器内 /app/static，其次查找本地 frontend/dist。"""
    candidates = (
        Path("/app/static"),
        REPO_ROOT / "frontend" / "dist",
    )
    for path in candidates:
        if (path / "index.html").is_file():
            return path.resolve()
    return None


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """应用启停生命周期：初始化运行目录、脱敏日志、主密钥、数据库连接池与后台调度器。"""
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    settings.logs_dir.mkdir(parents=True, exist_ok=True)

    setup_logging(settings)
    security_manager.get_master_key(settings)
    db_manager.get_engine(settings)
    scheduler_manager.start(settings)
    try:
        yield
    finally:
        scheduler_manager.shutdown()
        await db_manager.dispose()


def create_app() -> FastAPI:
    """工厂函数：创建并组装 FastAPI 实例（不在导入期访问数据库，确保测试环境完全隔离）。"""
    app = FastAPI(
        title="SubRadar API",
        version="1.0.0",
        description="Local-First Subscription, AI Balance & Infrastructure Radar",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
            "tauri://localhost",
            "http://tauri.localhost",
            "https://tauri.localhost",
        ],
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )

    register_exception_handlers(app)
    app.include_router(api_v1_router)

    @app.get("/uploads/{filename:path}", include_in_schema=False)
    async def serve_uploaded_file(filename: str) -> FileResponse:
        """安全托管用户上传的自定义背景文件，使用 is_relative_to 防御目录穿越。"""
        cfg = get_settings()
        uploads_root = cfg.uploads_dir.resolve()
        target = (uploads_root / filename).resolve()
        if not target.is_relative_to(uploads_root) or not target.is_file():
            raise ResourceNotFoundError("上传资源不存在")
        return FileResponse(target)

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str) -> FileResponse:
        """单端口生产模式 SPA History 路由回退：排除 /api 与 /uploads 后统一回退至 index.html。"""
        if full_path == "api" or full_path.startswith("api/"):
            raise ResourceNotFoundError("API 接口不存在")
        if full_path == "uploads" or full_path.startswith("uploads/"):
            raise ResourceNotFoundError("上传资源不存在")

        static_root = _resolve_static_dir()
        if static_root is None:
            raise ResourceNotFoundError("前端静态资源尚未构建，开发模式请访问 http://127.0.0.1:5173")

        if full_path:
            asset_file = (static_root / full_path).resolve()
            if asset_file.is_relative_to(static_root) and asset_file.is_file():
                return FileResponse(asset_file)

        return FileResponse(static_root / "index.html")

    return app


app = create_app()

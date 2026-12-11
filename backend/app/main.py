"""FastAPI 本地桌面边车引擎主入口：管理应用生命周期（日志/密钥/SQLite/调度器）、CORS 与自定义背景资源读取。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.core.database import db_manager
from app.core.exceptions import ResourceNotFoundError, register_exception_handlers
from app.core.logging import setup_logging
from app.core.security import security_manager
from app.services.scheduler import scheduler_manager


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """桌面引擎生命周期：初始化用户数据目录、脱敏日志、主密钥、数据库连接池与后台定时巡检。"""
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
    """工厂函数：创建并组装桌面端本地回环 FastAPI 实例（不在导入期访问数据库，确保测试环境完全隔离）。"""
    app = FastAPI(
        title="PingVault Desktop Engine",
        version="1.0.0",
        description="Local-First Desktop Sidecar Engine for PingVault",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "tauri://localhost",
            "http://tauri.localhost",
            "https://tauri.localhost",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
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
        """向桌面 WebView 安全提供用户上传的自定义深海背景文件，使用 is_relative_to 阻断目录穿越。"""
        cfg = get_settings()
        uploads_root = cfg.uploads_dir.resolve()
        target = (uploads_root / filename).resolve()
        if not target.is_relative_to(uploads_root) or not target.is_file():
            raise ResourceNotFoundError("上传资源不存在")
        return FileResponse(target)

    return app


app = create_app()

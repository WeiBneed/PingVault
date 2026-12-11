"""数据库连接池、SQLite PRAGMA 调优与惰性异步会话管理。"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event, pool
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import Settings, get_settings


def utc_now() -> datetime:
    """生成带时区的当前 UTC 时间（所有 ORM 时间戳字段统一使用）。"""
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """SQLAlchemy 2.0 声明式 ORM 基类。"""


def _attach_sqlite_pragmas(engine: AsyncEngine, db_url: str) -> None:
    """每次建立 SQLite 物理连接时强制开启 WAL 并发读写、外键级联约束与锁等待超时。"""
    if not db_url.startswith("sqlite"):
        return

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        # SQLite 默认关闭外键约束，必须显式开启以保证 ON DELETE CASCADE / SET NULL 生效
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()


def build_async_engine(
    settings: Settings | None = None,
    *,
    use_null_pool: bool = False,
) -> AsyncEngine:
    """根据当前配置创建异步数据库引擎（Alembic 迁移场景可传 use_null_pool=True 禁用连接池）。"""
    cfg = settings or get_settings()
    db_url = cfg.database_url
    if db_url.startswith("sqlite"):
        cfg.data_dir.mkdir(parents=True, exist_ok=True)

    engine_kwargs: dict[str, Any] = {"echo": False}
    if use_null_pool:
        engine_kwargs["poolclass"] = pool.NullPool
    else:
        engine_kwargs["pool_pre_ping"] = True

    engine = create_async_engine(db_url, **engine_kwargs)
    _attach_sqlite_pragmas(engine, db_url)
    return engine


class DatabaseManager:
    """惰性引擎与会话工厂管理器。

    设计目的：严禁在模块导入期提前读取配置或绑定真实数据库文件，
    确保 pytest fixture 通过环境变量切换 PINGVAULT_DATA_DIR 时能完全隔离测试库。
    """

    def __init__(self) -> None:
        self._engine: AsyncEngine | None = None
        self._session_maker: async_sessionmaker[AsyncSession] | None = None
        self._bound_url: str | None = None

    def get_engine(self, settings: Settings | None = None) -> AsyncEngine:
        """按需创建或返回当前生效的 AsyncEngine；若数据库 URL 变更则自动释放旧连接并重绑。"""
        cfg = settings or get_settings()
        target_url = cfg.database_url
        if self._engine is None or self._bound_url != target_url:
            if self._engine is not None:
                self._engine.sync_engine.dispose()
            self._engine = build_async_engine(cfg)
            self._session_maker = async_sessionmaker(
                bind=self._engine,
                class_=AsyncSession,
                expire_on_commit=False,
                autoflush=False,
            )
            self._bound_url = target_url
        return self._engine

    def get_session_maker(
        self,
        settings: Settings | None = None,
    ) -> async_sessionmaker[AsyncSession]:
        """获取与当前数据库引擎绑定的异步 Session 工厂（供 API 依赖注入与后台任务共用）。"""
        self.get_engine(settings)
        assert self._session_maker is not None
        return self._session_maker

    async def dispose(self) -> None:
        """应用关闭时异步释放连接池并清空绑定状态。"""
        if self._engine is not None:
            await self._engine.dispose()
        self._engine = None
        self._session_maker = None
        self._bound_url = None

    def reset_cache(self) -> None:
        """同步重置连接池缓存（专供同步测试夹具初始化与销毁阶段调用）。"""
        if self._engine is not None:
            self._engine.sync_engine.dispose()
        self._engine = None
        self._session_maker = None
        self._bound_url = None


db_manager = DatabaseManager()


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 路由层数据库会话依赖注入生成器。"""
    session_maker = db_manager.get_session_maker()
    async with session_maker() as session:
        yield session

"""后台定时调度器（APScheduler）生命周期管理。"""

from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.config import Settings, get_settings

logger = logging.getLogger("subradar.scheduler")


class SchedulerManager:
    """单进程异步调度器封装：随 FastAPI lifespan 启停，M4 阶段在此注册分级巡检与临期扫描任务。"""

    def __init__(self) -> None:
        self._scheduler: AsyncIOScheduler | None = None

    @property
    def is_running(self) -> bool:
        return bool(self._scheduler and self._scheduler.running)

    def start(self, settings: Settings | None = None) -> None:
        """按业务时区启动 AsyncIOScheduler（幂等防重入）。"""
        if self._scheduler is not None and self._scheduler.running:
            return
        cfg = settings or get_settings()
        self._scheduler = AsyncIOScheduler(timezone=cfg.tz)
        self._scheduler.start()
        logger.info("APScheduler started (timezone=%s)", cfg.subradar_timezone)

    def shutdown(self) -> None:
        """优雅停止后台调度器并清空引用。"""
        if self._scheduler is not None and self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("APScheduler stopped")
        self._scheduler = None


scheduler_manager = SchedulerManager()

"""后台定时调度器（APScheduler）全量任务注册与执行编排（工程规范 §3 / §9.1 / §9.3 / 附录 D-04）。

锁定的四项核心后台作业：
1. `due_probes_scan`（每 1 分钟唤醒检查）：筛选 `is_enabled == True` 且距离 `last_checked_at` 已达到 `check_interval_min`（API 默认 60m、域名/SSL 默认 720m）的到期探针，`Semaphore(5)` 并发巡检；
2. `daily_maintenance_0005`（`Asia/Shanghai` 每日 `00:05`）：执行过期订阅扣费日自动滚动 & 试用转正、6 币种公开汇率异步刷新、90 天过期 `probe_history` 清理；
3. `daily_sub_expiry_alert_0900`（`Asia/Shanghai` 每日 `09:00`）：扫描临期订阅并按 24h 冷却规则分发飞书/钉钉/邮件提醒；
4. `startup_catchup_sub_alert`（进程启动后延迟 `30s` 单次执行）：防止宿主机夜间关机错过 `09:00` 定时窗口导致漏报。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.database import db_manager
from app.core.exceptions import DuplicateRunningError
from app.core.locks import lock_manager
from app.models.probe import Probe
from app.services.fx_service import refresh_fx_rates_from_remote
from app.services.notifications import (
    mount_default_probe_alert_hook,
    scan_and_dispatch_expiring_subscriptions,
)
from app.services.probe_service import (
    CHECK_ALL_CONCURRENCY,
    check_single_probe,
    cleanup_expired_probe_history,
)
from app.services.subscription_service import rollover_due_subscriptions

logger = logging.getLogger("pingvault.scheduler")

STARTUP_CATCHUP_DELAY_SEC = 30


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


async def run_due_probes_job(
    settings: Settings | None = None,
    *,
    now_utc: datetime | None = None,
) -> int:
    """扫描所有已启用且到达各自 `check_interval_min` 周期的探针并并发执行巡检，返回本次执行数量。"""
    cfg = settings or get_settings()
    ref_now = _ensure_utc(now_utc or datetime.now(UTC))

    if lock_manager.is_locked("scheduler:due_probes"):
        return 0

    async with lock_manager.acquire_or_raise("scheduler:due_probes"):
        session_maker = db_manager.get_session_maker(cfg)
        async with session_maker() as session:
            rows = (
                await session.execute(
                    select(Probe.id, Probe.check_interval_min, Probe.last_checked_at)
                    .where(Probe.is_enabled.is_(True))
                    .order_by(Probe.id.asc())
                )
            ).all()

        due_ids: list[int] = []
        for probe_id, interval_min, last_checked in rows:
            eff_interval = max(5, int(interval_min or 60))
            if last_checked is None:
                due_ids.append(probe_id)
                continue
            elapsed = ref_now - _ensure_utc(last_checked)
            if elapsed >= timedelta(minutes=eff_interval):
                due_ids.append(probe_id)

        if not due_ids:
            return 0

        sem = asyncio.Semaphore(CHECK_ALL_CONCURRENCY)

        async def _check_worker(pid: int) -> bool:
            async with sem:
                try:
                    async with session_maker() as worker_sess:
                        await check_single_probe(worker_sess, pid, settings=cfg)
                    return True
                except DuplicateRunningError:
                    return False
                except Exception as exc:
                    logger.warning("Scheduled probe check failed for probe %s: %s", pid, exc)
                    return False

        results = await asyncio.gather(*(_check_worker(pid) for pid in due_ids))
        executed = sum(1 for ok in results if ok)
        logger.info("Scheduled probe scan completed: %d/%d due probes checked", executed, len(due_ids))
        return executed


async def run_daily_maintenance_job(settings: Settings | None = None) -> dict[str, int]:
    """每日 `00:05` 例行维护：过期订阅滚动续期、公开汇率更新、90 天过期历史清理。"""
    cfg = settings or get_settings()
    session_maker = db_manager.get_session_maker(cfg)
    rolled = 0
    cleaned = 0

    try:
        async with session_maker() as session:
            rolled = await rollover_due_subscriptions(session, settings=cfg)
            await refresh_fx_rates_from_remote(session)
            cleaned = await cleanup_expired_probe_history(session)
        logger.info(
            "Daily 00:05 maintenance completed (rolled_subs=%d, cleaned_history=%d)",
            rolled,
            cleaned,
        )
    except Exception as exc:
        logger.error("Daily maintenance job encountered error: %s", exc)

    return {"rolled_subscriptions": rolled, "cleaned_history_rows": cleaned}


async def run_subscription_expiry_alert_job(settings: Settings | None = None) -> int:
    """每日 `09:00` 及启动后 `30s` 补扫：检查临期活跃订阅并经 24h 冷却去重分发通知。"""
    cfg = settings or get_settings()
    session_maker = db_manager.get_session_maker(cfg)
    try:
        async with session_maker() as session:
            sent = await scan_and_dispatch_expiring_subscriptions(session, settings=cfg)
        if sent > 0:
            logger.info("Subscription expiry scan dispatched %d alert messages", sent)
        return sent
    except Exception as exc:
        logger.error("Subscription expiry alert scan encountered error: %s", exc)
        return 0


class SchedulerManager:
    """单进程异步调度器封装：随 FastAPI `lifespan` 启停（强制单 Worker 杜绝重复巡检）。"""

    def __init__(self) -> None:
        self._scheduler: AsyncIOScheduler | None = None

    @property
    def is_running(self) -> bool:
        return bool(self._scheduler and self._scheduler.running)

    def get_job_ids(self) -> list[str]:
        if self._scheduler is None:
            return []
        return [job.id for job in self._scheduler.get_jobs()]

    def start(self, settings: Settings | None = None) -> None:
        """按业务时区启动 `AsyncIOScheduler` 并注册全部 4 类后台作业（幂等防重入）。"""
        if self._scheduler is not None and self._scheduler.running:
            return

        cfg = settings or get_settings()
        mount_default_probe_alert_hook()

        scheduler = AsyncIOScheduler(
            timezone=cfg.tz,
            job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 300},
        )

        # 作业 ①：每 60 秒扫描到期需巡检的已启用探针（API 默认 60m、Infra 默认 720m）
        scheduler.add_job(
            run_due_probes_job,
            trigger=IntervalTrigger(seconds=60, timezone=cfg.tz),
            kwargs={"settings": cfg},
            id="due_probes_scan",
            replace_existing=True,
        )

        # 作业 ②：每日 00:05 执行订阅滚动续期、6 币种汇率刷新与 90 天历史清理
        scheduler.add_job(
            run_daily_maintenance_job,
            trigger=CronTrigger(hour=0, minute=5, timezone=cfg.tz),
            kwargs={"settings": cfg},
            id="daily_maintenance_0005",
            replace_existing=True,
        )

        # 作业 ③：每日 09:00 执行订阅临期告警扫描
        scheduler.add_job(
            run_subscription_expiry_alert_job,
            trigger=CronTrigger(hour=9, minute=0, timezone=cfg.tz),
            kwargs={"settings": cfg},
            id="daily_sub_expiry_alert_0900",
            replace_existing=True,
        )

        # 作业 ④：进程启动后延迟 30s 自动异步补扫一次，防止夜间/上午关机错过 09:00 窗口漏报
        run_at = datetime.now(cfg.tz) + timedelta(seconds=STARTUP_CATCHUP_DELAY_SEC)
        scheduler.add_job(
            run_subscription_expiry_alert_job,
            trigger=DateTrigger(run_date=run_at, timezone=cfg.tz),
            kwargs={"settings": cfg},
            id="startup_catchup_sub_alert",
            replace_existing=True,
        )

        scheduler.start()
        self._scheduler = scheduler
        logger.info(
            "APScheduler started with %d jobs (timezone=%s)",
            len(scheduler.get_jobs()),
            cfg.pingvault_timezone,
        )

    def shutdown(self) -> None:
        """优雅停止后台调度器并清空引用。"""
        if self._scheduler is not None and self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("APScheduler stopped")
        self._scheduler = None


scheduler_manager = SchedulerManager()

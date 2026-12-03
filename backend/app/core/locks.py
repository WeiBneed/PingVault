"""进程内轻量异步互斥锁管理器（防止探针巡检或批量任务并发重入）。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.core.exceptions import DuplicateRunningError


class MemoryLockManager:
    """基于键名的非阻塞异步互斥锁注册表。"""

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}

    def _get_lock(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock

    def is_locked(self, key: str) -> bool:
        lock = self._locks.get(key)
        return bool(lock and lock.locked())

    @asynccontextmanager
    async def acquire_or_raise(self, key: str) -> AsyncIterator[None]:
        """尝试立即获取指定任务的互斥锁；若已在执行中则直接抛出 409 DUPLICATE_RUNNING。"""
        lock = self._get_lock(key)
        if lock.locked():
            raise DuplicateRunningError(lock_key=key)
        await lock.acquire()
        try:
            yield
        finally:
            lock.release()


lock_manager = MemoryLockManager()

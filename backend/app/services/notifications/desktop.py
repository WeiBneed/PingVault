"""原生操作系统级桌面弹窗通知渠道适配器与内存回环投递队列。

架构设计说明：
- PingVault 采用 `Tauri v2 原生桌面外壳 (Rust) + pingvault-engine 本地隐藏边车 (Python)` 双进程架构；
- 当应用最小化隐藏至系统托盘（WebView 处于后台休眠或隐藏状态）时，定时巡检由 Python 边车触发，
  而操作系统原生弹窗（Windows Toast / macOS Notification Center / Linux D-Bus）必须由 Tauri Rust 主进程通过
  `tauri-plugin-notification` 调用系统 API 弹出；
- 因此本模块在本地回环（`127.0.0.1`）内维护一个轻量无锁/协程安全的内存事件队列 `DesktopPopupQueue`：
  1. `DesktopNotificationAdapter.send()` 将结构化告警推入队列（完整复用 `AlertLog` 24h/6h 冷却去重与审计落库）；
  2. Tauri Rust 主进程后台常驻线程每 1.5s 轮询 `POST /api/v1/notifications/desktop/drain` 取走待弹消息并立即调用原生系统通知；
  3. 队列无任何敏感凭证（零密钥配置），即使异机恢复备份也 100% 免重填直接可用。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from typing import Any

from app.services.notifications.base import AlertEvent, NotificationAdapter

MAX_DESKTOP_QUEUE_SIZE = 100


@dataclass(frozen=True, slots=True)
class DesktopPopupMessage:
    """待由 Tauri 原生外壳弹出的操作系统通知载荷。"""

    seq_id: int
    event_key: str
    event_type: str
    level: str
    title: str
    body: str
    sound: bool
    created_at: datetime


class DesktopPopupQueue:
    """线程安全的有界桌面弹窗待取队列（防极端无人消费时内存无限增长）。"""

    def __init__(self, maxlen: int = MAX_DESKTOP_QUEUE_SIZE) -> None:
        self._items: deque[DesktopPopupMessage] = deque(maxlen=maxlen)
        self._seq: int = 0
        self._lock = Lock()

    def enqueue(self, event: AlertEvent, *, sound: bool = True) -> DesktopPopupMessage:
        title = event.title.strip() or "【PingVault】桌面止损提醒"
        body = event.content.strip()
        with self._lock:
            self._seq += 1
            msg = DesktopPopupMessage(
                seq_id=self._seq,
                event_key=event.event_key,
                event_type=event.event_type,
                level=event.level,
                title=title,
                body=body,
                sound=sound,
                created_at=datetime.now(UTC),
            )
            self._items.append(msg)
            return msg

    def drain(self, limit: int = 20) -> list[DesktopPopupMessage]:
        """原子取走最多 `limit` 条待弹出桌面通知（供 Tauri 主进程本地回环消费）。"""
        capped = max(1, min(limit, MAX_DESKTOP_QUEUE_SIZE))
        out: list[DesktopPopupMessage] = []
        with self._lock:
            while self._items and len(out) < capped:
                out.append(self._items.popleft())
        return out

    def clear(self) -> None:
        """清空队列（供单元测试隔离重置使用）。"""
        with self._lock:
            self._items.clear()

    def pending_count(self) -> int:
        with self._lock:
            return len(self._items)


desktop_popup_queue = DesktopPopupQueue()


class DesktopNotificationAdapter(NotificationAdapter):
    """原生操作系统级桌面弹窗通知适配器（Windows Toast / macOS 通知中心 / Linux D-Bus）。"""

    channel_type = "desktop"

    async def send(self, event: AlertEvent, config: dict[str, Any]) -> None:
        sound = bool(config.get("sound", True))
        desktop_popup_queue.enqueue(event, sound=sound)

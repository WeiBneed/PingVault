"""系统健康探活与 Demo 演示数据管理 Schema（工程规范 §5.1 / §5.5）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str = "ok"
    scheduler_running: bool
    timezone: str
    version: str


class DemoSeedResponse(BaseModel):
    seeded: bool = True
    subscriptions_added: int
    pending_items_added: int
    probes_added: int


class DemoResetRequest(BaseModel):
    """清空业务数据防误触校验：confirm_text 必须严格等于 'RESET'。"""

    confirm_text: Literal["RESET"]


class DemoResetResponse(BaseModel):
    reset: bool = True

from __future__ import annotations

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str = "ok"
    scheduler_running: bool
    timezone: str
    version: str

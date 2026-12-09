"""系统健康探活、全局设置、AI 连通测试与 Demo 管理 Schema（工程规范 §4.2 表7 / §5.1 / §5.5）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

BgModeLiteral = Literal["liquid_glass", "video", "static", "custom_image", "custom_video"]
ThemePresetLiteral = Literal["glacial_sky", "mint_breeze", "twilight_crystal", "abyss_ocean"]


class HealthResponse(BaseModel):
    status: str = "ok"
    scheduler_running: bool
    timezone: str
    version: str


class AppearanceSchema(BaseModel):
    """液态玻璃清爽主题与动态/静态/自定义背景外观持久化参数。"""

    bg_mode: BgModeLiteral = "liquid_glass"
    theme_preset: ThemePresetLiteral = "glacial_sky"
    custom_bg_url: str = ""
    brightness: int = Field(default=100, ge=40, le=115)
    power_save: bool = False


class AppearanceUpdateSchema(BaseModel):
    bg_mode: BgModeLiteral | None = None
    theme_preset: ThemePresetLiteral | None = None
    custom_bg_url: str | None = None
    brightness: int | None = Field(default=None, ge=40, le=115)
    power_save: bool | None = None


class SettingsRead(BaseModel):
    """GET /api/v1/settings 响应结构（严禁返回明文 ai_api_key，仅返回掩码与是否已配置布尔值）。"""

    ai_base_url: str
    ai_model: str
    ai_api_key_mask: str
    ai_configured: bool
    sub_remind_days: list[int]
    default_infra_remind_days: int
    cooldown_hours: int
    default_spike_multiplier: float
    appearance: AppearanceSchema


class SettingsUpdate(BaseModel):
    """PUT /api/v1/settings 请求结构（ai_api_key 留空或传原掩码表示保持原加密密钥不变）。"""

    ai_base_url: str | None = None
    ai_model: str | None = None
    ai_api_key: str | None = None
    sub_remind_days: list[int] | None = None
    default_infra_remind_days: int | None = Field(default=None, ge=1, le=365)
    cooldown_hours: int | None = Field(default=None, ge=1, le=720)
    default_spike_multiplier: float | None = Field(default=None, ge=1.1, le=100.0)
    appearance: AppearanceUpdateSchema | None = None


class AiConnectivityTestRequest(BaseModel):
    """POST /api/v1/settings/ai/test 可选临时探测参数（api_key 留空则读取库中已加密密钥）。"""

    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None


class AiConnectivityTestResponse(BaseModel):
    ok: bool = True
    latency_ms: int
    model: str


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


class BackupImportResponse(BaseModel):
    """POST /api/v1/backup/import 全量恢复汇总回执（含异机主密钥不匹配时的安全降级提示）。"""

    restored: bool = True
    schema_version: str = "1.0"
    subscriptions_restored: int
    pending_items_restored: int
    probes_restored: int
    notification_channels_restored: int
    settings_restored: int
    degraded_credentials_count: int = 0
    degraded_items: list[str] = Field(default_factory=list)

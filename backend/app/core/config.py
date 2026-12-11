"""全局配置与环境变量管理模块（基于 Pydantic Settings）。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _detect_repo_root() -> Path:
    """自动识别运行根目录：兼容本地前后端同仓（Monorepo）与 Docker 容器（/app）两种目录层级。"""
    current = Path(__file__).resolve()
    # 本地开发目录：<root>/backend/app/core/config.py -> parents[3] 为仓库根目录
    if len(current.parents) >= 4 and (current.parents[3] / "backend").is_dir():
        return current.parents[3]
    # 容器生产目录：/app/app/core/config.py -> parents[2] 为 /app
    return current.parents[2]


REPO_ROOT = _detect_repo_root()


class Settings(BaseSettings):
    """应用统一环境配置，支持从根目录 .env 或进程环境变量读取。"""

    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    pingvault_data_dir: Path = REPO_ROOT / "data"
    pingvault_database_url: str = ""
    pingvault_master_key: str = ""
    pingvault_timezone: str = "Asia/Shanghai"
    pingvault_allow_local_ai_url: bool = False
    pingvault_log_level: str = "INFO"
    port: int = 8000
    version: str = "1.0.0"

    @field_validator("pingvault_data_dir", mode="before")
    @classmethod
    def _resolve_data_dir(cls, value: str | Path) -> Path:
        """将相对路径（如 ./data）统一锚定至项目根目录，避免从 backend/ 子目录启动时路径漂移。"""
        path = Path(value)
        if not path.is_absolute():
            return (REPO_ROOT / path).resolve()
        return path

    @property
    def data_dir(self) -> Path:
        return self.pingvault_data_dir

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def master_key_path(self) -> Path:
        return self.data_dir / ".master_key"

    @property
    def database_url(self) -> str:
        """未显式指定外部数据库 URL 时，默认拼接本地 SQLite 异步连接串。"""
        if self.pingvault_database_url.strip():
            return self.pingvault_database_url.strip()
        db_file = (self.data_dir / "pingvault.db").as_posix()
        return f"sqlite+aiosqlite:///{db_file}"

    @property
    def tz(self) -> ZoneInfo:
        """返回业务基准时区对象（用于账单倒计时与每日定时巡检）。"""
        return ZoneInfo(self.pingvault_timezone)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取单例配置对象；测试环境切换环境变量后可通过 get_settings.cache_clear() 重载。"""
    return Settings()

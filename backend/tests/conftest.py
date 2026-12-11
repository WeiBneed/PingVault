from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.core.database import db_manager
from app.core.security import security_manager


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    data_dir = tmp_path / "data"
    monkeypatch.setenv("PINGVAULT_DATA_DIR", str(data_dir))
    monkeypatch.delenv("PINGVAULT_MASTER_KEY", raising=False)
    monkeypatch.delenv("PINGVAULT_DATABASE_URL", raising=False)
    get_settings.cache_clear()
    security_manager.reset_cache()
    db_manager.reset_cache()
    yield data_dir
    db_manager.reset_cache()
    get_settings.cache_clear()
    security_manager.reset_cache()

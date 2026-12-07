from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.deps import DBSessionDep
from app.core.config import REPO_ROOT, Settings, get_settings
from app.core.database import Base, build_async_engine, db_manager
from app.core.exceptions import DuplicateRunningError, ErrorCode
from app.core.locks import MemoryLockManager
from app.main import create_app
from app.models import (
    AlertLog,
    AppSetting,
    NotificationChannel,
    PendingItem,
    Probe,
    ProbeHistory,
    Subscription,
)


def test_health_endpoint_and_error_envelope() -> None:
    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body == {
            "status": "ok",
            "scheduler_running": True,
            "timezone": "Asia/Shanghai",
            "version": "1.0.0",
        }

        not_found = client.get("/api/v1/non-existent-route")
        assert not_found.status_code == 404
        err_body = not_found.json()
        assert err_body["error"]["code"] == "RESOURCE_NOT_FOUND"
        assert isinstance(err_body["error"]["message"], str)


async def test_memory_lock_prevents_duplicate_reentry() -> None:
    mgr = MemoryLockManager()
    async with mgr.acquire_or_raise("probe:1"):
        assert mgr.is_locked("probe:1") is True
        with pytest.raises(DuplicateRunningError) as exc_info:
            async with mgr.acquire_or_raise("probe:1"):
                pass
        assert exc_info.value.code == ErrorCode.DUPLICATE_RUNNING
        assert exc_info.value.status_code == 409
    assert mgr.is_locked("probe:1") is False


def test_db_manager_lazy_binding_and_test_isolation(
    isolated_env: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Before any DB access, _engine is None (no import-time or fixture-time eager binding)
    assert db_manager._engine is None

    # 2. First access binds strictly to isolated_env, never REPO_ROOT/data
    active_engine = db_manager.get_engine()
    assert active_engine.url.database is not None
    assert Path(active_engine.url.database).resolve() == (isolated_env / "subradar.db").resolve()
    assert Path(active_engine.url.database).resolve() != (
        REPO_ROOT / "data" / "subradar.db"
    ).resolve()

    app = create_app()

    @app.post("/api/v1/_test_setting")
    async def _write_setting(session: DBSessionDep) -> dict[str, str]:
        await session.run_sync(lambda sync_sess: Base.metadata.create_all(sync_sess.bind))
        session.add(AppSetting(key="appearance.brightness", value="85"))
        await session.commit()
        row = await session.get(AppSetting, "appearance.brightness")
        return {"value": row.value if row else ""}

    @app.post("/api/v1/_read_setting")
    async def _read_setting(session: DBSessionDep) -> dict[str, str | None]:
        await session.run_sync(lambda sync_sess: Base.metadata.create_all(sync_sess.bind))
        row = await session.get(AppSetting, "appearance.brightness")
        return {"value": row.value if row else None}

    with TestClient(app) as client:
        res = client.post("/api/v1/_test_setting")
        assert res.status_code == 200
        assert res.json() == {"value": "85"}

    # 3. Switching SUBRADAR_DATA_DIR dynamically rebinds get_db_session() to an empty second DB
    second_dir = tmp_path / "data_second"
    monkeypatch.setenv("SUBRADAR_DATA_DIR", str(second_dir))
    get_settings.cache_clear()

    with TestClient(app) as client:
        res2 = client.post("/api/v1/_read_setting")
        assert res2.status_code == 200
        assert res2.json() == {"value": None}

    rebound_engine = db_manager.get_engine()
    # Note: TestClient lifespan exit disposed db_manager, so get_engine() lazily re-creates on second_dir
    assert rebound_engine.url.database is not None
    assert Path(rebound_engine.url.database).resolve() == (second_dir / "subradar.db").resolve()
    db_manager.reset_cache()


async def test_sqlite_pragmas_numeric_precision_and_fk_cascades(tmp_path: Path) -> None:
    settings = Settings(subradar_data_dir=tmp_path / "db_test")
    test_engine = build_async_engine(settings)

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

        journal = (await conn.execute(text("PRAGMA journal_mode;"))).scalar_one()
        fk_enabled = (await conn.execute(text("PRAGMA foreign_keys;"))).scalar_one()
        busy_timeout = (await conn.execute(text("PRAGMA busy_timeout;"))).scalar_one()

        assert str(journal).lower() == "wal"
        assert fk_enabled == 1
        assert busy_timeout == 5000

    session_factory = async_sessionmaker(test_engine, expire_on_commit=False)
    async with session_factory() as session:
        # 1. Subscription -> PendingItem (ON DELETE SET NULL) + Numeric(12, 4)
        sub = Subscription(
            name="Cursor Pro",
            icon_code="CU",
            category="AI 工具",
            amount=Decimal("20.1234"),
            currency="USD",
            billing_cycle="monthly",
            next_billing_date=date(2026, 12, 20),
        )
        session.add(sub)
        await session.flush()

        pending = PendingItem(
            source_type="csv",
            service_name="Cursor Pro",
            amount=Decimal("20.1234"),
            matched_subscription_id=sub.id,
            is_duplicate=True,
        )
        # 2. Probe -> ProbeHistory (ON DELETE CASCADE)
        probe = Probe(
            name="DeepSeek",
            probe_type="deepseek",
            mode="balance",
            balance_type="official",
            threshold_value=Decimal("10.0000"),
        )
        session.add_all([pending, probe])
        await session.flush()

        hist = ProbeHistory(
            probe_id=probe.id,
            status="ok",
            value=Decimal("42.5678"),
            latency_ms=120,
        )
        # 3. NotificationChannel -> AlertLog (ON DELETE SET NULL)
        chan = NotificationChannel(
            channel_type="feishu",
            name="飞书群",
            encrypted_config="v1:dummy",
            config_mask="https://open.feishu.cn/.../****1234",
        )
        session.add_all([hist, chan])
        await session.flush()

        alert = AlertLog(
            event_key="probe:1:low_balance",
            event_type="low_balance",
            title="余额预警",
            channel_id=chan.id,
        )
        session.add(alert)
        await session.commit()

        # Verify Decimal exact precision
        loaded_sub = await session.get(Subscription, sub.id)
        assert loaded_sub is not None
        assert loaded_sub.amount == Decimal("20.1234")

        # Delete parent entities to verify FK ON DELETE rules
        await session.delete(loaded_sub)
        await session.delete(probe)
        await session.delete(chan)
        await session.commit()

    async with session_factory() as session:
        rem_pending = (await session.execute(select(PendingItem))).scalar_one()
        assert rem_pending.matched_subscription_id is None

        rem_hist = (await session.execute(select(ProbeHistory))).scalars().all()
        assert rem_hist == []

        rem_alert = (await session.execute(select(AlertLog))).scalar_one()
        assert rem_alert.channel_id is None

    await test_engine.dispose()


def test_single_port_spa_history_fallback_and_traversal_guard() -> None:
    """验证前端构建后，FastAPI 单端口托管 `/` 及直接刷新 `/probes` 等 SPA 子路径返回 `index.html`，而未知 `/api/*` 与 `/uploads/*` 严格返回 404。"""
    dist_index = REPO_ROOT / "frontend" / "dist" / "index.html"
    if not dist_index.is_file():
        pytest.skip("frontend/dist not built")

    app = create_app()
    with TestClient(app) as client:
        for route in ("/", "/subscriptions", "/probes", "/inbox", "/settings"):
            resp = client.get(route)
            assert resp.status_code == 200
            assert "<!doctype html>" in resp.text.lower()

        bad_api = client.get("/api/v1/unknown-endpoint")
        assert bad_api.status_code == 404

        # 使用 URL 编码绕过 httpx 客户端自身的 URL 折叠，直接攻击服务端 /uploads/{filename:path} 目录穿越守卫
        bad_upload = client.get("/uploads/%2e%2e/.env")
        assert bad_upload.status_code == 404
        missing_upload = client.get("/uploads/nonexistent_bg.png")
        assert missing_upload.status_code == 404

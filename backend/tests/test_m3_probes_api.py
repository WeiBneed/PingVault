"""M3.2 探针编排服务与 `/api/v1/probes` REST API 集成测试：
覆盖失败保留 `last_value`、连续 2 次失败告警钩子、`MemoryLockManager` 并发 409 防重入、
批量窗口查询防 N+1、响应零密文泄露、`PATCH` 空密钥保留原凭证、级联删除与 90 天清理。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import event, func, select

from app.core.database import Base, db_manager
from app.core.exceptions import DuplicateRunningError, ErrorCode
from app.core.security import decrypt_str
from app.main import create_app
from app.models.probe import Probe, ProbeHistory
from app.services import probe_service
from app.services.probe_service import (
    ProbeAlertSignal,
    check_single_probe,
    cleanup_expired_probe_history,
    register_probe_alert_hook,
)
from app.services.probes import base as probe_base
from app.services.probes.base import (
    ProbeContext,
    ProbeResult,
    ProviderAdapter,
    ProviderCapabilities,
)


@pytest.fixture
async def init_schema() -> AsyncGenerator[None, None]:
    """在测试隔离 SQLite 库中建表，并在异步循环结束前主动释放连接池。"""
    engine = db_manager.get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await db_manager.dispose()


@pytest.fixture
def mock_public_ssrf(monkeypatch: pytest.MonkeyPatch) -> None:
    """放行非内网测试域名，保留真实 127.0.0.1 / 内网 SSRF 阻断行为。"""
    real_ssrf = probe_base.validate_target_ssrf

    async def _fake_ssrf(
        url_or_host: str,
        *,
        allow_local: bool = False,
        default_port: int = 443,
        field: str = "target",
    ) -> tuple[str, int, list[str]]:
        lowered = url_or_host.strip().lower()
        if any(k in lowered for k in ("127.", "localhost", "::1", "10.", "192.168.", "169.254.", "file:")):
            return await real_ssrf(
                url_or_host,
                allow_local=allow_local,
                default_port=default_port,
                field=field,
            )
        from app.core.ssrf import _parse_host_and_port

        host, port = _parse_host_and_port(url_or_host, default_port=default_port, field=field)
        return host, port, ["93.184.216.34"]

    monkeypatch.setattr(probe_base, "validate_target_ssrf", _fake_ssrf)
    monkeypatch.setattr(probe_service, "validate_target_ssrf", _fake_ssrf)


class _StubControlledAdapter(ProviderAdapter):
    """可控测试适配器：支持动态切换成功余额、上游网络失败以及事件门栓测试互斥锁。"""

    def __init__(
        self,
        *,
        next_result: ProbeResult,
        requires_secret: bool = True,
        mode: str = "balance",
        balance_type: str = "official",
        default_currency: str = "CNY",
        delay_sec: float = 0.0,
        entered_check: asyncio.Event | None = None,
        release_check: asyncio.Event | None = None,
        captured_secrets: list[str | None] | None = None,
    ) -> None:
        super().__init__()
        self.capabilities = ProviderCapabilities(
            probe_type="stub",
            mode=mode,
            balance_type=balance_type,
            default_currency=default_currency,
            requires_secret=requires_secret,
            requires_target=False,
            default_interval_min=60,
        )
        self._next_result = next_result
        self._delay_sec = delay_sec
        self._entered_check = entered_check
        self._release_check = release_check
        self._captured_secrets = captured_secrets

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        if self._captured_secrets is not None:
            self._captured_secrets.append(context.secret)
        if self._entered_check is not None:
            self._entered_check.set()
        if self._release_check is not None:
            await self._release_check.wait()
        elif self._delay_sec > 0:
            await asyncio.sleep(self._delay_sec)
        return self._next_result


async def test_probe_crud_secret_masking_failure_value_preservation_and_alert_hook(
    init_schema: None,
    mock_public_ssrf: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """全链路契约测试：
    1. 创建探针：SSRF 拦截 `127.0.0.1` 返回 `400 SSRF_BLOCKED`；合法创建立即触发首测并绝不暴露 `encrypted_secret`；
    2. 单次/连续失败：**原 `last_value` 严格保持不变**，第 2 次失败才向告警钩子发出 `probe_failed` 信号；
    3. `PATCH` 空 `secret` 保留原加密凭证，非空则更新凭证；
    4. `GET /probes/{id}/detail` 返回 7 天趋势、日志且级联删除清空 `probe_history`。
    """
    captured_signals: list[ProbeAlertSignal] = []
    captured_secrets: list[str | None] = []
    state: dict[str, Any] = {
        "result": ProbeResult(
            status="ok",
            value=Decimal("58.80"),
            balance_type="official",
            currency="CNY",
            latency_ms=120,
            meta={"topped_up_balance": "48.80", "granted_balance": "10.00"},
        )
    }

    async def _alert_recorder(_session: Any, signals: list[ProbeAlertSignal]) -> None:
        captured_signals.extend(signals)

    register_probe_alert_hook(_alert_recorder)
    monkeypatch.setattr(
        probe_service,
        "get_probe_adapter",
        lambda _ptype: _StubControlledAdapter(
            next_result=state["result"],
            captured_secrets=captured_secrets,
        ),
    )

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. 创建时 SSRF 阻断 127.0.0.1
            bad_resp = await client.post(
                "/api/v1/probes",
                json={
                    "name": "Local Evil Relay",
                    "probe_type": "oneapi",
                    "target": "http://127.0.0.1:3000",
                    "secret": "sk-evil-123456789",
                    "threshold_value": 5.0,
                },
            )
            assert bad_resp.status_code == 400
            assert bad_resp.json()["error"]["code"] == ErrorCode.SSRF_BLOCKED

            # 2. 正常创建 DeepSeek 探针
            create_resp = await client.post(
                "/api/v1/probes",
                json={
                    "name": "DeepSeek 生产账号",
                    "probe_type": "deepseek",
                    "secret": "sk-live-deepseek-secret-9988",
                    "currency": "CNY",
                    "threshold_value": 10.0,
                    "hourly_spike_limit": 25.0,
                },
            )
            assert create_resp.status_code == 201
            created = create_resp.json()
            probe_id = created["id"]
            assert "encrypted_secret" not in created
            assert "secret" not in created
            assert created["has_secret"] is True
            assert "9988" in created["secret_mask"]
            assert "sk-live-deepseek-secret-9988" not in str(created)
            assert created["last_status"] == "ok"
            assert created["last_value"] == 58.8
            assert created["meta"]["topped_up_balance"] == "48.80"
            assert len(created["recent_heartbeats"]) == 1
            assert created["sparkline"] == [58.8]

            # 3. 模拟上游网络超时（第 1 次失败）：last_value 必须保留 58.8，且连续失败 1 次尚不触发 probe_failed 告警
            state["result"] = ProbeResult(
                status="error",
                value=None,
                balance_type="official",
                currency="CNY",
                latency_ms=10000,
                error_code=ErrorCode.PROBE_UPSTREAM_ERROR,
                error_message="连接上游超时（>10s）",
            )
            fail1_resp = await client.post(f"/api/v1/probes/{probe_id}/check")
            assert fail1_resp.status_code == 200
            fail1 = fail1_resp.json()
            assert fail1["last_status"] == "error"
            assert fail1["last_value"] == 58.8  # 核心红线：绝不覆盖为 null 或 0！
            assert fail1["consecutive_failures"] == 1
            assert len(captured_signals) == 0

            # 4. 第 2 次连续失败：consecutive_failures == 2，触发 probe_failed 告警钩子，last_value 依然保留 58.8
            fail2_resp = await client.post(f"/api/v1/probes/{probe_id}/check")
            assert fail2_resp.status_code == 200
            fail2 = fail2_resp.json()
            assert fail2["last_value"] == 58.8
            assert fail2["consecutive_failures"] == 2
            assert len(captured_signals) == 1
            assert captured_signals[0].event_type == "probe_failed"

            # 5. PATCH 留空 secret 不覆盖数据库加密密钥
            patch_resp = await client.patch(
                f"/api/v1/probes/{probe_id}",
                json={"name": "DeepSeek 主力 Key", "secret": "", "threshold_value": 15.0},
            )
            assert patch_resp.status_code == 200
            assert patch_resp.json()["name"] == "DeepSeek 主力 Key"

            session_maker = db_manager.get_session_maker()
            async with session_maker() as db_sess:
                db_probe = await db_sess.get(Probe, probe_id)
                assert db_probe is not None and db_probe.encrypted_secret is not None
                assert db_probe.encrypted_secret.startswith("v1:")
                assert decrypt_str(db_probe.encrypted_secret) == "sk-live-deepseek-secret-9988"

            # 6. 恢复成功采样（余额降至 8.50 < 阈值 15.0）：consecutive_failures 归零并触发 low_balance + usage_spike
            state["result"] = ProbeResult(
                status="ok",
                value=Decimal("8.50"),
                balance_type="official",
                currency="CNY",
                latency_ms=145,
                meta={"topped_up_balance": "8.50", "granted_balance": "0.00"},
            )
            ok_again_resp = await client.post(f"/api/v1/probes/{probe_id}/check")
            assert ok_again_resp.status_code == 200
            ok_again = ok_again_resp.json()
            assert ok_again["last_status"] == "warning"
            assert ok_again["last_value"] == 8.5
            assert ok_again["consecutive_failures"] == 0
            event_types = {sig.event_type for sig in captured_signals}
            assert "low_balance" in event_types
            assert "usage_spike" in event_types  # 58.8 -> 8.5 单小时消耗 50.3 > hourly_spike_limit 25.0

            # 7. 查询详情抽屉接口
            detail_resp = await client.get(f"/api/v1/probes/{probe_id}/detail")
            assert detail_resp.status_code == 200
            detail = detail_resp.json()
            assert "encrypted_secret" not in detail
            assert len(detail["trend_7d"]) == 2  # 2 次成功带值采样点
            assert len(detail["history_logs"]) == 4  # 2 次成功 + 2 次失败
            assert detail["daily_avg_cost"] == 50.3

            # 8. 删除探针验证 ON DELETE CASCADE 级联清理 probe_history
            del_resp = await client.delete(f"/api/v1/probes/{probe_id}")
            assert del_resp.status_code == 200
            assert del_resp.json() == {"deleted": True, "id": probe_id}

            async with session_maker() as db_sess:
                rem_hist = (
                    await db_sess.execute(
                        select(func.count(ProbeHistory.id)).where(ProbeHistory.probe_id == probe_id)
                    )
                ).scalar_one()
                assert rem_hist == 0
    finally:
        register_probe_alert_hook(None)


async def test_get_probes_uses_batched_window_query_without_n_plus_one(
    init_schema: None,
) -> None:
    """验证 `GET /api/v1/probes` 当存在多个探针与大量历史记录时，仅执行固定 2 条 SELECT 查询（零 N+1）。"""
    app = create_app()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        seed_resp = await client.post("/api/v1/demo/seed")
        assert seed_resp.status_code == 200
        assert seed_resp.json()["probes_added"] == 5

        engine = db_manager.get_engine()
        select_statements: list[str] = []

        def _count_sql(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
            sql_upper = statement.lstrip().upper()
            if sql_upper.startswith("SELECT"):
                select_statements.append(statement)

        event.listen(engine.sync_engine, "before_cursor_execute", _count_sql)
        try:
            list_resp = await client.get("/api/v1/probes")
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", _count_sql)

        assert list_resp.status_code == 200
        probes_data = list_resp.json()
        assert len(probes_data) == 5
        # 无论有 5 个还是 50 个探针，列表接口固定只有 2 条 SELECT（1 条查 probes + 1 条窗口函数查 probe_history）
        assert len(select_statements) == 2
        for item in probes_data:
            assert "encrypted_secret" not in item
            assert len(item["recent_heartbeats"]) == 8
            assert len(item["sparkline"]) == 8


async def test_single_probe_mutex_lock_prevents_concurrent_reentry_and_cleanup_90d(
    init_schema: None,
) -> None:
    """验证：① 同一探针并发重入立即抛出 409 DUPLICATE_RUNNING；② 90 天历史清理仅删过期记录。"""
    session_maker = db_manager.get_session_maker()
    now_utc = datetime.now(UTC)

    async with session_maker() as session:
        probe = Probe(
            name="Slow SSL Probe",
            probe_type="ssl",
            mode="infra",
            target="example.com",
            encrypted_secret=None,
            secret_mask="",
            currency="DAYS",
            balance_type="expiry_days",
            threshold_value=Decimal("14"),
            check_interval_min=720,
            last_status="ok",
            last_value=Decimal("90"),
        )
        session.add(probe)
        await session.flush()
        probe_id = probe.id

        # 插入 1 条 95 天前的过期记录和 1 条 5 天前的近期记录
        session.add_all(
            [
                ProbeHistory(
                    probe_id=probe_id,
                    status="ok",
                    value=Decimal("180"),
                    checked_at=now_utc - timedelta(days=95),
                ),
                ProbeHistory(
                    probe_id=probe_id,
                    status="ok",
                    value=Decimal("95"),
                    checked_at=now_utc - timedelta(days=5),
                ),
            ]
        )
        await session.commit()

    entered_ev = asyncio.Event()
    release_ev = asyncio.Event()
    slow_adapter = _StubControlledAdapter(
        next_result=ProbeResult(
            status="ok",
            value=Decimal("89"),
            balance_type="expiry_days",
            currency="DAYS",
            latency_ms=200,
        ),
        requires_secret=False,
        mode="infra",
        balance_type="expiry_days",
        default_currency="DAYS",
        entered_check=entered_ev,
        release_check=release_ev,
    )

    async def _run_check() -> Any:
        async with session_maker() as s:
            return await check_single_probe(s, probe_id, adapter_factory=lambda _t: slow_adapter)

    task1 = asyncio.create_task(_run_check())
    await asyncio.wait_for(entered_ev.wait(), timeout=5.0)  # 确定性等待 task1 进入互斥锁内部

    try:
        with pytest.raises(DuplicateRunningError) as exc_info:
            await _run_check()
        assert exc_info.value.code == ErrorCode.DUPLICATE_RUNNING
        assert exc_info.value.status_code == 409
    finally:
        release_ev.set()

    res1 = await task1
    assert res1.last_value == Decimal("89")

    # 执行 90 天过期历史清理：95 天前的记录被清，5 天前 + 刚刚新增的记录保留（共剩 2 条）
    async with session_maker() as session:
        deleted_rows = await cleanup_expired_probe_history(session, retention_days=90, now_utc=now_utc)
        assert deleted_rows == 1
        remaining = (
            await session.execute(
                select(func.count(ProbeHistory.id)).where(ProbeHistory.probe_id == probe_id)
            )
        ).scalar_one()
        assert remaining == 2

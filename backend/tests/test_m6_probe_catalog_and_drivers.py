"""M6 探针引擎 V2 全面测试：
覆盖 `/api/v1/probes/catalog` 目录接口、声明式 REST 探针（Moonshot/智谱/LiteLLM/自定义 JSON）、
三大公有云财务 AK/SK 纯标准库签名驱动（阿里云 RPC / 腾讯云 TC3 / 火山引擎 SigV4）、
四大 AI 编程助手配额燃料表驱动（Claude Code / GitHub Copilot / Cursor / Codex CLI 本地文件只读与手动 Token）
以及 `mode="quota"` 低百分比预警信号与 SSRF 安全红线。
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from app.core.database import Base, db_manager
from app.core.exceptions import SSRFBlockedError
from app.main import create_app
from app.services import probe_service
from app.services.probe_service import ProbeAlertSignal, register_probe_alert_hook
from app.services.probes import (
    ProbeContext,
    extract_json_path,
    get_probe_adapter,
)
from app.services.probes import base as probe_base
from app.services.probes import coding_quota_adapters as coding_mod
from app.services.probes.cloud_billing_adapters import (
    build_aliyun_rpc_signed_params,
    build_tencent_tc3_headers,
    build_volcengine_sigv4_headers,
)


@pytest.fixture
def mock_public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """将合法公网域名的 SSRF 门禁指向测试公网 IP，保留真实回环/内网阻断。"""
    original_validate = probe_base.validate_target_ssrf

    async def _fake_validate(
        url_or_host: str,
        *,
        allow_local: bool = False,
        default_port: int = 443,
        field: str = "target",
    ) -> tuple[str, int, list[str]]:
        raw = url_or_host.strip().lower()
        if any(
            tok in raw
            for tok in ("127.", "localhost", "::1", "10.", "192.168.", "169.254.", "file:")
        ):
            return await original_validate(
                url_or_host,
                allow_local=allow_local,
                default_port=default_port,
                field=field,
            )
        from app.core.ssrf import _parse_host_and_port

        host, port = _parse_host_and_port(url_or_host, default_port=default_port, field=field)
        return host, port, ["93.184.216.34"]

    monkeypatch.setattr(probe_base, "validate_target_ssrf", _fake_validate)
    monkeypatch.setattr(probe_service, "validate_target_ssrf", _fake_validate)


@pytest.fixture
async def init_schema() -> AsyncGenerator[None, None]:
    engine = db_manager.get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await db_manager.dispose()


def test_extract_json_path_supports_nested_indices_fallbacks_and_rejects_unsafe() -> None:
    payload = {
        "data": {
            "items": [{"amount": "88.50"}],
            "nested-key": 12.34,
        }
    }
    assert extract_json_path(payload, "data.missing|data.items[0].amount") == "88.50"
    assert extract_json_path(payload, "data.nested-key") == 12.34

    with pytest.raises(ValueError, match="非法字符"):
        extract_json_path(payload, "data.__import__(os)")


async def test_declarative_rest_moonshot_zhipu_litellm_and_custom_json(mock_public_dns: None) -> None:
    """验证声明式驱动一次支撑 Kimi、智谱裸 Authorization 头、LiteLLM 差值计算与万能自定义 JSON 探针。"""

    # 1. Moonshot (Kimi)
    def moonshot_handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "https://api.moonshot.cn/v1/users/me/balance"
        assert req.headers["Authorization"] == "Bearer sk-kimi-test"
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "available_balance": 66.80,
                    "voucher_balance": 10.00,
                    "cash_balance": 56.80,
                },
            },
        )

    kimi = get_probe_adapter("moonshot", transport=httpx.MockTransport(moonshot_handler))
    res_kimi = await kimi.check(ProbeContext(probe_type="moonshot", secret="sk-kimi-test"))
    assert res_kimi.status == "ok"
    assert res_kimi.value == Decimal("66.8000")
    assert res_kimi.meta["cash_balance"] == "56.80"
    assert res_kimi.meta["voucher_balance"] == "10.00"

    # 2. 智谱 BigModel（裸 Authorization 头无 Bearer）
    def zhipu_handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "https://bigmodel.cn/api/biz/account/query-customer-account-report"
        assert req.headers["Authorization"] == "zhipu-raw-key-123"
        return httpx.Response(
            200,
            json={"success": True, "data": {"availableBalance": "128.45", "cashBalance": "100.00"}},
        )

    zhipu = get_probe_adapter("zhipu", transport=httpx.MockTransport(zhipu_handler))
    res_zhipu = await zhipu.check(ProbeContext(probe_type="zhipu", secret="zhipu-raw-key-123"))
    assert res_zhipu.status == "ok"
    assert res_zhipu.value == Decimal("128.4500")

    # 3. LiteLLM Proxy (max_budget - spend)
    def litellm_handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "https://litellm.company.com/key/info"
        return httpx.Response(200, json={"info": {"max_budget": 50.0, "spend": 12.25}})

    litellm = get_probe_adapter("litellm", transport=httpx.MockTransport(litellm_handler))
    res_lite = await litellm.check(
        ProbeContext(probe_type="litellm", target="https://litellm.company.com", secret="sk-lite")
    )
    assert res_lite.status == "ok"
    assert res_lite.value == Decimal("37.7500")

    # 4. 万能自定义 HTTP JSON 探针（含分转元除数 100 与自定义 Header）
    def custom_handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "https://billing.my-ai.dev/api/wallet"
        assert req.headers["X-Api-Token"] == "my-custom-secret"
        return httpx.Response(200, json={"wallet": {"total_cents": 15000, "used_cents": 2550}})

    custom = get_probe_adapter("custom_json", transport=httpx.MockTransport(custom_handler))
    res_custom = await custom.check(
        ProbeContext(
            probe_type="custom_json",
            target="https://billing.my-ai.dev/api/wallet",
            secret="my-custom-secret",
            currency="CNY",
            ext_config={
                "custom_value_path": "wallet.total_cents",
                "custom_subtract_path": "wallet.used_cents",
                "custom_unit_divisor": "100",
                "custom_auth_style": "custom_header",
                "custom_auth_header": "X-Api-Token",
            },
        )
    )
    assert res_custom.status == "ok"
    assert res_custom.value == Decimal("124.5000")

    # SSRF 保护验证：自定义 JSON 探针严禁探测 127.0.0.1
    with pytest.raises(SSRFBlockedError):
        await custom.check(
            ProbeContext(
                probe_type="custom_json",
                target="http://127.0.0.1:8000/api/v1/health",
                ext_config={"custom_value_path": "status"},
            )
        )


def test_cloud_billing_pure_stdlib_signatures_are_deterministic() -> None:
    """验证阿里云 RPC HMAC-SHA1、腾讯云 TC3-HMAC-SHA256、火山引擎 SigV4 纯标准库签名确定性。"""
    ali_params = build_aliyun_rpc_signed_params(
        access_key_id="testid",
        access_key_secret="testsecret",
        action="QueryAccountBalance",
        version="2017-12-14",
        timestamp_iso="2026-12-08T12:00:00Z",
        nonce="fixed-nonce-001",
    )
    assert ali_params["Signature"]
    assert ali_params["Action"] == "QueryAccountBalance"

    tc_headers = build_tencent_tc3_headers(
        secret_id="AKIDtest123",
        secret_key="SKtest456",
        service="billing",
        host="billing.tencentcloudapi.com",
        action="DescribeAccountBalance",
        version="2018-07-09",
        timestamp=1765195200,
    )
    assert tc_headers["Authorization"].startswith(
        "TC3-HMAC-SHA256 Credential=AKIDtest123/2025-12-08/billing/tc3_request"
    )

    qs, volc_headers = build_volcengine_sigv4_headers(
        access_key="AKLTtest",
        secret_key="SKvolctest",
        host="billing.volcengineapi.com",
        region="cn-north-1",
        service="billing",
        action="QueryBalanceAcct",
        version="2022-01-01",
        now_utc=datetime(2026, 12, 8, 12, 0, 0, tzinfo=UTC),
    )
    assert qs == "Action=QueryBalanceAcct&Version=2022-01-01"
    assert volc_headers["Authorization"].startswith(
        "HMAC-SHA256 Credential=AKLTtest/20261208/cn-north-1/billing/request"
    )


async def test_cloud_billing_adapters_aliyun_tencent_volcengine(mock_public_dns: None) -> None:
    """验证三大公有云财务适配器：千分位逗号清洗、腾讯云分转元与火山引擎余额解析。"""

    # 1. 阿里云 BSS（带千分位金额 '1,256.80'）
    def ali_handler(req: httpx.Request) -> httpx.Response:
        body_str = req.content.decode("utf-8")
        assert "Action=QueryAccountBalance" in body_str
        assert "Signature=" in body_str
        return httpx.Response(
            200,
            json={
                "Code": "200",
                "Success": True,
                "Data": {
                    "AvailableAmount": "1,256.80",
                    "AvailableCashAmount": "1,200.00",
                    "Currency": "CNY",
                },
            },
        )

    ali = get_probe_adapter("aliyun_billing", transport=httpx.MockTransport(ali_handler))
    res_ali = await ali.check(ProbeContext(probe_type="aliyun_billing", secret="LTAI_DEMO:SECRET_DEMO"))
    assert res_ali.status == "ok"
    assert res_ali.value == Decimal("1256.8000")
    assert res_ali.meta["cash_balance"] == "1200.00"

    # 2. 腾讯云 Billing（RealBalance 单位为分：35860 -> 358.60 元）
    def tc_handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["X-TC-Action"] == "DescribeAccountBalance"
        return httpx.Response(
            200,
            json={"Response": {"RealBalance": 35860, "CashAccountBalance": 30000}},
        )

    tc = get_probe_adapter("tencent_billing", transport=httpx.MockTransport(tc_handler))
    res_tc = await tc.check(ProbeContext(probe_type="tencent_billing", secret="AKID_DEMO:SK_DEMO"))
    assert res_tc.status == "ok"
    assert res_tc.value == Decimal("358.6000")
    assert res_tc.meta["cash_balance"] == "300.00"

    # 3. 火山引擎 Billing
    def volc_handler(req: httpx.Request) -> httpx.Response:
        assert "Action=QueryBalanceAcct" in str(req.url)
        return httpx.Response(
            200,
            json={"ResponseMetadata": {"Action": "QueryBalanceAcct"}, "Result": {"AvailableBalance": "89.35"}},
        )

    volc = get_probe_adapter("volcengine_billing", transport=httpx.MockTransport(volc_handler))
    res_volc = await volc.check(ProbeContext(probe_type="volcengine_billing", secret="AKLT_DEMO:SK_VOLC"))
    assert res_volc.status == "ok"
    assert res_volc.value == Decimal("89.3500")


async def test_coding_quota_adapters_local_cli_and_manual_tokens(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mock_public_dns: None,
) -> None:
    """验证 Claude Code / Copilot / Cursor / Codex 四大编程配额驱动及本地授权只读读取。"""
    # 构造隔离临时用户目录下的 Claude Code、Codex 与 Cursor state.vscdb 凭证文件
    claude_dir = tmp_path / ".claude"
    claude_dir.mkdir()
    (claude_dir / ".credentials.json").write_text(
        json.dumps({"claudeAiOauth": {"accessToken": "claude-local-oauth-tok"}}),
        encoding="utf-8",
    )

    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    (codex_dir / "auth.json").write_text(
        json.dumps({"tokens": {"access_token": "codex-local-jwt"}}),
        encoding="utf-8",
    )

    cursor_db = tmp_path / "state.vscdb"
    conn = sqlite3.connect(cursor_db)
    conn.execute("CREATE TABLE ItemTable (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT INTO ItemTable (key, value) VALUES ('cursorAuth/accessToken', 'cursor-sqlite-jwt')")
    conn.commit()
    conn.close()

    monkeypatch.setattr(
        coding_mod,
        "read_local_claude_oauth_token",
        lambda: coding_mod.read_local_claude_oauth_token.__wrapped__(tmp_path)  # type: ignore[attr-defined]
        if hasattr(coding_mod.read_local_claude_oauth_token, "__wrapped__")
        else "claude-local-oauth-tok",
    )
    assert coding_mod.read_local_codex_oauth_token(tmp_path) == "codex-local-jwt"
    assert coding_mod.read_local_cursor_access_token(cursor_db) == "cursor-sqlite-jwt"

    # 1. Claude Code（本机 CLI 授权读取，5h 用了 78% -> 剩 22%，7d 用了 40% -> 剩 60%，瓶颈取 22%）
    def claude_handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["Authorization"] == "Bearer claude-local-oauth-tok"
        return httpx.Response(
            200,
            json={
                "five_hour": {"utilization": 78.0, "resets_at": "2026-12-08T18:00:00Z"},
                "seven_day": {"utilization": 40.0, "resets_at": "2026-12-12T00:00:00Z"},
            },
        )

    claude = get_probe_adapter("claude_code", transport=httpx.MockTransport(claude_handler))
    res_claude = await claude.check(
        ProbeContext(probe_type="claude_code", ext_config={"use_local_cli_auth": "true"})
    )
    assert res_claude.status == "ok"
    assert res_claude.currency == "PCT"
    assert res_claude.value == Decimal("22.0000")
    assert res_claude.meta["five_hour_remaining_pct"] == "22.00"
    assert res_claude.meta["weekly_remaining_pct"] == "60.00"

    # 2. GitHub Copilot（300 次高级请求剩 45 次 -> 15%）
    def copilot_handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["Authorization"] == "token ghu_copilot_demo"
        return httpx.Response(
            200,
            json={
                "copilot_plan": "individual_pro",
                "quota_reset_date": "2027-01-01",
                "quota_snapshots": {
                    "premium_interactions": {"entitlement": 300, "remaining": 45, "percent_remaining": 15.0}
                },
            },
        )

    copilot = get_probe_adapter("github_copilot", transport=httpx.MockTransport(copilot_handler))
    res_cp = await copilot.check(ProbeContext(probe_type="github_copilot", secret="ghu_copilot_demo"))
    assert res_cp.status == "ok"
    assert res_cp.value == Decimal("15.0000")
    assert "45 / 总计 300" in res_cp.meta["quota_summary"]

    # 3. Cursor Pro（500 次用了 350 次 -> 剩 30%）
    def cursor_handler(req: httpx.Request) -> httpx.Response:
        assert "WorkosCursorSessionToken=" in req.headers["Cookie"]
        return httpx.Response(
            200,
            json={"gpt-4": {"numRequests": 350, "maxRequestUsage": 500}},
        )

    cursor = get_probe_adapter("cursor_quota", transport=httpx.MockTransport(cursor_handler))
    res_cur = await cursor.check(
        ProbeContext(probe_type="cursor_quota", secret="user_01ABC::eyJhbGciOiJIUzI1NiJ9")
    )
    assert res_cur.status == "ok"
    assert res_cur.value == Decimal("30.0000")

    # 4. Codex CLI（primary_window 已用 85% -> 剩 15%）
    def codex_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "plan_type": "pro",
                "rate_limit": {
                    "primary_window": {"used_percent": 85, "reset_at": "2026-12-08T20:00:00Z"},
                    "secondary_window": {"used_percent": 25},
                },
            },
        )

    codex = get_probe_adapter("codex_cli", transport=httpx.MockTransport(codex_handler))
    res_codex = await codex.check(ProbeContext(probe_type="codex_cli", secret="codex-jwt"))
    assert res_codex.status == "ok"
    assert res_codex.value == Decimal("15.0000")


async def test_probe_catalog_endpoint_and_quota_low_alert_integration(
    init_schema: None,
    mock_public_dns: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """集成测试：`GET /api/v1/probes/catalog` 返回全量动态模板，创建 `quota` 模式探针低于阈值触发预警信号。"""
    app = create_app()
    captured_signals: list[ProbeAlertSignal] = []

    async def _capture_hook(_session: object, signals: list[ProbeAlertSignal]) -> None:
        captured_signals.extend(signals)

    register_probe_alert_hook(_capture_hook)

    def fake_copilot_transport(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "copilot_plan": "pro",
                "quota_snapshots": {
                    "premium_interactions": {"entitlement": 300, "remaining": 24, "percent_remaining": 8.0}
                },
            },
        )

    orig_get_adapter = probe_service.get_probe_adapter
    monkeypatch.setattr(
        probe_service,
        "get_probe_adapter",
        lambda ptype: orig_get_adapter(ptype, transport=httpx.MockTransport(fake_copilot_transport)),
    )

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            cat_resp = await client.get("/api/v1/probes/catalog")
            assert cat_resp.status_code == 200
            catalog_list = cat_resp.json()
            assert len(catalog_list) >= 21
            ali_entry = next(x for x in catalog_list if x["probe_type"] == "aliyun_billing")
            assert ali_entry["dual_ak_sk"] is True
            custom_entry = next(x for x in catalog_list if x["probe_type"] == "custom_json")
            assert any(f["key"] == "custom_value_path" for f in custom_entry["ext_fields"])

            create_resp = await client.post(
                "/api/v1/probes",
                json={
                    "name": "Copilot 高级额度",
                    "probe_type": "github_copilot",
                    "secret": "ghu_secret_token_999",
                    "threshold_value": 15,
                    "ext_config": {"use_local_cli_auth": "false"},
                },
            )
            assert create_resp.status_code == 201
            created = create_resp.json()
            assert created["mode"] == "quota"
            assert created["currency"] == "PCT"
            assert created["last_value"] == 8.0
            assert created["last_status"] == "warning"
            assert "encrypted_secret" not in created

            quota_list_resp = await client.get("/api/v1/probes?mode=quota")
            assert quota_list_resp.status_code == 200
            assert len(quota_list_resp.json()) == 1

        assert len(captured_signals) == 1
        assert captured_signals[0].event_type == "low_balance"
        assert "8.0%" in captured_signals[0].content
    finally:
        register_probe_alert_hook(None)

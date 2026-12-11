"""M3.1 八类资产探针协议适配器、OneAPI 双模式、过期 TLS 负天数与强制 SSRF 防护单元测试。"""

from __future__ import annotations

import asyncio
import json
import ssl
import tempfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app.core.exceptions import AppException, ErrorCode, SSRFBlockedError
from app.services import probes as probes_pkg
from app.services.probes import (
    ProbeContext,
    extract_registrable_domain,
    get_probe_adapter,
    get_probe_capabilities,
    list_supported_probe_types,
)
from app.services.probes import base as probe_base


@pytest.fixture
def mock_public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """将测试中合法公网域名的 SSRF 门禁解析指向受控公网文档测试 IP（93.184.216.34），实现纯离线确定性单测。"""
    original_validate = probe_base.validate_target_ssrf

    async def _fake_validate_target_ssrf(
        url_or_host: str,
        *,
        allow_local: bool = False,
        default_port: int = 443,
        field: str = "target",
    ) -> tuple[str, int, list[str]]:
        raw = url_or_host.strip().lower()
        # 凡是回环、内网、元数据、非法协议一律走真实 SSRF 拦截器验证拦截效果
        if any(
            token in raw
            for token in (
                "127.",
                "localhost",
                "::1",
                "10.",
                "192.168.",
                "172.16.",
                "169.254.",
                "100.64.",
                "file:",
                "ftp:",
                "gopher:",
                ".local",
            )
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

    monkeypatch.setattr(probe_base, "validate_target_ssrf", _fake_validate_target_ssrf)


def _generate_der_and_pem_cert(
    *,
    common_name: str,
    issuer_org: str,
    not_before: datetime,
    not_after: datetime,
    self_signed: bool = True,
) -> tuple[bytes, bytes, bytes]:
    """动态生成指定有效期的 RSA X.509 证书（返回 DER 字节、PEM 证书字节、PEM 私钥字节）。"""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, issuer_org if self_signed else "PingVault Leaf"),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ]
    )
    issuer = (
        subject
        if self_signed
        else x509.Name(
            [
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, issuer_org),
                x509.NameAttribute(NameOID.COMMON_NAME, f"{issuer_org} Root CA"),
            ]
        )
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .sign(key, hashes.SHA256())
    )
    der_bytes = cert.public_bytes(serialization.Encoding.DER)
    pem_cert = cert.public_bytes(serialization.Encoding.PEM)
    pem_key = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )
    return der_bytes, pem_cert, pem_key


def test_registry_supports_all_eight_probe_types() -> None:
    """验证注册表完整保留原有 8 类核心探针位于前 8 项，同时纳管 V2 全生态扩展模板。"""
    supported = list_supported_probe_types()
    assert supported[:8] == (
        "deepseek",
        "openrouter",
        "siliconflow",
        "oneapi",
        "openai",
        "anthropic",
        "rdap",
        "ssl",
    )
    assert len(supported) >= 21
    for expected_new in (
        "moonshot",
        "zhipu",
        "litellm",
        "aliyun_billing",
        "tencent_billing",
        "volcengine_billing",
        "claude_code",
        "github_copilot",
        "cursor_quota",
        "codex_cli",
        "custom_json",
    ):
        assert expected_new in supported

    assert get_probe_capabilities("deepseek").mode == "balance"
    assert get_probe_capabilities("openai").mode == "usage"
    assert get_probe_capabilities("claude_code").mode == "quota"
    assert get_probe_capabilities("claude_code").default_currency == "PCT"
    assert get_probe_capabilities("rdap").default_currency == "DAYS"

    with pytest.raises(AppException) as exc_info:
        get_probe_adapter("unknown_vendor")
    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert exc_info.value.status_code == 422


async def test_mode_a_deepseek_prefers_cny_and_records_split_balances(mock_public_dns: None) -> None:
    """DeepSeek：同时存在 USD 与 CNY 时优先取 CNY，并写入 topped_up_balance / granted_balance。"""

    def handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "https://api.deepseek.com/user/balance"
        assert req.headers["Authorization"] == "Bearer sk-deepseek-test-123456"
        return httpx.Response(
            200,
            json={
                "is_available": True,
                "balance_infos": [
                    {
                        "currency": "USD",
                        "total_balance": "2.00",
                        "granted_balance": "0.00",
                        "topped_up_balance": "2.00",
                    },
                    {
                        "currency": "CNY",
                        "total_balance": "42.35",
                        "granted_balance": "10.00",
                        "topped_up_balance": "32.35",
                    },
                ],
            },
        )

    adapter = get_probe_adapter("deepseek", transport=httpx.MockTransport(handler))
    res = await adapter.check(ProbeContext(probe_type="deepseek", secret="sk-deepseek-test-123456"))

    assert res.status == "ok"
    assert res.currency == "CNY"
    assert res.balance_type == "official"
    assert res.value == Decimal("42.3500")
    assert res.meta["topped_up_balance"] == "32.35"
    assert res.meta["granted_balance"] == "10.00"


async def test_mode_a_openrouter_computes_remaining_credits(mock_public_dns: None) -> None:
    """OpenRouter：精确计算 total_credits - total_usage 并保留两位展示元数据。"""

    def handler(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "https://openrouter.ai/api/v1/credits"
        return httpx.Response(
            200,
            json={"data": {"total_credits": 50.0, "total_usage": 31.5475}},
        )

    adapter = get_probe_adapter("openrouter", transport=httpx.MockTransport(handler))
    res = await adapter.check(ProbeContext(probe_type="openrouter", secret="sk-or-v1-testkey999"))

    assert res.status == "ok"
    assert res.currency == "USD"
    assert res.value == Decimal("18.4525")
    assert res.meta == {"total_credits": "50.00", "total_usage": "31.55"}


async def test_mode_a_siliconflow_default_cn_and_global_override(mock_public_dns: None) -> None:
    """SiliconFlow：默认国内站 api.siliconflow.cn，同时支持 target 覆盖国际站并记录充赠余额。"""
    seen_urls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_urls.append(str(req.url))
        return httpx.Response(
            200,
            json={
                "code": 20000,
                "status": True,
                "data": {
                    "id": "u_1",
                    "balance": "14.00",
                    "chargeBalance": "50.50",
                    "totalBalance": "64.50",
                },
            },
        )

    adapter = get_probe_adapter("siliconflow", transport=httpx.MockTransport(handler))
    res_cn = await adapter.check(ProbeContext(probe_type="siliconflow", secret="sk-sf-cn-key12345"))
    res_global = await adapter.check(
        ProbeContext(
            probe_type="siliconflow",
            target="https://api.siliconflow.com",
            secret="sk-sf-global-key12345",
            currency="USD",
        )
    )

    assert seen_urls == [
        "https://api.siliconflow.cn/v1/user/info",
        "https://api.siliconflow.com/v1/user/info",
    ]
    assert res_cn.status == "ok"
    assert res_cn.value == Decimal("64.5000")
    assert res_cn.meta["chargeBalance"] == "50.50"
    assert res_cn.meta["giftBalance"] == "14.00"
    assert res_global.currency == "USD"


async def test_mode_a_oneapi_dual_modes(mock_public_dns: None) -> None:
    """OneAPI / NewAPI 双模式（附录 D-01）：未填 user_id 走 billing 兼容端点，填写则带 New-Api-User 走 /api/user/self。"""

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path == "/v1/dashboard/billing/subscription":
            return httpx.Response(200, json={"hard_limit_usd": 100.0})
        if path == "/v1/dashboard/billing/usage":
            # total_usage 为美分：2450 cents = $24.50 -> 剩余 $75.50
            return httpx.Response(200, json={"total_usage": 2450.0})
        if path == "/api/user/self":
            assert req.headers.get("New-Api-User") == "1024"
            # quota = 12,500,000 / 500,000 = 25.0000
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {
                        "id": 1024,
                        "username": "hou_dev",
                        "quota": 12500000,
                        "used_quota": 3000000,
                    },
                },
            )
        return httpx.Response(404)

    adapter = get_probe_adapter("oneapi", transport=httpx.MockTransport(handler))

    # 模式①：未填 oneapi_user_id
    res_token = await adapter.check(
        ProbeContext(
            probe_type="oneapi",
            target="https://relay.example.com/v1",
            secret="sk-oneapi-token-abc12345",
            currency="USD",
            ext_config={"oneapi_user_id": ""},
        )
    )
    assert res_token.status == "ok"
    assert res_token.value == Decimal("75.5000")
    assert res_token.meta["oneapi_mode"] == "billing_token"

    # 模式②：填写 oneapi_user_id
    res_wallet = await adapter.check(
        ProbeContext(
            probe_type="oneapi",
            target="https://relay.example.com",
            secret="newapi-access-token-xyz98765",
            currency="CNY",
            ext_config={"oneapi_user_id": "1024"},
        )
    )
    assert res_wallet.status == "ok"
    assert res_wallet.currency == "CNY"
    assert res_wallet.value == Decimal("25.0000")
    assert res_wallet.meta["oneapi_mode"] == "user_self"
    assert res_wallet.meta["used_balance"] == "6.00"


async def test_mode_b_openai_sums_monthly_buckets_and_403_admin_key_hint(mock_public_dns: None) -> None:
    """OpenAI Mode B：累加当月多个日 bucket 金额；若普通 Key 返回 403 则明确提示需 sk-admin-。"""

    def ok_handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/v1/organization/costs"
        assert "start_time=" in str(req.url)
        return httpx.Response(
            200,
            json={
                "object": "page",
                "has_more": False,
                "data": [
                    {"results": [{"amount": {"value": 12.34, "currency": "usd"}}]},
                    {
                        "results": [
                            {"amount": {"value": "5.66", "currency": "usd"}},
                            {"amount": {"value": 2.05, "currency": "usd"}},
                        ]
                    },
                ],
            },
        )

    adapter_ok = get_probe_adapter("openai", transport=httpx.MockTransport(ok_handler))
    res_ok = await adapter_ok.check(ProbeContext(probe_type="openai", secret="sk-admin-valid12345678"))
    assert res_ok.status == "ok"
    assert res_ok.balance_type == "usage_only"
    assert res_ok.value == Decimal("20.0500")

    def forbidden_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"error": {"message": "Insufficient permissions for organization costs"}},
        )

    adapter_403 = get_probe_adapter("openai", transport=httpx.MockTransport(forbidden_handler))
    res_403 = await adapter_403.check(ProbeContext(probe_type="openai", secret="sk-proj-normal12345678"))
    assert res_403.status == "error"
    assert res_403.error_message is not None
    assert "sk-admin-" in res_403.error_message


async def test_mode_b_anthropic_converts_cents_to_usd_and_401_admin_hint(mock_public_dns: None) -> None:
    """Anthropic Mode B：校验 x-api-key / anthropic-version 头，执行美分->美元换算，401/403 提示 sk-ant-admin。"""

    def ok_handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/v1/organizations/cost_report"
        assert req.headers["x-api-key"] == "sk-ant-admin01-testkey"
        assert req.headers["anthropic-version"] == "2023-06-01"
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "starting_at": "2026-12-01T00:00:00Z",
                        "results": [
                            {"amount": "1250.5", "currency": "USD"},  # 1250.5 cents = $12.505
                            {"amount": "349.5", "currency": "USD"},   # 349.5 cents  = $3.495
                        ],
                    }
                ],
                "has_more": False,
            },
        )

    adapter_ok = get_probe_adapter("anthropic", transport=httpx.MockTransport(ok_handler))
    res_ok = await adapter_ok.check(ProbeContext(probe_type="anthropic", secret="sk-ant-admin01-testkey"))
    assert res_ok.status == "ok"
    assert res_ok.value == Decimal("16.0000")

    def unauth_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "admin api key required"}})

    adapter_401 = get_probe_adapter("anthropic", transport=httpx.MockTransport(unauth_handler))
    res_401 = await adapter_401.check(ProbeContext(probe_type="anthropic", secret="sk-ant-api03-normal"))
    assert res_401.status == "error"
    assert res_401.error_message is not None
    assert "sk-ant-admin" in res_401.error_message
    # 验证真实 sk-ant-admin01-xxx 密钥仍会被日志脱敏器彻底擦除
    from app.core.logging import scrub_sensitive_text

    assert scrub_sensitive_text("leak sk-ant-admin01-secret999") == "leak [REDACTED]"


async def test_infra_rdap_extracts_root_domain_uses_iana_bootstrap_and_handles_expiry(
    mock_public_dns: None,
    isolated_env: Path,
) -> None:
    """RDAP：剥离 URL 子域/路径提取注册根域名，缓存 IANA dns.json，并正确计算剩余正/负天数。"""
    assert extract_registrable_domain("blog.pingvault.dev") == "pingvault.dev"
    assert extract_registrable_domain("api.service.example.co.uk") == "example.co.uk"

    future_exp = (datetime.now(UTC) + timedelta(days=120, hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url == "https://data.iana.org/rdap/dns.json":
            return httpx.Response(
                200,
                json={
                    "version": "1.0",
                    "services": [
                        [["dev", "app"], ["https://pubapi.registry.google/rdap/"]],
                    ],
                },
            )
        if url == "https://pubapi.registry.google/rdap/domain/pingvault.dev":
            return httpx.Response(
                200,
                json={
                    "ldhName": "pingvault.dev",
                    "events": [
                        {"eventAction": "registration", "eventDate": "2024-08-19T00:00:00Z"},
                        {"eventAction": "expiration", "eventDate": future_exp},
                    ],
                    "entities": [
                        {
                            "roles": ["registrar"],
                            "vcardArray": ["vcard", [["fn", {}, "text", "Cloudflare, Inc."]]],
                        }
                    ],
                },
            )
        return httpx.Response(404)

    adapter = get_probe_adapter("rdap", transport=httpx.MockTransport(handler))
    res = await adapter.check(
        ProbeContext(probe_type="rdap", target="https://blog.pingvault.dev/docs/getting-started")
    )

    assert res.status == "ok"
    assert res.currency == "DAYS"
    assert res.value == Decimal("120")
    assert res.meta["root_domain"] == "pingvault.dev"
    assert res.meta["registrar"] == "Cloudflare, Inc."
    # 验证 IANA Bootstrap 已缓存至隔离的 data/iana_rdap_dns.json
    cache_file = isolated_env / "iana_rdap_dns.json"
    assert cache_file.is_file()
    cached_json = json.loads(cache_file.read_text(encoding="utf-8"))
    assert cached_json["version"] == "1.0"


async def test_infra_ssl_real_tls_handshake_captures_negative_days_on_expired_self_signed_cert(
    mock_public_dns: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SSL 核心防退化红线测试：

    启动真实异步本地 TLS Server 挂载一张【自签名 + 已过期 3 天】的 X.509 证书，
    验证 SSLCertAdapter 通过 SSLContext(CERT_NONE) + cryptography.x509 握手后，
    绝不因证书过期/自签名抛握手异常丢失日期，而是精确返回 value = -3 且 status = 'error'！
    """
    now = datetime.now(UTC)
    # 构造在 2 天 12 小时前过期的证书 -> floor(-2.5) == -3 天
    _, pem_cert, pem_key = _generate_der_and_pem_cert(
        common_name="expired.example.com",
        issuer_org="Let's Encrypt Expired Test",
        not_before=now - timedelta(days=93),
        not_after=now - timedelta(days=2, hours=12),
        self_signed=True,
    )

    with (
        tempfile.NamedTemporaryFile(suffix=".pem", delete=False) as cert_f,
        tempfile.NamedTemporaryFile(suffix=".key", delete=False) as key_f,
    ):
        cert_f.write(pem_cert)
        key_f.write(pem_key)
        cert_path = Path(cert_f.name)
        key_path = Path(key_f.name)

    server_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ssl.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))

    async def _noop_client_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await asyncio.sleep(0.05)
        finally:
            writer.close()

    server = await asyncio.start_server(
        _noop_client_handler,
        host="127.0.0.1",
        port=0,
        ssl=server_ssl,
    )
    bound_port = server.sockets[0].getsockname()[1]

    # 将 asyncio.open_connection 重定向至刚刚启动的本地测试 TLS Server，同时保留 server_hostname 校验
    real_open_connection = asyncio.open_connection
    captured_sni: list[str] = []

    async def _redirect_to_local_tls_server(
        host: str | None = None,
        port: int | str | None = None,
        **kwargs: Any,
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        captured_sni.append(str(kwargs.get("server_hostname") or ""))
        return await real_open_connection(host="127.0.0.1", port=bound_port, **kwargs)

    monkeypatch.setattr(probes_pkg.infra_adapters.asyncio, "open_connection", _redirect_to_local_tls_server)

    try:
        adapter = get_probe_adapter("ssl")
        res = await adapter.check(ProbeContext(probe_type="ssl", target="expired.example.com"))
    finally:
        server.close()
        await server.wait_closed()
        cert_path.unlink(missing_ok=True)
        key_path.unlink(missing_ok=True)

    assert captured_sni == ["expired.example.com"]
    assert res.status == "error"
    assert res.value == Decimal("-3")
    assert res.currency == "DAYS"
    assert res.meta["issuer"] == "Let's Encrypt Expired Test"
    assert res.meta["is_self_signed"] is True
    assert res.error_message is not None
    assert "-3" in res.error_message


@pytest.mark.parametrize(
    ("probe_type", "forbidden_target"),
    [
        ("oneapi", "http://127.0.0.1:3000"),
        ("siliconflow", "http://169.254.169.254/latest/meta-data"),
        ("rdap", "http://192.168.1.1"),
        ("ssl", "127.0.0.1:443"),
        ("ssl", "localhost"),
        ("ssl", "file:///etc/passwd"),
    ],
)
async def test_all_custom_target_adapters_enforce_ssrf_block(
    probe_type: str,
    forbidden_target: str,
) -> None:
    """强制安全门禁测试：任意探针指向 127.0.0.1、内网、云元数据或 file:// 协议均立即抛出 SSRFBlockedError。"""
    adapter = get_probe_adapter(probe_type)
    with pytest.raises(SSRFBlockedError) as exc_info:
        await adapter.check(
            ProbeContext(
                probe_type=probe_type,
                target=forbidden_target,
                secret="sk-dummy-secret-key-123456",
            )
        )
    assert exc_info.value.code == ErrorCode.SSRF_BLOCKED
    assert exc_info.value.status_code == 400

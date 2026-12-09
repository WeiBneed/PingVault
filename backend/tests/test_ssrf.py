from __future__ import annotations

import socket
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import ErrorCode, SSRFBlockedError
from app.core.ssrf import validate_target_ssrf


@pytest.mark.parametrize(
    "blocked_target",
    [
        "127.0.0.1",
        "http://127.0.0.1:8080/v1/models",
        "localhost",
        "http://localhost:11434/v1",
        "[::1]",
        "http://[::1]:8000/",
        "::1",
        "10.0.0.1",
        "172.16.0.5",
        "192.168.1.1",
        "169.254.169.254",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "ftp://example.com/resource",
        "0.0.0.0",
        "100.64.1.10",
    ],
)
async def test_ssrf_blocks_private_loopback_metadata_and_bad_schemes(blocked_target: str) -> None:
    with pytest.raises(SSRFBlockedError) as exc_info:
        await validate_target_ssrf(blocked_target)
    assert exc_info.value.code == ErrorCode.SSRF_BLOCKED
    assert exc_info.value.status_code == 400


async def test_ssrf_blocks_dns_rebinding_to_private_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    loop = __import__("asyncio").get_running_loop()
    fake_addrinfo = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.10.25", 443)),
    ]
    monkeypatch.setattr(loop, "getaddrinfo", AsyncMock(return_value=fake_addrinfo))

    with pytest.raises(SSRFBlockedError):
        await validate_target_ssrf("evil-rebind.example.com")


async def test_ssrf_allows_public_domain(monkeypatch: pytest.MonkeyPatch) -> None:
    loop = __import__("asyncio").get_running_loop()
    fake_addrinfo = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
    ]
    monkeypatch.setattr(loop, "getaddrinfo", AsyncMock(return_value=fake_addrinfo))

    host, port, ips = await validate_target_ssrf("https://api.deepseek.com/user/balance")
    assert host == "api.deepseek.com"
    assert port == 443
    assert ips == ["93.184.216.34"]


async def test_ssrf_allow_local_only_when_explicitly_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Loopback IP literal allowed when allow_local=True
    host, port, ips = await validate_target_ssrf(
        "http://127.0.0.1:11434/v1",
        allow_local=True,
    )
    assert host == "127.0.0.1"
    assert port == 11434
    assert ips == ["127.0.0.1"]

    # Localhost hostname allowed when allow_local=True
    loop = __import__("asyncio").get_running_loop()
    monkeypatch.setattr(
        loop,
        "getaddrinfo",
        AsyncMock(return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 11434))]),
    )
    l_host, l_port, l_ips = await validate_target_ssrf(
        "http://localhost:11434/v1",
        allow_local=True,
    )
    assert l_host == "localhost"
    assert l_port == 11434
    assert l_ips == ["127.0.0.1"]

    # Cloud metadata & file:// MUST still be blocked even when allow_local=True
    with pytest.raises(SSRFBlockedError):
        await validate_target_ssrf("http://169.254.169.254/latest/meta-data/", allow_local=True)

    with pytest.raises(SSRFBlockedError):
        await validate_target_ssrf("file:///etc/passwd", allow_local=True)


async def test_ssrf_allows_proxy_fake_ip_for_public_domains_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """兼容桌面代理 TUN Fake-IP（198.18.0.0/15）：公网域名解析命中时放行，直接输入裸 IP 仍拦截。"""
    loop = __import__("asyncio").get_running_loop()
    monkeypatch.setattr(
        loop,
        "getaddrinfo",
        AsyncMock(return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.18.0.23", 443))]),
    )
    host, port, ips = await validate_target_ssrf("https://api.deepseek.com/user/balance")
    assert host == "api.deepseek.com"
    assert port == 443
    assert ips == ["198.18.0.23"]

    with pytest.raises(SSRFBlockedError):
        await validate_target_ssrf("http://198.18.0.23/user/balance")

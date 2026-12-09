"""SSRF（服务端请求伪造）异步防护器：校验协议白名单、解析 DNS 并拦截内网/回环/云元数据地址。"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

from app.core.exceptions import SSRFBlockedError

# 运营商级 NAT 私有地址段（RFC 6598）
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
# 本地桌面代理软件（Clash / Mihomo / sing-box / Surge TUN 模式）使用的 RFC 2544 Fake-IP 虚拟网段
_PROXY_FAKE_IP_NETWORK = ipaddress.ip_network("198.18.0.0/15")
_LOCAL_HOSTNAMES = frozenset({"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"})
_ALLOWED_SCHEMES = frozenset({"http", "https"})


def _normalize_ip(raw_ip: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """解析 IP 字符串，并将 IPv4-mapped IPv6（如 ::ffff:127.0.0.1）还原为底层 IPv4 地址校验。"""
    cleaned = raw_ip.split("%", 1)[0]
    addr = ipaddress.ip_address(cleaned)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def _check_ip_allowed(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_local: bool,
    field: str,
    allow_proxy_fake_ip: bool = False,
) -> None:
    """校验单个解析出的 IP 是否安全。

    注意：
    - 即使显式开启 allow_local=True（仅供本地 Ollama 视觉模型豁免），
      云厂商元数据地址（169.254.169.254 等链路本地段）、多播与未指定地址依然永久拦截；
    - 当 `allow_proxy_fake_ip=True`（仅限公网域名经本机 DNS 解析时，不包含裸 IP 字面量）时，
      放行 RFC 2544 `198.18.0.0/15` 网段，兼容桌面端 Clash/Mihomo/sing-box TUN Fake-IP 代理模式。
    """
    if ip_obj.is_link_local:
        raise SSRFBlockedError(
            f"出于安全限制，禁止访问链路本地或云元数据地址 ({ip_obj})",
            field=field,
        )
    if ip_obj.is_multicast or ip_obj.is_unspecified or ip_obj.is_reserved:
        raise SSRFBlockedError(
            f"出于安全限制，禁止访问保留或广播地址 ({ip_obj})",
            field=field,
        )

    if allow_local:
        return

    if (
        allow_proxy_fake_ip
        and isinstance(ip_obj, ipaddress.IPv4Address)
        and ip_obj in _PROXY_FAKE_IP_NETWORK
    ):
        return

    if ip_obj.is_loopback or ip_obj.is_private or (
        isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NETWORK
    ):
        raise SSRFBlockedError(
            f"出于安全限制，禁止探测本地回环或内网私有地址 ({ip_obj})",
            field=field,
        )


def _parse_host_and_port(
    url_or_host: str,
    default_port: int,
    field: str,
) -> tuple[str, int]:
    """从完整 URL 或裸域名（含 host:port 与 IPv6 字面量）中安全提取主机名与端口，拒绝危险协议。"""
    raw = url_or_host.strip()
    if not raw:
        raise SSRFBlockedError("目标地址不能为空", field=field)

    if "://" in raw:
        parsed = urlsplit(raw)
        scheme = parsed.scheme.lower()
        if scheme not in _ALLOWED_SCHEMES:
            raise SSRFBlockedError(
                f"出于安全限制，不支持的协议类型 ({scheme}://)，仅允许 http/https",
                field=field,
            )
        hostname = parsed.hostname
        try:
            port = parsed.port or (443 if scheme == "https" else 80)
        except ValueError as exc:
            raise SSRFBlockedError("目标端口格式不合法", field=field) from exc
    else:
        # 拦截无 '//' 的伪协议输入（如 file:/etc/passwd、javascript:...）
        first_colon = raw.find(":")
        if first_colon > 0 and not raw.startswith("["):
            prefix = raw[:first_colon].lower()
            rest = raw[first_colon + 1 :]
            if prefix in {"file", "javascript", "data", "ftp", "gopher", "dict", "ldap"}:
                raise SSRFBlockedError(
                    f"出于安全限制，不支持的协议类型 ({prefix}:)",
                    field=field,
                )
            if not rest.isdigit() and ":" not in rest:
                raise SSRFBlockedError(
                    f"出于安全限制，目标地址格式或协议不合法 ({raw})",
                    field=field,
                )

        # 裸 IPv6 字面量（如 ::1）需补齐方括号后再交由 urlsplit 解析
        candidate = raw.split("/", 1)[0]
        if candidate.count(":") >= 2 and not candidate.startswith("["):
            candidate = f"[{candidate}]"

        parsed = urlsplit(f"//{candidate}")
        hostname = parsed.hostname
        try:
            port = parsed.port or default_port
        except ValueError as exc:
            raise SSRFBlockedError("目标端口格式不合法", field=field) from exc

    if not hostname:
        raise SSRFBlockedError("无法解析目标主机名", field=field)

    if not (1 <= port <= 65535):
        raise SSRFBlockedError("目标端口超出合法范围 (1-65535)", field=field)

    return hostname.rstrip(".").lower(), port


async def validate_target_ssrf(
    url_or_host: str,
    *,
    allow_local: bool = False,
    default_port: int = 443,
    field: str = "target",
) -> tuple[str, int, list[str]]:
    """发起外部探测请求前的统一安全门禁：异步解析全部 A/AAAA 记录并逐一拦截私有网段与 DNS 重绑定。"""
    hostname, port = _parse_host_and_port(url_or_host, default_port=default_port, field=field)

    if not allow_local and (
        hostname in _LOCAL_HOSTNAMES
        or hostname.endswith(".localhost")
        or hostname.endswith(".local")
    ):
        raise SSRFBlockedError(
            f"出于安全限制，禁止探测本地回环或内网主机 ({hostname})",
            field=field,
        )

    # IP 字面量走直接校验快路径，无需依赖外部 DNS 服务
    try:
        literal_ip = _normalize_ip(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        _check_ip_allowed(literal_ip, allow_local=allow_local, field=field)
        return hostname, port, [str(literal_ip)]

    loop = asyncio.get_running_loop()
    try:
        addr_infos = await loop.getaddrinfo(
            hostname,
            port,
            family=socket.AF_UNSPEC,
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise SSRFBlockedError(f"无法解析目标域名 DNS ({hostname})", field=field) from exc

    if not addr_infos:
        raise SSRFBlockedError(f"目标域名无有效 DNS 记录 ({hostname})", field=field)

    resolved_ips: list[str] = []
    for info in addr_infos:
        sockaddr = info[4]
        raw_ip = str(sockaddr[0])
        ip_obj = _normalize_ip(raw_ip)
        _check_ip_allowed(
            ip_obj,
            allow_local=allow_local,
            field=field,
            allow_proxy_fake_ip=True,
        )
        ip_str = str(ip_obj)
        if ip_str not in resolved_ips:
            resolved_ips.append(ip_str)

    return hostname, port, resolved_ips

"""基础设施到期探针适配器：RDAP 域名到期（含 IANA Bootstrap 本地缓存/离线兜底）与异步非阻塞 TLS 证书探测（工程规范 §12.1）。"""

from __future__ import annotations

import asyncio
import json
import math
import ssl
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.x509.oid import NameOID

from app.core.config import get_settings
from app.core.exceptions import ErrorCode
from app.services.probes.base import (
    ProbeContext,
    ProbeResult,
    ProviderAdapter,
    ProviderCapabilities,
)

IANA_BOOTSTRAP_URL = "https://data.iana.org/rdap/dns.json"
BOOTSTRAP_CACHE_TTL_SEC = 7 * 24 * 3600  # 7 天本地文件缓存

# 常见二级公共后缀（Multi-part Public Suffixes），确保 app.example.co.uk -> example.co.uk
_MULTI_PART_SUFFIXES: frozenset[str] = frozenset(
    {
        "com.cn",
        "net.cn",
        "org.cn",
        "gov.cn",
        "edu.cn",
        "ac.cn",
        "co.uk",
        "org.uk",
        "ac.uk",
        "gov.uk",
        "co.jp",
        "ne.jp",
        "or.jp",
        "ac.jp",
        "com.hk",
        "org.hk",
        "edu.hk",
        "net.hk",
        "com.tw",
        "org.tw",
        "net.tw",
        "com.au",
        "net.au",
        "org.au",
        "com.sg",
        "co.kr",
        "com.br",
    }
)

# 离线静态高频 TLD RDAP 根服务器兜底表（即使 data.iana.org 不可达也能正常探测主流域名）
_FALLBACK_RDAP_SERVERS: dict[str, str] = {
    "com": "https://rdap.verisign.com/com/v1",
    "net": "https://rdap.verisign.com/net/v1",
    "org": "https://rdap.publicinterestregistry.org/rdap",
    "dev": "https://pubapi.registry.google/rdap",
    "app": "https://pubapi.registry.google/rdap",
    "page": "https://pubapi.registry.google/rdap",
    "xyz": "https://rdap.centralnic.com/xyz",
    "top": "https://rdap.zdnsgtld.com/top",
    "vip": "https://rdap.nic.vip",
    "club": "https://rdap.nic.club",
    "online": "https://rdap.centralnic.com/online",
    "site": "https://rdap.centralnic.com/site",
    "tech": "https://rdap.centralnic.com/tech",
    "store": "https://rdap.centralnic.com/store",
    "fun": "https://rdap.centralnic.com/fun",
    "icu": "https://rdap.centralnic.com/icu",
    "info": "https://rdap.afilias.net/rdap/info",
    "biz": "https://rdap.nic.biz",
    "me": "https://rdap.nic.me",
    "cc": "https://tld-rdap.verisign.com/cc/v1",
    "tv": "https://tld-rdap.verisign.com/tv/v1",
    "io": "https://rdap.identitydigital.services/rdap",
    "ai": "https://rdap.identitydigital.services/rdap",
    "co": "https://rdap.nic.co",
    "cloud": "https://rdap.registry.cloud/rdap",
    "cn": "https://rdap.conac.cn",
    "uk": "https://rdap.nominet.uk/uk",
}


def extract_registrable_domain(hostname: str) -> str:
    """从已通过 SSRF 语法解析的主机名中提取可注册根域名（如 `blog.pingvault.dev` -> `pingvault.dev`）。"""
    cleaned = hostname.strip().rstrip(".").lower()
    parts = [p for p in cleaned.split(".") if p]
    if len(parts) < 2:
        raise ValueError(f"无效的注册域名格式: `{hostname}`")

    # 支持 IDN 中文域名转 Punycode（ACE）
    ascii_parts = [p.encode("idna").decode("ascii") for p in parts]
    if len(ascii_parts) >= 3:
        tail_two = f"{ascii_parts[-2]}.{ascii_parts[-1]}"
        if tail_two in _MULTI_PART_SUFFIXES:
            return ".".join(ascii_parts[-3:])
    return ".".join(ascii_parts[-2:])


def _parse_iana_services_map(payload: dict[str, Any]) -> dict[str, str]:
    """将 IANA `dns.json` 的 `services` 二维结构解析为 `{tld: rdap_base_url}` 字典。"""
    mapping: dict[str, str] = {}
    services = payload.get("services")
    if not isinstance(services, list):
        return mapping

    for entry in services:
        if not isinstance(entry, list) or len(entry) < 2:
            continue
        tlds, urls = entry[0], entry[1]
        if not isinstance(tlds, list) or not isinstance(urls, list) or not urls:
            continue
        # 优先挑选 https:// 开头的官方 RDAP 服务器
        chosen_url = ""
        for candidate in urls:
            if isinstance(candidate, str) and candidate.lower().startswith("https://"):
                chosen_url = candidate.rstrip("/")
                break
        if not chosen_url and isinstance(urls[0], str):
            chosen_url = urls[0].rstrip("/")
        if not chosen_url:
            continue
        for tld in tlds:
            if isinstance(tld, str) and tld.strip():
                mapping[tld.strip().lower().lstrip(".")] = chosen_url
    return mapping


def parse_iso_datetime_utc(raw_date: str) -> datetime:
    """解析 RDAP `eventDate` ISO-8601 时间字符串并统一归一为带时区的 UTC `datetime`。"""
    cleaned = raw_date.strip()
    if cleaned.endswith("Z") or cleaned.endswith("z"):
        cleaned = f"{cleaned[:-1]}+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def compute_remaining_days(expires_at_utc: datetime, now_utc: datetime | None = None) -> int:
    """计算目标到期时间距离当前的整数剩余天数。

    规则：
    - 未到期（`delta_seconds > 0`）：使用 `math.floor` 保守取整（例如剩 `0.4` 天计为 `0` 天，提前暴露当日即将失效风险）；
    - 已过期（`delta_seconds <= 0`）：使用 `math.floor` 产出精确负天数（例如已过期 `2.3` 天返回 `-3` 天）。
    """
    ref = (now_utc or datetime.now(UTC)).astimezone(UTC)
    delta_days = (expires_at_utc.astimezone(UTC) - ref).total_seconds() / 86400.0
    return int(math.floor(delta_days))


def _extract_rdap_registrar_name(rdap_payload: dict[str, Any]) -> str:
    """尝试从 RDAP `entities`（vCard `jCard`）提取注册商可读名称。"""
    entities = rdap_payload.get("entities")
    if not isinstance(entities, list):
        return ""
    for ent in entities:
        if not isinstance(ent, dict):
            continue
        roles = ent.get("roles")
        if not isinstance(roles, list) or "registrar" not in [str(r).lower() for r in roles]:
            continue
        vcard = ent.get("vcardArray")
        if isinstance(vcard, list) and len(vcard) >= 2 and isinstance(vcard[1], list):
            for prop in vcard[1]:
                if isinstance(prop, list) and len(prop) >= 4 and str(prop[0]).lower() == "fn":
                    return str(prop[3]).strip()
        handle = ent.get("handle")
        if isinstance(handle, str) and handle.strip():
            return handle.strip()
    return ""


class RDAPDomainAdapter(ProviderAdapter):
    """RDAP 域名注册到期探针（工程规范 §12.1）。

    工作流：
    1. 剥离输入 URL 的协议/路径并先对用户输入的域名做 SSRF 校验（拦截 `127.0.0.1`、`localhost`、内网域名）；
    2. 提取可注册根域名（如 `blog.pingvault.dev` -> `pingvault.dev`），读取 `data/iana_rdap_dns.json` 本地缓存（过期或缺失则异步拉取刷新，断网自动降级内置静态映射表）；
    3. 对路由出的 RDAP 服务器再次做 SSRF 校验，请求 `GET {rdap_base}/domain/{root_domain}` 解析 `expiration` 事件计算距今天数。
    """

    capabilities = ProviderCapabilities(
        probe_type="rdap",
        mode="infra",
        balance_type="expiry_days",
        default_currency="DAYS",
        requires_secret=False,
        requires_target=True,
        default_interval_min=720,
    )

    def _cache_file_path(self) -> Path:
        settings = get_settings()
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        return settings.data_dir / "iana_rdap_dns.json"

    async def _resolve_rdap_base_for_tld(self, tld: str, timeout_sec: float) -> str:
        """查询指定 TLD 的权威 RDAP 服务器根路径（本地缓存优先 -> 在线 IANA Bootstrap -> 离线静态兜底）。"""
        cache_path = self._cache_file_path()
        now_ts = time.time()

        # 1. 若本地缓存存在且未超 7 天，直接命中本地 JSON
        if cache_path.is_file():
            try:
                stat = cache_path.stat()
                if now_ts - stat.st_mtime < BOOTSTRAP_CACHE_TTL_SEC:
                    cached_map = _parse_iana_services_map(json.loads(cache_path.read_text(encoding="utf-8")))
                    if tld in cached_map:
                        return cached_map[tld]
            except (OSError, ValueError):
                pass

        # 2. 尝试在线拉取 IANA Bootstrap 并持久化写入 data/iana_rdap_dns.json
        try:
            await self.ensure_safe_url(IANA_BOOTSTRAP_URL, field_name="rdap_bootstrap")
            async with self.create_http_client(min(timeout_sec, 6.0)) as client:
                resp = await client.get(IANA_BOOTSTRAP_URL, headers={"Accept": "application/json"})
                if resp.status_code == 200:
                    payload = resp.json()
                    if isinstance(payload, dict):
                        live_map = _parse_iana_services_map(payload)
                        if live_map:
                            try:
                                cache_path.write_text(
                                    json.dumps(payload, ensure_ascii=False),
                                    encoding="utf-8",
                                )
                            except OSError:
                                pass
                            if tld in live_map:
                                return live_map[tld]
        except Exception:
            # IANA 在线同步失败时静默回退到过期缓存或内置静态映射表，保证局域网/离线可用性
            pass

        # 3. 尝试读取过期缓存
        if cache_path.is_file():
            try:
                stale_map = _parse_iana_services_map(json.loads(cache_path.read_text(encoding="utf-8")))
                if tld in stale_map:
                    return stale_map[tld]
            except (OSError, ValueError):
                pass

        # 4. 最终回退内置高频 TLD 静态表
        if tld in _FALLBACK_RDAP_SERVERS:
            return _FALLBACK_RDAP_SERVERS[tld]

        raise ValueError(f"暂未找到顶级域 `.{tld}` 对应的公开 RDAP 注册局服务器")

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        if not context.target or not context.target.strip():
            elapsed = int((time.perf_counter() - started_perf) * 1000)
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message="域名 RDAP 探针必须填写目标域名",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        # 第一道安全门禁：校验用户提交的目标域名/地址本身（拦截 127.0.0.1 / 内网 IP / localhost / 非法协议）
        hostname, _, _ = await self.ensure_safe_url(context.target, field_name="target")
        root_domain = extract_registrable_domain(hostname)
        tld = root_domain.rsplit(".", 1)[-1].lower()

        rdap_base = await self._resolve_rdap_base_for_tld(tld, context.timeout_sec)
        query_url = f"{rdap_base.rstrip('/')}/domain/{root_domain}"

        # 第二道安全门禁：对拼装出的 RDAP 注册局端点再次执行 SSRF 校验
        await self.ensure_safe_url(query_url, field_name="rdap_server")

        async with self.create_http_client(context.timeout_sec) as client:
            resp = await client.get(
                query_url,
                headers={"Accept": "application/rdap+json, application/json"},
            )

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        if resp.status_code == 404:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"RDAP 未查到域名 `{root_domain}`（可能未注册或注册局未开放公共查询）",
            )
        if resp.status_code >= 400:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"RDAP 注册局返回异常 ({resp.status_code})",
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise ValueError("RDAP 服务器返回非 JSON 报文") from exc

        events = body.get("events") if isinstance(body, dict) else None
        if not isinstance(events, list):
            raise ValueError(f"域名 `{root_domain}` 的 RDAP 响应缺少 `events` 到期信息")

        expiration_raw: str | None = None
        for ev in events:
            if not isinstance(ev, dict):
                continue
            action = str(ev.get("eventAction") or "").strip().lower()
            if action in {"expiration", "registrar expiration"} and ev.get("eventDate"):
                expiration_raw = str(ev["eventDate"])
                break

        if not expiration_raw:
            raise ValueError(f"域名 `{root_domain}` 的 RDAP 记录未公开 `expiration` 到期日")

        expires_at = parse_iso_datetime_utc(expiration_raw)
        days_left = compute_remaining_days(expires_at)
        registrar = _extract_rdap_registrar_name(body)

        meta: dict[str, Any] = {
            "root_domain": root_domain,
            "expires_at": expires_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "rdap_server": rdap_base,
        }
        if registrar:
            meta["registrar"] = registrar

        if days_left <= 0:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                value=Decimal(days_left),
                meta=meta,
                message=f"域名 `{root_domain}` 已过期或今日到期（剩余 {days_left} 天）",
            )

        return ProbeResult(
            status="ok",
            value=Decimal(days_left),
            balance_type=self.capabilities.balance_type,
            currency="DAYS",
            latency_ms=elapsed,
            meta=meta,
        )


def _extract_x509_issuer_display(cert: x509.Certificate) -> str:
    """从 X.509 证书 Issuer 字段提取人类可读颁发机构名（优先 Organization，其次 CommonName）。"""
    org_attrs = cert.issuer.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
    if org_attrs and org_attrs[0].value:
        return str(org_attrs[0].value)
    cn_attrs = cert.issuer.get_attributes_for_oid(NameOID.COMMON_NAME)
    if cn_attrs and cn_attrs[0].value:
        return str(cn_attrs[0].value)
    return cert.issuer.rfc4514_string()


def _extract_x509_subject_cn(cert: x509.Certificate) -> str:
    cn_attrs = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    if cn_attrs and cn_attrs[0].value:
        return str(cn_attrs[0].value)
    return ""


class SSLCertAdapter(ProviderAdapter):
    """异步非阻塞 TLS/SSL 证书有效期探针（工程规范 §12.1）。

    防模糊核心红线：
    - 先对目标 `host:port`（默认 `443`）执行严格 `validate_target_ssrf()`；
    - 使用原生 `asyncio.wait_for(asyncio.open_connection(...), timeout=10.0)` + `SSLContext(CERT_NONE)`
      搭配 `server_hostname=host`（完整保留 SNI 扩展），直接提取服务端返回的二进制 DER 证书并用
      `cryptography.x509.load_der_x509_certificate` 解析 `not_valid_after_utc` 与 `issuer`；
    - **即使远端证书已过期或自签名，也不会在 TLS 握手阶段因默认校验证书链抛异常而丢失证书日期，
      能够精确计算出负剩余天数（如 `-3`）并标记 `status='error'`！**
    """

    capabilities = ProviderCapabilities(
        probe_type="ssl",
        mode="infra",
        balance_type="expiry_days",
        default_currency="DAYS",
        requires_secret=False,
        requires_target=True,
        default_interval_min=720,
    )

    async def _fetch_peer_der_cert(self, host: str, port: int, timeout_sec: float) -> bytes:
        """通过异步 TLS 握手（启用 SNI、关闭握手期链阻断）获取对端原始 DER 字节证书。"""
        ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE

        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(
                host=host,
                port=port,
                ssl=ssl_ctx,
                server_hostname=host,
            ),
            timeout=timeout_sec,
        )
        try:
            ssl_obj = writer.get_extra_info("ssl_object")
            if ssl_obj is None:
                raise ValueError("未能建立 TLS 会话对象")
            der_bytes = ssl_obj.getpeercert(binary_form=True)
            if not der_bytes:
                raise ValueError("远端服务未返回有效的 X.509 证书")
            return bytes(der_bytes)
        finally:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=2.0)
            except Exception:
                pass

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        if not context.target or not context.target.strip():
            elapsed = int((time.perf_counter() - started_perf) * 1000)
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message="SSL 证书探针必须填写目标域名",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        host, port, _ = await self.ensure_safe_url(context.target, field_name="target")

        try:
            der_bytes = await self._fetch_peer_der_cert(host, port, context.timeout_sec)
        except TimeoutError:
            elapsed = int((time.perf_counter() - started_perf) * 1000)
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"TLS 握手超时（{host}:{port} > {context.timeout_sec:.0f}s）",
            )
        except (OSError, ssl.SSLError) as exc:
            elapsed = int((time.perf_counter() - started_perf) * 1000)
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"TLS 连接失败 ({host}:{port}): {exc}",
            )

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        cert = x509.load_der_x509_certificate(der_bytes)

        expires_at = cert.not_valid_after_utc
        not_before = cert.not_valid_before_utc
        issuer_name = _extract_x509_issuer_display(cert)
        subject_cn = _extract_x509_subject_cn(cert)
        is_self_signed = cert.issuer == cert.subject

        days_left = compute_remaining_days(expires_at)
        meta: dict[str, Any] = {
            "host": host,
            "port": port,
            "issuer": issuer_name,
            "subject_cn": subject_cn,
            "not_before": not_before.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "expires_at": expires_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "is_self_signed": is_self_signed,
        }

        if days_left <= 0:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                value=Decimal(days_left),
                meta=meta,
                message=f"TLS 证书已过期或今日失效（剩余 {days_left} 天，颁发者：{issuer_name}）",
            )

        return ProbeResult(
            status="ok",
            value=Decimal(days_left),
            balance_type=self.capabilities.balance_type,
            currency="DAYS",
            latency_ms=elapsed,
            meta=meta,
        )

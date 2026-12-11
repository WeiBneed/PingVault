"""资产探针协议适配器抽象基类、能力声明与标准化探测结果模型（工程规范 §3 / §12.1）。"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import httpx

from app.core.exceptions import ErrorCode, SSRFBlockedError
from app.core.logging import scrub_sensitive_text
from app.core.ssrf import validate_target_ssrf

DEFAULT_PROBE_TIMEOUT_SEC = 10.0
FOUR_DP = Decimal("0.0001")


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    """探针厂商协议能力描述，用于约束新建探针时的默认模式、单位与巡检周期。"""

    probe_type: str
    mode: str  # "balance" | "usage" | "infra"
    balance_type: str  # "official" | "usage_only" | "expiry_days"
    default_currency: str  # "CNY" | "USD" | "DAYS"
    requires_secret: bool
    requires_target: bool
    default_interval_min: int


@dataclass(slots=True)
class ProbeContext:
    """单次探针执行上下文（仅存内存，由编排层解密后组装传入，禁止落盘记录明文 secret）。"""

    probe_type: str
    target: str = ""
    secret: str | None = None
    currency: str = ""
    ext_config: dict[str, Any] = field(default_factory=dict)
    timeout_sec: float = DEFAULT_PROBE_TIMEOUT_SEC


@dataclass(slots=True)
class ProbeResult:
    """标准化探针执行产出结构（工程规范 §3）。

    约定：
    - 协议层仅汇报上游数值、元数据与协议可达性状态（'ok' 表示拿到合法数据，'error' 表示上游报错或证书/域名已过期 <= 0 天）；
    - 与用户自定义 threshold_value 的比对（'ok' -> 'warning'）在 M3.2 编排层统一完成，确保协议层纯粹无状态。
    """

    status: str  # "ok" | "error"
    value: Decimal | None
    balance_type: str
    currency: str
    latency_ms: int
    meta: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None


def parse_decimal_safe(raw: Any, field_name: str = "value") -> Decimal:
    """将上游返回的数值或字符串安全转换为高精度 Decimal，拒绝 NaN/Infinity。"""
    if raw is None or isinstance(raw, bool):
        raise ValueError(f"上游响应缺少数值字段 `{field_name}`")
    try:
        dec = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"上游字段 `{field_name}` 格式非法: {raw!r}") from exc
    if not dec.is_finite():
        raise ValueError(f"上游字段 `{field_name}` 包含非有限数值")
    return dec


def format_decimal_meta(val: Decimal, places: str = "0.01") -> str:
    """格式化写入 meta_json 的金额拆分子项文本。"""
    return str(val.quantize(Decimal(places), rounding=ROUND_HALF_UP))


def normalize_http_base_url(raw_target: str, *, default_url: str = "") -> str:
    """规范化 HTTP/HTTPS 端点根路径（去除末尾斜杠；未带协议头时默认补 https://）。"""
    cleaned = raw_target.strip() if raw_target else ""
    if not cleaned:
        return default_url.rstrip("/")
    if "://" not in cleaned and cleaned.split(":", 1)[0].lower() not in {
        "file",
        "javascript",
        "data",
        "ftp",
        "gopher",
        "dict",
        "ldap",
    }:
        cleaned = f"https://{cleaned}"
    return cleaned.rstrip("/")


class ProviderAdapter(ABC):
    """八类资产探针统一抽象基类：封装强制 SSRF 门禁、无重定向 HTTP 客户端与异常归一化。"""

    capabilities: ProviderCapabilities

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        # 允许单元测试注入 httpx.MockTransport，生产环境为 None 走真实异步网络栈
        self._transport = transport

    def create_http_client(self, timeout_sec: float = DEFAULT_PROBE_TIMEOUT_SEC) -> httpx.AsyncClient:
        """创建遵循安全红线的异步 HTTP 客户端：强制 follow_redirects=False 防重定向绕过 SSRF。"""
        return httpx.AsyncClient(
            follow_redirects=False,
            timeout=httpx.Timeout(timeout_sec),
            transport=self._transport,
            headers={"User-Agent": "PingVault-Probe/1.0"},
        )

    async def ensure_safe_url(self, url_or_host: str, *, field_name: str = "target") -> tuple[str, int, list[str]]:
        """所有外部请求发出前的强制 SSRF 安全门禁（资产探针永久设置 allow_local=False）。"""
        return await validate_target_ssrf(
            url_or_host,
            allow_local=False,
            default_port=443,
            field=field_name,
        )

    def build_error_result(
        self,
        *,
        context: ProbeContext,
        latency_ms: int,
        message: str,
        error_code: str = ErrorCode.PROBE_UPSTREAM_ERROR,
        value: Decimal | None = None,
        meta: dict[str, Any] | None = None,
    ) -> ProbeResult:
        """构造已脱敏的标准化失败结果（注意：对已过期证书/域名可同时保留负剩余天数 value）。"""
        resolved_currency = (
            "DAYS"
            if self.capabilities.mode == "infra"
            else "PCT"
            if self.capabilities.mode == "quota"
            else (context.currency or self.capabilities.default_currency).upper()
        )
        return ProbeResult(
            status="error",
            value=value,
            balance_type=self.capabilities.balance_type,
            currency=resolved_currency,
            latency_ms=max(0, latency_ms),
            meta=meta or {},
            error_code=error_code,
            error_message=scrub_sensitive_text(message),
        )

    async def check(self, context: ProbeContext) -> ProbeResult:
        """执行探针检查主入口：统计耗时，放行 SSRFBlockedError 供 API 层直接拦截，其余网络异常转 ProbeResult(error)。"""
        started = time.perf_counter()
        try:
            if self.capabilities.requires_secret and not (context.secret and context.secret.strip()):
                elapsed = int((time.perf_counter() - started) * 1000)
                return self.build_error_result(
                    context=context,
                    latency_ms=elapsed,
                    message="未提供有效的 API Key 凭证",
                    error_code=ErrorCode.VALIDATION_ERROR,
                )
            return await self._do_check(context, started)
        except SSRFBlockedError:
            # SSRF 属于高危安全阻断，原样向上抛出以便创建/编辑接口返回 400 SSRF_BLOCKED，或由编排层捕获记录
            raise
        except httpx.TimeoutException:
            elapsed = int((time.perf_counter() - started) * 1000)
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"连接上游超时（>{context.timeout_sec:.0f}s）",
            )
        except httpx.RequestError as exc:
            elapsed = int((time.perf_counter() - started) * 1000)
            detail_text = str(exc).strip() or type(exc).__name__
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"上游网络请求失败 ({type(exc).__name__}): {detail_text}",
            )
        except ValueError as exc:
            elapsed = int((time.perf_counter() - started) * 1000)
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=str(exc),
            )

    @abstractmethod
    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        """子类实现具体厂商协议请求与报文解析。"""

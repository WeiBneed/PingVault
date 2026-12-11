"""探针引擎 V2 声明式模板目录（Probe Catalog）与通用 HTTP REST + JSON 路径提取驱动。

设计职责：
1. 作为前后端共享的单一权威探针目录（Single Source of Truth），统一纳管原有 8 个核心探针与扩展的 AI 大模型、
   聚合网关、三大公有云财务 AK/SK、AI 编程助手燃料表及万能自定义 JSON 探针；
2. 提供零 `eval` 的安全 JSON 点号/下标路径提取器（如 `data.available_balance`、`balance_infos.0.total_balance`）
   以及双字段差值（`total_expr - subtract_expr`）与单位换算除数（`unit_divisor`），用 1 个 `DeclarativeRestAdapter`
   覆盖所有常规 REST API 余额/配额查询。
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import httpx

from app.core.exceptions import AppException, ErrorCode
from app.services.probes.base import (
    FOUR_DP,
    ProbeContext,
    ProbeResult,
    ProviderAdapter,
    ProviderCapabilities,
    format_decimal_meta,
    normalize_http_base_url,
    parse_decimal_safe,
)
from app.services.probes.mode_a_adapters import _extract_upstream_error_hint

_SAFE_PATH_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass(frozen=True, slots=True)
class ProbeCatalogFieldSpec:
    """前端动态表单额外扩展字段描述（自动渲染在 ProbeModal 中并持久化进 `ext_config`）。"""

    key: str
    label: str
    placeholder: str = ""
    input_type: str = "text"  # "text" | "number" | "select" | "checkbox"
    required: bool = False
    default_value: str = ""
    help_text: str = ""
    options: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class DeclarativeRestRule:
    """通用 REST JSON 探针提取规则（无代码声明式配置）。"""

    default_base_url: str
    default_path: str
    method: str = "GET"
    # "bearer" -> Authorization: Bearer {secret}
    # "raw_auth" -> Authorization: {secret}
    # "header_custom" -> 使用 ext_config["auth_header_name"] / auth_scheme
    # "none" -> 不自动附加鉴权头
    auth_style: str = "bearer"
    auth_header_name: str = "Authorization"
    value_path: str = ""
    subtract_path: str = ""
    invert_sign: bool = False
    unit_divisor: Decimal = Decimal("1")
    meta_paths: tuple[tuple[str, str], ...] = ()
    extra_headers: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class ProbeCatalogEntry:
    """单个探针模板在全局目录中的完整定义（前后端表单渲染 + 协议能力 + 驱动路由）。"""

    probe_type: str
    label: str
    short_badge: str
    category: str  # "ai_balance" | "gateway" | "org_usage" | "cloud_billing" | "coding_quota" | "infra" | "custom"
    category_label: str
    driver: str  # "native" | "declarative_rest" | "cloud_billing" | "coding_quota"
    capabilities: ProviderCapabilities
    default_threshold: Decimal
    default_budget: Decimal | None = None
    default_spike_limit: Decimal | None = None
    target_label: str = ""
    target_placeholder: str = ""
    allow_target_override: bool = False
    secret_label: str = "API Key / 访问凭证"
    secret_placeholder: str = ""
    dual_ak_sk: bool = False
    ak_label: str = "AccessKey ID"
    ak_placeholder: str = ""
    sk_label: str = "AccessKey Secret"
    sk_placeholder: str = ""
    hint: str = ""
    doc_url: str = ""
    ext_fields: tuple[ProbeCatalogFieldSpec, ...] = ()
    rest_rule: DeclarativeRestRule | None = None


def extract_json_path(payload: Any, path_expr: str) -> Any:
    """安全解析点号/数组下标 JSON 路径（如 `data.available_balance` 或 `data.items[0].amount`）。

    支持以 `|` 分隔多个备选回退路径（如 `data.available_balance|available_balance`），按顺序命中首个非 None 值。
    严禁使用 `eval`，杜绝任意代码执行风险。
    """
    cleaned_expr = (path_expr or "").strip()
    if not cleaned_expr:
        raise ValueError("JSON 提取路径不能为空")

    candidates = [c.strip() for c in cleaned_expr.split("|") if c.strip()]
    last_err = f"未找到 JSON 路径 `{cleaned_expr}`"

    for candidate in candidates:
        # 将 items[0].value 归一化为 items.0.value
        normalized = re.sub(r"\[(\d+)\]", r".\1", candidate).strip(".")
        if not normalized:
            return payload

        tokens = [tok for tok in normalized.split(".") if tok]
        current: Any = payload
        matched = True

        for tok in tokens:
            if not _SAFE_PATH_TOKEN_RE.match(tok):
                raise ValueError(f"JSON 路径包含非法字符: `{tok}`")
            if isinstance(current, dict):
                if tok not in current:
                    matched = False
                    last_err = f"响应 JSON 缺少字段 `{candidate}`（停在 `{tok}`）"
                    break
                current = current[tok]
            elif isinstance(current, list):
                if not tok.isdigit():
                    matched = False
                    last_err = f"响应数组下标必须为非负整数: `{tok}`"
                    break
                idx = int(tok)
                if idx < 0 or idx >= len(current):
                    matched = False
                    last_err = f"响应数组越界: `{tok}` (长度 {len(current)})"
                    break
                current = current[idx]
            else:
                matched = False
                last_err = f"无法在非对象类型上继续读取属性 `{tok}`"
                break

        if matched and current is not None:
            return current

    raise ValueError(last_err)


def _join_endpoint_url(base_url: str, default_path: str) -> str:
    """智能拼接 Base URL 与默认接口路径（若用户直接在 target 填写了完整路径则避免重复拼接）。"""
    clean_base = base_url.rstrip("/")
    clean_path = (default_path or "").strip()
    if not clean_path:
        return clean_base
    if not clean_path.startswith("/"):
        clean_path = f"/{clean_path}"
    if clean_base.endswith(clean_path):
        return clean_base
    # 若 base_url 已以 /v1 结尾而 default_path 以 /v1/ 开头，自动去重 /v1
    if clean_base.endswith("/v1") and clean_path.startswith("/v1/"):
        return f"{clean_base}{clean_path[3:]}"
    if clean_base.endswith("/v2") and clean_path.startswith("/v2/"):
        return f"{clean_base}{clean_path[3:]}"
    return f"{clean_base}{clean_path}"


class DeclarativeRestAdapter(ProviderAdapter):
    """通用声明式 HTTP REST + JSON 提取探针适配器（同时驱动内置 REST 厂商模板与 `custom_json` 自定义探针）。"""

    def __init__(
        self,
        entry: ProbeCatalogEntry,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(transport=transport)
        self._entry = entry
        self.capabilities = entry.capabilities

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        rule = self._entry.rest_rule
        ext = context.ext_config or {}

        # custom_json 允许用户通过 ext_config 完全自定义提取路径、请求方法、鉴权头与换算除数
        is_custom = self._entry.probe_type == "custom_json"

        default_base = rule.default_base_url if rule else ""
        default_path = rule.default_path if rule else ""
        base_url = normalize_http_base_url(context.target, default_url=default_base)
        if not base_url:
            return self.build_error_result(
                context=context,
                latency_ms=int((time.perf_counter() - started_perf) * 1000),
                message=f"{self._entry.label} 必须填写有效的 HTTPS/HTTP 接口地址",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        url = base_url if is_custom else _join_endpoint_url(base_url, default_path)
        await self.ensure_safe_url(url)

        method = (
            str(ext.get("custom_http_method") or (rule.method if rule else "GET")).strip().upper()
        )
        if method not in {"GET", "POST"}:
            method = "GET"

        headers: dict[str, str] = {"Accept": "application/json"}
        if rule:
            for hk, hv in rule.extra_headers:
                headers[hk] = hv

        secret_val = (context.secret or "").strip()
        auth_style = str(ext.get("custom_auth_style") or (rule.auth_style if rule else "bearer")).strip().lower()
        header_name = (
            str(ext.get("custom_auth_header") or (rule.auth_header_name if rule else "Authorization")).strip()
            or "Authorization"
        )

        if secret_val and auth_style != "none":
            if auth_style == "raw_auth":
                headers[header_name] = secret_val
            elif auth_style == "custom_header":
                headers[header_name] = secret_val
            else:
                # 默认标准 Bearer 令牌（若用户粘贴时已自带 Bearer 前缀则自动去重）
                token_clean = secret_val[7:].strip() if secret_val.lower().startswith("bearer ") else secret_val
                headers[header_name] = f"Bearer {token_clean}"

        post_json: dict[str, Any] | None = None
        if method == "POST" and is_custom:
            raw_body = str(ext.get("custom_request_body") or "").strip()
            if raw_body:
                try:
                    parsed_body = json.loads(raw_body)
                    if isinstance(parsed_body, dict):
                        post_json = parsed_body
                except ValueError as exc:
                    raise ValueError("自定义 POST 请求体不是合法的 JSON 对象") from exc

        async with self.create_http_client(context.timeout_sec) as client:
            if method == "POST":
                resp = await client.post(url, headers=headers, json=post_json)
            else:
                resp = await client.get(url, headers=headers)

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        if resp.status_code in (401, 403):
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=(
                    f"{self._entry.label} 凭证鉴权失败 ({resp.status_code}): "
                    f"{_extract_upstream_error_hint(resp)}"
                ),
            )
        if resp.status_code >= 400:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=(
                    f"{self._entry.label} 接口异常 ({resp.status_code}): "
                    f"{_extract_upstream_error_hint(resp)}"
                ),
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise ValueError(f"{self._entry.label} 返回非 JSON 报文") from exc

        # 兼容部分国内平台（如智谱 / Moonshot）200 响应内嵌业务错误码
        if isinstance(body, dict):
            biz_success = body.get("success")
            if biz_success is False:
                biz_msg = body.get("msg") or body.get("message") or "上游业务返回 success=false"
                return self.build_error_result(
                    context=context,
                    latency_ms=elapsed,
                    message=f"{self._entry.label} 查询失败: {str(biz_msg)[:180]}",
                )

        value_path = str(ext.get("custom_value_path") or (rule.value_path if rule else "")).strip()
        if not value_path:
            raise ValueError("未配置有效的 JSON 数值提取路径（如 `data.balance`）")

        raw_primary = extract_json_path(body, value_path)
        primary_dec = parse_decimal_safe(raw_primary, value_path)

        subtract_path = str(ext.get("custom_subtract_path") or (rule.subtract_path if rule else "")).strip()
        subtract_dec = Decimal("0")
        if subtract_path:
            raw_sub = extract_json_path(body, subtract_path)
            subtract_dec = parse_decimal_safe(raw_sub, subtract_path)

        net_value = primary_dec - subtract_dec
        if rule and rule.invert_sign:
            net_value = -net_value

        divisor = rule.unit_divisor if rule else Decimal("1")
        raw_custom_div = str(ext.get("custom_unit_divisor") or "").strip()
        if raw_custom_div:
            try:
                parsed_div = Decimal(raw_custom_div)
                if parsed_div > Decimal("0"):
                    divisor = parsed_div
            except InvalidOperation as exc:
                raise ValueError(f"自定义单位换算除数非法: `{raw_custom_div}`") from exc

        final_value = (net_value / divisor).quantize(FOUR_DP, rounding=ROUND_HALF_UP)

        meta: dict[str, Any] = {}
        if rule and rule.meta_paths:
            for meta_key, m_path in rule.meta_paths:
                try:
                    extracted = extract_json_path(body, m_path)
                    try:
                        dec_m = parse_decimal_safe(extracted, meta_key)
                        meta[meta_key] = format_decimal_meta(dec_m / divisor)
                    except ValueError:
                        meta[meta_key] = str(extracted)[:120]
                except ValueError:
                    continue

        if subtract_path:
            meta["raw_total"] = format_decimal_meta(primary_dec / divisor)
            meta["raw_used"] = format_decimal_meta(subtract_dec / divisor)

        resolved_currency = (context.currency or self.capabilities.default_currency).upper()
        return ProbeResult(
            status="ok",
            value=final_value,
            balance_type=self.capabilities.balance_type,
            currency=resolved_currency,
            latency_ms=elapsed,
            meta=meta,
        )


# ==============================================================================
# 全局统一探针模板目录（原有 8 个探针 100% 原名保留排在前面 + 15 个高频扩展模板）
# ==============================================================================
PROBE_CATALOG: tuple[ProbeCatalogEntry, ...] = (
    # ---------------- 1. 原有 8 大核心探针（顺序与 probe_type 100% 兼容） ----------------
    ProbeCatalogEntry(
        probe_type="deepseek",
        label="DeepSeek 官方余额",
        short_badge="Mode A · 官方余额",
        category="ai_balance",
        category_label="AI 模型余额",
        driver="native",
        capabilities=ProviderCapabilities(
            probe_type="deepseek",
            mode="balance",
            balance_type="official",
            default_currency="CNY",
            requires_secret=True,
            requires_target=False,
            default_interval_min=60,
        ),
        default_threshold=Decimal("10"),
        default_spike_limit=Decimal("20"),
        secret_placeholder="sk-xxxxxxxxxxxxxxxx",
        hint="查询 DeepSeek /user/balance 官方实时余额，自动优先匹配 CNY 并拆分充值余额与赠金。",
        doc_url="https://platform.deepseek.com/usage",
    ),
    ProbeCatalogEntry(
        probe_type="openrouter",
        label="OpenRouter 实时余额",
        short_badge="Mode A · 官方余额",
        category="ai_balance",
        category_label="AI 模型余额",
        driver="native",
        capabilities=ProviderCapabilities(
            probe_type="openrouter",
            mode="balance",
            balance_type="official",
            default_currency="USD",
            requires_secret=True,
            requires_target=False,
            default_interval_min=60,
        ),
        default_threshold=Decimal("5"),
        default_spike_limit=Decimal("10"),
        secret_placeholder="sk-or-v1-xxxxxxxxxxxxxxxx",
        hint="通过 /api/v1/credits 精确计算 total_credits - total_usage 剩余可用美元额度。",
        doc_url="https://openrouter.ai/settings/credits",
    ),
    ProbeCatalogEntry(
        probe_type="siliconflow",
        label="硅基流动 (SiliconFlow)",
        short_badge="Mode A · 官方余额",
        category="ai_balance",
        category_label="AI 模型余额",
        driver="native",
        capabilities=ProviderCapabilities(
            probe_type="siliconflow",
            mode="balance",
            balance_type="official",
            default_currency="CNY",
            requires_secret=True,
            requires_target=False,
            default_interval_min=60,
        ),
        default_threshold=Decimal("15"),
        default_spike_limit=Decimal("25"),
        allow_target_override=True,
        target_label="自定义站点端点（可选，留空默认国内站）",
        target_placeholder="https://api.siliconflow.cn 或 https://api.siliconflow.com",
        secret_placeholder="sk-xxxxxxxxxxxxxxxx",
        hint="默认连接国内站 api.siliconflow.cn/v1/user/info，自动拆分充值额与赠送金。",
        doc_url="https://cloud.siliconflow.cn/account/ak",
    ),
    ProbeCatalogEntry(
        probe_type="oneapi",
        label="One-API / New-API 中转站",
        short_badge="Mode A · 中转网关",
        category="gateway",
        category_label="聚合与中转网关",
        driver="native",
        capabilities=ProviderCapabilities(
            probe_type="oneapi",
            mode="balance",
            balance_type="official",
            default_currency="USD",
            requires_secret=True,
            requires_target=True,
            default_interval_min=60,
        ),
        default_threshold=Decimal("5"),
        default_spike_limit=Decimal("15"),
        target_label="中转站网关根地址（必填，经过 SSRF 安全校验）",
        target_placeholder="https://api.your-relay.com",
        secret_label="令牌 sk-Key 或 系统访问令牌",
        secret_placeholder="sk-xxxx 或个人中心系统访问令牌",
        hint="兼容 One-API / New-API / VoAPI：留空 User ID 查单令牌剩余额度；填写 User ID 查账户总钱包真实余额。",
        ext_fields=(
            ProbeCatalogFieldSpec(
                key="oneapi_user_id",
                label="New-API / One-API 用户 ID（可选）",
                placeholder="留空查单令牌；填数字 ID 查账户总钱包",
                help_text="查询总钱包需在上方密钥框填写个人中心生成的「系统访问令牌」。",
            ),
            ProbeCatalogFieldSpec(
                key="quota_per_unit",
                label="内部额度换算系数（可选）",
                placeholder="默认 500000",
                help_text="仅在总钱包模式下生效，标准 One-API 默认 500000 内部配额 = 1 货币单位。",
            ),
        ),
    ),
    ProbeCatalogEntry(
        probe_type="openai",
        label="OpenAI 组织月度账单",
        short_badge="Mode B · 当月消耗",
        category="org_usage",
        category_label="组织消耗账单",
        driver="native",
        capabilities=ProviderCapabilities(
            probe_type="openai",
            mode="usage",
            balance_type="usage_only",
            default_currency="USD",
            requires_secret=True,
            requires_target=False,
            default_interval_min=60,
        ),
        default_threshold=Decimal("80"),
        default_budget=Decimal("100"),
        default_spike_limit=Decimal("15"),
        secret_label="组织级 Admin Key (sk-admin-)",
        secret_placeholder="sk-admin-xxxxxxxxxxxxxxxx",
        hint="调用 /v1/organization/costs 聚合当月真实消耗，必须使用 sk-admin- 开头的组织级只读密钥。",
        doc_url="https://platform.openai.com/settings/organization/admin-keys",
    ),
    ProbeCatalogEntry(
        probe_type="anthropic",
        label="Anthropic 组织月度账单",
        short_badge="Mode B · 当月消耗",
        category="org_usage",
        category_label="组织消耗账单",
        driver="native",
        capabilities=ProviderCapabilities(
            probe_type="anthropic",
            mode="usage",
            balance_type="usage_only",
            default_currency="USD",
            requires_secret=True,
            requires_target=False,
            default_interval_min=60,
        ),
        default_threshold=Decimal("80"),
        default_budget=Decimal("100"),
        default_spike_limit=Decimal("15"),
        secret_label="组织级 Admin Key (sk-ant-admin)",
        secret_placeholder="sk-ant-admin01-xxxxxxxxxxxxxxxx",
        hint="调用 /v1/organizations/cost_report 聚合当月账单，需使用 sk-ant-admin 组织管理密钥。",
        doc_url="https://console.anthropic.com/settings/admin-keys",
    ),
    ProbeCatalogEntry(
        probe_type="rdap",
        label="域名注册到期 (RDAP)",
        short_badge="RDAP · 域名到期",
        category="infra",
        category_label="域名与 SSL 证书",
        driver="native",
        capabilities=ProviderCapabilities(
            probe_type="rdap",
            mode="infra",
            balance_type="expiry_days",
            default_currency="DAYS",
            requires_secret=False,
            requires_target=True,
            default_interval_min=720,
        ),
        default_threshold=Decimal("14"),
        target_label="监控公网域名（支持自动提取注册根域名）",
        target_placeholder="example.com 或 app.pingvault.dev",
        hint="免密钥探测：通过 IANA RDAP 权威注册局（含 7 天本地缓存）精确计算域名到期剩余天数。",
    ),
    ProbeCatalogEntry(
        probe_type="ssl",
        label="TLS / SSL 证书到期",
        short_badge="TLS · 证书到期",
        category="infra",
        category_label="域名与 SSL 证书",
        driver="native",
        capabilities=ProviderCapabilities(
            probe_type="ssl",
            mode="infra",
            balance_type="expiry_days",
            default_currency="DAYS",
            requires_secret=False,
            requires_target=True,
            default_interval_min=720,
        ),
        default_threshold=Decimal("14"),
        target_label="监控 HTTPS 域名与可选端口",
        target_placeholder="github.com 或 api.example.com:8443",
        hint="免密钥探测：异步 TLS SNI 握手解析 X.509 证书，即使已过期或自签名也能算出精确负天数。",
    ),
    # ---------------- 2. 新增高频国内外 AI 大模型与网关（声明式 REST 驱动） ----------------
    ProbeCatalogEntry(
        probe_type="moonshot",
        label="Moonshot (Kimi) 官方余额",
        short_badge="Mode A · 官方余额",
        category="ai_balance",
        category_label="AI 模型余额",
        driver="declarative_rest",
        capabilities=ProviderCapabilities(
            probe_type="moonshot",
            mode="balance",
            balance_type="official",
            default_currency="CNY",
            requires_secret=True,
            requires_target=False,
            default_interval_min=60,
        ),
        default_threshold=Decimal("15"),
        default_spike_limit=Decimal("25"),
        allow_target_override=True,
        target_label="API 站点地址（可选，留空默认国内站 api.moonshot.cn）",
        target_placeholder="https://api.moonshot.cn 或 https://api.moonshot.ai",
        secret_placeholder="sk-xxxxxxxxxxxxxxxx",
        hint="直连 Kimi 开放平台 /v1/users/me/balance，实时返回可用余额并拆分现金余额与代金券。",
        doc_url="https://platform.moonshot.cn/console/account",
        rest_rule=DeclarativeRestRule(
            default_base_url="https://api.moonshot.cn",
            default_path="/v1/users/me/balance",
            auth_style="bearer",
            value_path="data.available_balance|available_balance",
            meta_paths=(
                ("cash_balance", "data.cash_balance"),
                ("voucher_balance", "data.voucher_balance"),
            ),
        ),
    ),
    ProbeCatalogEntry(
        probe_type="zhipu",
        label="智谱清言 (BigModel / Z.ai)",
        short_badge="Mode A · 官方余额",
        category="ai_balance",
        category_label="AI 模型余额",
        driver="declarative_rest",
        capabilities=ProviderCapabilities(
            probe_type="zhipu",
            mode="balance",
            balance_type="official",
            default_currency="CNY",
            requires_secret=True,
            requires_target=False,
            default_interval_min=60,
        ),
        default_threshold=Decimal("15"),
        default_spike_limit=Decimal("25"),
        allow_target_override=True,
        target_label="站点域名（可选，国内默认 bigmodel.cn，国际站可填 api.z.ai）",
        target_placeholder="https://bigmodel.cn 或 https://api.z.ai",
        secret_placeholder="粘贴智谱开放平台 API Key",
        hint="使用智谱专属裸 Authorization 头查询 /api/biz/account/query-customer-account-report 账户实时可用余额。",
        doc_url="https://bigmodel.cn/finance/overview",
        rest_rule=DeclarativeRestRule(
            default_base_url="https://bigmodel.cn",
            default_path="/api/biz/account/query-customer-account-report",
            auth_style="raw_auth",
            value_path="data.availableBalance|data.balance|data.totalBalance",
            meta_paths=(
                ("cash_balance", "data.cashBalance"),
                ("give_balance", "data.giveBalance"),
            ),
        ),
    ),
    ProbeCatalogEntry(
        probe_type="litellm",
        label="LiteLLM Proxy 预算余额",
        short_badge="Mode A · 聚合网关",
        category="gateway",
        category_label="聚合与中转网关",
        driver="declarative_rest",
        capabilities=ProviderCapabilities(
            probe_type="litellm",
            mode="balance",
            balance_type="official",
            default_currency="USD",
            requires_secret=True,
            requires_target=True,
            default_interval_min=60,
        ),
        default_threshold=Decimal("10"),
        default_spike_limit=Decimal("15"),
        target_label="LiteLLM Proxy 公网网关地址（必填）",
        target_placeholder="https://litellm.example.com",
        secret_label="LiteLLM Virtual Key",
        secret_placeholder="sk-litellm-xxxxxxxxxxxxxxxx",
        hint="查询 LiteLLM /key/info 接口，自动计算 info.max_budget - info.spend 剩余可用预算。",
        doc_url="https://docs.litellm.ai/docs/proxy/virtual_keys",
        rest_rule=DeclarativeRestRule(
            default_base_url="",
            default_path="/key/info",
            auth_style="bearer",
            value_path="info.max_budget|max_budget",
            subtract_path="info.spend|spend",
        ),
    ),
    # ---------------- 3. 新增国内外主流公有云账户余额（纯标准库 AK/SK 签名 + REST） ----------------
    ProbeCatalogEntry(
        probe_type="aliyun_billing",
        label="阿里云账户余额（含百炼 DashScope）",
        short_badge="公有云 · 财务余额",
        category="cloud_billing",
        category_label="公有云财务余额",
        driver="cloud_billing",
        capabilities=ProviderCapabilities(
            probe_type="aliyun_billing",
            mode="balance",
            balance_type="official",
            default_currency="CNY",
            requires_secret=True,
            requires_target=False,
            default_interval_min=60,
        ),
        default_threshold=Decimal("50"),
        default_spike_limit=Decimal("50"),
        dual_ak_sk=True,
        ak_label="阿里云 RAM AccessKey ID",
        ak_placeholder="LTAI5txxxxxxxxxxxxxxxx",
        sk_label="阿里云 RAM AccessKey Secret",
        sk_placeholder="填写仅授予 AliyunBSSReadOnlyAccess 只读财务权限的 Secret",
        hint="百炼 DashScope 与 ECS 共享阿里云主账户资金池。通过纯标准库 HMAC-SHA1 签名直查 BSS QueryAccountBalance 可用总额。",
        doc_url="https://ram.console.aliyun.com/users",
    ),
    ProbeCatalogEntry(
        probe_type="tencent_billing",
        label="腾讯云账户余额（含混元大模型）",
        short_badge="公有云 · 财务余额",
        category="cloud_billing",
        category_label="公有云财务余额",
        driver="cloud_billing",
        capabilities=ProviderCapabilities(
            probe_type="tencent_billing",
            mode="balance",
            balance_type="official",
            default_currency="CNY",
            requires_secret=True,
            requires_target=False,
            default_interval_min=60,
        ),
        default_threshold=Decimal("50"),
        default_spike_limit=Decimal("50"),
        dual_ak_sk=True,
        ak_label="腾讯云 CAM SecretId",
        ak_placeholder="AKIDxxxxxxxxxxxxxxxxxxxxxxxx",
        sk_label="腾讯云 CAM SecretKey",
        sk_placeholder="填写仅授予 QcloudFinanceReadOnlyAccess 只读财务权限的 SecretKey",
        hint="纯标准库 TC3-HMAC-SHA256 签名调用 billing.tencentcloudapi.com DescribeAccountBalance，自动完成分转元高精度折算。",
        doc_url="https://console.cloud.tencent.com/cam",
    ),
    ProbeCatalogEntry(
        probe_type="volcengine_billing",
        label="火山引擎余额（含豆包火山方舟 Ark）",
        short_badge="公有云 · 财务余额",
        category="cloud_billing",
        category_label="公有云财务余额",
        driver="cloud_billing",
        capabilities=ProviderCapabilities(
            probe_type="volcengine_billing",
            mode="balance",
            balance_type="official",
            default_currency="CNY",
            requires_secret=True,
            requires_target=False,
            default_interval_min=60,
        ),
        default_threshold=Decimal("50"),
        default_spike_limit=Decimal("50"),
        dual_ak_sk=True,
        ak_label="火山引擎 AccessKey ID",
        ak_placeholder="AKLTxxxxxxxxxxxxxxxxxxxxxxxx",
        sk_label="火山引擎 SecretAccessKey",
        sk_placeholder="填写授予 BillingReadOnlyAccess 只读财务权限的密钥",
        hint="豆包大模型（火山方舟 Ark）不提供单推理 Key 查钱接口，通过纯标准库 HMAC-SHA256 SigV4 签名直查火山财务 QueryBalanceAcct。",
        doc_url="https://console.volcengine.com/iam/keymanage/",
    ),
    ProbeCatalogEntry(
        probe_type="digitalocean",
        label="DigitalOcean 账户账单余额",
        short_badge="海外云 · 账单消耗",
        category="cloud_billing",
        category_label="公有云财务余额",
        driver="declarative_rest",
        capabilities=ProviderCapabilities(
            probe_type="digitalocean",
            mode="usage",
            balance_type="usage_only",
            default_currency="USD",
            requires_secret=True,
            requires_target=False,
            default_interval_min=120,
        ),
        default_threshold=Decimal("40"),
        default_budget=Decimal("50"),
        default_spike_limit=Decimal("10"),
        secret_label="DigitalOcean Read-Only PAT",
        secret_placeholder="dop_v1_xxxxxxxxxxxxxxxxxxxxxxxx",
        hint="查询 DigitalOcean /v2/customers/my/balance 当月累计未出账消耗（month_to_date_usage），配合预算条止损。",
        doc_url="https://cloud.digitalocean.com/account/api/tokens",
        rest_rule=DeclarativeRestRule(
            default_base_url="https://api.digitalocean.com",
            default_path="/v2/customers/my/balance",
            auth_style="bearer",
            value_path="month_to_date_usage",
            meta_paths=(
                ("account_balance", "account_balance"),
                ("month_to_date_balance", "month_to_date_balance"),
            ),
        ),
    ),
    ProbeCatalogEntry(
        probe_type="vultr",
        label="Vultr 账户可用净余额",
        short_badge="海外云 · 财务余额",
        category="cloud_billing",
        category_label="公有云财务余额",
        driver="declarative_rest",
        capabilities=ProviderCapabilities(
            probe_type="vultr",
            mode="balance",
            balance_type="official",
            default_currency="USD",
            requires_secret=True,
            requires_target=False,
            default_interval_min=120,
        ),
        default_threshold=Decimal("10"),
        default_spike_limit=Decimal("10"),
        secret_label="Vultr API Key",
        secret_placeholder="VULTR-API-KEY-XXXXXXXX",
        hint="查询 Vultr /v2/account（自动将预存款负值符号反转为正可用额度，并扣除当期 pending_charges）。",
        doc_url="https://my.vultr.com/settings/#settingsapi",
        rest_rule=DeclarativeRestRule(
            default_base_url="https://api.vultr.com",
            default_path="/v2/account",
            auth_style="bearer",
            # Vultr account.balance 预充值余额以负数表示（如 -50.00 代表有 $50 余额），pending_charges 为正数待扣费
            value_path="account.balance",
            subtract_path="",
            invert_sign=True,
            meta_paths=(("pending_charges", "account.pending_charges"),),
        ),
    ),
    # ---------------- 4. AI 编程助手配额燃料表（借鉴 CodexBar / UsageAtlas 本地优先设计） ----------------
    ProbeCatalogEntry(
        probe_type="claude_code",
        label="Claude Code (Pro / Max 窗口配额)",
        short_badge="燃料表 · 剩余配额 %",
        category="coding_quota",
        category_label="AI 编程助手配额",
        driver="coding_quota",
        capabilities=ProviderCapabilities(
            probe_type="claude_code",
            mode="quota",
            balance_type="quota_pct",
            default_currency="PCT",
            requires_secret=False,
            requires_target=False,
            default_interval_min=30,
        ),
        default_threshold=Decimal("20"),
        secret_label="Claude OAuth Access Token（可选，留空可授权读本机 CLI）",
        secret_placeholder="粘贴 OAuth Token，或在下方开启读取本机 ~/.claude/.credentials.json",
        hint="追踪 Claude Code 5 小时会话与周速率限制窗口剩余百分比（0~100%）及窗口重置时间，低于阈值立即弹桌面通知。",
        ext_fields=(
            ProbeCatalogFieldSpec(
                key="use_local_cli_auth",
                label="授权读取本机已登录 Claude Code CLI 凭证（~/.claude/.credentials.json）",
                input_type="checkbox",
                default_value="true",
                help_text="仅在本机桌面端按需只读解析 OAuth Token，凭证绝不上传任何第三方服务器。",
            ),
        ),
    ),
    ProbeCatalogEntry(
        probe_type="github_copilot",
        label="GitHub Copilot 高级请求配额",
        short_badge="燃料表 · 剩余配额 %",
        category="coding_quota",
        category_label="AI 编程助手配额",
        driver="coding_quota",
        capabilities=ProviderCapabilities(
            probe_type="github_copilot",
            mode="quota",
            balance_type="quota_pct",
            default_currency="PCT",
            requires_secret=False,
            requires_target=False,
            default_interval_min=60,
        ),
        default_threshold=Decimal("15"),
        secret_label="GitHub OAuth / PAT 令牌（可选，留空可授权读本机 Copilot CLI/IDE 配置）",
        secret_placeholder="ghu_xxxx / gho_xxxx，或勾选下方读取本机登录凭证",
        hint="查询 GitHub Copilot internal user 配额快照，实时追踪月度 Premium Requests 剩余百分比与下次重置日期。",
        ext_fields=(
            ProbeCatalogFieldSpec(
                key="use_local_cli_auth",
                label="授权读取本机 GitHub Copilot / gh CLI 本地登录令牌",
                input_type="checkbox",
                default_value="true",
                help_text="支持自动查找本机 ~/.config/github-copilot/apps.json 中的 OAuth 令牌。",
            ),
        ),
    ),
    ProbeCatalogEntry(
        probe_type="cursor_quota",
        label="Cursor Pro 快速请求配额",
        short_badge="燃料表 · 剩余配额 %",
        category="coding_quota",
        category_label="AI 编程助手配额",
        driver="coding_quota",
        capabilities=ProviderCapabilities(
            probe_type="cursor_quota",
            mode="quota",
            balance_type="quota_pct",
            default_currency="PCT",
            requires_secret=False,
            requires_target=False,
            default_interval_min=60,
        ),
        default_threshold=Decimal("15"),
        secret_label="Cursor Session Token（WorkosCursorSessionToken，可选）",
        secret_placeholder="user_01XXXX%3A%3AeyJhbGci...（或勾选读取本机 Cursor 状态库）",
        hint="计算 Cursor Pro 月度 Fast Requests（如 500 次额度）剩余百分比与已用/上限明细。",
        ext_fields=(
            ProbeCatalogFieldSpec(
                key="use_local_cli_auth",
                label="授权读取本机 Cursor 桌面端 state.vscdb 登录态令牌",
                input_type="checkbox",
                default_value="true",
                help_text="只读读取本机 Cursor 本地 SQLite 中的 cursorAuth/accessToken，零写入、零外传。",
            ),
        ),
    ),
    ProbeCatalogEntry(
        probe_type="codex_cli",
        label="OpenAI Codex CLI 速率配额",
        short_badge="燃料表 · 剩余配额 %",
        category="coding_quota",
        category_label="AI 编程助手配额",
        driver="coding_quota",
        capabilities=ProviderCapabilities(
            probe_type="codex_cli",
            mode="quota",
            balance_type="quota_pct",
            default_currency="PCT",
            requires_secret=False,
            requires_target=False,
            default_interval_min=30,
        ),
        default_threshold=Decimal("20"),
        secret_label="ChatGPT / Codex OAuth Access Token（可选）",
        secret_placeholder="eyJhbGci...（或勾选下方读取本机 ~/.codex/auth.json）",
        hint="追踪 Codex CLI 5 小时与每周编码配额窗口剩余百分比及窗口重置倒计时。",
        ext_fields=(
            ProbeCatalogFieldSpec(
                key="use_local_cli_auth",
                label="授权读取本机 Codex CLI 登录凭证（~/.codex/auth.json）",
                input_type="checkbox",
                default_value="true",
                help_text="自动复用本机 `codex login` 生成的本地 auth.json OAuth 令牌。",
            ),
        ),
    ),
    # ---------------- 5. 万能自定义 HTTP JSON 探针（适配任意未收录小众平台） ----------------
    ProbeCatalogEntry(
        probe_type="custom_json",
        label="万能自定义 HTTP JSON 探针",
        short_badge="自定义 · JSON 提取",
        category="custom",
        category_label="自定义万能接口",
        driver="declarative_rest",
        capabilities=ProviderCapabilities(
            probe_type="custom_json",
            mode="balance",
            balance_type="official",
            default_currency="CNY",
            requires_secret=False,
            requires_target=True,
            default_interval_min=60,
        ),
        default_threshold=Decimal("10"),
        default_spike_limit=Decimal("20"),
        target_label="完整 API 查询 URL（必填，自动执行公网 SSRF 安全校验）",
        target_placeholder="https://api.example-llm.com/v1/user/balance",
        secret_label="鉴权密钥 / Token（可选，免鉴权接口可留空）",
        secret_placeholder="sk-xxxx 或自定义 Header 密钥",
        hint="无需等版本更新！只要目标平台提供返回 JSON 的余额接口，填好 URL 与字段路径（如 data.balance）即可接入全套曲线与告警。",
        rest_rule=DeclarativeRestRule(
            default_base_url="",
            default_path="",
            auth_style="bearer",
            value_path="data.balance|balance",
        ),
        ext_fields=(
            ProbeCatalogFieldSpec(
                key="custom_value_path",
                label="余额 JSON 提取路径（必填）",
                placeholder="例如 data.balance 或 balance_infos.0.total_balance",
                required=True,
                default_value="data.balance",
                help_text="用点号层级定位 JSON 数值字段；支持用 `|` 写多个备选路径。",
            ),
            ProbeCatalogFieldSpec(
                key="custom_subtract_path",
                label="扣减已用字段路径（可选）",
                placeholder="例如 data.total_usage（计算 总额 - 已用）",
                help_text="若接口只返回总额与已用额，填此项会自动计算差值作为剩余余额。",
            ),
            ProbeCatalogFieldSpec(
                key="custom_unit_divisor",
                label="单位换算除数（可选）",
                placeholder="默认 1（若接口返回“分”可填 100）",
                default_value="1",
            ),
            ProbeCatalogFieldSpec(
                key="custom_http_method",
                label="HTTP 请求方法",
                input_type="select",
                default_value="GET",
                options=(("GET", "GET 请求"), ("POST", "POST 请求 (JSON)")),
            ),
            ProbeCatalogFieldSpec(
                key="custom_auth_style",
                label="请求头鉴权格式",
                input_type="select",
                default_value="bearer",
                options=(
                    ("bearer", "Bearer Token (Authorization: Bearer <Key>)"),
                    ("raw_auth", "裸密钥头 (Authorization: <Key>)"),
                    ("custom_header", "自定义 Header 名称 (如 X-API-Key)"),
                    ("none", "不附加鉴权头"),
                ),
            ),
            ProbeCatalogFieldSpec(
                key="custom_auth_header",
                label="自定义鉴权 Header 名（可选）",
                placeholder="默认 Authorization（如 X-API-Key）",
                default_value="Authorization",
            ),
        ),
    ),
)

_CATALOG_MAP: dict[str, ProbeCatalogEntry] = {entry.probe_type: entry for entry in PROBE_CATALOG}


def list_probe_catalog() -> tuple[ProbeCatalogEntry, ...]:
    """返回完整有序的探针模板目录（原 8 探针固定位于前 8 项，后续为扩展模板）。"""
    return PROBE_CATALOG


def get_catalog_entry(probe_type: str) -> ProbeCatalogEntry:
    """按 `probe_type` 查询模板目录条目，未知类型抛出 422 VALIDATION_ERROR。"""
    key = (probe_type or "").strip().lower()
    entry = _CATALOG_MAP.get(key)
    if entry is None:
        supported = ", ".join(_CATALOG_MAP.keys())
        raise AppException(
            code=ErrorCode.VALIDATION_ERROR,
            message=f"不支持的探针类型 `{probe_type}`，支持列表: {supported}",
            status_code=422,
            detail={"field": "probe_type"},
        )
    return entry

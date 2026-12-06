"""Mode A（官方实时余额直查）四类探针适配器：DeepSeek / OpenRouter / SiliconFlow / OneAPI（工程规范 §12.1 / D-01）。"""

from __future__ import annotations

import time
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import httpx

from app.core.exceptions import ErrorCode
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


def _extract_upstream_error_hint(resp: httpx.Response) -> str:
    """从非 2xx 响应体提取简明错误原因（兼容 OpenAI/OneAPI/DeepSeek 常见报错格式）。"""
    try:
        payload = resp.json()
    except ValueError:
        text = resp.text.strip()
        return text[:180] if text else f"HTTP {resp.status_code}"

    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or err.get("code")
            if msg:
                return str(msg)[:180]
        elif isinstance(err, str) and err.strip():
            return err.strip()[:180]

        for key in ("message", "msg", "detail"):
            val = payload.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()[:180]

    return f"HTTP {resp.status_code}"


class DeepSeekAdapter(ProviderAdapter):
    """DeepSeek 官方余额探针：`GET https://api.deepseek.com/user/balance`。

    解析规则（工程规范 §12.1）：
    - 优先读取 `balance_infos` 数组中 `currency == 'CNY'` 的条目（无则回退首项）；
    - 将充值余额 `topped_up_balance` 与赠金余额 `granted_balance` 写入 `meta`。
    """

    capabilities = ProviderCapabilities(
        probe_type="deepseek",
        mode="balance",
        balance_type="official",
        default_currency="CNY",
        requires_secret=True,
        requires_target=False,
        default_interval_min=60,
    )

    DEFAULT_ENDPOINT = "https://api.deepseek.com/user/balance"

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        base_url = normalize_http_base_url(context.target, default_url="https://api.deepseek.com")
        url = f"{base_url}/user/balance" if not base_url.endswith("/user/balance") else base_url
        await self.ensure_safe_url(url)

        async with self.create_http_client(context.timeout_sec) as client:
            resp = await client.get(
                url,
                headers={"Authorization": f"Bearer {context.secret.strip()}"},  # type: ignore[union-attr]
            )

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        if resp.status_code in (401, 403):
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"DeepSeek API Key 鉴权失败 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )
        if resp.status_code >= 400:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"DeepSeek 接口异常 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise ValueError("DeepSeek 返回非 JSON 报文") from exc

        infos = body.get("balance_infos") if isinstance(body, dict) else None
        if not isinstance(infos, list) or not infos:
            raise ValueError("DeepSeek 响应缺少有效的 `balance_infos` 列表")

        selected: dict[str, Any] | None = None
        preferred_currency = (context.currency or "CNY").upper()
        for item in infos:
            if isinstance(item, dict) and str(item.get("currency", "")).upper() == "CNY":
                selected = item
                break
        if selected is None:
            for item in infos:
                if isinstance(item, dict) and str(item.get("currency", "")).upper() == preferred_currency:
                    selected = item
                    break
        if selected is None and isinstance(infos[0], dict):
            selected = infos[0]
        if selected is None:
            raise ValueError("DeepSeek `balance_infos` 条目结构不合法")

        total_balance = parse_decimal_safe(selected.get("total_balance"), "total_balance").quantize(
            FOUR_DP, rounding=ROUND_HALF_UP
        )
        topped_up = parse_decimal_safe(selected.get("topped_up_balance", "0"), "topped_up_balance")
        granted = parse_decimal_safe(selected.get("granted_balance", "0"), "granted_balance")
        detected_currency = str(selected.get("currency") or context.currency or "CNY").upper()

        meta: dict[str, Any] = {
            "topped_up_balance": format_decimal_meta(topped_up),
            "granted_balance": format_decimal_meta(granted),
            "is_available": bool(body.get("is_available", total_balance > 0)),
        }

        return ProbeResult(
            status="ok",
            value=total_balance,
            balance_type=self.capabilities.balance_type,
            currency=detected_currency,
            latency_ms=elapsed,
            meta=meta,
        )


class OpenRouterAdapter(ProviderAdapter):
    """OpenRouter 官方余额探针：`GET https://openrouter.ai/api/v1/credits`。

    解析规则：精确计算 `data.total_credits - data.total_usage`，并在 `meta` 中保留累计充值与已消耗额。
    """

    capabilities = ProviderCapabilities(
        probe_type="openrouter",
        mode="balance",
        balance_type="official",
        default_currency="USD",
        requires_secret=True,
        requires_target=False,
        default_interval_min=60,
    )

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        base_url = normalize_http_base_url(context.target, default_url="https://openrouter.ai")
        url = (
            base_url
            if base_url.endswith("/credits")
            else f"{base_url}/api/v1/credits"
            if not base_url.endswith("/api/v1")
            else f"{base_url}/credits"
        )
        await self.ensure_safe_url(url)

        async with self.create_http_client(context.timeout_sec) as client:
            resp = await client.get(
                url,
                headers={"Authorization": f"Bearer {context.secret.strip()}"},  # type: ignore[union-attr]
            )

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        if resp.status_code in (401, 403):
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"OpenRouter API Key 无效或无权限 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )
        if resp.status_code >= 400:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"OpenRouter 接口异常 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise ValueError("OpenRouter 返回非 JSON 报文") from exc

        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, dict):
            raise ValueError("OpenRouter 响应缺少 `data` 对象")

        total_credits = parse_decimal_safe(data.get("total_credits"), "data.total_credits")
        total_usage = parse_decimal_safe(data.get("total_usage", "0"), "data.total_usage")
        remaining = (total_credits - total_usage).quantize(FOUR_DP)

        return ProbeResult(
            status="ok",
            value=remaining,
            balance_type=self.capabilities.balance_type,
            currency="USD",
            latency_ms=elapsed,
            meta={
                "total_credits": format_decimal_meta(total_credits),
                "total_usage": format_decimal_meta(total_usage),
            },
        )


class SiliconFlowAdapter(ProviderAdapter):
    """硅基流动余额探针：`GET {target|https://api.siliconflow.cn}/v1/user/info`（附录 D-01）。

    边界：默认请求国内站 `api.siliconflow.cn`；允许用户通过 `target` 覆盖为国际站 `https://api.siliconflow.com`
    并强制通过 SSRF 校验；提取 `data.totalBalance` 并记录 `chargeBalance`（充值）与 `giftBalance`（赠金）。
    """

    capabilities = ProviderCapabilities(
        probe_type="siliconflow",
        mode="balance",
        balance_type="official",
        default_currency="CNY",
        requires_secret=True,
        requires_target=False,
        default_interval_min=60,
    )

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        base_url = normalize_http_base_url(context.target, default_url="https://api.siliconflow.cn")
        if base_url.endswith("/v1/user/info"):
            url = base_url
        elif base_url.endswith("/v1"):
            url = f"{base_url}/user/info"
        else:
            url = f"{base_url}/v1/user/info"

        await self.ensure_safe_url(url)

        async with self.create_http_client(context.timeout_sec) as client:
            resp = await client.get(
                url,
                headers={"Authorization": f"Bearer {context.secret.strip()}"},  # type: ignore[union-attr]
            )

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        if resp.status_code in (401, 403):
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"SiliconFlow API Key 鉴权失败 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )
        if resp.status_code >= 400:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"SiliconFlow 接口异常 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise ValueError("SiliconFlow 返回非 JSON 报文") from exc

        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, dict):
            raise ValueError("SiliconFlow 响应缺少 `data` 用户对象")

        total_balance = parse_decimal_safe(data.get("totalBalance"), "data.totalBalance").quantize(FOUR_DP)
        charge_balance = parse_decimal_safe(data.get("chargeBalance", "0"), "data.chargeBalance")
        gift_balance = parse_decimal_safe(data.get("balance", "0"), "data.balance")
        # 部分版本字段名为 giftBalance，若显式存在则优先采用
        if "giftBalance" in data and data.get("giftBalance") is not None:
            gift_balance = parse_decimal_safe(data.get("giftBalance"), "data.giftBalance")

        # 若用户连接国际站 siliconflow.com 且未显式锁定币种，保持 context.currency（默认 CNY，表单可选 USD）
        currency = (context.currency or "CNY").upper()

        return ProbeResult(
            status="ok",
            value=total_balance,
            balance_type=self.capabilities.balance_type,
            currency=currency,
            latency_ms=elapsed,
            meta={
                "chargeBalance": format_decimal_meta(charge_balance),
                "giftBalance": format_decimal_meta(gift_balance),
                "endpoint": base_url,
            },
        )


class OneAPIAdapter(ProviderAdapter):
    """OneAPI / NewAPI 中转站双模式余额探针（工程规范 §12.1 / 附录 D-01）。

    双模式协议边界：
    1. 未填 `oneapi_user_id`（Token 计费兼容模式）：
       依次请求 `{target}/v1/dashboard/billing/subscription` 与 `{target}/v1/dashboard/billing/usage`，
       按 `hard_limit_usd - (total_usage / 100)` 计算剩余额度。
    2. 已填 `oneapi_user_id`（NewAPI 账户总钱包模式）：
       附带 `New-Api-User: {uid}` 请求 `{target}/api/user/self`，
       按 `data.quota / quota_per_unit`（默认 `500000`）换算真实钱包余额。
    """

    capabilities = ProviderCapabilities(
        probe_type="oneapi",
        mode="balance",
        balance_type="official",
        default_currency="USD",
        requires_secret=True,
        requires_target=True,
        default_interval_min=60,
    )

    DEFAULT_QUOTA_PER_UNIT = Decimal("500000")

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        if not context.target or not context.target.strip():
            elapsed = int((time.perf_counter() - started_perf) * 1000)
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message="OneAPI / NewAPI 探针必须填写中转站 Base URL",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        base_url = normalize_http_base_url(context.target)
        # 若用户粘贴了末尾带 /v1 的 Base URL，剥离 /v1 以便统一拼接 /v1/dashboard/* 与 /api/user/self
        if base_url.endswith("/v1"):
            base_url = base_url[:-3].rstrip("/")

        await self.ensure_safe_url(base_url)

        oneapi_user_id = str(context.ext_config.get("oneapi_user_id") or "").strip()
        token = context.secret.strip()  # type: ignore[union-attr]

        if oneapi_user_id:
            return await self._check_user_self_mode(
                context=context,
                base_url=base_url,
                token=token,
                user_id=oneapi_user_id,
                started_perf=started_perf,
            )
        return await self._check_billing_compat_mode(
            context=context,
            base_url=base_url,
            token=token,
            started_perf=started_perf,
        )

    async def _check_billing_compat_mode(
        self,
        *,
        context: ProbeContext,
        base_url: str,
        token: str,
        started_perf: float,
    ) -> ProbeResult:
        """模式①：未填 `oneapi_user_id` 时走 `/v1/dashboard/billing/subscription` + `usage`。"""
        sub_url = f"{base_url}/v1/dashboard/billing/subscription"
        usage_url = f"{base_url}/v1/dashboard/billing/usage"
        headers = {"Authorization": f"Bearer {token}"}

        async with self.create_http_client(context.timeout_sec) as client:
            sub_resp = await client.get(sub_url, headers=headers)
            if sub_resp.status_code >= 400:
                elapsed = int((time.perf_counter() - started_perf) * 1000)
                return self.build_error_result(
                    context=context,
                    latency_ms=elapsed,
                    message=f"OneAPI 额度接口异常 ({sub_resp.status_code}): {_extract_upstream_error_hint(sub_resp)}",
                )

            usage_resp = await client.get(usage_url, headers=headers)
            if usage_resp.status_code >= 400:
                elapsed = int((time.perf_counter() - started_perf) * 1000)
                return self.build_error_result(
                    context=context,
                    latency_ms=elapsed,
                    message=f"OneAPI 用量接口异常 ({usage_resp.status_code}): {_extract_upstream_error_hint(usage_resp)}",
                )

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        try:
            sub_body = sub_resp.json()
            usage_body = usage_resp.json()
        except ValueError as exc:
            raise ValueError("OneAPI billing 接口返回非 JSON 报文") from exc

        if not isinstance(sub_body, dict) or not isinstance(usage_body, dict):
            raise ValueError("OneAPI billing 响应结构不合法")

        hard_limit = parse_decimal_safe(
            sub_body.get("hard_limit_usd", sub_body.get("system_hard_limit_usd")),
            "hard_limit_usd",
        )
        # OpenAI / OneAPI billing usage 接口的 total_usage 单位为美分（cents），需除以 100
        raw_usage_cents = parse_decimal_safe(usage_body.get("total_usage", "0"), "total_usage")
        used_amount = raw_usage_cents / Decimal("100")
        remaining = (hard_limit - used_amount).quantize(FOUR_DP)

        return ProbeResult(
            status="ok",
            value=remaining,
            balance_type=self.capabilities.balance_type,
            currency=(context.currency or "USD").upper(),
            latency_ms=elapsed,
            meta={
                "oneapi_mode": "billing_token",
                "hard_limit_usd": format_decimal_meta(hard_limit),
                "used_usd": format_decimal_meta(used_amount),
            },
        )

    async def _check_user_self_mode(
        self,
        *,
        context: ProbeContext,
        base_url: str,
        token: str,
        user_id: str,
        started_perf: float,
    ) -> ProbeResult:
        """模式②：已填 `oneapi_user_id` 时带 `New-Api-User` 请求 `/api/user/self` 换算总钱包真实配额。"""
        self_url = f"{base_url}/api/user/self"
        headers = {
            "Authorization": f"Bearer {token}",
            "New-Api-User": user_id,
        }

        async with self.create_http_client(context.timeout_sec) as client:
            resp = await client.get(self_url, headers=headers)

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        if resp.status_code >= 400:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"NewAPI /api/user/self 鉴权或请求失败 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise ValueError("NewAPI `/api/user/self` 返回非 JSON 报文") from exc

        if not isinstance(body, dict) or body.get("success") is False:
            msg = str(body.get("message") or "获取账户钱包信息失败") if isinstance(body, dict) else "响应格式异常"
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"NewAPI 返回业务错误: {msg}",
            )

        data = body.get("data")
        if not isinstance(data, dict):
            raise ValueError("NewAPI 响应缺少 `data` 用户对象")

        quota_raw = parse_decimal_safe(data.get("quota"), "data.quota")
        used_quota_raw = parse_decimal_safe(data.get("used_quota", "0"), "data.used_quota")

        # 支持站点或 ext_config 提供自定义 quota_per_unit，未提供时采用 OneAPI/NewAPI 标准 500000
        raw_unit = context.ext_config.get("quota_per_unit") or body.get("quota_per_unit") or data.get("quota_per_unit")
        quota_per_unit = (
            parse_decimal_safe(raw_unit, "quota_per_unit")
            if raw_unit is not None and str(raw_unit).strip() != ""
            else self.DEFAULT_QUOTA_PER_UNIT
        )
        if quota_per_unit <= 0:
            quota_per_unit = self.DEFAULT_QUOTA_PER_UNIT

        remaining = (quota_raw / quota_per_unit).quantize(FOUR_DP)
        used_amount = (used_quota_raw / quota_per_unit).quantize(FOUR_DP)

        return ProbeResult(
            status="ok",
            value=remaining,
            balance_type=self.capabilities.balance_type,
            currency=(context.currency or "USD").upper(),
            latency_ms=elapsed,
            meta={
                "oneapi_mode": "user_self",
                "oneapi_user_id": user_id,
                "quota_per_unit": str(quota_per_unit),
                "used_balance": format_decimal_meta(used_amount),
                "username": str(data.get("username") or ""),
            },
        )

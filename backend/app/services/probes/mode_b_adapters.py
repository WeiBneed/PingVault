"""Mode B（组织级当月消耗账单）两类探针适配器：OpenAI / Anthropic（工程规范 §12.1 / 附录 D-01）。"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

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


def _current_utc_month_start(now: datetime | None = None) -> tuple[int, str]:
    """计算当前 UTC 自然月 1 日 00:00:00 的 Unix 秒级时间戳与 ISO-8601 字符串。"""
    current = (now or datetime.now(UTC)).astimezone(UTC)
    month_start = datetime(current.year, current.month, 1, 0, 0, 0, tzinfo=UTC)
    return int(month_start.timestamp()), month_start.strftime("%Y-%m-%dT%H:%M:%SZ")


class OpenAIUsageAdapter(ProviderAdapter):
    """OpenAI 组织当月消耗探针：`GET https://api.openai.com/v1/organization/costs`。

    解析与鉴权边界（工程规范 §12.1）：
    - 累加当月所有日粒度 bucket 下 `results[].amount.value` 作为当月累计消耗美元金额；
    - 若上游返回 `403`（或 `401` 普通项目 `sk-proj-` Key 无组织账单权限），明确提示必须使用 `sk-admin-` 组织级 Admin Key。
    """

    capabilities = ProviderCapabilities(
        probe_type="openai",
        mode="usage",
        balance_type="usage_only",
        default_currency="USD",
        requires_secret=True,
        requires_target=False,
        default_interval_min=60,
    )

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        base_url = normalize_http_base_url(context.target, default_url="https://api.openai.com")
        if base_url.endswith("/v1/organization/costs"):
            url = base_url
        elif base_url.endswith("/v1"):
            url = f"{base_url}/organization/costs"
        else:
            url = f"{base_url}/v1/organization/costs"

        await self.ensure_safe_url(url)

        month_start_ts, month_start_iso = _current_utc_month_start()
        headers = {"Authorization": f"Bearer {context.secret.strip()}"}  # type: ignore[union-attr]

        total_usd = Decimal("0")
        bucket_count = 0
        next_page: str | None = None

        async with self.create_http_client(context.timeout_sec) as client:
            # 最多翻页 3 次覆盖整月 31 天 bucket，防止异常无限分页阻塞协程
            for _ in range(3):
                params: dict[str, Any] = {"start_time": month_start_ts, "limit": 31}
                if next_page:
                    params["page"] = next_page

                resp = await client.get(url, params=params, headers=headers)
                if resp.status_code == 403:
                    elapsed = int((time.perf_counter() - started_perf) * 1000)
                    return self.build_error_result(
                        context=context,
                        latency_ms=elapsed,
                        message=(
                            "OpenAI 权限不足 (403)：普通 API Key 无法读取账单，需使用 `sk-admin-` 开头的组织级 Admin Key "
                            f"({_extract_upstream_error_hint(resp)})"
                        ),
                    )
                if resp.status_code == 401:
                    elapsed = int((time.perf_counter() - started_perf) * 1000)
                    return self.build_error_result(
                        context=context,
                        latency_ms=elapsed,
                        message=(
                            "OpenAI 鉴权失败 (401)：请确认填写有效的 `sk-admin-` 组织级 Admin Key "
                            f"({_extract_upstream_error_hint(resp)})"
                        ),
                    )
                if resp.status_code >= 400:
                    elapsed = int((time.perf_counter() - started_perf) * 1000)
                    return self.build_error_result(
                        context=context,
                        latency_ms=elapsed,
                        message=f"OpenAI 账单接口异常 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
                    )

                try:
                    body = resp.json()
                except ValueError as exc:
                    raise ValueError("OpenAI costs 接口返回非 JSON 报文") from exc

                if not isinstance(body, dict) or not isinstance(body.get("data"), list):
                    raise ValueError("OpenAI costs 响应缺少 `data` 数组")

                buckets = body["data"]
                bucket_count += len(buckets)
                for bucket in buckets:
                    if not isinstance(bucket, dict):
                        continue
                    results = bucket.get("results")
                    if isinstance(results, list):
                        for item in results:
                            if not isinstance(item, dict):
                                continue
                            amount_obj = item.get("amount")
                            if isinstance(amount_obj, dict) and amount_obj.get("value") is not None:
                                total_usd += parse_decimal_safe(amount_obj["value"], "amount.value")
                    elif isinstance(bucket.get("amount"), dict) and bucket["amount"].get("value") is not None:
                        total_usd += parse_decimal_safe(bucket["amount"]["value"], "bucket.amount.value")

                has_more = bool(body.get("has_more"))
                raw_next = body.get("next_page")
                if has_more and isinstance(raw_next, str) and raw_next.strip():
                    next_page = raw_next.strip()
                else:
                    break

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        quantized = total_usd.quantize(FOUR_DP, rounding=ROUND_HALF_UP)
        return ProbeResult(
            status="ok",
            value=quantized,
            balance_type=self.capabilities.balance_type,
            currency="USD",
            latency_ms=elapsed,
            meta={
                "billing_period_start": month_start_iso,
                "buckets_scanned": bucket_count,
                "month_spend_usd": format_decimal_meta(quantized),
            },
        )


def _extract_anthropic_item_usd(item: dict[str, Any]) -> Decimal:
    """从 Anthropic `cost_report` 单条成本明细中提取金额并统一换算为美元（USD）。

    兼容边界（工程规范 §12.1）：
    - Anthropic 官方 Admin Cost Report 默认以美分（cents，最低货币单位字符串，如 `"125.5"` = `$1.255`）返回 `amount`；
    - 若条目显式提供 `cost_usd` 或嵌套 `{"value": ..., "unit": "usd"}` 则按实际单位解析，默认 `amount` 执行 `/ 100` 美分转美元。
    """
    if "cost_usd" in item and item["cost_usd"] is not None:
        return parse_decimal_safe(item["cost_usd"], "cost_usd")

    raw_amount = item.get("amount")
    if isinstance(raw_amount, dict):
        val = parse_decimal_safe(raw_amount.get("value", "0"), "amount.value")
        unit = str(raw_amount.get("unit") or raw_amount.get("currency_unit") or "cents").lower()
        if unit in {"usd", "dollar", "dollars"}:
            return val
        return val / Decimal("100")

    if raw_amount is not None:
        val = parse_decimal_safe(raw_amount, "amount")
        unit_hint = str(item.get("unit") or item.get("amount_unit") or "cents").lower()
        if unit_hint in {"usd", "dollar", "dollars"}:
            return val
        return val / Decimal("100")

    if "cents" in item and item["cents"] is not None:
        return parse_decimal_safe(item["cents"], "cents") / Decimal("100")

    return Decimal("0")


class AnthropicUsageAdapter(ProviderAdapter):
    """Anthropic 组织当月消耗探针：`GET https://api.anthropic.com/v1/organizations/cost_report`。

    解析与鉴权边界（工程规范 §12.1）：
    - 请求头携带 `x-api-key: {admin_key}` 与 `anthropic-version: 2023-06-01`；
    - 遍历当月时间桶累加美分成本并换算为美元（`cents / 100`）；
    - `401 / 403` 明确提示需使用 `sk-ant-admin` 组织级 Admin Key。
    """

    capabilities = ProviderCapabilities(
        probe_type="anthropic",
        mode="usage",
        balance_type="usage_only",
        default_currency="USD",
        requires_secret=True,
        requires_target=False,
        default_interval_min=60,
    )

    ANTHROPIC_VERSION = "2023-06-01"

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        base_url = normalize_http_base_url(context.target, default_url="https://api.anthropic.com")
        if base_url.endswith("/v1/organizations/cost_report"):
            url = base_url
        elif base_url.endswith("/v1"):
            url = f"{base_url}/organizations/cost_report"
        else:
            url = f"{base_url}/v1/organizations/cost_report"

        await self.ensure_safe_url(url)

        _, month_start_iso = _current_utc_month_start()
        headers = {
            "x-api-key": context.secret.strip(),  # type: ignore[union-attr]
            "anthropic-version": self.ANTHROPIC_VERSION,
        }

        total_usd = Decimal("0")
        bucket_count = 0
        next_page: str | None = None

        async with self.create_http_client(context.timeout_sec) as client:
            for _ in range(3):
                params: dict[str, Any] = {"starting_at": month_start_iso, "limit": 31}
                if next_page:
                    params["page"] = next_page

                resp = await client.get(url, params=params, headers=headers)
                if resp.status_code in (401, 403):
                    elapsed = int((time.perf_counter() - started_perf) * 1000)
                    return self.build_error_result(
                        context=context,
                        latency_ms=elapsed,
                        message=(
                            f"Anthropic 鉴权或权限失败 ({resp.status_code})：普通推理 Key 无权查账单，"
                            f"需使用 `sk-ant-admin` 开头的组织级 Admin Key ({_extract_upstream_error_hint(resp)})"
                        ),
                    )
                if resp.status_code >= 400:
                    elapsed = int((time.perf_counter() - started_perf) * 1000)
                    return self.build_error_result(
                        context=context,
                        latency_ms=elapsed,
                        message=f"Anthropic 成本报表接口异常 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
                    )

                try:
                    body = resp.json()
                except ValueError as exc:
                    raise ValueError("Anthropic cost_report 接口返回非 JSON 报文") from exc

                if not isinstance(body, dict) or not isinstance(body.get("data"), list):
                    raise ValueError("Anthropic cost_report 响应缺少 `data` 数组")

                buckets = body["data"]
                bucket_count += len(buckets)
                for entry in buckets:
                    if not isinstance(entry, dict):
                        continue
                    nested_results = entry.get("results")
                    if isinstance(nested_results, list):
                        for sub_item in nested_results:
                            if isinstance(sub_item, dict):
                                total_usd += _extract_anthropic_item_usd(sub_item)
                    else:
                        total_usd += _extract_anthropic_item_usd(entry)

                has_more = bool(body.get("has_more"))
                raw_next = body.get("next_page")
                if has_more and isinstance(raw_next, str) and raw_next.strip():
                    next_page = raw_next.strip()
                else:
                    break

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        quantized = total_usd.quantize(FOUR_DP, rounding=ROUND_HALF_UP)
        return ProbeResult(
            status="ok",
            value=quantized,
            balance_type=self.capabilities.balance_type,
            currency="USD",
            latency_ms=elapsed,
            meta={
                "billing_period_start": month_start_iso,
                "buckets_scanned": bucket_count,
                "month_spend_usd": format_decimal_meta(quantized),
            },
        )

"""国内三大公有云财务余额探针适配器：阿里云 BSS / 腾讯云 Billing / 火山引擎 Billing（零第三方臃肿 SDK）。

安全与凭证约定：
- 用户在前端填写只读财务权限子账号的 `AccessKey ID` 与 `AccessKey Secret`，以 `ak_id:ak_secret`（或 JSON）
  组合格式统一经 `AES-256-GCM` 加密存入 `probes.encrypted_secret`；
- 阿里云使用标准 RPC `HMAC-SHA1` 签名调用 `bssopenapi.aliyuncs.com` -> `QueryAccountBalance`；
- 腾讯云使用标准 V3 `TC3-HMAC-SHA256` 签名调用 `billing.tencentcloudapi.com` -> `DescribeAccountBalance`；
- 火山引擎使用标准 `HMAC-SHA256` (SigV4 同源) 签名调用 `billing.volcengineapi.com` -> `QueryBalanceAcct`。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import urllib.parse
import uuid
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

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
from app.services.probes.mode_a_adapters import _extract_upstream_error_hint


def parse_ak_sk_secret(raw_secret: str | None) -> tuple[str, str]:
    """解析组合存储的 `AccessKeyId:AccessKeySecret` 或 JSON `{"ak": "...", "sk": "..."}` 凭证对。"""
    cleaned = (raw_secret or "").strip()
    if not cleaned:
        raise ValueError("缺少公有云 AccessKey ID 与 AccessKey Secret 凭证")

    if cleaned.startswith("{"):
        try:
            obj = json.loads(cleaned)
            if isinstance(obj, dict):
                ak = str(obj.get("ak") or obj.get("access_key_id") or "").strip()
                sk = str(obj.get("sk") or obj.get("access_key_secret") or "").strip()
                if ak and sk:
                    return ak, sk
        except ValueError:
            pass

    if ":" in cleaned:
        ak, sk = cleaned.split(":", 1)
        ak, sk = ak.strip(), sk.strip()
        if ak and sk:
            return ak, sk

    raise ValueError("公有云凭证格式应为 `AccessKeyId:AccessKeySecret`（请在弹窗两个输入框中分别填写 ID 与 Secret）")


def _percent_encode_rfc3986(val: str) -> str:
    """阿里云 RPC 签名规范要求的 RFC 3986 URL 编码（空格转 %20，~ 不编码）。"""
    return urllib.parse.quote(str(val), safe="-_.~")


def build_aliyun_rpc_signed_params(
    *,
    access_key_id: str,
    access_key_secret: str,
    action: str,
    version: str,
    timestamp_iso: str | None = None,
    nonce: str | None = None,
    extra_params: dict[str, str] | None = None,
    http_method: str = "POST",
) -> dict[str, str]:
    """生成符合阿里云 OpenAPI RPC 规范的 `HMAC-SHA1` 签名参数字典（纯标准库实现，可确定性单测）。"""
    ts = timestamp_iso or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    sig_nonce = nonce or uuid.uuid4().hex
    params: dict[str, str] = {
        "Format": "JSON",
        "Version": version,
        "AccessKeyId": access_key_id,
        "SignatureMethod": "HMAC-SHA1",
        "Timestamp": ts,
        "SignatureVersion": "1.0",
        "SignatureNonce": sig_nonce,
        "Action": action,
    }
    if extra_params:
        params.update(extra_params)

    sorted_items = sorted(params.items(), key=lambda kv: kv[0])
    canonicalized_query = "&".join(
        f"{_percent_encode_rfc3986(k)}={_percent_encode_rfc3986(v)}" for k, v in sorted_items
    )
    string_to_sign = (
        f"{http_method.upper()}&{_percent_encode_rfc3986('/')}&"
        f"{_percent_encode_rfc3986(canonicalized_query)}"
    )
    signing_key = f"{access_key_secret}&".encode()
    digest = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha1).digest()
    params["Signature"] = base64.b64encode(digest).decode("ascii")
    return params


def _hmac_sha256_bytes(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def build_tencent_tc3_headers(
    *,
    secret_id: str,
    secret_key: str,
    service: str,
    host: str,
    action: str,
    version: str,
    payload_json: str = "{}",
    timestamp: int | None = None,
) -> dict[str, str]:
    """生成腾讯云 API 3.0 标准 `TC3-HMAC-SHA256` 签名请求头。"""
    ts = int(timestamp if timestamp is not None else time.time())
    date_utc = datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%d")
    content_type = "application/json; charset=utf-8"

    hashed_payload = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
    canonical_headers = f"content-type:{content_type}\nhost:{host.lower()}\nx-tc-action:{action.lower()}\n"
    signed_headers = "content-type;host;x-tc-action"
    canonical_request = (
        f"POST\n/\n\n{canonical_headers}\n{signed_headers}\n{hashed_payload}"
    )

    credential_scope = f"{date_utc}/{service}/tc3_request"
    hashed_canonical = hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()
    string_to_sign = f"TC3-HMAC-SHA256\n{ts}\n{credential_scope}\n{hashed_canonical}"

    secret_date = _hmac_sha256_bytes(f"TC3{secret_key}".encode(), date_utc)
    secret_service = _hmac_sha256_bytes(secret_date, service)
    secret_signing = _hmac_sha256_bytes(secret_service, "tc3_request")
    signature = hmac.new(secret_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    authorization = (
        f"TC3-HMAC-SHA256 Credential={secret_id}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return {
        "Authorization": authorization,
        "Content-Type": content_type,
        "Host": host,
        "X-TC-Action": action,
        "X-TC-Version": version,
        "X-TC-Timestamp": str(ts),
    }


def build_volcengine_sigv4_headers(
    *,
    access_key: str,
    secret_key: str,
    host: str,
    region: str,
    service: str,
    action: str,
    version: str,
    payload_json: str = "{}",
    now_utc: datetime | None = None,
) -> tuple[str, dict[str, str]]:
    """生成火山引擎 OpenAPI 标准 `HMAC-SHA256` (SigV4) 签名查询串与请求头。"""
    dt = (now_utc or datetime.now(UTC)).astimezone(UTC)
    x_date = dt.strftime("%Y%m%dT%H%M%SZ")
    short_date = dt.strftime("%Y%m%d")
    content_type = "application/json; charset=utf-8"

    query_params = [("Action", action), ("Version", version)]
    canonical_querystring = "&".join(
        f"{_percent_encode_rfc3986(k)}={_percent_encode_rfc3986(v)}" for k, v in query_params
    )
    payload_hash = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()

    canonical_headers = (
        f"content-type:{content_type}\n"
        f"host:{host.lower()}\n"
        f"x-content-sha256:{payload_hash}\n"
        f"x-date:{x_date}\n"
    )
    signed_headers = "content-type;host;x-content-sha256;x-date"
    canonical_request = (
        f"POST\n/\n{canonical_querystring}\n{canonical_headers}\n{signed_headers}\n{payload_hash}"
    )

    credential_scope = f"{short_date}/{region}/{service}/request"
    hashed_canonical = hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()
    string_to_sign = f"HMAC-SHA256\n{x_date}\n{credential_scope}\n{hashed_canonical}"

    k_date = _hmac_sha256_bytes(secret_key.encode("utf-8"), short_date)
    k_region = _hmac_sha256_bytes(k_date, region)
    k_service = _hmac_sha256_bytes(k_region, service)
    k_signing = _hmac_sha256_bytes(k_service, "request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    authorization = (
        f"HMAC-SHA256 Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    headers = {
        "Authorization": authorization,
        "Content-Type": content_type,
        "Host": host,
        "X-Date": x_date,
        "X-Content-Sha256": payload_hash,
    }
    return canonical_querystring, headers


def _clean_money_string(raw: Any) -> str:
    """剥离阿里云财务接口返回的千分位逗号（如 `'1,234.56'` -> `'1234.56'`）。"""
    if raw is None:
        raise ValueError("金额字段为空")
    return str(raw).replace(",", "").strip()


class AliyunBillingAdapter(ProviderAdapter):
    """阿里云主账户/百炼财务余额探针：`POST https://bssopenapi.aliyuncs.com` (`QueryAccountBalance`)。"""

    capabilities = ProviderCapabilities(
        probe_type="aliyun_billing",
        mode="balance",
        balance_type="official",
        default_currency="CNY",
        requires_secret=True,
        requires_target=False,
        default_interval_min=60,
    )

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        try:
            ak, sk = parse_ak_sk_secret(context.secret)
        except ValueError as exc:
            return self.build_error_result(
                context=context,
                latency_ms=int((time.perf_counter() - started_perf) * 1000),
                message=str(exc),
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        base_url = normalize_http_base_url(context.target, default_url="https://bssopenapi.aliyuncs.com")
        await self.ensure_safe_url(base_url)

        signed_params = build_aliyun_rpc_signed_params(
            access_key_id=ak,
            access_key_secret=sk,
            action="QueryAccountBalance",
            version="2017-12-14",
            http_method="POST",
        )

        async with self.create_http_client(context.timeout_sec) as client:
            resp = await client.post(
                f"{base_url}/",
                data=signed_params,
                headers={"Accept": "application/json"},
            )

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        try:
            body = resp.json()
        except ValueError as exc:
            if resp.status_code >= 400:
                return self.build_error_result(
                    context=context,
                    latency_ms=elapsed,
                    message=f"阿里云 BSS 接口异常 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
                )
            raise ValueError("阿里云 BSS 返回非 JSON 报文") from exc

        if resp.status_code >= 400 or (isinstance(body, dict) and body.get("Success") is False):
            err_code = body.get("Code", resp.status_code) if isinstance(body, dict) else resp.status_code
            err_msg = body.get("Message", _extract_upstream_error_hint(resp)) if isinstance(body, dict) else ""
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"阿里云财务查询失败 ({err_code}): {str(err_msg)[:180]}",
            )

        data = body.get("Data") if isinstance(body, dict) else None
        if not isinstance(data, dict):
            raise ValueError("阿里云响应缺少 `Data` 对象")

        raw_avail = data.get("AvailableAmount")
        if raw_avail is None:
            raw_avail = data.get("AvailableCashAmount")
        avail_dec = parse_decimal_safe(_clean_money_string(raw_avail), "Data.AvailableAmount").quantize(
            FOUR_DP, rounding=ROUND_HALF_UP
        )
        currency = str(data.get("Currency") or context.currency or "CNY").upper()

        meta: dict[str, Any] = {}
        for src_k, dst_k in (
            ("AvailableCashAmount", "cash_balance"),
            ("CreditAmount", "credit_amount"),
            ("MybankCreditAmount", "mybank_credit"),
        ):
            if data.get(src_k) is not None:
                try:
                    meta[dst_k] = format_decimal_meta(
                        parse_decimal_safe(_clean_money_string(data[src_k]), src_k)
                    )
                except ValueError:
                    continue

        return ProbeResult(
            status="ok",
            value=avail_dec,
            balance_type=self.capabilities.balance_type,
            currency=currency,
            latency_ms=elapsed,
            meta=meta,
        )


class TencentBillingAdapter(ProviderAdapter):
    """腾讯云账户余额探针：`POST https://billing.tencentcloudapi.com` (`DescribeAccountBalance`)。"""

    capabilities = ProviderCapabilities(
        probe_type="tencent_billing",
        mode="balance",
        balance_type="official",
        default_currency="CNY",
        requires_secret=True,
        requires_target=False,
        default_interval_min=60,
    )

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        try:
            secret_id, secret_key = parse_ak_sk_secret(context.secret)
        except ValueError as exc:
            return self.build_error_result(
                context=context,
                latency_ms=int((time.perf_counter() - started_perf) * 1000),
                message=str(exc),
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        base_url = normalize_http_base_url(context.target, default_url="https://billing.tencentcloudapi.com")
        host, _, _ = await self.ensure_safe_url(base_url)

        payload_json = "{}"
        headers = build_tencent_tc3_headers(
            secret_id=secret_id,
            secret_key=secret_key,
            service="billing",
            host=host,
            action="DescribeAccountBalance",
            version="2018-07-09",
            payload_json=payload_json,
        )

        async with self.create_http_client(context.timeout_sec) as client:
            resp = await client.post(f"{base_url}/", content=payload_json.encode("utf-8"), headers=headers)

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        if resp.status_code >= 400:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"腾讯云账单接口异常 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise ValueError("腾讯云账单接口返回非 JSON 报文") from exc

        response_obj = body.get("Response") if isinstance(body, dict) else None
        if not isinstance(response_obj, dict):
            raise ValueError("腾讯云响应缺少 `Response` 对象")

        if isinstance(response_obj.get("Error"), dict):
            err = response_obj["Error"]
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=(
                    f"腾讯云鉴权或权限失败 ({err.get('Code', 'Error')}): "
                    f"{str(err.get('Message', ''))[:180]}"
                ),
            )

        # 腾讯云 DescribeAccountBalance 中 RealBalance / Balance 单位均为“分”（100 分 = 1 元）
        raw_cents = response_obj.get("RealBalance")
        if raw_cents is None:
            raw_cents = response_obj.get("Balance")
        cents_dec = parse_decimal_safe(raw_cents, "Response.RealBalance")
        cny_value = (cents_dec / Decimal("100")).quantize(FOUR_DP, rounding=ROUND_HALF_UP)

        meta: dict[str, Any] = {}
        for src_k, dst_k in (
            ("CashAccountBalance", "cash_balance"),
            ("IncomeIntoAccountBalance", "voucher_balance"),
            ("OweAmount", "owe_amount"),
        ):
            if response_obj.get(src_k) is not None:
                try:
                    val_yuan = parse_decimal_safe(response_obj[src_k], src_k) / Decimal("100")
                    meta[dst_k] = format_decimal_meta(val_yuan)
                except ValueError:
                    continue

        return ProbeResult(
            status="ok",
            value=cny_value,
            balance_type=self.capabilities.balance_type,
            currency="CNY",
            latency_ms=elapsed,
            meta=meta,
        )


class VolcengineBillingAdapter(ProviderAdapter):
    """火山引擎账户余额探针：`POST https://billing.volcengineapi.com/?Action=QueryBalanceAcct&Version=2022-01-01`。"""

    capabilities = ProviderCapabilities(
        probe_type="volcengine_billing",
        mode="balance",
        balance_type="official",
        default_currency="CNY",
        requires_secret=True,
        requires_target=False,
        default_interval_min=60,
    )

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        try:
            ak, sk = parse_ak_sk_secret(context.secret)
        except ValueError as exc:
            return self.build_error_result(
                context=context,
                latency_ms=int((time.perf_counter() - started_perf) * 1000),
                message=str(exc),
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        base_url = normalize_http_base_url(context.target, default_url="https://billing.volcengineapi.com")
        host, _, _ = await self.ensure_safe_url(base_url)

        payload_json = "{}"
        qs, headers = build_volcengine_sigv4_headers(
            access_key=ak,
            secret_key=sk,
            host=host,
            region="cn-north-1",
            service="billing",
            action="QueryBalanceAcct",
            version="2022-01-01",
            payload_json=payload_json,
        )

        async with self.create_http_client(context.timeout_sec) as client:
            resp = await client.post(
                f"{base_url}/?{qs}",
                content=payload_json.encode("utf-8"),
                headers=headers,
            )

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        try:
            body = resp.json()
        except ValueError as exc:
            if resp.status_code >= 400:
                return self.build_error_result(
                    context=context,
                    latency_ms=elapsed,
                    message=f"火山引擎财务接口异常 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
                )
            raise ValueError("火山引擎返回非 JSON 报文") from exc

        meta_info = body.get("ResponseMetadata") if isinstance(body, dict) else None
        if isinstance(meta_info, dict) and isinstance(meta_info.get("Error"), dict):
            err = meta_info["Error"]
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=(
                    f"火山引擎财务鉴权失败 ({err.get('Code', resp.status_code)}): "
                    f"{str(err.get('Message', ''))[:180]}"
                ),
            )
        if resp.status_code >= 400:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"火山引擎接口异常 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )

        result_obj = body.get("Result") if isinstance(body, dict) else None
        if not isinstance(result_obj, dict):
            raise ValueError("火山引擎响应缺少 `Result` 对象")

        raw_avail = result_obj.get("AvailableBalance")
        avail_dec = parse_decimal_safe(_clean_money_string(raw_avail), "Result.AvailableBalance").quantize(
            FOUR_DP, rounding=ROUND_HALF_UP
        )

        meta: dict[str, Any] = {}
        for src_k, dst_k in (
            ("CashBalance", "cash_balance"),
            ("FreezeAmount", "freeze_amount"),
            ("ArrearsBalance", "arrears_balance"),
        ):
            if result_obj.get(src_k) is not None:
                try:
                    meta[dst_k] = format_decimal_meta(
                        parse_decimal_safe(_clean_money_string(result_obj[src_k]), src_k)
                    )
                except ValueError:
                    continue

        return ProbeResult(
            status="ok",
            value=avail_dec,
            balance_type=self.capabilities.balance_type,
            currency="CNY",
            latency_ms=elapsed,
            meta=meta,
        )

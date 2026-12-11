"""AI 编程助手配额燃料表探针驱动：Claude Code / GitHub Copilot / Cursor Pro / OpenAI Codex CLI。

借鉴开源本地优先工具（`CodexBar` / `UsageAtlas`）的核心机制，遵循 PingVault 隐私与安全红线：
1. 支持双凭证来源：
   - 显式填入只读 OAuth / Session Token（经 AES-256-GCM 加密落库，跨端 & Docker 通用）；
   - 当用户在探针表单显式勾选 `use_local_cli_auth=true` 时，按需只读读取本机已登录 CLI/IDE 本地凭证文件
     （`~/.claude/.credentials.json`、`~/.config/github-copilot/apps.json`、Cursor `state.vscdb`、`~/.codex/auth.json`），
     绝不在后台扫描无关目录，也不回写或上传凭证。
2. 统一输出 `mode="quota"`、`currency="PCT"`（当前最紧迫窗口的剩余配额百分比 `0.00 ~ 100.00`），
   并在 `meta` 中返回窗口明细（如 `five_hour_remaining_pct`、`weekly_remaining_pct`、`reset_at`、`used_count` / `limit_count`）。
"""

from __future__ import annotations

import json
import os
import platform
import sqlite3
import time
import urllib.parse
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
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


def _is_local_cli_authorized(ext_config: dict[str, Any]) -> bool:
    raw = str(ext_config.get("use_local_cli_auth", "false")).strip().lower()
    return raw in {"true", "1", "yes", "on"}


def _clamp_pct(val: Decimal) -> Decimal:
    clamped = max(Decimal("0"), min(Decimal("100"), val))
    return clamped.quantize(FOUR_DP, rounding=ROUND_HALF_UP)


def read_local_claude_oauth_token(home_dir: Path | None = None) -> str | None:
    """只读读取本机 Claude Code CLI `~/.claude/.credentials.json` 中的 `claudeAiOauth.accessToken`。"""
    base = home_dir or Path.home()
    candidates = [
        base / ".claude" / ".credentials.json",
        base / ".claude" / "credentials.json",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                oauth = data.get("claudeAiOauth")
                if isinstance(oauth, dict):
                    tok = str(oauth.get("accessToken") or "").strip()
                    if tok:
                        return tok
                tok_flat = str(data.get("accessToken") or data.get("access_token") or "").strip()
                if tok_flat:
                    return tok_flat
        except (OSError, ValueError):
            continue
    return None


def read_local_copilot_oauth_token(home_dir: Path | None = None) -> str | None:
    """只读读取本机 GitHub Copilot CLI/IDE 本地配置 `apps.json` 或 `hosts.json` 中的 `oauth_token`。"""
    base = home_dir or Path.home()
    candidates: list[Path] = [
        base / ".config" / "github-copilot" / "apps.json",
        base / ".config" / "github-copilot" / "hosts.json",
    ]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "github-copilot" / "apps.json")
        candidates.append(Path(local_app_data) / "github-copilot" / "hosts.json")

    for path in candidates:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for entry in data.values():
                    if isinstance(entry, dict):
                        tok = str(entry.get("oauth_token") or "").strip()
                        if tok:
                            return tok
        except (OSError, ValueError):
            continue
    return None


def read_local_codex_oauth_token(home_dir: Path | None = None) -> str | None:
    """只读读取本机 OpenAI Codex CLI `~/.codex/auth.json` 中的 OAuth `access_token`。"""
    base = home_dir or Path.home()
    auth_path = base / ".codex" / "auth.json"
    if not auth_path.is_file():
        return None
    try:
        data = json.loads(auth_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            tokens = data.get("tokens")
            if isinstance(tokens, dict):
                tok = str(tokens.get("access_token") or "").strip()
                if tok:
                    return tok
            tok_flat = str(data.get("access_token") or data.get("OPENAI_API_KEY") or "").strip()
            if tok_flat:
                return tok_flat
    except (OSError, ValueError):
        return None
    return None


def read_local_cursor_access_token(db_path_override: Path | None = None) -> str | None:
    """只读模式（`mode=ro`）读取本机 Cursor 桌面端 `state.vscdb` 中的 `cursorAuth/accessToken`。"""
    candidates: list[Path] = []
    if db_path_override is not None:
        candidates.append(db_path_override)
    else:
        sys_name = platform.system().lower()
        home = Path.home()
        if sys_name == "windows":
            appdata = os.environ.get("APPDATA")
            if appdata:
                candidates.append(Path(appdata) / "Cursor" / "User" / "globalStorage" / "state.vscdb")
        elif sys_name == "darwin":
            candidates.append(
                home / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage" / "state.vscdb"
            )
        else:
            candidates.append(home / ".config" / "Cursor" / "User" / "globalStorage" / "state.vscdb")

    for db_file in candidates:
        if not db_file.is_file():
            continue
        try:
            uri = f"{db_file.resolve().as_uri()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=1.5)
            try:
                cur = conn.execute(
                    "SELECT value FROM ItemTable WHERE key = 'cursorAuth/accessToken' LIMIT 1"
                )
                row = cur.fetchone()
                if row and row[0]:
                    tok = str(row[0]).strip()
                    if tok:
                        return tok
            finally:
                conn.close()
        except (OSError, sqlite3.Error, ValueError):
            continue
    return None


def _resolve_coding_token(
    context: ProbeContext,
    local_reader: Any,
    provider_label: str,
) -> tuple[str | None, str, str | None]:
    """优先使用探针显式填写的加密凭证；留空且用户授权 `use_local_cli_auth` 时读取本机 CLI 凭证。

    返回 `(token, auth_source, error_message)`。
    """
    explicit = (context.secret or "").strip()
    if explicit:
        return explicit, "manual_token", None

    if _is_local_cli_authorized(context.ext_config):
        local_tok = local_reader()
        if local_tok:
            return local_tok, "local_cli", None
        return (
            None,
            "local_cli",
            f"未在本机检测到已登录的 {provider_label} 本地凭证文件，请先在终端完成登录或直接在探针中粘贴 Token",
        )

    return (
        None,
        "none",
        f"请填写 {provider_label} 访问令牌，或在编辑探针中勾选「授权读取本机 CLI 登录凭证」",
    )


class ClaudeCodeQuotaAdapter(ProviderAdapter):
    """Claude Code (Pro / Max) 5h 与 7d 速率配额窗口探针：`GET https://api.anthropic.com/api/oauth/usage`。"""

    capabilities = ProviderCapabilities(
        probe_type="claude_code",
        mode="quota",
        balance_type="quota_pct",
        default_currency="PCT",
        requires_secret=False,
        requires_target=False,
        default_interval_min=30,
    )

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        token, auth_source, err = _resolve_coding_token(
            context,
            read_local_claude_oauth_token,
            "Claude Code",
        )
        if not token:
            return self.build_error_result(
                context=context,
                latency_ms=int((time.perf_counter() - started_perf) * 1000),
                message=err or "缺少 Claude Code OAuth 凭证",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        base_url = normalize_http_base_url(context.target, default_url="https://api.anthropic.com")
        url = base_url if base_url.endswith("/usage") else f"{base_url}/api/oauth/usage"
        await self.ensure_safe_url(url)

        clean_tok = token[7:].strip() if token.lower().startswith("bearer ") else token
        async with self.create_http_client(context.timeout_sec) as client:
            resp = await client.get(
                url,
                headers={
                    "Authorization": f"Bearer {clean_tok}",
                    "anthropic-beta": "oauth-2025-04-20",
                    "Accept": "application/json",
                },
            )

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        if resp.status_code in (401, 403):
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=(
                    f"Claude Code OAuth 令牌已过期或无权限 ({resp.status_code})，请在终端运行 `claude` 刷新登录: "
                    f"{_extract_upstream_error_hint(resp)}"
                ),
            )
        if resp.status_code >= 400:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"Claude Code 配额接口异常 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise ValueError("Claude Code 配额接口返回非 JSON 报文") from exc
        if not isinstance(body, dict):
            raise ValueError("Claude Code 配额响应结构非法")

        # Anthropic OAuth usage 返回 five_hour: {utilization: 0~100 (或 0~1), resets_at: ISO}
        # 以及 seven_day: {utilization: ..., resets_at: ISO}
        windows: list[tuple[str, dict[str, Any]]] = []
        for win_key in ("five_hour", "seven_day", "seven_day_sonnet"):
            win_obj = body.get(win_key)
            if isinstance(win_obj, dict) and win_obj.get("utilization") is not None:
                windows.append((win_key, win_obj))

        if not windows:
            raise ValueError("Claude Code 响应缺少 `five_hour` / `seven_day` 配额窗口数据")

        meta: dict[str, Any] = {"auth_source": auth_source}
        remaining_candidates: list[Decimal] = []
        primary_reset: str = ""

        for win_key, win_obj in windows:
            raw_util = parse_decimal_safe(win_obj.get("utilization"), f"{win_key}.utilization")
            # 兼容 0.0~1.0 小数或 0~100 百分比两种表达（>1 视为已是百分比；==1 若带小数点且 <=1.0 按百分比安全兜底）
            util_pct = raw_util * Decimal("100") if (Decimal("0") < raw_util <= Decimal("1") and "." in str(win_obj.get("utilization")) and Decimal(str(win_obj.get("utilization"))) <= Decimal("1.0")) else raw_util
            rem_pct = _clamp_pct(Decimal("100") - util_pct)
            remaining_candidates.append(rem_pct)

            if win_key == "five_hour":
                meta["five_hour_remaining_pct"] = format_decimal_meta(rem_pct)
                if win_obj.get("resets_at"):
                    primary_reset = str(win_obj["resets_at"])
                    meta["reset_at"] = primary_reset
            elif win_key == "seven_day":
                meta["weekly_remaining_pct"] = format_decimal_meta(rem_pct)
                if not primary_reset and win_obj.get("resets_at"):
                    meta["reset_at"] = str(win_obj["resets_at"])

        # 取最紧迫（剩余最少）的窗口作为主燃料表读数（优先暴露即将撞墙的 5h 或周限流）
        bottleneck_remaining = min(remaining_candidates)

        return ProbeResult(
            status="ok",
            value=bottleneck_remaining,
            balance_type=self.capabilities.balance_type,
            currency="PCT",
            latency_ms=elapsed,
            meta=meta,
        )


class GitHubCopilotQuotaAdapter(ProviderAdapter):
    """GitHub Copilot 月度高级请求（Premium Interactions）配额探针：`GET https://api.github.com/copilot_internal/user`。"""

    capabilities = ProviderCapabilities(
        probe_type="github_copilot",
        mode="quota",
        balance_type="quota_pct",
        default_currency="PCT",
        requires_secret=False,
        requires_target=False,
        default_interval_min=60,
    )

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        token, auth_source, err = _resolve_coding_token(
            context,
            read_local_copilot_oauth_token,
            "GitHub Copilot",
        )
        if not token:
            return self.build_error_result(
                context=context,
                latency_ms=int((time.perf_counter() - started_perf) * 1000),
                message=err or "缺少 GitHub Copilot 访问令牌",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        base_url = normalize_http_base_url(context.target, default_url="https://api.github.com")
        url = base_url if base_url.endswith("/copilot_internal/user") else f"{base_url}/copilot_internal/user"
        await self.ensure_safe_url(url)

        clean_tok = token.split()[-1] if token.lower().startswith(("bearer ", "token ")) else token
        async with self.create_http_client(context.timeout_sec) as client:
            resp = await client.get(
                url,
                headers={
                    "Authorization": f"token {clean_tok}",
                    "Accept": "application/json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
            )

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        if resp.status_code in (401, 403):
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"GitHub Copilot 令牌无效或无权限 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )
        if resp.status_code >= 400:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"GitHub Copilot 接口异常 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise ValueError("GitHub Copilot 返回非 JSON 报文") from exc
        if not isinstance(body, dict):
            raise ValueError("GitHub Copilot 响应结构非法")

        snapshots = body.get("quota_snapshots")
        meta: dict[str, Any] = {"auth_source": auth_source}
        if body.get("copilot_plan"):
            meta["plan"] = str(body["copilot_plan"])
        if body.get("quota_reset_date"):
            meta["reset_at"] = str(body["quota_reset_date"])

        remaining_pct: Decimal | None = None
        if isinstance(snapshots, dict):
            prem = snapshots.get("premium_interactions") or snapshots.get("chat")
            if isinstance(prem, dict):
                if prem.get("unlimited") is True:
                    remaining_pct = Decimal("100.0000")
                    meta["quota_summary"] = "无限额度 (Unlimited)"
                elif prem.get("percent_remaining") is not None:
                    remaining_pct = _clamp_pct(
                        parse_decimal_safe(prem["percent_remaining"], "percent_remaining")
                    )
                elif prem.get("entitlement") is not None and prem.get("remaining") is not None:
                    ent = parse_decimal_safe(prem["entitlement"], "entitlement")
                    rem = parse_decimal_safe(prem["remaining"], "remaining")
                    remaining_pct = _clamp_pct((rem / ent) * Decimal("100")) if ent > 0 else Decimal("0")

                if prem.get("entitlement") is not None and prem.get("remaining") is not None:
                    ent_i = int(parse_decimal_safe(prem["entitlement"], "entitlement"))
                    rem_i = int(parse_decimal_safe(prem["remaining"], "remaining"))
                    meta["quota_summary"] = f"剩余 {rem_i} / 总计 {ent_i} 次"

        if remaining_pct is None:
            raise ValueError("GitHub Copilot 响应缺少 `quota_snapshots.premium_interactions` 配额数据")

        return ProbeResult(
            status="ok",
            value=remaining_pct,
            balance_type=self.capabilities.balance_type,
            currency="PCT",
            latency_ms=elapsed,
            meta=meta,
        )


class CursorQuotaAdapter(ProviderAdapter):
    """Cursor Pro 月度快速请求（Fast Requests）配额探针：`GET https://www.cursor.com/api/usage`。"""

    capabilities = ProviderCapabilities(
        probe_type="cursor_quota",
        mode="quota",
        balance_type="quota_pct",
        default_currency="PCT",
        requires_secret=False,
        requires_target=False,
        default_interval_min=60,
    )

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        token, auth_source, err = _resolve_coding_token(
            context,
            read_local_cursor_access_token,
            "Cursor",
        )
        if not token:
            return self.build_error_result(
                context=context,
                latency_ms=int((time.perf_counter() - started_perf) * 1000),
                message=err or "缺少 Cursor Session Token",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        base_url = normalize_http_base_url(context.target, default_url="https://www.cursor.com")
        url = base_url if base_url.endswith("/api/usage") else f"{base_url}/api/usage"
        await self.ensure_safe_url(url)

        # 兼容两种格式：① Web Cookie `user_01XXX%3A%3AeyJ...` 或 `user_01XXX::eyJ...` ② 桌面端纯 JWT `eyJ...`
        unquoted = urllib.parse.unquote(token.strip())
        headers: dict[str, str] = {"Accept": "application/json"}
        params: dict[str, str] = {}
        if "::" in unquoted:
            user_id, jwt_part = unquoted.split("::", 1)
            params["user"] = user_id.strip()
            cookie_val = urllib.parse.quote(f"{user_id.strip()}::{jwt_part.strip()}", safe="")
            headers["Cookie"] = f"WorkosCursorSessionToken={cookie_val}"
        else:
            headers["Authorization"] = f"Bearer {unquoted}"
            headers["Cookie"] = f"WorkosCursorSessionToken={unquoted}"

        async with self.create_http_client(context.timeout_sec) as client:
            resp = await client.get(url, params=params or None, headers=headers)

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        if resp.status_code in (401, 403):
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"Cursor 登录凭证已失效 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )
        if resp.status_code >= 400:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"Cursor 配额接口异常 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise ValueError("Cursor 配额接口返回非 JSON 报文") from exc
        if not isinstance(body, dict):
            raise ValueError("Cursor 配额响应结构非法")

        # Cursor /api/usage 典型结构: {"gpt-4": {"numRequests": 120, "maxRequestUsage": 500}, "startOfMonth": "..."}
        bucket = body.get("gpt-4")
        if not isinstance(bucket, dict):
            for candidate in body.values():
                if isinstance(candidate, dict) and "numRequests" in candidate and "maxRequestUsage" in candidate:
                    bucket = candidate
                    break
        if not isinstance(bucket, dict) or bucket.get("maxRequestUsage") is None:
            raise ValueError("Cursor 响应缺少 `numRequests` / `maxRequestUsage` 配额字段")

        used_req = parse_decimal_safe(bucket.get("numRequests", 0), "numRequests")
        max_req = parse_decimal_safe(bucket.get("maxRequestUsage"), "maxRequestUsage")
        if max_req <= Decimal("0"):
            rem_pct = Decimal("0.0000")
        else:
            rem_pct = _clamp_pct(((max_req - used_req) / max_req) * Decimal("100"))

        meta: dict[str, Any] = {
            "auth_source": auth_source,
            "quota_summary": f"已用 {int(used_req)} / 上限 {int(max_req)} 次",
        }
        if body.get("startOfMonth"):
            meta["cycle_start"] = str(body["startOfMonth"])

        return ProbeResult(
            status="ok",
            value=rem_pct,
            balance_type=self.capabilities.balance_type,
            currency="PCT",
            latency_ms=elapsed,
            meta=meta,
        )


class CodexCliQuotaAdapter(ProviderAdapter):
    """OpenAI Codex CLI 速率窗口配额探针：`GET https://chatgpt.com/backend-api/wham/usage`。"""

    capabilities = ProviderCapabilities(
        probe_type="codex_cli",
        mode="quota",
        balance_type="quota_pct",
        default_currency="PCT",
        requires_secret=False,
        requires_target=False,
        default_interval_min=30,
    )

    async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
        token, auth_source, err = _resolve_coding_token(
            context,
            read_local_codex_oauth_token,
            "Codex CLI",
        )
        if not token:
            return self.build_error_result(
                context=context,
                latency_ms=int((time.perf_counter() - started_perf) * 1000),
                message=err or "缺少 Codex CLI OAuth 凭证",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

        base_url = normalize_http_base_url(context.target, default_url="https://chatgpt.com")
        url = base_url if base_url.endswith("/usage") else f"{base_url}/backend-api/wham/usage"
        await self.ensure_safe_url(url)

        clean_tok = token[7:].strip() if token.lower().startswith("bearer ") else token
        async with self.create_http_client(context.timeout_sec) as client:
            resp = await client.get(
                url,
                headers={
                    "Authorization": f"Bearer {clean_tok}",
                    "Accept": "application/json",
                },
            )

        elapsed = int((time.perf_counter() - started_perf) * 1000)
        if resp.status_code in (401, 403):
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=(
                    f"Codex OAuth 令牌失效或被拒绝 ({resp.status_code})，请运行 `codex login` 刷新凭证: "
                    f"{_extract_upstream_error_hint(resp)}"
                ),
            )
        if resp.status_code >= 400:
            return self.build_error_result(
                context=context,
                latency_ms=elapsed,
                message=f"Codex 配额接口异常 ({resp.status_code}): {_extract_upstream_error_hint(resp)}",
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise ValueError("Codex 配额接口返回非 JSON 报文") from exc
        if not isinstance(body, dict):
            raise ValueError("Codex 配额响应结构非法")

        rate_limit = body.get("rate_limit")
        if not isinstance(rate_limit, dict):
            raise ValueError("Codex 响应缺少 `rate_limit` 配额字段")

        meta: dict[str, Any] = {"auth_source": auth_source}
        if body.get("plan_type"):
            meta["plan"] = str(body["plan_type"])

        candidates: list[Decimal] = []
        for win_key, meta_label in (
            ("primary_window", "five_hour_remaining_pct"),
            ("secondary_window", "weekly_remaining_pct"),
        ):
            win = rate_limit.get(win_key)
            if isinstance(win, dict) and win.get("used_percent") is not None:
                used_pct = parse_decimal_safe(win["used_percent"], f"{win_key}.used_percent")
                rem = _clamp_pct(Decimal("100") - used_pct)
                candidates.append(rem)
                meta[meta_label] = format_decimal_meta(rem)
                if win_key == "primary_window" and win.get("reset_at") is not None:
                    meta["reset_at"] = str(win["reset_at"])

        if not candidates:
            raise ValueError("Codex `rate_limit` 缺少 `primary_window.used_percent` 数据")

        return ProbeResult(
            status="ok",
            value=min(candidates),
            balance_type=self.capabilities.balance_type,
            currency="PCT",
            latency_ms=elapsed,
            meta=meta,
        )

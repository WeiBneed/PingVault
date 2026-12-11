"""AI 视觉模型配置管理、连通性测试与截图结构化订阅提取服务（工程规范 §5.3 / §5.5 / §12.3）。"""

from __future__ import annotations

import base64
import json
import logging
import re
import time
from collections.abc import Callable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import httpx
from cryptography.exceptions import InvalidTag
from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException, ErrorCode
from app.core.security import decrypt_str, encrypt_str, mask_secret
from app.core.ssrf import validate_target_ssrf
from app.models.pending_item import PendingItem
from app.models.setting import AppSetting
from app.schemas.system import (
    AiConnectivityTestRequest,
    AiConnectivityTestResponse,
    AppearanceSchema,
    SettingsRead,
    SettingsUpdate,
)
from app.services.csv_import.detector import DetectedCandidate, upsert_candidates_to_inbox
from app.services.fx_service import SUPPORTED_CURRENCIES
from app.services.templates_data import (
    VALID_BILLING_CYCLES,
    match_template_by_name,
)

logger = logging.getLogger("pingvault.vision")

DEFAULT_AI_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_AI_MODEL = "qwen-vl-plus"

_CODE_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)
_TWO_DP = Decimal("0.01")

VISION_SYSTEM_PROMPT = """你是一个专业的订阅账单结构化提取助手。请从用户上传的微信/支付宝自动续费列表、App Store 订阅页或电子收据截图中，精确提取所有周期性订阅项目。
你必须严格只输出一个纯 JSON 对象（不要输出任何解释文字或 Markdown 代码围栏），格式如下：
{
  "items": [
    {
      "service_name": "服务名称",
      "amount": 18.00,
      "currency": "CNY",
      "billing_cycle": "monthly",
      "next_billing_date": "2026-12-20",
      "is_trial": false,
      "confidence": 92,
      "note": "简短来源说明"
    }
  ]
}
硬性规则：
1. currency 仅限 CNY / USD / EUR / HKD / JPY / GBP；
2. billing_cycle 仅限 weekly / monthly / quarterly / yearly；
3. 严禁编造或猜测截图中未明确出现的下次扣款日期！如果截图中看不见具体的下次扣费年月日，next_billing_date 必须输出 null；
4. 若截图中无任何订阅记录，输出 {"items": []}。"""

OpenAIClientFactory = Callable[[str, str, float], Any]


def _default_openai_factory(api_key: str, base_url: str, timeout_sec: float) -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=timeout_sec,
        max_retries=0,
    )


def detect_image_mime(raw_bytes: bytes) -> str:
    """基于文件头魔数（Magic Bytes）校验截图真实 MIME 类型，拦截伪造后缀。"""
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "image/webp"
    raise AppException(
        code=ErrorCode.VALIDATION_ERROR,
        message="不支持的图片格式：仅允许上传 PNG、JPEG 或 WebP 截图",
        status_code=422,
        detail={"field": "file"},
    )


async def _load_settings_map(session: AsyncSession) -> dict[str, AppSetting]:
    rows = (await session.execute(select(AppSetting))).scalars().all()
    return {row.key: row for row in rows}


async def _upsert_app_setting(
    session: AsyncSession,
    key: str,
    value: str,
    *,
    is_encrypted: bool = False,
) -> None:
    existing = await session.get(AppSetting, key)
    if existing is None:
        session.add(AppSetting(key=key, value=value, is_encrypted=is_encrypted))
    else:
        existing.value = value
        existing.is_encrypted = is_encrypted


def _decrypt_stored_ai_key(
    settings_map: dict[str, AppSetting],
    cfg: Settings,
) -> tuple[str, str]:
    """安全解密库内存储的 ai.api_key；若遇异机恢复导致 InvalidTag 则静默返回空串防崩溃。"""
    key_row = settings_map.get("ai.api_key")
    mask_row = settings_map.get("ai.api_key_mask")
    if key_row is None or not key_row.value.strip():
        return "", ""
    try:
        plain = decrypt_str(key_row.value, settings=cfg)
        mask = mask_row.value if (mask_row and mask_row.value) else mask_secret(plain)
        return plain, mask
    except InvalidTag:
        logger.warning("Stored ai.api_key failed AES-GCM authentication tag check")
        return "", ""


async def get_system_settings(
    session: AsyncSession,
    *,
    settings: Settings | None = None,
) -> SettingsRead:
    """读取全量系统配置（AI 视觉参数、全局告警策略与深海外观配置）。"""
    cfg = settings or get_settings()
    smap = await _load_settings_map(session)
    plain_key, key_mask = _decrypt_stored_ai_key(smap, cfg)

    raw_remind = smap.get("alert.sub_remind_days")
    remind_days = [7, 3]
    if raw_remind and raw_remind.value:
        try:
            parsed_days = json.loads(raw_remind.value)
            if isinstance(parsed_days, list) and all(isinstance(x, int) for x in parsed_days):
                remind_days = parsed_days
        except json.JSONDecodeError:
            pass

    def _get_int(key: str, default: int) -> int:
        row = smap.get(key)
        if row and row.value:
            try:
                return int(row.value)
            except ValueError:
                pass
        return default

    def _get_float(key: str, default: float) -> float:
        row = smap.get(key)
        if row and row.value:
            try:
                return float(row.value)
            except ValueError:
                pass
        return default

    bg_mode_raw = (
        smap.get("appearance.bg_mode").value if "appearance.bg_mode" in smap else "liquid_glass"
    )
    bg_mode = (
        bg_mode_raw
        if bg_mode_raw in ("liquid_glass", "video", "static", "custom_image", "custom_video")
        else "liquid_glass"
    )
    preset_raw = (
        smap.get("appearance.theme_preset").value
        if "appearance.theme_preset" in smap
        else "glacial_sky"
    )
    theme_preset = (
        preset_raw
        if preset_raw in ("glacial_sky", "mint_breeze", "twilight_crystal", "abyss_ocean")
        else "glacial_sky"
    )
    default_brightness = 85 if theme_preset == "abyss_ocean" else 100
    custom_bg_url = smap["appearance.custom_bg_url"].value if "appearance.custom_bg_url" in smap else ""
    brightness = max(40, min(115, _get_int("appearance.brightness", default_brightness)))
    power_save_raw = smap["appearance.power_save"].value if "appearance.power_save" in smap else "false"

    return SettingsRead(
        ai_base_url=(smap["ai.base_url"].value if "ai.base_url" in smap and smap["ai.base_url"].value else DEFAULT_AI_BASE_URL),
        ai_model=(smap["ai.model"].value if "ai.model" in smap and smap["ai.model"].value else DEFAULT_AI_MODEL),
        ai_api_key_mask=key_mask,
        ai_configured=bool(plain_key),
        sub_remind_days=remind_days,
        default_infra_remind_days=_get_int("alert.default_infra_remind_days", 14),
        cooldown_hours=_get_int("alert.cooldown_hours", 24),
        default_spike_multiplier=_get_float("alert.default_spike_multiplier", 3.0),
        appearance=AppearanceSchema(
            bg_mode=bg_mode,  # type: ignore[arg-type]
            theme_preset=theme_preset,  # type: ignore[arg-type]
            custom_bg_url=custom_bg_url,
            brightness=brightness,
            power_save=power_save_raw.lower() == "true",
        ),
    )


async def update_system_settings(
    session: AsyncSession,
    payload: SettingsUpdate,
    *,
    settings: Settings | None = None,
) -> SettingsRead:
    """保存系统设置：校验 AI Base URL SSRF 边界，并在 ai_api_key 留空时保留库内已有加密密钥。"""
    cfg = settings or get_settings()
    smap = await _load_settings_map(session)
    _, existing_mask = _decrypt_stored_ai_key(smap, cfg)

    if payload.ai_base_url is not None and payload.ai_base_url.strip():
        clean_url = payload.ai_base_url.strip()
        await validate_target_ssrf(
            clean_url,
            allow_local=cfg.pingvault_allow_local_ai_url,
            field="ai_base_url",
        )
        await _upsert_app_setting(session, "ai.base_url", clean_url)

    if payload.ai_model is not None and payload.ai_model.strip():
        await _upsert_app_setting(session, "ai.model", payload.ai_model.strip())

    if payload.ai_api_key is not None:
        candidate_key = payload.ai_api_key.strip()
        # 留空或传回原掩码文本时保持数据库现有密文不变
        if candidate_key and candidate_key != existing_mask:
            encrypted = encrypt_str(candidate_key, settings=cfg)
            masked = mask_secret(candidate_key)
            await _upsert_app_setting(session, "ai.api_key", encrypted, is_encrypted=True)
            await _upsert_app_setting(session, "ai.api_key_mask", masked)

    if payload.sub_remind_days is not None:
        clean_days = sorted({int(d) for d in payload.sub_remind_days if 0 <= int(d) <= 90}, reverse=True)
        await _upsert_app_setting(session, "alert.sub_remind_days", json.dumps(clean_days or [7, 3]))

    if payload.default_infra_remind_days is not None:
        await _upsert_app_setting(
            session,
            "alert.default_infra_remind_days",
            str(payload.default_infra_remind_days),
        )

    if payload.cooldown_hours is not None:
        await _upsert_app_setting(session, "alert.cooldown_hours", str(payload.cooldown_hours))

    if payload.default_spike_multiplier is not None:
        await _upsert_app_setting(
            session,
            "alert.default_spike_multiplier",
            str(payload.default_spike_multiplier),
        )

    if payload.appearance is not None:
        app_upd = payload.appearance
        if app_upd.bg_mode is not None:
            await _upsert_app_setting(session, "appearance.bg_mode", app_upd.bg_mode)
        if app_upd.theme_preset is not None:
            await _upsert_app_setting(session, "appearance.theme_preset", app_upd.theme_preset)
        if app_upd.custom_bg_url is not None:
            await _upsert_app_setting(session, "appearance.custom_bg_url", app_upd.custom_bg_url)
        if app_upd.brightness is not None:
            await _upsert_app_setting(session, "appearance.brightness", str(app_upd.brightness))
        if app_upd.power_save is not None:
            await _upsert_app_setting(
                session,
                "appearance.power_save",
                "true" if app_upd.power_save else "false",
            )

    await session.commit()
    return await get_system_settings(session, settings=cfg)


def _map_ai_exception(exc: Exception) -> AppException:
    """将 OpenAI SDK / httpx 上游异常统一映射为脱敏后的 502 AI_UPSTREAM_ERROR。"""
    if isinstance(exc, APITimeoutError | httpx.TimeoutException):
        return AppException(
            code=ErrorCode.AI_UPSTREAM_ERROR,
            message="视觉大模型请求超时（>45s），请检查网络或更换响应更快的模型",
            status_code=502,
        )
    if isinstance(exc, APIStatusError):
        status_code = exc.status_code
        if status_code == 401:
            msg = "视觉大模型 API Key 认证失败（HTTP 401），请核对密钥是否正确"
        elif status_code == 429:
            msg = "视觉大模型触发速率或额度限制（HTTP 429），请稍后重试"
        else:
            msg = f"视觉大模型上游返回错误（HTTP {status_code}）"
        return AppException(code=ErrorCode.AI_UPSTREAM_ERROR, message=msg, status_code=502)
    if isinstance(exc, APIConnectionError | APIError | httpx.HTTPError):
        return AppException(
            code=ErrorCode.AI_UPSTREAM_ERROR,
            message=f"无法连接视觉大模型服务端：{exc}",
            status_code=502,
        )
    return AppException(
        code=ErrorCode.AI_UPSTREAM_ERROR,
        message=f"视觉大模型调用失败：{exc}",
        status_code=502,
    )


async def test_ai_connectivity(
    session: AsyncSession,
    payload: AiConnectivityTestRequest,
    *,
    settings: Settings | None = None,
    client_factory: OpenAIClientFactory = _default_openai_factory,
) -> AiConnectivityTestResponse:
    """发送最小化对话探活请求验证 AI 模型连通性与密钥有效性。"""
    cfg = settings or get_settings()
    smap = await _load_settings_map(session)
    stored_key, stored_mask = _decrypt_stored_ai_key(smap, cfg)

    base_url = (
        payload.base_url.strip()
        if (payload.base_url and payload.base_url.strip())
        else (smap["ai.base_url"].value if "ai.base_url" in smap and smap["ai.base_url"].value else DEFAULT_AI_BASE_URL)
    )
    model = (
        payload.model.strip()
        if (payload.model and payload.model.strip())
        else (smap["ai.model"].value if "ai.model" in smap and smap["ai.model"].value else DEFAULT_AI_MODEL)
    )
    req_key = payload.api_key.strip() if payload.api_key else ""
    api_key = req_key if (req_key and req_key != stored_mask) else stored_key

    if not api_key:
        raise AppException(
            code=ErrorCode.AI_NOT_CONFIGURED,
            message="尚未配置 AI 视觉模型 API Key，请先填写密钥后再测试连通性",
            status_code=400,
        )

    await validate_target_ssrf(
        base_url,
        allow_local=cfg.pingvault_allow_local_ai_url,
        field="base_url",
    )

    started = time.perf_counter()
    client = client_factory(api_key, base_url, 15.0)
    try:
        await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=5,
        )
    except AppException:
        raise
    except Exception as exc:
        raise _map_ai_exception(exc) from exc

    latency_ms = max(1, round((time.perf_counter() - started) * 1000))
    return AiConnectivityTestResponse(ok=True, latency_ms=latency_ms, model=model)


def _strip_json_fences(raw_text: str) -> str:
    """剥离大模型可能包裹的 ```json ... ``` 代码围栏或前后解释废话。"""
    stripped = raw_text.strip()
    fence_match = _CODE_FENCE_RE.match(stripped)
    if fence_match:
        return fence_match.group(1).strip()

    # 若混有前后自然语言说明，定位最外层 '{...}' 或 '[...]'
    first_brace = stripped.find("{")
    last_brace = stripped.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        return stripped[first_brace : last_brace + 1]

    return stripped


def _coerce_currency(raw_cur: Any) -> str:
    if not isinstance(raw_cur, str):
        return "CNY"
    val = raw_cur.strip().upper()
    symbol_map = {"¥": "CNY", "￥": "CNY", "RMB": "CNY", "$": "USD", "€": "EUR", "£": "GBP"}
    mapped = symbol_map.get(val, val)
    return mapped if mapped in SUPPORTED_CURRENCIES else "CNY"


def _coerce_optional_date(raw_date: Any) -> date | None:
    """仅接受合法的 YYYY-MM-DD 日期字符串；缺失、null 或无法解析的字符串安全降级为 None（严禁编造日期）。"""
    if raw_date is None or not isinstance(raw_date, str):
        return None
    cleaned = raw_date.strip()
    if not cleaned or cleaned.lower() in ("null", "none", "unknown", "未知"):
        return None
    try:
        return date.fromisoformat(cleaned[:10])
    except ValueError:
        return None


def parse_vision_json_content(raw_text: str) -> list[DetectedCandidate]:
    """容错解析视觉模型输出：支持剥离 Markdown 围栏，且单条脏数据仅记录警告跳过，不毁整张长图结果（§12.3）。"""
    cleaned_json = _strip_json_fences(raw_text)
    try:
        parsed = json.loads(cleaned_json)
    except json.JSONDecodeError as exc:
        raise AppException(
            code=ErrorCode.AI_UPSTREAM_ERROR,
            message="视觉模型返回的内容无法解析为有效 JSON，请更换清晰截图重试",
            status_code=502,
        ) from exc

    if isinstance(parsed, dict):
        raw_items = parsed.get("items")
    elif isinstance(parsed, list):
        raw_items = parsed
    else:
        raw_items = None

    if not isinstance(raw_items, list):
        raise AppException(
            code=ErrorCode.AI_UPSTREAM_ERROR,
            message="视觉模型响应缺少标准 items 数组结构",
            status_code=502,
        )

    candidates: list[DetectedCandidate] = []
    for idx, entry in enumerate(raw_items):
        if not isinstance(entry, dict):
            logger.warning("Skipping non-object vision item at index %d", idx)
            continue

        raw_name = str(entry.get("service_name") or "").strip()
        if not raw_name:
            logger.warning("Skipping vision item #%d with empty service_name", idx)
            continue

        try:
            amount = Decimal(str(entry.get("amount"))).quantize(_TWO_DP, rounding=ROUND_HALF_UP)
        except (InvalidOperation, ValueError, TypeError):
            logger.warning("Skipping vision item '%s' due to invalid amount", raw_name)
            continue

        if amount <= Decimal("0"):
            logger.warning("Skipping vision item '%s' with non-positive amount %s", raw_name, amount)
            continue

        currency = _coerce_currency(entry.get("currency"))
        raw_cycle = str(entry.get("billing_cycle") or "monthly").strip().lower()
        billing_cycle = raw_cycle if raw_cycle in VALID_BILLING_CYCLES else "monthly"
        next_billing_date = _coerce_optional_date(entry.get("next_billing_date"))
        is_trial = bool(entry.get("is_trial", False))

        try:
            confidence = max(0, min(100, int(entry.get("confidence", 85))))
        except (ValueError, TypeError):
            confidence = 85

        tpl = match_template_by_name(raw_name)
        service_name = tpl.name if tpl else raw_name[:100]
        category = tpl.category if tpl else "其他"
        template_key = tpl.key if tpl else None

        raw_note = str(entry.get("note") or "").strip()
        if not raw_note:
            raw_note = (
                "提取自截图 AI 识别 · 扣费日期未显示，请手动补充"
                if next_billing_date is None
                else "提取自截图 AI 识别"
            )

        candidates.append(
            DetectedCandidate(
                service_name=service_name,
                category=category,
                amount=amount,
                currency=currency,
                billing_cycle=billing_cycle,
                next_billing_date=next_billing_date,
                is_trial=is_trial,
                confidence=confidence,
                raw_summary=raw_note,
                template_key=template_key,
            )
        )

    return candidates


async def import_screenshot_bytes_to_inbox(
    session: AsyncSession,
    raw_bytes: bytes,
    *,
    settings: Settings | None = None,
    client_factory: OpenAIClientFactory = _default_openai_factory,
) -> tuple[int, int, list[PendingItem]]:
    """执行截图 AI 识别完整链路：魔数校验 -> AI Key 前置检查 -> SSRF 校验 -> 多模态提取 -> 草稿箱幂等入库。"""
    if not raw_bytes:
        raise AppException(
            code=ErrorCode.VALIDATION_ERROR,
            message="上传的图片文件为空",
            status_code=422,
            detail={"field": "file"},
        )

    mime_type = detect_image_mime(raw_bytes)
    cfg = settings or get_settings()
    smap = await _load_settings_map(session)
    api_key, _ = _decrypt_stored_ai_key(smap, cfg)

    if not api_key:
        raise AppException(
            code=ErrorCode.AI_NOT_CONFIGURED,
            message="尚未配置 AI 视觉模型 API Key，请前往「通知与设置」配置后再使用截图识别",
            status_code=400,
        )

    base_url = (
        smap["ai.base_url"].value
        if ("ai.base_url" in smap and smap["ai.base_url"].value)
        else DEFAULT_AI_BASE_URL
    )
    model = (
        smap["ai.model"].value
        if ("ai.model" in smap and smap["ai.model"].value)
        else DEFAULT_AI_MODEL
    )

    await validate_target_ssrf(
        base_url,
        allow_local=cfg.pingvault_allow_local_ai_url,
        field="ai_base_url",
    )

    b64_data = base64.b64encode(raw_bytes).decode("ascii")
    data_uri = f"data:{mime_type};base64,{b64_data}"

    client = client_factory(api_key, base_url, 45.0)
    try:
        completion = await client.chat.completions.create(
            model=model,
            temperature=0.1,
            messages=[
                {"role": "system", "content": VISION_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "请提取这张截图中的全部周期订阅项目并按规定输出纯 JSON。"},
                        {"type": "image_url", "image_url": {"url": data_uri}},
                    ],
                },
            ],
        )
    except AppException:
        raise
    except Exception as exc:
        raise _map_ai_exception(exc) from exc

    content = ""
    if getattr(completion, "choices", None):
        first_msg = completion.choices[0].message
        content = str(getattr(first_msg, "content", "") or "")

    candidates = parse_vision_json_content(content)
    return await upsert_candidates_to_inbox(session, candidates, source_type="screenshot")

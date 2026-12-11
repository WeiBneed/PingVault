"""演示数据一键注入、深海背景魔数校验上传与全量脱敏 JSON 备份导出/异机密钥降级恢复服务（工程规范 §5.5 / §9.5）。"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException, ErrorCode
from app.core.security import decrypt_str, encrypt_str, mask_secret
from app.models.notification import AlertLog, NotificationChannel
from app.models.pending_item import PendingItem
from app.models.probe import Probe, ProbeHistory
from app.models.setting import AppSetting
from app.models.subscription import Subscription
from app.schemas.system import (
    AppearanceSchema,
    BackupImportResponse,
    DemoResetResponse,
    DemoSeedResponse,
)
from app.services.subscription_service import get_local_today
from app.services.templates_data import get_template_by_key
from app.services.vision_import import get_system_settings

BACKUP_SCHEMA_VERSION = "1.0"
MAX_BG_IMAGE_BYTES = 10 * 1024 * 1024  # 图片上限 10MB
MAX_BG_VIDEO_BYTES = 30 * 1024 * 1024  # 视频上限 30MB
# 导出与导入时排除本机磁盘强绑定的临时状态键
_EXCLUDED_MACHINE_SETTING_KEYS = frozenset({"appearance.custom_bg_url"})


async def seed_demo_data(
    session: AsyncSession,
    *,
    force: bool = False,
    settings: Settings | None = None,
) -> DemoSeedResponse:
    """注入开箱即用演示数据集（5 项订阅 + 3 条待确认草稿 + 5 个探针及历史采样点）。

    防护规则：
    - 若 subscriptions 或 probes 表非空且未显式传入 force=True，抛出 409 DATA_NOT_EMPTY 供前端弹窗二次确认；
    - 确认 force=True 后按名称幂等追加缺失演示项，避免重复生成多份同名 Demo 记录。
    """
    sub_count = int((await session.execute(select(func.count(Subscription.id)))).scalar_one() or 0)
    probe_count = int((await session.execute(select(func.count(Probe.id)))).scalar_one() or 0)

    if (sub_count > 0 or probe_count > 0) and not force:
        raise AppException(
            code=ErrorCode.DATA_NOT_EMPTY,
            message="当前库内已有订阅或探针数据，是否确认追加演示数据？",
            status_code=409,
            detail={"subscriptions": sub_count, "probes": probe_count},
        )

    today = get_local_today(settings)
    now_utc = datetime.now(UTC)

    existing_sub_names = set((await session.execute(select(Subscription.name))).scalars().all())
    existing_pending_names = set(
        (
            await session.execute(
                select(PendingItem.service_name).where(PendingItem.status == "pending")
            )
        ).scalars().all()
    )
    existing_probe_names = set((await session.execute(select(Probe.name))).scalars().all())

    # 1. 注入 5 条覆盖多币种、试用期与年付折算的演示订阅（对齐 prototype.html）
    demo_sub_specs = [
        ("cursor_pro", "Cursor Pro", Decimal("20.00"), "USD", "monthly", 2, True),
        ("tencent_video", "腾讯视频 VIP", Decimal("25.00"), "CNY", "monthly", 6, False),
        ("aliyun_ecs", "阿里云轻量服务器", Decimal("99.00"), "CNY", "yearly", 9, False),
        ("apple_icloud", "iCloud+ 200GB", Decimal("21.00"), "CNY", "monthly", 14, False),
        ("github_copilot", "GitHub Copilot", Decimal("10.00"), "USD", "monthly", 21, False),
    ]

    subs_added = 0
    tencent_sub_id: int | None = None
    for tpl_key, name, amount, currency, cycle, days_offset, is_trial in demo_sub_specs:
        if name in existing_sub_names:
            if tpl_key == "tencent_video":
                tencent_sub_id = (
                    await session.execute(
                        select(Subscription.id).where(Subscription.name == name).limit(1)
                    )
                ).scalar_one_or_none()
            continue

        tpl = get_template_by_key(tpl_key)
        sub = Subscription(
            name=name,
            icon_code=tpl.icon_code if tpl else name[:2].upper(),
            category=tpl.category if tpl else "其他",
            amount=amount,
            currency=currency,
            billing_cycle=cycle,
            next_billing_date=today + timedelta(days=days_offset),
            is_trial=is_trial,
            status="active",
            cancel_guide=tpl.cancel_guide if tpl else "",
            cancel_url=tpl.cancel_url if tpl else "",
            notes="Demo 演示数据",
            template_key=tpl_key,
        )
        session.add(sub)
        await session.flush()
        subs_added += 1
        if tpl_key == "tencent_video":
            tencent_sub_id = sub.id

    # 2. 注入 3 条待确认导入草稿（覆盖缺失日期琥珀高亮、CSV 周期发现、涨价查重合并三类典型场景）
    demo_pending_specs = [
        PendingItem(
            source_type="screenshot",
            confidence=92,
            service_name="网易云音乐黑胶 VIP",
            category="影音娱乐",
            amount=Decimal("15.00"),
            currency="CNY",
            billing_cycle="monthly",
            next_billing_date=None,
            is_trial=False,
            raw_summary="提取自微信自动续费列表截图 · 扣费日期未识别，请手动补充",
            is_duplicate=False,
            matched_subscription_id=None,
            original_amount=None,
            status="pending",
        ),
        PendingItem(
            source_type="csv",
            confidence=98,
            service_name="百度网盘超级会员",
            category="效率工具",
            amount=Decimal("18.00"),
            currency="CNY",
            billing_cycle="monthly",
            next_billing_date=today + timedelta(days=19),
            is_trial=False,
            raw_summary="微信账单 CSV 扫描：连续 4 个月每月固定日扣款 ¥18.00",
            is_duplicate=False,
            matched_subscription_id=None,
            original_amount=None,
            status="pending",
        ),
        PendingItem(
            source_type="screenshot",
            confidence=88,
            service_name="腾讯视频 VIP",
            category="影音娱乐",
            amount=Decimal("28.00"),
            currency="CNY",
            billing_cycle="monthly",
            next_billing_date=today + timedelta(days=6),
            is_trial=False,
            raw_summary="检测到涨价：原记录 ¥25.00 → 新识别 ¥28.00，确认将自动更新价格",
            is_duplicate=tencent_sub_id is not None,
            matched_subscription_id=tencent_sub_id,
            original_amount=Decimal("25.00") if tencent_sub_id is not None else None,
            status="pending",
        ),
    ]

    pending_added = 0
    for item in demo_pending_specs:
        if item.service_name in existing_pending_names:
            continue
        session.add(item)
        pending_added += 1

    # 3. 注入 5 个覆盖 Mode A / Mode B / RDAP / TLS 的演示资产探针与 8 点历史曲线
    demo_probe_specs = [
        {
            "name": "DeepSeek API",
            "probe_type": "deepseek",
            "mode": "balance",
            "target": "",
            "raw_secret": "sk-demo-deepseek-00008f2a",
            "currency": "CNY",
            "balance_type": "official",
            "threshold_value": Decimal("10.00"),
            "monthly_budget": None,
            "hourly_spike_limit": Decimal("20.00"),
            "check_interval_min": 60,
            "last_status": "warning",
            "last_value": Decimal("4.20"),
            "meta": {"topped_up_balance": "3.20", "granted_balance": "1.00"},
            "series": ["38.00", "34.00", "29.00", "24.00", "18.00", "13.00", "8.50", "4.20"],
        },
        {
            "name": "OpenRouter API",
            "probe_type": "openrouter",
            "mode": "balance",
            "target": "",
            "raw_secret": "sk-or-v1-demo-000091c0",
            "currency": "USD",
            "balance_type": "official",
            "threshold_value": Decimal("5.00"),
            "monthly_budget": None,
            "hourly_spike_limit": Decimal("5.00"),
            "check_interval_min": 60,
            "last_status": "ok",
            "last_value": Decimal("18.45"),
            "meta": {"total_credits": "30.00", "total_usage": "11.55"},
            "series": ["25.00", "24.20", "23.10", "22.00", "21.30", "20.10", "19.20", "18.45"],
        },
        {
            "name": "OpenAI Org",
            "probe_type": "openai",
            "mode": "usage",
            "target": "",
            "raw_secret": "sk-admin-demo-00004e9b",
            "currency": "USD",
            "balance_type": "usage_only",
            "threshold_value": Decimal("80.00"),
            "monthly_budget": Decimal("100.00"),
            "hourly_spike_limit": Decimal("15.00"),
            "check_interval_min": 60,
            "last_status": "ok",
            "last_value": Decimal("42.80"),
            "meta": {"organization": "org-pingvault-demo"},
            "series": ["4.20", "8.50", "14.00", "19.80", "25.40", "31.20", "37.50", "42.80"],
        },
        {
            "name": "pingvault.dev",
            "probe_type": "rdap",
            "mode": "infra",
            "target": "pingvault.dev",
            "raw_secret": None,
            "currency": "DAYS",
            "balance_type": "expiry_days",
            "threshold_value": Decimal("14.00"),
            "monthly_budget": None,
            "hourly_spike_limit": None,
            "check_interval_min": 720,
            "last_status": "ok",
            "last_value": Decimal("260.00"),
            "meta": {"registrar": "Cloudflare, Inc."},
            "series": ["267", "266", "265", "264", "263", "262", "261", "260"],
        },
        {
            "name": "blog.example.com",
            "probe_type": "ssl",
            "mode": "infra",
            "target": "blog.example.com",
            "raw_secret": None,
            "currency": "DAYS",
            "balance_type": "expiry_days",
            "threshold_value": Decimal("14.00"),
            "monthly_budget": None,
            "hourly_spike_limit": None,
            "check_interval_min": 720,
            "last_status": "warning",
            "last_value": Decimal("11.00"),
            "meta": {"issuer": "Let's Encrypt"},
            "series": ["18", "17", "16", "15", "14", "13", "12", "11"],
        },
    ]

    probes_added = 0
    for spec in demo_probe_specs:
        probe_name = str(spec["name"])
        if probe_name in existing_probe_names:
            continue

        raw_secret = spec["raw_secret"]
        encrypted_secret = (
            encrypt_str(str(raw_secret), settings=settings) if raw_secret else None
        )
        secret_mask = mask_secret(str(raw_secret)) if raw_secret else ""

        probe = Probe(
            name=probe_name,
            probe_type=str(spec["probe_type"]),
            mode=str(spec["mode"]),
            target=str(spec["target"]),
            encrypted_secret=encrypted_secret,
            secret_mask=secret_mask,
            currency=str(spec["currency"]),
            balance_type=str(spec["balance_type"]),
            threshold_value=Decimal(spec["threshold_value"]),  # type: ignore[arg-type]
            monthly_budget=spec["monthly_budget"],  # type: ignore[arg-type]
            hourly_spike_limit=spec["hourly_spike_limit"],  # type: ignore[arg-type]
            spike_enabled=spec["mode"] in ("balance", "usage"),
            is_enabled=True,
            check_interval_min=int(spec["check_interval_min"]),  # type: ignore[arg-type]
            last_status=str(spec["last_status"]),
            last_value=Decimal(spec["last_value"]),  # type: ignore[arg-type]
            last_error=None,
            consecutive_failures=0,
            meta_json=json.dumps(spec["meta"], ensure_ascii=False),
            last_checked_at=now_utc - timedelta(minutes=12),
        )
        session.add(probe)
        await session.flush()
        probes_added += 1

        series_vals = [Decimal(v) for v in spec["series"]]  # type: ignore[union-attr]
        total_pts = len(series_vals)
        for idx, pt_val in enumerate(series_vals):
            prev_val = series_vals[idx - 1] if idx > 0 else pt_val
            if probe.mode == "balance":
                delta = max(Decimal("0"), prev_val - pt_val)
                pt_status = "warning" if pt_val < probe.threshold_value else "ok"
            elif probe.mode == "usage":
                delta = max(Decimal("0"), pt_val - prev_val)
                pt_status = "warning" if pt_val >= probe.threshold_value else "ok"
            else:
                delta = None
                pt_status = "warning" if pt_val <= probe.threshold_value else "ok"

            session.add(
                ProbeHistory(
                    probe_id=probe.id,
                    status=pt_status,
                    value=pt_val,
                    delta_cost=delta,
                    is_recharged=False,
                    latency_ms=165 + idx * 9,
                    error_message=None,
                    checked_at=now_utc - timedelta(hours=(total_pts - 1 - idx) * 6),
                )
            )

    await session.commit()
    return DemoSeedResponse(
        seeded=True,
        subscriptions_added=subs_added,
        pending_items_added=pending_added,
        probes_added=probes_added,
    )


async def reset_business_data(session: AsyncSession) -> DemoResetResponse:
    """清空业务表（订阅、待确认草稿、探针与历史、告警日志），保留外观/AI/通知渠道基础配置。"""
    await session.execute(delete(AlertLog))
    await session.execute(delete(ProbeHistory))
    await session.execute(delete(PendingItem))
    await session.execute(delete(Probe))
    await session.execute(delete(Subscription))
    await session.commit()
    return DemoResetResponse(reset=True)


def detect_background_media_magic(raw_bytes: bytes) -> tuple[str, str, str]:
    """基于文件头二进制魔数（Magic Bytes）严格识别背景媒体类型 `(mime, ext, bg_mode)`。

    仅放行 5 种安全媒体头（严禁信任客户端 `Content-Type` 或扩展名防伪造脚本上传）：
    - 图片（`custom_image`）：`image/png`、`image/jpeg`、`image/webp`
    - 视频（`custom_video`）：`video/mp4`（ISO BMFF `ftyp` 盒）、`video/webm`（EBML 头 `1A 45 DF A3`）
    """
    if len(raw_bytes) < 12:
        raise AppException(
            code=ErrorCode.VALIDATION_ERROR,
            message="背景文件内容为空或格式不完整",
            status_code=422,
            detail={"field": "file"},
        )

    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", "png", "custom_image"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "jpg", "custom_image"
    if raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "image/webp", "webp", "custom_image"
    if raw_bytes[4:8] == b"ftyp":
        return "video/mp4", "mp4", "custom_video"
    if raw_bytes.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm", "webm", "custom_video"

    raise AppException(
        code=ErrorCode.VALIDATION_ERROR,
        message="不支持的背景文件魔数格式：仅允许 PNG/JPEG/WebP 图片或 MP4/WebM 视频",
        status_code=422,
        detail={"field": "file"},
    )


def _safe_remove_old_custom_bg_file(custom_bg_url: str, uploads_dir: Path) -> None:
    """安全删除上一份自定义背景磁盘文件（校验 `is_relative_to` 与 `bg_` 前缀防误删）。"""
    if not custom_bg_url or not custom_bg_url.startswith("/uploads/"):
        return
    rel_name = custom_bg_url.removeprefix("/uploads/").strip("/")
    if not rel_name or "/" in rel_name or "\\" in rel_name or not rel_name.startswith("bg_"):
        return
    uploads_root = uploads_dir.resolve()
    target = (uploads_root / rel_name).resolve()
    if target.is_relative_to(uploads_root) and target.is_file():
        target.unlink(missing_ok=True)


async def _upsert_setting_row(
    session: AsyncSession,
    key: str,
    value: str,
    *,
    is_encrypted: bool = False,
) -> None:
    row = await session.get(AppSetting, key)
    if row is None:
        session.add(AppSetting(key=key, value=value, is_encrypted=is_encrypted))
    else:
        row.value = value
        row.is_encrypted = is_encrypted


async def upload_custom_background(
    session: AsyncSession,
    raw_bytes: bytes,
    *,
    settings: Settings | None = None,
) -> AppearanceSchema:
    """校验背景文件头魔数与体积上限（图片 `<=10MB`、视频 `<=30MB`），写入随机安全文件名并清理上一张旧背景。"""
    cfg = settings or get_settings()
    _, ext, bg_mode = detect_background_media_magic(raw_bytes)

    size_bytes = len(raw_bytes)
    if bg_mode == "custom_image" and size_bytes > MAX_BG_IMAGE_BYTES:
        raise AppException(
            code=ErrorCode.FILE_TOO_LARGE,
            message="自定义背景图片大小不能超过 10MB",
            status_code=413,
            detail={"max_bytes": MAX_BG_IMAGE_BYTES, "actual_bytes": size_bytes},
        )
    if bg_mode == "custom_video" and size_bytes > MAX_BG_VIDEO_BYTES:
        raise AppException(
            code=ErrorCode.FILE_TOO_LARGE,
            message="自定义背景视频大小不能超过 30MB",
            status_code=413,
            detail={"max_bytes": MAX_BG_VIDEO_BYTES, "actual_bytes": size_bytes},
        )

    uploads_dir = cfg.uploads_dir
    uploads_dir.mkdir(parents=True, exist_ok=True)

    prev_url_row = await session.get(AppSetting, "appearance.custom_bg_url")
    old_url = prev_url_row.value if prev_url_row else ""

    filename = f"bg_{uuid.uuid4().hex[:8]}.{ext}"
    dest_path = uploads_dir / filename
    dest_path.write_bytes(raw_bytes)

    new_url = f"/uploads/{filename}"
    await _upsert_setting_row(session, "appearance.bg_mode", bg_mode)
    await _upsert_setting_row(session, "appearance.custom_bg_url", new_url)
    await session.commit()

    # 新文件与数据库提交成功后再安全清理上一份旧文件，避免极端异常导致无背景可读
    if old_url and old_url != new_url:
        _safe_remove_old_custom_bg_file(old_url, uploads_dir)

    sys_settings = await get_system_settings(session, settings=cfg)
    return sys_settings.appearance


async def reset_custom_background(
    session: AsyncSession,
    *,
    settings: Settings | None = None,
) -> AppearanceSchema:
    """恢复为内置默认暗夜动态海浪背景（`video`），并物理清理自定义上传文件。"""
    cfg = settings or get_settings()
    prev_url_row = await session.get(AppSetting, "appearance.custom_bg_url")
    old_url = prev_url_row.value if prev_url_row else ""

    await _upsert_setting_row(session, "appearance.bg_mode", "liquid_glass")
    await _upsert_setting_row(session, "appearance.theme_preset", "glacial_sky")
    await _upsert_setting_row(session, "appearance.custom_bg_url", "")
    await session.commit()

    if old_url:
        _safe_remove_old_custom_bg_file(old_url, cfg.uploads_dir)

    sys_settings = await get_system_settings(session, settings=cfg)
    return sys_settings.appearance


async def export_sanitized_backup(
    session: AsyncSession,
) -> dict[str, Any]:
    """生成全量脱敏 JSON 备份载荷（工程规范 §9.5）：
    - 包含 `schema_version: "1.0"`、`exported_at`、`subscriptions`、`pending_items`、`probes`、`notification_channels`、`app_settings`；
    - **安全铁律**：严禁解密导出任何明文密钥！仅原样输出 `v1:` 密文字段与脱敏掩码。
    """
    subs = (await session.execute(select(Subscription).order_by(Subscription.id.asc()))).scalars().all()
    pendings = (await session.execute(select(PendingItem).order_by(PendingItem.id.asc()))).scalars().all()
    probes = (await session.execute(select(Probe).order_by(Probe.id.asc()))).scalars().all()
    channels = (
        (await session.execute(select(NotificationChannel).order_by(NotificationChannel.id.asc())))
        .scalars()
        .all()
    )
    app_settings = (
        (await session.execute(select(AppSetting).order_by(AppSetting.key.asc())))
        .scalars()
        .all()
    )

    serialized_settings: list[dict[str, Any]] = []
    for row in app_settings:
        if row.key in _EXCLUDED_MACHINE_SETTING_KEYS:
            continue
        val = row.value
        # 若原本处于 custom_image/custom_video，导出时归位为默认 liquid_glass，避免异机指向不存在的本地文件
        if row.key == "appearance.bg_mode" and val in ("custom_image", "custom_video"):
            val = "liquid_glass"
        # 安全断言：加密配置项若非空必须以 v1: 密文前缀开头，绝不导出非加密明文
        if row.is_encrypted and val and not val.startswith("v1:"):
            continue
        serialized_settings.append(
            {
                "key": row.key,
                "value": val,
                "is_encrypted": bool(row.is_encrypted),
            }
        )

    return {
        "schema_version": BACKUP_SCHEMA_VERSION,
        "exported_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "subscriptions": [
            {
                "id": s.id,
                "name": s.name,
                "icon_code": s.icon_code,
                "category": s.category,
                "amount": str(s.amount),
                "currency": s.currency,
                "billing_cycle": s.billing_cycle,
                "next_billing_date": s.next_billing_date.isoformat(),
                "is_trial": bool(s.is_trial),
                "status": s.status,
                "cancel_guide": s.cancel_guide or "",
                "cancel_url": s.cancel_url or "",
                "notes": s.notes or "",
                "template_key": s.template_key,
            }
            for s in subs
        ],
        "pending_items": [
            {
                "source_type": p.source_type,
                "confidence": p.confidence,
                "service_name": p.service_name,
                "category": p.category,
                "amount": str(p.amount),
                "currency": p.currency,
                "billing_cycle": p.billing_cycle,
                "next_billing_date": p.next_billing_date.isoformat() if p.next_billing_date else None,
                "is_trial": bool(p.is_trial),
                "raw_summary": p.raw_summary or "",
                "is_duplicate": bool(p.is_duplicate),
                "matched_subscription_id": p.matched_subscription_id,
                "original_amount": str(p.original_amount) if p.original_amount is not None else None,
                "status": p.status,
            }
            for p in pendings
        ],
        "probes": [
            {
                "name": pr.name,
                "probe_type": pr.probe_type,
                "mode": pr.mode,
                "target": pr.target or "",
                "encrypted_secret": (
                    pr.encrypted_secret
                    if (pr.encrypted_secret and pr.encrypted_secret.startswith("v1:"))
                    else None
                ),
                "secret_mask": pr.secret_mask or "",
                "currency": pr.currency,
                "balance_type": pr.balance_type,
                "threshold_value": str(pr.threshold_value),
                "monthly_budget": str(pr.monthly_budget) if pr.monthly_budget is not None else None,
                "hourly_spike_limit": str(pr.hourly_spike_limit) if pr.hourly_spike_limit is not None else None,
                "spike_enabled": bool(pr.spike_enabled),
                "is_enabled": bool(pr.is_enabled),
                "check_interval_min": pr.check_interval_min,
                "last_status": pr.last_status,
                "last_value": str(pr.last_value) if pr.last_value is not None else None,
                "last_error": pr.last_error,
                "consecutive_failures": pr.consecutive_failures,
                "meta_json": pr.meta_json or "{}",
            }
            for pr in probes
        ],
        "notification_channels": [
            {
                "channel_type": ch.channel_type,
                "name": ch.name,
                "encrypted_config": (
                    ch.encrypted_config
                    if (ch.encrypted_config and ch.encrypted_config.startswith("v1:"))
                    else ""
                ),
                "config_mask": ch.config_mask,
                "is_enabled": bool(ch.is_enabled),
            }
            for ch in channels
        ],
        "app_settings": serialized_settings,
    }


def _parse_backup_decimal(raw: Any, field: str, *, allow_none: bool = False) -> Decimal | None:
    if raw is None or raw == "":
        if allow_none:
            return None
        raise AppException(
            code=ErrorCode.BACKUP_INVALID,
            message=f"备份文件缺少必填数值字段 `{field}`",
            status_code=400,
            detail={"field": field},
        )
    try:
        dec = Decimal(str(raw))
        if not dec.is_finite():
            raise ValueError("Non-finite decimal")
        return dec
    except (InvalidOperation, ValueError) as exc:
        raise AppException(
            code=ErrorCode.BACKUP_INVALID,
            message=f"备份字段 `{field}` 数值格式非法: {raw!r}",
            status_code=400,
            detail={"field": field},
        ) from exc


def _parse_backup_date(raw: Any, field: str, *, allow_none: bool = False) -> date | None:
    if raw is None or raw == "":
        if allow_none:
            return None
        raise AppException(
            code=ErrorCode.BACKUP_INVALID,
            message=f"备份文件缺少必填日期字段 `{field}`",
            status_code=400,
            detail={"field": field},
        )
    try:
        return date.fromisoformat(str(raw).strip())
    except ValueError as exc:
        raise AppException(
            code=ErrorCode.BACKUP_INVALID,
            message=f"备份字段 `{field}` 日期格式不合法: {raw!r}",
            status_code=400,
            detail={"field": field},
        ) from exc


async def import_backup_payload(
    session: AsyncSession,
    payload: Any,
    *,
    settings: Settings | None = None,
) -> BackupImportResponse:
    """在单数据库事务内恢复全量备份，并执行异机主密钥安全降级（工程规范 §7.2 `BACKUP_INVALID` / §9.5）：

    异机密钥兼容核心逻辑：
    - 对每条含密文的探针、通知渠道与 `ai.api_key`，用当前实例主密钥执行 `decrypt_str` 试解密验证；
    - 同密钥环境（解密通过）：无损还原密文与启用状态；
    - 异机环境未同步 `.master_key`（捕获 `InvalidTag`）：**绝不中断导入！** 自动将该条记录的密文置空、
      `is_enabled = False`、探针 `last_status = 'error'`、`last_error = '备份来自不同主密钥环境，请重新填写 API Key'`，
      并统计 `degraded_credentials_count` 返回前端弹窗提醒补填。
    """
    cfg = settings or get_settings()

    if not isinstance(payload, dict):
        raise AppException(
            code=ErrorCode.BACKUP_INVALID,
            message="备份文件根节点必须为 JSON 对象",
            status_code=400,
        )

    version = str(payload.get("schema_version") or "").strip()
    if version != BACKUP_SCHEMA_VERSION:
        raise AppException(
            code=ErrorCode.BACKUP_INVALID,
            message=f"不支持的备份协议版本 `{version or '未知'}`（仅支持 1.0）",
            status_code=400,
            detail={"schema_version": version},
        )

    for list_key in ("subscriptions", "pending_items", "probes", "notification_channels", "app_settings"):
        val = payload.get(list_key, [])
        if not isinstance(val, list):
            raise AppException(
                code=ErrorCode.BACKUP_INVALID,
                message=f"备份字段 `{list_key}` 必须为数组结构",
                status_code=400,
                detail={"field": list_key},
            )

    degraded_items: list[str] = []

    try:
        # 1. 在同一事务内先清空旧业务数据（如后续任一步抛 AppException，外层 rollback 完整保全原数据！）
        await session.execute(delete(AlertLog))
        await session.execute(delete(ProbeHistory))
        await session.execute(delete(PendingItem))
        await session.execute(delete(Probe))
        await session.execute(delete(NotificationChannel))
        await session.execute(delete(Subscription))

        # 2. 恢复正式订阅并建立旧 ID -> 新 ID 映射供草稿外键关联
        old_to_new_sub_id: dict[int, int] = {}
        subs_raw = payload.get("subscriptions", [])
        for idx, item in enumerate(subs_raw):
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                raise AppException(
                    code=ErrorCode.BACKUP_INVALID,
                    message=f"订阅条目 #{idx + 1} 缺少有效名称",
                    status_code=400,
                )
            amount = _parse_backup_decimal(item.get("amount"), f"subscriptions[{idx}].amount")
            next_date = _parse_backup_date(
                item.get("next_billing_date"),
                f"subscriptions[{idx}].next_billing_date",
            )
            assert amount is not None and next_date is not None

            sub = Subscription(
                name=str(item["name"]).strip()[:100],
                icon_code=str(item.get("icon_code") or "SR").strip()[:16],
                category=str(item.get("category") or "其他").strip()[:32],
                amount=amount,
                currency=str(item.get("currency") or "CNY").strip().upper()[:8],
                billing_cycle=str(item.get("billing_cycle") or "monthly").strip()[:16],
                next_billing_date=next_date,
                is_trial=bool(item.get("is_trial", False)),
                status=str(item.get("status") or "active").strip()[:16],
                cancel_guide=str(item.get("cancel_guide") or ""),
                cancel_url=str(item.get("cancel_url") or "")[:512],
                notes=str(item.get("notes") or ""),
                template_key=(str(item["template_key"])[:64] if item.get("template_key") else None),
            )
            session.add(sub)
            await session.flush()
            if isinstance(item.get("id"), int):
                old_to_new_sub_id[int(item["id"])] = sub.id

        # 3. 恢复待确认导入草稿
        pendings_raw = payload.get("pending_items", [])
        for idx, item in enumerate(pendings_raw):
            if not isinstance(item, dict) or not str(item.get("service_name") or "").strip():
                raise AppException(
                    code=ErrorCode.BACKUP_INVALID,
                    message=f"待确认草稿 #{idx + 1} 缺少服务名称",
                    status_code=400,
                )
            p_amount = _parse_backup_decimal(item.get("amount"), f"pending_items[{idx}].amount")
            assert p_amount is not None
            p_date = _parse_backup_date(
                item.get("next_billing_date"),
                f"pending_items[{idx}].next_billing_date",
                allow_none=True,
            )
            orig_amt = _parse_backup_decimal(
                item.get("original_amount"),
                f"pending_items[{idx}].original_amount",
                allow_none=True,
            )
            raw_matched_id = item.get("matched_subscription_id")
            mapped_sub_id = (
                old_to_new_sub_id.get(int(raw_matched_id))
                if isinstance(raw_matched_id, int)
                else None
            )

            session.add(
                PendingItem(
                    source_type=str(item.get("source_type") or "csv")[:16],
                    confidence=max(0, min(100, int(item.get("confidence", 85)))),
                    service_name=str(item["service_name"]).strip()[:100],
                    category=str(item.get("category") or "其他")[:32],
                    amount=p_amount,
                    currency=str(item.get("currency") or "CNY").upper()[:8],
                    billing_cycle=str(item.get("billing_cycle") or "monthly")[:16],
                    next_billing_date=p_date,
                    is_trial=bool(item.get("is_trial", False)),
                    raw_summary=str(item.get("raw_summary") or ""),
                    is_duplicate=bool(item.get("is_duplicate", False)) and mapped_sub_id is not None,
                    matched_subscription_id=mapped_sub_id,
                    original_amount=orig_amt,
                    status=str(item.get("status") or "pending")[:16],
                )
            )

        # 4. 恢复资产探针（试解密 encrypted_secret，异机密钥不匹配则安全降级不报错）
        probes_raw = payload.get("probes", [])
        for idx, item in enumerate(probes_raw):
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                raise AppException(
                    code=ErrorCode.BACKUP_INVALID,
                    message=f"资产探针 #{idx + 1} 缺少名称",
                    status_code=400,
                )
            probe_name = str(item["name"]).strip()[:100]
            probe_mode = str(item.get("mode") or "balance")[:16]
            threshold = _parse_backup_decimal(item.get("threshold_value"), f"probes[{idx}].threshold_value")
            assert threshold is not None
            budget = _parse_backup_decimal(
                item.get("monthly_budget"),
                f"probes[{idx}].monthly_budget",
                allow_none=True,
            )
            spike_lim = _parse_backup_decimal(
                item.get("hourly_spike_limit"),
                f"probes[{idx}].hourly_spike_limit",
                allow_none=True,
            )
            last_val = _parse_backup_decimal(
                item.get("last_value"),
                f"probes[{idx}].last_value",
                allow_none=True,
            )

            enc_secret = item.get("encrypted_secret")
            enc_secret_str = str(enc_secret).strip() if enc_secret else None
            is_enabled = bool(item.get("is_enabled", True))
            last_status = str(item.get("last_status") or "pending")[:16]
            last_error = str(item["last_error"]) if item.get("last_error") else None

            if enc_secret_str:
                try:
                    decrypt_str(enc_secret_str, settings=cfg)
                except InvalidTag:
                    enc_secret_str = None
                    is_enabled = False
                    last_status = "error"
                    last_error = "备份来自不同主密钥环境，请重新填写 API Key"
                    degraded_items.append(f"探针：{probe_name}")
            elif probe_mode in ("balance", "usage"):
                # 导出前该探针就已处于凭证缺失态
                is_enabled = False
                last_status = "error"
                last_error = last_error or "备份来自不同主密钥环境，请重新填写 API Key"

            session.add(
                Probe(
                    name=probe_name,
                    probe_type=str(item.get("probe_type") or "deepseek")[:32],
                    mode=probe_mode,
                    target=str(item.get("target") or "")[:512],
                    encrypted_secret=enc_secret_str,
                    secret_mask=str(item.get("secret_mask") or "")[:64],
                    currency=str(item.get("currency") or "CNY").upper()[:8],
                    balance_type=str(item.get("balance_type") or "official")[:16],
                    threshold_value=threshold,
                    monthly_budget=budget,
                    hourly_spike_limit=spike_lim,
                    spike_enabled=bool(item.get("spike_enabled", probe_mode != "infra")),
                    is_enabled=is_enabled,
                    check_interval_min=max(5, int(item.get("check_interval_min", 60))),
                    last_status=last_status,
                    last_value=last_val,
                    last_error=last_error,
                    consecutive_failures=int(item.get("consecutive_failures", 0)),
                    meta_json=str(item.get("meta_json") or "{}"),
                    last_checked_at=None,
                )
            )

        # 5. 恢复通知渠道（试解密 encrypted_config，异机密钥不匹配安全降级；desktop 原生弹窗零敏感密钥免降级）
        channels_raw = payload.get("notification_channels", [])
        for idx, item in enumerate(channels_raw):
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                raise AppException(
                    code=ErrorCode.BACKUP_INVALID,
                    message=f"通知渠道 #{idx + 1} 缺少名称",
                    status_code=400,
                )
            ch_type = str(item.get("channel_type") or "feishu")[:16]
            ch_name = str(item["name"]).strip()[:64]
            enc_cfg_str = str(item.get("encrypted_config") or "").strip()
            ch_enabled = bool(item.get("is_enabled", True))

            if ch_type == "desktop":
                if enc_cfg_str:
                    try:
                        decrypt_str(enc_cfg_str, settings=cfg)
                    except InvalidTag:
                        enc_cfg_str = encrypt_str(json.dumps({"sound": True}), settings=cfg)
                else:
                    enc_cfg_str = encrypt_str(json.dumps({"sound": True}), settings=cfg)
            elif enc_cfg_str:
                try:
                    decrypt_str(enc_cfg_str, settings=cfg)
                except InvalidTag:
                    enc_cfg_str = ""
                    ch_enabled = False
                    degraded_items.append(f"通知渠道：{ch_name}")
            else:
                ch_enabled = False

            session.add(
                NotificationChannel(
                    channel_type=ch_type,
                    name=ch_name,
                    encrypted_config=enc_cfg_str,
                    config_mask=str(item.get("config_mask") or "需重新填写配置")[:128],
                    is_enabled=ch_enabled,
                )
            )

        # 6. 恢复系统设置（保留本机已有自定义背景文件不破坏，加密项如 ai.api_key 试解密降级）
        settings_raw = payload.get("app_settings", [])
        restored_settings_count = 0
        degraded_ai_key = False
        for item in settings_raw:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "").strip()
            if not key or key in _EXCLUDED_MACHINE_SETTING_KEYS:
                continue
            val = str(item.get("value") or "")
            is_enc = bool(item.get("is_encrypted", False))

            if is_enc and val:
                try:
                    decrypt_str(val, settings=cfg)
                except InvalidTag:
                    val = ""
                    if key == "ai.api_key":
                        degraded_ai_key = True
                    degraded_items.append(f"系统设置：{key}")

            await _upsert_setting_row(session, key, val, is_encrypted=is_enc)
            restored_settings_count += 1

        if degraded_ai_key:
            await _upsert_setting_row(session, "ai.api_key_mask", "")

        await session.commit()
    except AppException:
        await session.rollback()
        raise
    except Exception as exc:
        await session.rollback()
        raise AppException(
            code=ErrorCode.BACKUP_INVALID,
            message=f"备份文件结构解析失败: {exc}",
            status_code=400,
        ) from exc

    return BackupImportResponse(
        restored=True,
        schema_version=BACKUP_SCHEMA_VERSION,
        subscriptions_restored=len(subs_raw),
        pending_items_restored=len(pendings_raw),
        probes_restored=len(probes_raw),
        notification_channels_restored=len(channels_raw),
        settings_restored=restored_settings_count,
        degraded_credentials_count=len(degraded_items),
        degraded_items=degraded_items,
    )

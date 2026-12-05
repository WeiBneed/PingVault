"""演示数据一键注入（demo/seed）、安全清空重置（demo/reset）与备份服务底座（工程规范 §5.5）。

注：M1.1 先完整实现 Demo 种子注入（订阅 + 待确认草稿 + 探针与时序历史）与防误触重置，
全量 JSON 脱敏导出与异机密钥降级导入将在 M4.2 在本模块内扩展收口。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppException, ErrorCode
from app.core.security import encrypt_str, mask_secret
from app.models.notification import AlertLog
from app.models.pending_item import PendingItem
from app.models.probe import Probe, ProbeHistory
from app.models.subscription import Subscription
from app.schemas.system import DemoResetResponse, DemoSeedResponse
from app.services.subscription_service import get_local_today
from app.services.templates_data import get_template_by_key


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
            "meta": {"organization": "org-subradar-demo"},
            "series": ["4.20", "8.50", "14.00", "19.80", "25.40", "31.20", "37.50", "42.80"],
        },
        {
            "name": "subradar.dev",
            "probe_type": "rdap",
            "mode": "infra",
            "target": "subradar.dev",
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

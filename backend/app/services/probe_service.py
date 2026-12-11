"""资产探针执行编排服务：CRUD、防重入锁、并发限流、失败数值保护、批量窗口防 N+1 查询与 90 天历史清理（工程规范 §5.4 / §9.3）。"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from cryptography.exceptions import InvalidTag
from sqlalchemy import delete, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import db_manager
from app.core.exceptions import (
    AppException,
    DuplicateRunningError,
    ErrorCode,
    ResourceNotFoundError,
    SSRFBlockedError,
)
from app.core.locks import lock_manager
from app.core.security import decrypt_str, encrypt_str, mask_secret
from app.core.ssrf import validate_target_ssrf
from app.models.probe import Probe, ProbeHistory
from app.models.setting import AppSetting
from app.schemas.probe import (
    ProbeCatalogFieldOptionSchema,
    ProbeCatalogFieldSchema,
    ProbeCatalogItemSchema,
    ProbeCheckAllResponse,
    ProbeCreate,
    ProbeDetailRead,
    ProbeHeartbeatItem,
    ProbeHistoryLogItem,
    ProbeRead,
    ProbeTrendPoint,
    ProbeUpdate,
)
from app.services.probes.base import ProbeContext, ProviderAdapter
from app.services.probes.registry import (
    get_probe_adapter,
    get_probe_capabilities,
    get_probe_catalog_entries,
)
from app.services.probes.spike_detector import (
    DEFAULT_SPIKE_MULTIPLIER,
    HistoryPoint,
    estimate_daily_avg_and_days_left,
    evaluate_usage_spike,
)

logger = logging.getLogger("pingvault.probe_service")

CHECK_ALL_CONCURRENCY = 5
HISTORY_RETENTION_DAYS = 90
HEARTBEAT_WINDOW_SIZE = 20
SPARKLINE_WINDOW_SIZE = 8
DETAIL_LOGS_LIMIT = 30

# 用户可在表单 ext_config 中配置并持久化到 meta_json 的配置键名（与探测产出的动态元数据区分）
_EXT_CONFIG_KEYS = (
    "oneapi_user_id",
    "quota_per_unit",
    "use_local_cli_auth",
    "custom_value_path",
    "custom_subtract_path",
    "custom_unit_divisor",
    "custom_http_method",
    "custom_auth_style",
    "custom_auth_header",
    "custom_request_body",
)


@dataclass(frozen=True, slots=True)
class ProbeAlertSignal:
    """探针巡检产出的标准告警事件载荷（预留干净异步钩子，供 M4.1 `AlertDispatcher` 无侵入接入）。"""

    probe_id: int
    probe_name: str
    probe_type: str
    mode: str
    event_key: str
    event_type: str  # "low_balance" | "budget_exceeded" | "infra_expiring" | "usage_spike" | "probe_failed"
    level: str  # "warning" | "critical"
    title: str
    content: str


ProbeAlertHook = Callable[[AsyncSession, list[ProbeAlertSignal]], Awaitable[None]]
ProbeAdapterFactory = Callable[[str], ProviderAdapter]

_registered_alert_hook: ProbeAlertHook | None = None


def register_probe_alert_hook(hook: ProbeAlertHook | None) -> None:
    """注册探针告警分发钩子（M4.1 启动或模块加载时挂载，M3.2 默认安全静默记录）。"""
    global _registered_alert_hook
    _registered_alert_hook = hook


def _parse_meta_dict(raw_json: str | None) -> dict[str, Any]:
    if not raw_json or not raw_json.strip():
        return {}
    try:
        parsed = json.loads(raw_json)
        return parsed if isinstance(parsed, dict) else {}
    except ValueError:
        return {}


def _extract_ext_config(meta: dict[str, Any]) -> dict[str, Any]:
    return {k: meta[k] for k in _EXT_CONFIG_KEYS if k in meta}


def _merge_ext_config(existing_meta: dict[str, Any], ext_config: dict[str, Any] | None) -> dict[str, Any]:
    """更新用户配置项（如 `oneapi_user_id`），同时保留既有探测产出的动态元数据（如充赠余额、到期日）。"""
    merged = dict(existing_meta)
    if ext_config is not None:
        for key in _EXT_CONFIG_KEYS:
            if key in ext_config:
                val = ext_config[key]
                merged[key] = "" if val is None else str(val).strip()
    return merged


async def _load_spike_multiplier(session: AsyncSession) -> Decimal:
    """读取 `app_settings` 中的 `alert.default_spike_multiplier`（未设置或非法时回退 3.0）。"""
    row = await session.get(AppSetting, "alert.default_spike_multiplier")
    if row is None or not row.value.strip():
        return DEFAULT_SPIKE_MULTIPLIER
    try:
        val = Decimal(row.value.strip())
        return val if val >= Decimal("1.1") else DEFAULT_SPIKE_MULTIPLIER
    except InvalidOperation:
        return DEFAULT_SPIKE_MULTIPLIER


async def _validate_probe_inputs(
    *,
    probe_type: str,
    target: str,
    secret: str | None,
    require_secret_present: bool,
) -> tuple[str, str]:
    """创建或更新探针前的同步参数与强制 SSRF 预检。"""
    caps = get_probe_capabilities(probe_type)
    clean_target = (target or "").strip()

    if caps.requires_target and not clean_target:
        raise AppException(
            code=ErrorCode.VALIDATION_ERROR,
            message=f"`{probe_type}` 探针必须填写目标地址或域名",
            status_code=422,
            detail={"field": "target"},
        )

    # 只要填写了自定义 target（含 oneapi、rdap、ssl 以及自定义端点的 siliconflow 等），立即执行 SSRF 预检拦截
    if clean_target:
        await validate_target_ssrf(
            clean_target,
            allow_local=False,
            default_port=443,
            field="target",
        )

    clean_secret = (secret or "").strip()
    if caps.requires_secret and require_secret_present and not clean_secret:
        raise AppException(
            code=ErrorCode.VALIDATION_ERROR,
            message=f"`{probe_type}` 探针必须提供有效的 API Key 凭证",
            status_code=422,
            detail={"field": "secret"},
        )

    return clean_target, clean_secret


async def _fetch_windowed_history_map(
    session: AsyncSession,
    probe_ids: list[int],
    *,
    window_limit: int = HEARTBEAT_WINDOW_SIZE,
) -> dict[int, list[ProbeHistory]]:
    """使用单次 SQL 窗口函数 `ROW_NUMBER() OVER (PARTITION BY probe_id ORDER BY checked_at DESC)`
    批量拉取所有探针最近 `window_limit` 条采样记录，彻底杜绝列表页 N+1 循环查库！
    """
    if not probe_ids:
        return {}

    ranked_subq = (
        select(
            ProbeHistory.id.label("history_id"),
            func.row_number()
            .over(
                partition_by=ProbeHistory.probe_id,
                order_by=(desc(ProbeHistory.checked_at), desc(ProbeHistory.id)),
            )
            .label("rn"),
        )
        .where(ProbeHistory.probe_id.in_(probe_ids))
        .subquery()
    )

    stmt = (
        select(ProbeHistory)
        .join(ranked_subq, ProbeHistory.id == ranked_subq.c.history_id)
        .where(ranked_subq.c.rn <= window_limit)
        .order_by(ProbeHistory.probe_id.asc(), ProbeHistory.checked_at.asc(), ProbeHistory.id.asc())
    )
    rows = (await session.execute(stmt)).scalars().all()

    grouped: dict[int, list[ProbeHistory]] = {pid: [] for pid in probe_ids}
    for item in rows:
        grouped.setdefault(item.probe_id, []).append(item)
    return grouped


def _serialize_probe_card(probe: Probe, recent_rows_asc: list[ProbeHistory]) -> ProbeRead:
    """将探针 ORM 与其按时间升序排列的最近采样窗口组装为安全的 `ProbeRead` 卡片对象。"""
    heartbeats = [
        ProbeHeartbeatItem(
            status=h.status,
            checked_at=h.checked_at,
            value=h.value,
        )
        for h in recent_rows_asc[-HEARTBEAT_WINDOW_SIZE:]
    ]
    valid_values = [h.value for h in recent_rows_asc if h.value is not None]
    sparkline = valid_values[-SPARKLINE_WINDOW_SIZE:]

    return ProbeRead(
        id=probe.id,
        name=probe.name,
        probe_type=probe.probe_type,
        mode=probe.mode,
        target=probe.target or "",
        secret_mask=probe.secret_mask or "",
        has_secret=bool(probe.encrypted_secret and probe.encrypted_secret.strip()),
        currency=probe.currency,
        balance_type=probe.balance_type,
        threshold_value=probe.threshold_value,
        monthly_budget=probe.monthly_budget,
        hourly_spike_limit=probe.hourly_spike_limit,
        spike_enabled=probe.spike_enabled,
        is_enabled=probe.is_enabled,
        check_interval_min=probe.check_interval_min,
        last_status=probe.last_status,
        last_value=probe.last_value,
        last_error=probe.last_error,
        consecutive_failures=probe.consecutive_failures,
        meta=_parse_meta_dict(probe.meta_json),
        last_checked_at=probe.last_checked_at,
        created_at=probe.created_at,
        updated_at=probe.updated_at,
        recent_heartbeats=heartbeats,
        sparkline=sparkline,
    )


def list_probe_catalog_schemas() -> list[ProbeCatalogItemSchema]:
    """将内置探针模板目录序列化为前端动态表单与分组选择器所需 Schema 列表。"""
    items: list[ProbeCatalogItemSchema] = []
    for entry in get_probe_catalog_entries():
        caps = entry.capabilities
        items.append(
            ProbeCatalogItemSchema(
                probe_type=entry.probe_type,
                label=entry.label,
                short_badge=entry.short_badge,
                category=entry.category,
                category_label=entry.category_label,
                driver=entry.driver,
                mode=caps.mode,  # type: ignore[arg-type]
                balance_type=caps.balance_type,
                default_currency=caps.default_currency,  # type: ignore[arg-type]
                requires_secret=caps.requires_secret,
                requires_target=caps.requires_target,
                allow_target_override=entry.allow_target_override,
                default_interval_min=caps.default_interval_min,
                default_threshold=entry.default_threshold,
                default_budget=entry.default_budget,
                default_spike_limit=entry.default_spike_limit,
                target_label=entry.target_label,
                target_placeholder=entry.target_placeholder,
                secret_label=entry.secret_label,
                secret_placeholder=entry.secret_placeholder,
                dual_ak_sk=entry.dual_ak_sk,
                ak_label=entry.ak_label,
                ak_placeholder=entry.ak_placeholder,
                sk_label=entry.sk_label,
                sk_placeholder=entry.sk_placeholder,
                hint=entry.hint,
                doc_url=entry.doc_url,
                ext_fields=[
                    ProbeCatalogFieldSchema(
                        key=f.key,
                        label=f.label,
                        placeholder=f.placeholder,
                        input_type=f.input_type,
                        required=f.required,
                        default_value=f.default_value,
                        help_text=f.help_text,
                        options=[
                            ProbeCatalogFieldOptionSchema(value=opt_v, label=opt_l)
                            for opt_v, opt_l in f.options
                        ],
                    )
                    for f in entry.ext_fields
                ],
            )
        )
    return items


async def list_probes(
    session: AsyncSession,
    *,
    mode: str | None = None,
) -> list[ProbeRead]:
    """查询探针卡片列表（单次主表查询 + 单次窗口函数查询，总共严格 2 条 SQL，零密文泄露）。"""
    stmt = select(Probe).order_by(Probe.id.asc())
    if mode and mode.strip():
        clean_mode = mode.strip().lower()
        if clean_mode not in {"balance", "usage", "quota", "infra"}:
            raise AppException(
                code=ErrorCode.VALIDATION_ERROR,
                message="无效的探针模式筛选参数，仅支持 balance / usage / quota / infra",
                status_code=422,
                detail={"field": "mode"},
            )
        stmt = stmt.where(Probe.mode == clean_mode)

    probes = list((await session.execute(stmt)).scalars().all())
    if not probes:
        return []

    history_map = await _fetch_windowed_history_map(
        session,
        [p.id for p in probes],
        window_limit=HEARTBEAT_WINDOW_SIZE,
    )
    return [_serialize_probe_card(p, history_map.get(p.id, [])) for p in probes]


async def get_probe_or_404(session: AsyncSession, probe_id: int) -> Probe:
    probe = await session.get(Probe, probe_id)
    if probe is None:
        raise ResourceNotFoundError(f"探针 (ID={probe_id}) 不存在", detail={"id": probe_id})
    return probe


async def get_probe_detail(
    session: AsyncSession,
    probe_id: int,
) -> ProbeDetailRead:
    """获取探针详情抽屉完整数据：7 天趋势点、`daily_avg_cost`、`estimated_days_left` 与近 30 条日志。"""
    probe = await get_probe_or_404(session, probe_id)
    now_utc = datetime.now(UTC)
    cutoff_7d = now_utc - timedelta(days=7)

    # 1. 查询近 7 天采样点用于大曲线与日均消耗估算（按时间升序）
    stmt_7d = (
        select(ProbeHistory)
        .where(
            ProbeHistory.probe_id == probe.id,
            ProbeHistory.checked_at >= cutoff_7d,
        )
        .order_by(ProbeHistory.checked_at.asc(), ProbeHistory.id.asc())
    )
    rows_7d = list((await session.execute(stmt_7d)).scalars().all())

    # 2. 查询最近 30 条巡检日志（按时间倒序展示，同时复用前 20 条组装心跳与微缩折线）
    stmt_logs = (
        select(ProbeHistory)
        .where(ProbeHistory.probe_id == probe.id)
        .order_by(desc(ProbeHistory.checked_at), desc(ProbeHistory.id))
        .limit(DETAIL_LOGS_LIMIT)
    )
    rows_logs_desc = list((await session.execute(stmt_logs)).scalars().all())
    rows_recent_asc = list(reversed(rows_logs_desc[:HEARTBEAT_WINDOW_SIZE]))

    card_base = _serialize_probe_card(probe, rows_recent_asc)

    trend_7d = [
        ProbeTrendPoint(
            checked_at=r.checked_at,
            value=r.value,
            delta_cost=r.delta_cost,
        )
        for r in rows_7d
        if r.value is not None
    ]

    history_pts = [
        HistoryPoint(
            checked_at=r.checked_at,
            status=r.status,
            value=r.value,
            delta_cost=r.delta_cost,
            is_recharged=r.is_recharged,
        )
        for r in rows_7d
    ]
    daily_avg, est_days = estimate_daily_avg_and_days_left(
        mode=probe.mode,
        current_value=probe.last_value,
        history_points=history_pts,
        now_utc=now_utc,
    )

    history_logs = [ProbeHistoryLogItem.model_validate(r) for r in rows_logs_desc]

    return ProbeDetailRead(
        **card_base.model_dump(),
        trend_7d=trend_7d,
        daily_avg_cost=daily_avg,
        estimated_days_left=est_days,
        history_logs=history_logs,
    )


def _evaluate_threshold_status(mode: str, value: Decimal, threshold: Decimal) -> str:
    """根据探针模式与用户配置的 `threshold_value` 判定健康/预警/危险状态。"""
    if mode == "balance":
        return "warning" if value < threshold else "ok"
    if mode == "quota":
        if value <= Decimal("0"):
            return "error"
        return "warning" if value <= threshold else "ok"
    if mode == "usage":
        return "warning" if value >= threshold else "ok"
    if mode == "infra":
        if value <= Decimal("0"):
            return "error"
        return "warning" if value <= threshold else "ok"
    return "ok"


def _build_alert_signals_on_success(
    *,
    probe: Probe,
    value: Decimal,
    threshold_status: str,
    is_spike: bool,
    spike_reason: str | None,
) -> list[ProbeAlertSignal]:
    """根据成功巡检后的阈值越界与暴涨结果构造待派发告警信号（供 M4.1 24h/6h 冷却分发）。"""
    signals: list[ProbeAlertSignal] = []
    sym = "¥" if probe.currency == "CNY" else ("$" if probe.currency == "USD" else "")

    if is_spike and spike_reason:
        signals.append(
            ProbeAlertSignal(
                probe_id=probe.id,
                probe_name=probe.name,
                probe_type=probe.probe_type,
                mode=probe.mode,
                event_key=f"probe:{probe.id}:usage_spike",
                event_type="usage_spike",
                level="critical",
                title=f"【PingVault】API 异常暴涨紧急预警：{probe.name}",
                content=f"探针 `{probe.name}` ({probe.probe_type}) 检测到异常消耗突增：{spike_reason}。",
            )
        )

    if threshold_status in ("warning", "error"):
        if probe.mode == "balance":
            signals.append(
                ProbeAlertSignal(
                    probe_id=probe.id,
                    probe_name=probe.name,
                    probe_type=probe.probe_type,
                    mode=probe.mode,
                    event_key=f"probe:{probe.id}:low_balance",
                    event_type="low_balance",
                    level="warning" if value > Decimal("0") else "critical",
                    title=f"【PingVault】API 余额低于阈值：{probe.name}",
                    content=(
                        f"探针 `{probe.name}` 当前实时余额为 {sym}{value:.2f}，"
                        f"低于设定预警线 {sym}{probe.threshold_value:.2f}。"
                    ),
                )
            )
        elif probe.mode == "usage":
            signals.append(
                ProbeAlertSignal(
                    probe_id=probe.id,
                    probe_name=probe.name,
                    probe_type=probe.probe_type,
                    mode=probe.mode,
                    event_key=f"probe:{probe.id}:budget_exceeded",
                    event_type="budget_exceeded",
                    level="warning",
                    title=f"【PingVault】当月 API 消耗触达预警线：{probe.name}",
                    content=(
                        f"探针 `{probe.name}` 本月官方已消耗 {sym}{value:.2f}，"
                        f"已达到预警阈值 {sym}{probe.threshold_value:.2f}。"
                    ),
                )
            )
        elif probe.mode == "quota":
            signals.append(
                ProbeAlertSignal(
                    probe_id=probe.id,
                    probe_name=probe.name,
                    probe_type=probe.probe_type,
                    mode=probe.mode,
                    event_key=f"probe:{probe.id}:low_balance",
                    event_type="low_balance",
                    level="critical" if value <= Decimal("0") else "warning",
                    title=f"【PingVault】编程助手配额不足预警：{probe.name}",
                    content=(
                        f"配额探针 `{probe.name}` 当前窗口剩余配额仅剩 {value:.1f}%，"
                        f"已触及设定安全预警线 {probe.threshold_value:.1f}%。"
                    ),
                )
            )
        elif probe.mode == "infra":
            days_int = int(value)
            signals.append(
                ProbeAlertSignal(
                    probe_id=probe.id,
                    probe_name=probe.name,
                    probe_type=probe.probe_type,
                    mode=probe.mode,
                    event_key=f"probe:{probe.id}:infra_expiring",
                    event_type="infra_expiring",
                    level="critical" if days_int <= 0 else "warning",
                    title=f"【PingVault】域名/证书到期预警：{probe.name}",
                    content=(
                        f"基础设施探针 `{probe.name}` ({probe.target}) 当前剩余有效期为 {days_int} 天"
                        f"（安全预警阈值：{int(probe.threshold_value)} 天）。"
                    ),
                )
            )
    return signals


async def _emit_alert_signals(session: AsyncSession, signals: list[ProbeAlertSignal]) -> None:
    """安全调用已挂载的告警分发钩子（钩子内部异常隔离，绝不影响探针巡检主数据入库）。"""
    if not signals or _registered_alert_hook is None:
        return
    try:
        await _registered_alert_hook(session, signals)
    except Exception as exc:
        logger.warning("Alert hook execution failed for %d signals: %s", len(signals), exc)


async def check_single_probe(
    session: AsyncSession,
    probe_id: int,
    *,
    settings: Settings | None = None,
    adapter_factory: ProbeAdapterFactory | None = None,
) -> ProbeRead:
    """执行单条探针实时巡检（带 `probe:{id}` 进程内互斥锁，重复并发点击立即抛 `409 DUPLICATE_RUNNING`）。

    关键保护红线（工程规范 §4.2 表3 / §9.3）：
    - 当发生网络超时、鉴权失败或 SSRF 阻断导致 `result.value is None` 时，**严禁覆盖 `probe.last_value`**，
      完整保留最近一次成功采样值，仅置 `last_status='error'`、`consecutive_failures += 1`；
    - 当基础设施探针（SSL/RDAP）已过期但成功解析出精确负天数（`status='error'` 且 `value <= 0`）时，
      属于真实有效探测值，正常更新 `last_value` 为负天数并写入 `meta_json`（颁发者/到期日），`consecutive_failures = 0`。
    """
    cfg = settings or get_settings()
    resolved_factory = adapter_factory or get_probe_adapter
    lock_key = f"probe:{probe_id}"

    async with lock_manager.acquire_or_raise(lock_key):
        probe = await get_probe_or_404(session, probe_id)
        now_utc = datetime.now(UTC)
        existing_meta = _parse_meta_dict(probe.meta_json)
        ext_cfg = _extract_ext_config(existing_meta)

        # 1. 解密凭证（若异机恢复密文失效捕获 InvalidTag，走标准探测失败分支保留原 last_value）
        plain_secret: str | None = None
        decrypt_error: str | None = None
        if probe.encrypted_secret and probe.encrypted_secret.strip():
            try:
                plain_secret = decrypt_str(probe.encrypted_secret, settings=cfg)
            except InvalidTag:
                decrypt_error = "本地主密钥无法解密该探针凭证，请重新编辑填写 API Key"

        if decrypt_error is not None:
            probe.last_status = "error"
            probe.last_error = decrypt_error
            probe.consecutive_failures = (probe.consecutive_failures or 0) + 1
            probe.last_checked_at = now_utc
            session.add(
                ProbeHistory(
                    probe_id=probe.id,
                    status="error",
                    value=None,
                    delta_cost=None,
                    is_recharged=False,
                    latency_ms=0,
                    error_message=decrypt_error,
                    checked_at=now_utc,
                )
            )
            await session.commit()
            history_map = await _fetch_windowed_history_map(session, [probe.id])
            return _serialize_probe_card(probe, history_map.get(probe.id, []))

        adapter = resolved_factory(probe.probe_type)
        ctx = ProbeContext(
            probe_type=probe.probe_type,
            target=probe.target or "",
            secret=plain_secret,
            currency=probe.currency,
            ext_config=ext_cfg,
        )

        try:
            result = await adapter.check(ctx)
        except SSRFBlockedError as exc:
            # 运行期若 DNS 被篡改指向内网（DNS Rebinding），拦截并记为探针错误，绝不覆盖原 last_value
            probe.last_status = "error"
            probe.last_error = exc.message
            probe.consecutive_failures = (probe.consecutive_failures or 0) + 1
            probe.last_checked_at = now_utc
            session.add(
                ProbeHistory(
                    probe_id=probe.id,
                    status="error",
                    value=None,
                    delta_cost=None,
                    is_recharged=False,
                    latency_ms=0,
                    error_message=exc.message,
                    checked_at=now_utc,
                )
            )
            signals: list[ProbeAlertSignal] = []
            if probe.consecutive_failures >= 2:
                signals.append(
                    ProbeAlertSignal(
                        probe_id=probe.id,
                        probe_name=probe.name,
                        probe_type=probe.probe_type,
                        mode=probe.mode,
                        event_key=f"probe:{probe.id}:probe_failed",
                        event_type="probe_failed",
                        level="warning",
                        title=f"【PingVault】探针连续巡检失败：{probe.name}",
                        content=f"探针 `{probe.name}` 连续 {probe.consecutive_failures} 次检测失败：{exc.message}",
                    )
                )
            await session.commit()
            await _emit_alert_signals(session, signals)
            history_map = await _fetch_windowed_history_map(session, [probe.id])
            return _serialize_probe_card(probe, history_map.get(probe.id, []))

        # 分支 A：网络不可达 / 401 / 超时 / 报文损坏（value is None）-> 严格保留 probe.last_value 不变！
        if result.value is None:
            err_msg = result.error_message or "上游探测失败"
            probe.last_status = "error"
            probe.last_error = err_msg
            probe.consecutive_failures = (probe.consecutive_failures or 0) + 1
            probe.last_checked_at = now_utc

            session.add(
                ProbeHistory(
                    probe_id=probe.id,
                    status="error",
                    value=None,
                    delta_cost=None,
                    is_recharged=False,
                    latency_ms=result.latency_ms,
                    error_message=err_msg,
                    checked_at=now_utc,
                )
            )
            fail_signals: list[ProbeAlertSignal] = []
            if probe.consecutive_failures >= 2:
                fail_signals.append(
                    ProbeAlertSignal(
                        probe_id=probe.id,
                        probe_name=probe.name,
                        probe_type=probe.probe_type,
                        mode=probe.mode,
                        event_key=f"probe:{probe.id}:probe_failed",
                        event_type="probe_failed",
                        level="warning",
                        title=f"【PingVault】探针连续巡检失败：{probe.name}",
                        content=f"探针 `{probe.name}` 连续 {probe.consecutive_failures} 次检测失败：{err_msg}",
                    )
                )
            await session.commit()
            await _emit_alert_signals(session, fail_signals)
            history_map = await _fetch_windowed_history_map(session, [probe.id])
            return _serialize_probe_card(probe, history_map.get(probe.id, []))

        # 分支 B：拿到合法探测数值（含正常余额/用量，以及已过期证书/域名的精确负剩余天数）
        cutoff_8d = now_utc - timedelta(days=8)
        stmt_hist = (
            select(ProbeHistory)
            .where(
                ProbeHistory.probe_id == probe.id,
                ProbeHistory.checked_at >= cutoff_8d,
            )
            .order_by(ProbeHistory.checked_at.asc(), ProbeHistory.id.asc())
        )
        prior_rows = list((await session.execute(stmt_hist)).scalars().all())
        # 若近 8 天无成功记录但更早曾有采样，补取最近 1 条成功记录以保证差值连续性
        if not any(r.status in ("ok", "warning") and r.value is not None for r in prior_rows):
            last_ok_row = (
                await session.execute(
                    select(ProbeHistory)
                    .where(
                        ProbeHistory.probe_id == probe.id,
                        ProbeHistory.value.is_not(None),
                    )
                    .order_by(desc(ProbeHistory.checked_at), desc(ProbeHistory.id))
                    .limit(1)
                )
            ).scalar_one_or_none()
            if last_ok_row is not None:
                prior_rows = [last_ok_row]

        prior_pts = [
            HistoryPoint(
                checked_at=r.checked_at,
                status=r.status,
                value=r.value,
                delta_cost=r.delta_cost,
                is_recharged=r.is_recharged,
            )
            for r in prior_rows
        ]
        multiplier = await _load_spike_multiplier(session)
        spike_eval = evaluate_usage_spike(
            mode=probe.mode,
            currency=result.currency or probe.currency,
            current_value=result.value,
            current_checked_at=now_utc,
            history_points=prior_pts,
            spike_enabled=probe.spike_enabled,
            hourly_spike_limit=probe.hourly_spike_limit,
            spike_multiplier=multiplier,
            tz=cfg.tz,
        )

        threshold_status = _evaluate_threshold_status(
            probe.mode,
            result.value,
            probe.threshold_value,
        )
        # 若触发暴涨止损但余额尚未跌破阈值，卡片状态同样升级为 warning 激活琥珀电流边框警示
        final_status = (
            "error"
            if result.status == "error" or threshold_status == "error"
            else ("warning" if (threshold_status == "warning" or spike_eval.is_spike) else "ok")
        )

        merged_meta = {**existing_meta, **result.meta, **ext_cfg}
        if spike_eval.is_spike and spike_eval.spike_reason:
            merged_meta["last_spike_reason"] = spike_eval.spike_reason
            merged_meta["last_spike_at"] = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        else:
            merged_meta.pop("last_spike_reason", None)

        probe.currency = result.currency or probe.currency
        probe.last_value = result.value
        probe.last_status = final_status
        probe.last_error = result.error_message if final_status == "error" else None
        probe.consecutive_failures = 0
        probe.meta_json = json.dumps(merged_meta, ensure_ascii=False)
        probe.last_checked_at = now_utc

        session.add(
            ProbeHistory(
                probe_id=probe.id,
                status=final_status,
                value=result.value,
                delta_cost=spike_eval.delta_cost,
                is_recharged=spike_eval.is_recharged,
                latency_ms=result.latency_ms,
                error_message=result.error_message if final_status == "error" else None,
                checked_at=now_utc,
            )
        )

        ok_signals = _build_alert_signals_on_success(
            probe=probe,
            value=result.value,
            threshold_status=threshold_status,
            is_spike=spike_eval.is_spike,
            spike_reason=spike_eval.spike_reason,
        )
        await session.commit()
        await _emit_alert_signals(session, ok_signals)

        history_map = await _fetch_windowed_history_map(session, [probe.id])
        return _serialize_probe_card(probe, history_map.get(probe.id, []))


async def create_probe(
    session: AsyncSession,
    payload: ProbeCreate,
    *,
    settings: Settings | None = None,
    adapter_factory: ProbeAdapterFactory | None = None,
) -> ProbeRead:
    """创建新探针并立即执行首次探测（工程规范 §5.4）：
    - 先对 `target` 做 SSRF 预检（违规直接返 `400 SSRF_BLOCKED`，绝不入库）；
    - `AES-256-GCM` 加密凭证落库；
    - 立即执行首次探测写入首条 `probe_history`（即使上游 Key 错误也保留探针并标 `error` 供用户修正）。
    """
    cfg = settings or get_settings()
    probe_type = payload.probe_type.strip().lower()
    caps = get_probe_capabilities(probe_type)

    clean_target, clean_secret = await _validate_probe_inputs(
        probe_type=probe_type,
        target=payload.target,
        secret=payload.secret,
        require_secret_present=caps.requires_secret,
    )

    encrypted_secret = encrypt_str(clean_secret, settings=cfg) if clean_secret else None
    secret_mask = mask_secret(clean_secret) if clean_secret else ""

    resolved_currency = (
        "DAYS"
        if caps.mode == "infra"
        else "PCT"
        if caps.mode == "quota"
        else (payload.currency or caps.default_currency).upper()
    )
    interval_min = payload.check_interval_min or caps.default_interval_min
    meta_dict = _merge_ext_config({}, payload.ext_config)

    probe = Probe(
        name=payload.name,
        probe_type=probe_type,
        mode=caps.mode,
        target=clean_target,
        encrypted_secret=encrypted_secret,
        secret_mask=secret_mask,
        currency=resolved_currency,
        balance_type=caps.balance_type,
        threshold_value=payload.threshold_value,
        monthly_budget=payload.monthly_budget if caps.mode == "usage" else None,
        hourly_spike_limit=payload.hourly_spike_limit if caps.mode in ("balance", "usage") else None,
        spike_enabled=payload.spike_enabled if caps.mode in ("balance", "usage") else False,
        is_enabled=payload.is_enabled,
        check_interval_min=interval_min,
        last_status="pending",
        last_value=None,
        last_error=None,
        consecutive_failures=0,
        meta_json=json.dumps(meta_dict, ensure_ascii=False),
        last_checked_at=None,
    )
    session.add(probe)
    await session.commit()
    await session.refresh(probe)

    return await check_single_probe(
        session,
        probe.id,
        settings=cfg,
        adapter_factory=adapter_factory,
    )


async def update_probe(
    session: AsyncSession,
    probe_id: int,
    payload: ProbeUpdate,
    *,
    settings: Settings | None = None,
) -> ProbeRead:
    """部分更新探针配置：
    - `target` 修改时重新执行 SSRF 预检；
    - `secret` 留空字符串、`None` 或等于当前 `secret_mask` 时保留原加密凭证不覆盖；
    - 阈值修改后根据已有 `last_value` 即时重算健康/预警状态。
    """
    cfg = settings or get_settings()
    probe = await get_probe_or_404(session, probe_id)
    caps = get_probe_capabilities(probe.probe_type)

    next_target = probe.target or ""
    if payload.target is not None:
        next_target = payload.target.strip()
        if caps.requires_target and not next_target:
            raise AppException(
                code=ErrorCode.VALIDATION_ERROR,
                message=f"`{probe.probe_type}` 探针的目标地址不能为空",
                status_code=422,
                detail={"field": "target"},
            )
        if next_target:
            await validate_target_ssrf(
                next_target,
                allow_local=False,
                default_port=443,
                field="target",
            )
        probe.target = next_target

    if payload.name is not None:
        probe.name = payload.name

    # secret 留空或与掩码相同则保持原密文不变
    if payload.secret is not None:
        candidate_secret = payload.secret.strip()
        if candidate_secret and candidate_secret != (probe.secret_mask or ""):
            probe.encrypted_secret = encrypt_str(candidate_secret, settings=cfg)
            probe.secret_mask = mask_secret(candidate_secret)

    if payload.currency is not None and caps.mode not in ("infra", "quota"):
        probe.currency = payload.currency.upper()

    if payload.threshold_value is not None:
        probe.threshold_value = payload.threshold_value
        if probe.last_value is not None and probe.last_status in ("ok", "warning"):
            probe.last_status = _evaluate_threshold_status(
                probe.mode,
                probe.last_value,
                probe.threshold_value,
            )

    if "monthly_budget" in payload.model_fields_set:
        probe.monthly_budget = payload.monthly_budget if caps.mode == "usage" else None

    if "hourly_spike_limit" in payload.model_fields_set:
        probe.hourly_spike_limit = (
            payload.hourly_spike_limit if caps.mode in ("balance", "usage") else None
        )

    if payload.spike_enabled is not None and caps.mode in ("balance", "usage"):
        probe.spike_enabled = payload.spike_enabled

    if payload.is_enabled is not None:
        probe.is_enabled = payload.is_enabled

    if payload.check_interval_min is not None:
        probe.check_interval_min = payload.check_interval_min

    if payload.ext_config is not None:
        current_meta = _parse_meta_dict(probe.meta_json)
        probe.meta_json = json.dumps(
            _merge_ext_config(current_meta, payload.ext_config),
            ensure_ascii=False,
        )

    await session.commit()
    await session.refresh(probe)

    history_map = await _fetch_windowed_history_map(session, [probe.id])
    return _serialize_probe_card(probe, history_map.get(probe.id, []))


async def delete_probe(session: AsyncSession, probe_id: int) -> int:
    """删除指定探针（依赖 SQLite `PRAGMA foreign_keys=ON` 自动级联清理全部关联 `probe_history`）。"""
    probe = await get_probe_or_404(session, probe_id)
    await session.delete(probe)
    await session.commit()
    return probe_id


async def check_all_enabled_probes(
    session: AsyncSession,
    *,
    mode: str | None = None,
    settings: Settings | None = None,
    adapter_factory: ProbeAdapterFactory | None = None,
) -> ProbeCheckAllResponse:
    """并发检测所有 `is_enabled == True` 的探针（`Semaphore(5)` 限流，每协程独立 Session 安全隔离）。"""
    cfg = settings or get_settings()
    async with lock_manager.acquire_or_raise("probe:check_all"):
        stmt = select(Probe.id).where(Probe.is_enabled.is_(True)).order_by(Probe.id.asc())
        if mode:
            stmt = stmt.where(Probe.mode == mode)
        enabled_ids = list((await session.execute(stmt)).scalars().all())

        if not enabled_ids:
            return ProbeCheckAllResponse(
                checked_count=0,
                ok_count=0,
                warning_count=0,
                error_count=0,
            )

        semaphore = asyncio.Semaphore(CHECK_ALL_CONCURRENCY)
        session_maker = db_manager.get_session_maker(cfg)

        async def _run_one(pid: int) -> str | None:
            async with semaphore:
                try:
                    async with session_maker() as worker_session:
                        card = await check_single_probe(
                            worker_session,
                            pid,
                            settings=cfg,
                            adapter_factory=adapter_factory,
                        )
                        return card.last_status
                except DuplicateRunningError:
                    # 单个探针正在被用户手动单点刷新时，批量任务平顺跳过不中断全局
                    return None
                except Exception as exc:
                    logger.error("Unexpected error checking probe %s in check_all: %s", pid, exc)
                    return "error"

        statuses = await asyncio.gather(*(_run_one(pid) for pid in enabled_ids))

        checked_count = 0
        ok_count = 0
        warning_count = 0
        error_count = 0
        for st in statuses:
            if st is None:
                continue
            checked_count += 1
            if st == "ok":
                ok_count += 1
            elif st == "warning":
                warning_count += 1
            else:
                error_count += 1

        return ProbeCheckAllResponse(
            checked_count=checked_count,
            ok_count=ok_count,
            warning_count=warning_count,
            error_count=error_count,
        )


async def cleanup_expired_probe_history(
    session: AsyncSession,
    *,
    retention_days: int = HISTORY_RETENTION_DAYS,
    now_utc: datetime | None = None,
) -> int:
    """清理超过 `retention_days`（默认 90 天）的过期 `probe_history` 时序记录，防止本地 SQLite 无限膨胀。"""
    ref = now_utc or datetime.now(UTC)
    cutoff = ref - timedelta(days=retention_days)
    result = await session.execute(
        delete(ProbeHistory).where(ProbeHistory.checked_at < cutoff)
    )
    await session.commit()
    return int(result.rowcount or 0)  # type: ignore[attr-defined]

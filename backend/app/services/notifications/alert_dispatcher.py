"""通知渠道 CRUD、24h/6h 冷却去重判定、多渠道分发审计与订阅临期告警扫描服务（工程规范 §4.2 表5/表6 / §5.5 / §9.3–§9.4）。"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from cryptography.exceptions import InvalidTag
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import (
    AppException,
    ErrorCode,
    ResourceNotFoundError,
    SSRFBlockedError,
)
from app.core.security import decrypt_str, encrypt_str, mask_secret
from app.core.ssrf import validate_target_ssrf
from app.models.notification import AlertLog, NotificationChannel
from app.models.setting import AppSetting
from app.models.subscription import Subscription
from app.services.notifications.base import (
    AlertEvent,
    NotificationAdapter,
    NotificationDeliveryError,
)
from app.services.notifications.desktop import DesktopNotificationAdapter
from app.services.notifications.dingtalk import DingTalkNotificationAdapter
from app.services.notifications.feishu import FeishuNotificationAdapter
from app.services.notifications.smtp_email import SmtpEmailNotificationAdapter
from app.services.probe_service import ProbeAlertSignal, register_probe_alert_hook
from app.services.subscription_service import get_local_today, rollover_due_subscriptions

logger = logging.getLogger("pingvault.alert_dispatcher")

DEFAULT_COOLDOWN_HOURS = 24
SPIKE_COOLDOWN_HOURS = 6
DEFAULT_SUB_REMIND_DAYS = [7, 3]
TRIAL_EXTRA_REMIND_DAYS = {3, 1, 0}

NotificationAdapterFactory = Callable[[str], NotificationAdapter]

_ADAPTER_REGISTRY: dict[str, type[NotificationAdapter]] = {
    "desktop": DesktopNotificationAdapter,
    "feishu": FeishuNotificationAdapter,
    "dingtalk": DingTalkNotificationAdapter,
    "smtp": SmtpEmailNotificationAdapter,
}


def get_notification_adapter(channel_type: str) -> NotificationAdapter:
    key = channel_type.strip().lower()
    cls = _ADAPTER_REGISTRY.get(key)
    if cls is None:
        raise AppException(
            code=ErrorCode.VALIDATION_ERROR,
            message=f"不支持的通知渠道类型 `{channel_type}`，仅支持 desktop / feishu / dingtalk / smtp",
            status_code=422,
            detail={"field": "channel_type"},
        )
    return cls()


def _mask_email_address(email: str) -> str:
    cleaned = email.strip()
    if "@" not in cleaned:
        return mask_secret(cleaned)
    local, domain = cleaned.split("@", 1)
    if len(local) <= 1:
        return f"*@{domain}"
    return f"{local[0]}***@{domain}"


def build_channel_config_mask(channel_type: str, config: dict[str, Any]) -> str:
    """生成渠道配置脱敏摘要（如原生系统弹窗、`https://open.feishu.cn/.../****9c2e` 或 `smtp.qq.com (u***@qq.com)`）。"""
    ctype = channel_type.strip().lower()
    if ctype == "desktop":
        sound_desc = "已开启提示音" if bool(config.get("sound", True)) else "静音弹窗"
        return f"Windows / macOS / Linux 原生系统通知中心（{sound_desc}）"

    if ctype in ("feishu", "dingtalk"):
        url_mask = mask_secret(str(config.get("webhook_url") or ""))
        if ctype == "dingtalk" and str(config.get("secret") or "").strip():
            return f"{url_mask} [已开启 SEC 加签]"
        return url_mask

    host = str(config.get("host") or "").strip()
    user = str(config.get("username") or config.get("from_addr") or "").strip()
    to_addr = str(config.get("to_addr") or "").strip()
    masked_user = _mask_email_address(user) if user else "匿名"
    masked_to = _mask_email_address(to_addr) if to_addr else ""
    return f"{host} ({masked_user} -> {masked_to})"[:128]


def _is_unchanged_secret_input(new_val: Any, existing_plain: str) -> bool:
    """判断编辑渠道时敏感字段是否留空或原样回传了脱敏掩码（表示保留原加密值不覆盖）。"""
    if new_val is None:
        return True
    s = str(new_val).strip()
    if not s:
        return True
    if existing_plain and s == mask_secret(existing_plain):
        return True
    if "****" in s or "[REDACTED]" in s:
        return True
    return False


async def _validate_and_normalize_channel_config(
    channel_type: str,
    raw_config: dict[str, Any],
    *,
    existing_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """校验通知渠道配置结构、执行敏感字段留空合并，并对 Webhook / SMTP 主机做前置 SSRF 校验。"""
    ctype = channel_type.strip().lower()
    prev = existing_config or {}

    if ctype == "desktop":
        sound = bool(raw_config.get("sound") if raw_config.get("sound") is not None else prev.get("sound", True))
        return {"sound": sound}

    if ctype == "feishu":
        in_url = raw_config.get("webhook_url")
        prev_url = str(prev.get("webhook_url") or "")
        webhook_url = prev_url if _is_unchanged_secret_input(in_url, prev_url) else str(in_url).strip()
        if not webhook_url:
            raise AppException(
                code=ErrorCode.VALIDATION_ERROR,
                message="飞书渠道必须填写 Webhook URL",
                status_code=422,
                detail={"field": "config.webhook_url"},
            )
        await validate_target_ssrf(webhook_url, allow_local=False, default_port=443, field="webhook_url")
        return {"webhook_url": webhook_url}

    if ctype == "dingtalk":
        in_url = raw_config.get("webhook_url")
        prev_url = str(prev.get("webhook_url") or "")
        webhook_url = prev_url if _is_unchanged_secret_input(in_url, prev_url) else str(in_url).strip()
        if not webhook_url:
            raise AppException(
                code=ErrorCode.VALIDATION_ERROR,
                message="钉钉渠道必须填写 Webhook URL",
                status_code=422,
                detail={"field": "config.webhook_url"},
            )
        await validate_target_ssrf(webhook_url, allow_local=False, default_port=443, field="webhook_url")

        # 钉钉 secret 支持显式传 clear_secret=True 清空加签切换回纯关键词模式；默认留空保留既有加签密钥
        prev_secret = str(prev.get("secret") or "")
        if raw_config.get("clear_secret") is True:
            secret = ""
        else:
            in_secret = raw_config.get("secret")
            secret = (
                prev_secret
                if _is_unchanged_secret_input(in_secret, prev_secret)
                else str(in_secret).strip()
            )
        return {"webhook_url": webhook_url, "secret": secret}

    if ctype == "smtp":
        host = str(raw_config.get("host") if raw_config.get("host") is not None else prev.get("host") or "").strip()
        if not host:
            raise AppException(
                code=ErrorCode.VALIDATION_ERROR,
                message="SMTP 渠道必须填写邮件服务器地址 (host)",
                status_code=422,
                detail={"field": "config.host"},
            )
        try:
            port = int(raw_config.get("port") if raw_config.get("port") is not None else prev.get("port") or 465)
        except (TypeError, ValueError) as exc:
            raise AppException(
                code=ErrorCode.VALIDATION_ERROR,
                message="SMTP 端口号必须为整数",
                status_code=422,
                detail={"field": "config.port"},
            ) from exc
        if not (1 <= port <= 65535):
            raise AppException(
                code=ErrorCode.VALIDATION_ERROR,
                message="SMTP 端口超出合法范围 (1-65535)",
                status_code=422,
                detail={"field": "config.port"},
            )

        await validate_target_ssrf(f"{host}:{port}", allow_local=False, default_port=port, field="host")

        username = str(
            raw_config.get("username") if raw_config.get("username") is not None else prev.get("username") or ""
        ).strip()
        prev_pwd = str(prev.get("password") or "")
        in_pwd = raw_config.get("password")
        password = prev_pwd if _is_unchanged_secret_input(in_pwd, prev_pwd) else str(in_pwd)

        from_addr = str(
            raw_config.get("from_addr")
            if raw_config.get("from_addr") is not None
            else (prev.get("from_addr") or username)
        ).strip()
        to_addr = str(
            raw_config.get("to_addr") if raw_config.get("to_addr") is not None else prev.get("to_addr") or ""
        ).strip()
        if not from_addr or not to_addr:
            raise AppException(
                code=ErrorCode.VALIDATION_ERROR,
                message="SMTP 渠道必须填写发件邮箱 (from_addr) 与收件邮箱 (to_addr)",
                status_code=422,
                detail={"field": "config.to_addr"},
            )
        use_tls = bool(raw_config.get("use_tls") if raw_config.get("use_tls") is not None else prev.get("use_tls", True))

        return {
            "host": host,
            "port": port,
            "username": username,
            "password": password,
            "from_addr": from_addr,
            "to_addr": to_addr,
            "use_tls": use_tls,
        }

    raise AppException(
        code=ErrorCode.VALIDATION_ERROR,
        message=f"不支持的通知渠道类型 `{channel_type}`",
        status_code=422,
        detail={"field": "channel_type"},
    )


def _decrypt_channel_config_safe(
    channel: NotificationChannel,
    cfg: Settings,
) -> tuple[dict[str, Any] | None, str | None]:
    """解密渠道配置 JSON；若异机恢复密文为空或抛 `InvalidTag`，返回友好错误原因而不崩溃。
    特殊豁免：`desktop` 原生系统弹窗渠道零敏感凭证，异机恢复密文为空或主密钥变更时直接回退默认 `{sound: True}` 免补填！
    """
    if not channel.encrypted_config or not channel.encrypted_config.strip():
        if channel.channel_type == "desktop":
            return {"sound": True}, None
        return None, "该通知渠道凭证尚未补填（可能来自异机备份恢复），请重新编辑保存密钥"
    try:
        plain = decrypt_str(channel.encrypted_config, settings=cfg)
        parsed = json.loads(plain)
        if not isinstance(parsed, dict):
            return None, "通知渠道配置结构已损坏"
        return parsed, None
    except (InvalidTag, ValueError):
        if channel.channel_type == "desktop":
            return {"sound": True}, None
        return None, "本地主密钥无法解密该通知渠道凭证，请重新编辑填写 Webhook 或密码"


def build_safe_masked_fields(channel: NotificationChannel, cfg: Settings) -> dict[str, Any]:
    """构造仅包含非敏感项与掩码的前端编辑回显摘要（严禁返回明文 `webhook_url`、`secret`、`password`）。"""
    parsed, _ = _decrypt_channel_config_safe(channel, cfg)
    if not parsed:
        return {"has_valid_credentials": False}

    ctype = channel.channel_type
    if ctype == "desktop":
        return {
            "has_valid_credentials": True,
            "sound": bool(parsed.get("sound", True)),
        }
    if ctype == "feishu":
        return {
            "has_valid_credentials": True,
            "webhook_url_mask": mask_secret(str(parsed.get("webhook_url") or "")),
        }
    if ctype == "dingtalk":
        sec = str(parsed.get("secret") or "").strip()
        return {
            "has_valid_credentials": True,
            "webhook_url_mask": mask_secret(str(parsed.get("webhook_url") or "")),
            "has_secret": bool(sec),
            "secret_mask": mask_secret(sec) if sec else "",
        }
    if ctype == "smtp":
        pwd = str(parsed.get("password") or "")
        return {
            "has_valid_credentials": True,
            "host": str(parsed.get("host") or ""),
            "port": int(parsed.get("port") or 465),
            "username": str(parsed.get("username") or ""),
            "has_password": bool(pwd),
            "from_addr": str(parsed.get("from_addr") or ""),
            "to_addr": str(parsed.get("to_addr") or ""),
            "use_tls": bool(parsed.get("use_tls", True)),
        }
    return {"has_valid_credentials": True}


async def list_notification_channels(
    session: AsyncSession,
    *,
    settings: Settings | None = None,
) -> list[tuple[NotificationChannel, dict[str, Any]]]:
    cfg = settings or get_settings()
    rows = list(
        (await session.execute(select(NotificationChannel).order_by(NotificationChannel.id.asc())))
        .scalars()
        .all()
    )
    return [(row, build_safe_masked_fields(row, cfg)) for row in rows]


async def get_channel_or_404(session: AsyncSession, channel_id: int) -> NotificationChannel:
    ch = await session.get(NotificationChannel, channel_id)
    if ch is None:
        raise ResourceNotFoundError(f"通知渠道 (ID={channel_id}) 不存在", detail={"id": channel_id})
    return ch


async def create_notification_channel(
    session: AsyncSession,
    *,
    channel_type: str,
    name: str,
    config: dict[str, Any],
    is_enabled: bool = True,
    settings: Settings | None = None,
) -> tuple[NotificationChannel, dict[str, Any]]:
    cfg = settings or get_settings()
    ctype = channel_type.strip().lower()
    normalized_cfg = await _validate_and_normalize_channel_config(ctype, config)
    encrypted_cfg = encrypt_str(json.dumps(normalized_cfg, ensure_ascii=False), settings=cfg)
    mask_str = build_channel_config_mask(ctype, normalized_cfg)

    channel = NotificationChannel(
        channel_type=ctype,
        name=name.strip(),
        encrypted_config=encrypted_cfg,
        config_mask=mask_str,
        is_enabled=is_enabled,
    )
    session.add(channel)
    await session.commit()
    await session.refresh(channel)
    return channel, build_safe_masked_fields(channel, cfg)


async def update_notification_channel(
    session: AsyncSession,
    channel_id: int,
    *,
    name: str | None = None,
    config: dict[str, Any] | None = None,
    is_enabled: bool | None = None,
    settings: Settings | None = None,
) -> tuple[NotificationChannel, dict[str, Any]]:
    """更新通知渠道：敏感字段（`webhook_url / secret / password`）留空或传掩码时自动保留原加密值。"""
    cfg = settings or get_settings()
    channel = await get_channel_or_404(session, channel_id)

    if name is not None:
        channel.name = name.strip()
    if is_enabled is not None:
        channel.is_enabled = is_enabled

    if config is not None:
        existing_cfg, _ = _decrypt_channel_config_safe(channel, cfg)
        normalized_cfg = await _validate_and_normalize_channel_config(
            channel.channel_type,
            config,
            existing_config=existing_cfg or {},
        )
        channel.encrypted_config = encrypt_str(
            json.dumps(normalized_cfg, ensure_ascii=False),
            settings=cfg,
        )
        channel.config_mask = build_channel_config_mask(channel.channel_type, normalized_cfg)

    await session.commit()
    await session.refresh(channel)
    return channel, build_safe_masked_fields(channel, cfg)


async def delete_notification_channel(session: AsyncSession, channel_id: int) -> int:
    channel = await get_channel_or_404(session, channel_id)
    await session.delete(channel)
    await session.commit()
    return channel_id


async def send_test_notification(
    session: AsyncSession,
    channel_id: int,
    *,
    settings: Settings | None = None,
    adapter_factory: NotificationAdapterFactory | None = None,
) -> int:
    """立即向指定渠道发送一条标准测试消息（工程规范 §5.5）：
    - 标题固定带 `【PingVault】连通性测试`；
    - 成功返回毫秒耗时 `latency_ms`；
    - 失败抛出 `400 NOTIFICATION_SEND_FAILED` 并附带脱敏后的具体上游错误说明。
    """
    cfg = settings or get_settings()
    factory = adapter_factory or get_notification_adapter
    channel = await get_channel_or_404(session, channel_id)

    plain_cfg, decrypt_err = _decrypt_channel_config_safe(channel, cfg)
    if plain_cfg is None:
        raise AppException(
            code=ErrorCode.NOTIFICATION_SEND_FAILED,
            message=decrypt_err or "无法解密通知渠道配置",
            status_code=400,
            detail={"channel_id": channel.id},
        )

    test_event = AlertEvent(
        event_key=f"test:channel:{channel.id}",
        event_type="test",
        level="info",
        title="【PingVault】连通性测试",
        content=f"这是一条来自 PingVault 的通知连通性测试消息（渠道：{channel.name} / {channel.channel_type}）。若您收到此消息，说明告警推送链路完全正常！",
    )

    adapter = factory(channel.channel_type)
    started = time.perf_counter()
    try:
        await adapter.send(test_event, plain_cfg)
    except SSRFBlockedError:
        raise
    except NotificationDeliveryError as exc:
        raise AppException(
            code=ErrorCode.NOTIFICATION_SEND_FAILED,
            message=exc.message,
            status_code=400,
            detail={"channel_id": channel.id},
        ) from exc

    return max(1, int((time.perf_counter() - started) * 1000))


async def _load_configured_cooldown_hours(session: AsyncSession) -> int:
    row = await session.get(AppSetting, "alert.cooldown_hours")
    if row is None or not row.value.strip():
        return DEFAULT_COOLDOWN_HOURS
    try:
        hours = int(row.value.strip())
        return max(1, hours)
    except ValueError:
        return DEFAULT_COOLDOWN_HOURS


async def _load_sub_remind_days(session: AsyncSession) -> set[int]:
    row = await session.get(AppSetting, "alert.sub_remind_days")
    if row is None or not row.value.strip():
        return set(DEFAULT_SUB_REMIND_DAYS)
    try:
        parsed = json.loads(row.value)
        if isinstance(parsed, list):
            days = {int(x) for x in parsed if isinstance(x, int | float | str) and str(x).lstrip("-").isdigit()}
            return days or set(DEFAULT_SUB_REMIND_DAYS)
    except (ValueError, TypeError):
        pass
    return set(DEFAULT_SUB_REMIND_DAYS)


def resolve_event_cooldown_hours(event_type: str, default_cooldown_hours: int) -> int:
    """工程规范 §9.4 精确冷却窗口规则：
    - `usage_spike`（异常暴涨）级别固定为 `critical`，冷却窗口缩短为 `6 小时`；
    - 其余常规预警遵循全局 `alert.cooldown_hours`（默认 `24 小时`）。
    """
    if event_type == "usage_spike":
        return SPIKE_COOLDOWN_HOURS
    return max(1, default_cooldown_hours)


async def _is_channel_in_cooldown(
    session: AsyncSession,
    *,
    channel_id: int,
    event_key: str,
    cooldown_hours: int,
    now_utc: datetime,
) -> bool:
    """查询同一渠道在冷却窗口内是否已有 `status == 'sent'` 的相同 `event_key` 记录。

    防漏报关键红线（工程规范 §4.2 表6 / §9.4）：
    **仅 `status == 'sent'` 计入冷却抑制！** 若某渠道上次因网络波动或签名错误记录为 `status == 'failed'`，
    下次巡检绝不受冷却限制，自动执行重发补推。
    """
    cutoff = now_utc - timedelta(hours=cooldown_hours)
    stmt = (
        select(AlertLog.id)
        .where(
            AlertLog.channel_id == channel_id,
            AlertLog.event_key == event_key,
            AlertLog.status == "sent",
            AlertLog.sent_at >= cutoff,
        )
        .order_by(desc(AlertLog.sent_at))
        .limit(1)
    )
    hit = (await session.execute(stmt)).scalar_one_or_none()
    return hit is not None


async def dispatch_alert_events(
    session: AsyncSession,
    events: list[AlertEvent],
    *,
    settings: Settings | None = None,
    adapter_factory: NotificationAdapterFactory | None = None,
    now_utc: datetime | None = None,
) -> int:
    """向所有 `is_enabled == True` 的通知渠道执行按渠道独立 24h/6h 冷却去重与推送，并落盘 `alert_logs`。

    返回本次实际成功发出的渠道消息总条数（`sent_count`）。
    """
    if not events:
        return 0

    cfg = settings or get_settings()
    factory = adapter_factory or get_notification_adapter
    ref_now = now_utc or datetime.now(UTC)

    channels = list(
        (
            await session.execute(
                select(NotificationChannel)
                .where(NotificationChannel.is_enabled.is_(True))
                .order_by(NotificationChannel.id.asc())
            )
        )
        .scalars()
        .all()
    )
    if not channels:
        return 0

    default_cooldown = await _load_configured_cooldown_hours(session)
    sent_count = 0

    for event in events:
        cooldown_hours = resolve_event_cooldown_hours(event.event_type, default_cooldown)
        effective_level = "critical" if event.event_type == "usage_spike" else event.level

        normalized_event = AlertEvent(
            event_key=event.event_key,
            event_type=event.event_type,
            level=effective_level,
            title=event.title,
            content=event.content,
        )

        for ch in channels:
            if await _is_channel_in_cooldown(
                session,
                channel_id=ch.id,
                event_key=normalized_event.event_key,
                cooldown_hours=cooldown_hours,
                now_utc=ref_now,
            ):
                continue

            plain_cfg, decrypt_err = _decrypt_channel_config_safe(ch, cfg)
            if plain_cfg is None:
                session.add(
                    AlertLog(
                        event_key=normalized_event.event_key,
                        event_type=normalized_event.event_type,
                        level=normalized_event.level,
                        title=normalized_event.title,
                        content=normalized_event.content,
                        channel_id=ch.id,
                        status="failed",
                        error_message=decrypt_err,
                        sent_at=ref_now,
                    )
                )
                continue

            adapter = factory(ch.channel_type)
            try:
                await adapter.send(normalized_event, plain_cfg)
                session.add(
                    AlertLog(
                        event_key=normalized_event.event_key,
                        event_type=normalized_event.event_type,
                        level=normalized_event.level,
                        title=normalized_event.title,
                        content=normalized_event.content,
                        channel_id=ch.id,
                        status="sent",
                        error_message=None,
                        sent_at=ref_now,
                    )
                )
                sent_count += 1
            except (NotificationDeliveryError, SSRFBlockedError, Exception) as exc:
                err_text = exc.message if isinstance(exc, NotificationDeliveryError | SSRFBlockedError) else str(exc)
                logger.warning(
                    "Alert delivery failed on channel %s (%s) for %s: %s",
                    ch.id,
                    ch.channel_type,
                    normalized_event.event_key,
                    err_text,
                )
                session.add(
                    AlertLog(
                        event_key=normalized_event.event_key,
                        event_type=normalized_event.event_type,
                        level=normalized_event.level,
                        title=normalized_event.title,
                        content=normalized_event.content,
                        channel_id=ch.id,
                        status="failed",
                        error_message=err_text[:500],
                        sent_at=ref_now,
                    )
                )

    await session.commit()
    return sent_count


async def scan_and_dispatch_expiring_subscriptions(
    session: AsyncSession,
    *,
    today_local: date | None = None,
    settings: Settings | None = None,
    adapter_factory: NotificationAdapterFactory | None = None,
    now_utc: datetime | None = None,
) -> int:
    """扫描所有 `status == 'active'` 的订阅并推送临期扣费/免费试用转正提醒（工程规范 §9.4 / 附录 D-04）。

    精确 `event_key` 规范：
    - 普通订阅命中 `alert.sub_remind_days`（默认 `[7, 3]`）；
    - 免费试用订阅（`is_trial == True`）命中 `alert.sub_remind_days ∪ {3, 1, 0}`；
    - `event_key` 严格编码为 **`sub:{sub.id}:due_{days_left}d:{sub.next_billing_date}`**：
      保证第 7 天提醒成功后，到了第 3 天因 `days_left` 不同仍能正常提醒第二次，而同一天多次补扫绝不重发！
    """
    cfg = settings or get_settings()
    today = today_local or get_local_today(cfg)
    await rollover_due_subscriptions(session, today_local=today, settings=cfg)

    base_remind_days = await _load_sub_remind_days(session)
    trial_remind_days = base_remind_days | TRIAL_EXTRA_REMIND_DAYS

    active_subs = list(
        (
            await session.execute(
                select(Subscription)
                .where(Subscription.status == "active")
                .order_by(Subscription.next_billing_date.asc(), Subscription.id.asc())
            )
        )
        .scalars()
        .all()
    )

    events: list[AlertEvent] = []
    for sub in active_subs:
        days_left = (sub.next_billing_date - today).days
        target_set = trial_remind_days if sub.is_trial else base_remind_days
        if days_left not in target_set:
            continue

        event_key = f"sub:{sub.id}:due_{days_left}d:{sub.next_billing_date.isoformat()}"
        if sub.is_trial:
            day_desc = "今日到期即将自动扣费转正" if days_left == 0 else f"将于 {days_left} 天后试用期满转正扣费"
            events.append(
                AlertEvent(
                    event_key=event_key,
                    event_type="trial_expiring",
                    level="critical" if days_left <= 1 else "warning",
                    title=f"【PingVault】免费试用即将扣费预警：{sub.name}",
                    content=(
                        f"免费试用服务 `{sub.name}` {day_desc}（扣费日：{sub.next_billing_date.isoformat()}，"
                        f"金额：{sub.amount:.2f} {sub.currency}）。若无需继续使用，请及时前往退订止损！"
                    ),
                )
            )
        else:
            day_desc = "今日扣费" if days_left == 0 else f"将在 {days_left} 天后自动续费"
            events.append(
                AlertEvent(
                    event_key=event_key,
                    event_type="sub_expiring",
                    level="warning",
                    title=f"【PingVault】订阅续费临期提醒：{sub.name}",
                    content=(
                        f"订阅服务 `{sub.name}`（{sub.category}）{day_desc}"
                        f"（扣费日：{sub.next_billing_date.isoformat()}，单期金额：{sub.amount:.2f} {sub.currency}）。"
                    ),
                )
            )

    return await dispatch_alert_events(
        session,
        events,
        settings=cfg,
        adapter_factory=adapter_factory,
        now_utc=now_utc,
    )


async def _handle_probe_alert_signals(
    session: AsyncSession,
    signals: list[ProbeAlertSignal],
) -> None:
    """将 `probe_service` 产出的 `ProbeAlertSignal` 桥接转换为 `AlertEvent` 统一进入冷却去重分发管道。"""
    events = [
        AlertEvent(
            event_key=sig.event_key,
            event_type=sig.event_type,
            level=sig.level,
            title=sig.title,
            content=sig.content,
        )
        for sig in signals
    ]
    await dispatch_alert_events(session, events)


def mount_default_probe_alert_hook() -> None:
    """向 `probe_service` 挂载正式通知分发钩子。"""
    register_probe_alert_hook(_handle_probe_alert_signals)


# 模块导入时自动完成默认钩子桥接，确保手动与定时探针巡检触发越界时直通通知分发器
mount_default_probe_alert_hook()

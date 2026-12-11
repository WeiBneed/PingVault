"""M4.1 飞书/钉钉 HMAC-SHA256 加签/SMTP 适配器、24h/6h 冷却去重、`failed` 自动补发与订阅临期区分集成测试。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import urllib.parse
from collections.abc import AsyncGenerator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from email.message import EmailMessage
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.core.database import Base, db_manager
from app.core.exceptions import ErrorCode, SSRFBlockedError
from app.core.security import decrypt_str
from app.main import create_app
from app.models.notification import AlertLog, NotificationChannel
from app.models.probe import Probe
from app.models.subscription import Subscription
from app.services.notifications import (
    AlertEvent,
    DingTalkNotificationAdapter,
    FeishuNotificationAdapter,
    NotificationAdapter,
    NotificationDeliveryError,
    SmtpEmailNotificationAdapter,
    build_signed_dingtalk_url,
    compute_dingtalk_signature,
    desktop_popup_queue,
    dispatch_alert_events,
    mount_default_probe_alert_hook,
    scan_and_dispatch_expiring_subscriptions,
)
from app.services.notifications import alert_dispatcher as dispatcher_mod
from app.services.notifications import base as notify_base_mod
from app.services.notifications import smtp_email as smtp_mod
from app.services.probe_service import check_single_probe
from app.services.probes.base import (
    ProbeContext,
    ProbeResult,
    ProviderAdapter,
    ProviderCapabilities,
)


@pytest.fixture
async def init_schema() -> AsyncGenerator[None, None]:
    engine = db_manager.get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await db_manager.dispose()


@pytest.fixture
def mock_public_ssrf(monkeypatch: pytest.MonkeyPatch) -> None:
    """放行测试公网 Webhook / SMTP 域名，保留 127.0.0.1 / 内网真实 SSRF 阻断。"""
    real_ssrf = notify_base_mod.validate_target_ssrf

    async def _fake_ssrf(
        url_or_host: str,
        *,
        allow_local: bool = False,
        default_port: int = 443,
        field: str = "target",
    ) -> tuple[str, int, list[str]]:
        lowered = url_or_host.strip().lower()
        if any(k in lowered for k in ("127.", "localhost", "::1", "10.", "192.168.", "169.254.", "file:")):
            return await real_ssrf(
                url_or_host,
                allow_local=allow_local,
                default_port=default_port,
                field=field,
            )
        from app.core.ssrf import _parse_host_and_port

        host, port = _parse_host_and_port(url_or_host, default_port=default_port, field=field)
        return host, port, ["93.184.216.34"]

    monkeypatch.setattr(notify_base_mod, "validate_target_ssrf", _fake_ssrf)
    monkeypatch.setattr(dispatcher_mod, "validate_target_ssrf", _fake_ssrf)
    monkeypatch.setattr(smtp_mod, "validate_target_ssrf", _fake_ssrf)


def test_dingtalk_sec_hmac_sha256_signature_vector() -> None:
    """严格核验工程规范 §12.5 钉钉 SEC 加签公式：HMAC-SHA256(secret, f'{timestamp}\\n{secret}') -> Base64 -> quote_plus。"""
    secret = "SECthisisademosecret123456"
    fixed_ts = 1733126400000

    expected_raw = f"{fixed_ts}\n{secret}".encode()
    expected_hmac = hmac.new(secret.encode("utf-8"), expected_raw, digestmod=hashlib.sha256).digest()
    expected_sign = urllib.parse.quote_plus(base64.b64encode(expected_hmac))

    ts_out, sign_out = compute_dingtalk_signature(secret, timestamp_ms=fixed_ts)
    assert ts_out == str(fixed_ts)
    assert sign_out == expected_sign

    signed_url = build_signed_dingtalk_url(
        "https://oapi.dingtalk.com/robot/send?access_token=abc123token",
        secret,
        timestamp_ms=fixed_ts,
    )
    assert f"&timestamp={fixed_ts}&sign={expected_sign}" in signed_url

    # 留空 secret 时不追加签名查询参数
    plain_url = build_signed_dingtalk_url(
        "https://oapi.dingtalk.com/robot/send?access_token=abc123token",
        "",
    )
    assert plain_url == "https://oapi.dingtalk.com/robot/send?access_token=abc123token"


async def test_feishu_dingtalk_and_smtp_adapters_format_and_ssrf(mock_public_ssrf: None) -> None:
    """验证飞书富文本卡片、钉钉【PingVault】前缀 + 加签请求、非阻塞 SMTP 投递及 SSRF 拦截。"""
    event = AlertEvent(
        event_key="probe:1:low_balance",
        event_type="low_balance",
        level="warning",
        title="DeepSeek 余额预警",
        content="当前余额 ¥4.20，低于阈值 ¥10.00",
    )

    # 1. 飞书卡片验证
    feishu_seen: list[dict[str, Any]] = []

    def feishu_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        feishu_seen.append(body)
        return httpx.Response(200, json={"code": 0, "msg": "success"})

    feishu = FeishuNotificationAdapter(transport=httpx.MockTransport(feishu_handler))
    await feishu.send(event, {"webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/feishu1234567890"})
    assert len(feishu_seen) == 1
    assert feishu_seen[0]["msg_type"] == "interactive"
    assert feishu_seen[0]["card"]["header"]["title"]["content"].startswith("【PingVault】")

    # 2. 钉钉加签与正文【PingVault】前缀双兼容验证
    ding_urls: list[str] = []
    ding_bodies: list[dict[str, Any]] = []

    def ding_handler(req: httpx.Request) -> httpx.Response:
        ding_urls.append(str(req.url))
        ding_bodies.append(json.loads(req.content.decode("utf-8")))
        return httpx.Response(200, json={"errcode": 0, "errmsg": "ok"})

    ding = DingTalkNotificationAdapter(transport=httpx.MockTransport(ding_handler))
    await ding.send(
        event,
        {
            "webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=tok12345678",
            "secret": "SECdemokey9876543210",
        },
    )
    assert len(ding_urls) == 1
    assert "timestamp=" in ding_urls[0] and "sign=" in ding_urls[0]
    assert "【PingVault】" in ding_bodies[0]["markdown"]["title"]
    assert "【PingVault】" in ding_bodies[0]["markdown"]["text"]

    # 3. SMTP 异步线程池投递验证
    sent_emails: list[EmailMessage] = []

    def fake_sync_smtp(msg: EmailMessage, cfg: dict[str, Any], timeout: float) -> None:
        assert cfg["host"] == "smtp.qq.com"
        assert timeout > 0
        sent_emails.append(msg)

    smtp_adapter = SmtpEmailNotificationAdapter(sync_sender=fake_sync_smtp)
    await smtp_adapter.send(
        event,
        {
            "host": "smtp.qq.com",
            "port": 465,
            "username": "alert@qq.com",
            "password": "secret-app-password",
            "from_addr": "alert@qq.com",
            "to_addr": "owner@example.com",
            "use_tls": True,
        },
    )
    assert len(sent_emails) == 1
    assert str(sent_emails[0]["Subject"]).startswith("【PingVault】")

    # 4. SSRF 拦截回环 Webhook / SMTP
    with pytest.raises(SSRFBlockedError):
        await feishu.send(event, {"webhook_url": "http://127.0.0.1:8080/hook"})
    with pytest.raises(SSRFBlockedError):
        await smtp_adapter.send(
            event,
            {"host": "127.0.0.1", "port": 25, "from_addr": "a@b.c", "to_addr": "d@b.c"},
        )


class _ToggleMockAdapter(NotificationAdapter):
    """可控通知适配器：支持按渠道名称模拟发送失败再恢复成功，核验冷却去重与失败自动补发。"""

    channel_type = "mock"

    def __init__(self, fail_state: dict[str, bool], records: list[tuple[str, str]]) -> None:
        super().__init__()
        self._fail_state = fail_state
        self._records = records

    async def send(self, event: AlertEvent, config: dict[str, Any]) -> None:
        url = str(config.get("webhook_url") or config.get("host") or "")
        if self._fail_state.get(url, False):
            raise NotificationDeliveryError("模拟上游签名校验失败")
        self._records.append((url, event.event_key))


async def test_cooldown_24h_vs_6h_spike_failed_retry_and_subscription_due_days(
    init_schema: None,
    mock_public_ssrf: None,
) -> None:
    """核心冷却去重红线测试：
    1. 常规告警 `low_balance` 在 24h 内不重复发送，超过 24h 后恢复发送；
    2. `usage_spike` 固定升级为 `critical` 且缩短为 `6h` 冷却（7 小时后再次盗刷可再次告警）；
    3. **上次 `status == 'failed'` 的渠道绝不计入冷却抑制，下次巡检立即自动补发**；
    4. 订阅临期：普通订阅第 7 天提醒成功后，推进到第 3 天因 `event_key` 含 `due_3d` 仍能正常提醒第二次，同一天重复补扫不重发！
    """
    session_maker = db_manager.get_session_maker()
    fail_state: dict[str, bool] = {
        "https://open.feishu.cn/open-apis/bot/v2/hook/ch1_ok_hook_9999": False,
        "https://oapi.dingtalk.com/robot/send?access_token=ch2_flaky_9999": True,  # 首次故意失败
    }
    sent_records: list[tuple[str, str]] = []

    def factory(_ctype: str) -> NotificationAdapter:
        return _ToggleMockAdapter(fail_state, sent_records)

    t0 = datetime(2026, 12, 6, 1, 0, tzinfo=UTC)

    async with session_maker() as session:
        await dispatcher_mod.create_notification_channel(
            session,
            channel_type="feishu",
            name="主力飞书群",
            config={"webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/ch1_ok_hook_9999"},
        )
        await dispatcher_mod.create_notification_channel(
            session,
            channel_type="dingtalk",
            name="备用钉钉群",
            config={"webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=ch2_flaky_9999"},
        )

        low_event = AlertEvent(
            event_key="probe:10:low_balance",
            event_type="low_balance",
            level="warning",
            title="【PingVault】余额过低",
            content="余额低于 ¥10",
        )
        spike_event = AlertEvent(
            event_key="probe:10:usage_spike",
            event_type="usage_spike",
            level="warning",  # 传入 warning 也应被强制升级为 critical
            title="【PingVault】消耗暴涨",
            content="单小时超限",
        )

        # 第 1 轮（t0）：飞书成功（2条），钉钉失败（写入 failed 日志）
        sent_1 = await dispatch_alert_events(
            session,
            [low_event, spike_event],
            adapter_factory=factory,
            now_utc=t0,
        )
        assert sent_1 == 2

        # 修复钉钉配置并在 t0 + 1h 执行第 2 轮：
        # - 飞书处于 24h/6h 冷却中，静默跳过（0条）；
        # - 钉钉上次为 failed，不受冷却抑制，自动补发全部 2 条！
        fail_state["https://oapi.dingtalk.com/robot/send?access_token=ch2_flaky_9999"] = False
        sent_2 = await dispatch_alert_events(
            session,
            [low_event, spike_event],
            adapter_factory=factory,
            now_utc=t0 + timedelta(hours=1),
        )
        assert sent_2 == 2

        # 第 3 轮（t0 + 7.5h）：距离两渠道成功均已超过 6h 但不满 24h
        # -> low_balance（24h 冷却）两渠道均抑制；usage_spike（6h 冷却）两渠道均重新告警（共 2 条）！
        sent_3 = await dispatch_alert_events(
            session,
            [low_event, spike_event],
            adapter_factory=factory,
            now_utc=t0 + timedelta(hours=7, minutes=30),
        )
        assert sent_3 == 2

        spike_logs = (
            await session.execute(select(AlertLog).where(AlertLog.event_type == "usage_spike"))
        ).scalars().all()
        assert all(row.level == "critical" for row in spike_logs)

        # 4. 验证订阅临期扫描：7 天提醒后，同日二扫不重发，4 天后剩 3 天时正常触发第 2 次提醒
        due_date = date(2026, 12, 13)
        sub = Subscription(
            name="Netflix 4K",
            icon_code="NF",
            category="影音娱乐",
            amount=Decimal("68.00"),
            currency="HKD",
            billing_cycle="monthly",
            next_billing_date=due_date,
            is_trial=False,
            status="active",
        )
        session.add(sub)
        await session.commit()

        # 12月6日（距 12月13日 剩 7 天）：两渠道各发 1 条 -> 共 2 条
        sub_sent_7d = await scan_and_dispatch_expiring_subscriptions(
            session,
            today_local=date(2026, 12, 6),
            adapter_factory=factory,
            now_utc=t0,
        )
        assert sub_sent_7d == 2

        # 同一天再次扫描（如服务重启补扫）：24h 冷却抑制 -> 0 条
        sub_sent_7d_dup = await scan_and_dispatch_expiring_subscriptions(
            session,
            today_local=date(2026, 12, 6),
            adapter_factory=factory,
            now_utc=t0 + timedelta(minutes=10),
        )
        assert sub_sent_7d_dup == 0

        # 即使在 24h 内（假设用户调了日期或推进到剩 3 天）：event_key 变为 due_3d，绝不误抑 -> 共 2 条
        sub_sent_3d = await scan_and_dispatch_expiring_subscriptions(
            session,
            today_local=date(2026, 12, 10),
            adapter_factory=factory,
            now_utc=t0 + timedelta(hours=2),
        )
        assert sub_sent_3d == 2


async def test_notifications_rest_api_secret_preservation_test_endpoint_and_probe_hook_e2e(
    init_schema: None,
    mock_public_ssrf: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证 `/api/v1/notifications` CRUD 密文零泄露、编辑空值保留原密钥、测试推送 `200 / 400` 及 `probe_service` 钩子端到端打通。"""
    mount_default_probe_alert_hook()
    delivered_titles: list[str] = []
    should_fail = {"flag": False}

    class _ApiStubNotifyAdapter(NotificationAdapter):
        channel_type = "dingtalk"

        async def send(self, event: AlertEvent, config: dict[str, Any]) -> None:
            assert config.get("secret") == "SECinitial_sign_secret_12345"
            if should_fail["flag"]:
                raise NotificationDeliveryError("钉钉机器人返回 errcode=310000: sign not match")
            delivered_titles.append(event.title)

    monkeypatch.setattr(
        dispatcher_mod,
        "get_notification_adapter",
        lambda _ctype: _ApiStubNotifyAdapter(),
    )

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. 创建钉钉加签渠道
        create_resp = await client.post(
            "/api/v1/notifications",
            json={
                "channel_type": "dingtalk",
                "name": "运维告警群",
                "config": {
                    "webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=real_tok_8888",
                    "secret": "SECinitial_sign_secret_12345",
                },
                "is_enabled": True,
            },
        )
        assert create_resp.status_code == 201
        ch_data = create_resp.json()
        ch_id = ch_data["id"]
        # 严禁暴露密文与明文令牌
        assert "encrypted_config" not in ch_data
        assert "real_tok_8888" not in json.dumps(ch_data)
        assert "SECinitial_sign_secret_12345" not in json.dumps(ch_data)
        assert ch_data["masked_fields"]["has_secret"] is True

        # 2. PATCH 编辑名称但将 webhook_url 和 secret 留空 -> 必须保留原加密配置
        patch_resp = await client.patch(
            f"/api/v1/notifications/{ch_id}",
            json={
                "name": "核心止损钉钉群",
                "config": {"webhook_url": "", "secret": ""},
            },
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["name"] == "核心止损钉钉群"

        session_maker = db_manager.get_session_maker()
        async with session_maker() as s:
            db_ch = await s.get(NotificationChannel, ch_id)
            assert db_ch is not None
            raw_json = json.loads(decrypt_str(db_ch.encrypted_config))
            assert raw_json["webhook_url"].endswith("real_tok_8888")
            assert raw_json["secret"] == "SECinitial_sign_secret_12345"

        # 3. 发送测试消息成功 -> 200 {"sent": True, "latency_ms": ...}
        test_ok = await client.post(f"/api/v1/notifications/{ch_id}/test")
        assert test_ok.status_code == 200
        assert test_ok.json()["sent"] is True
        assert test_ok.json()["latency_ms"] >= 1
        assert delivered_titles[-1] == "【PingVault】连通性测试"

        # 4. 上游签名错误 -> 400 NOTIFICATION_SEND_FAILED
        should_fail["flag"] = True
        test_fail = await client.post(f"/api/v1/notifications/{ch_id}/test")
        assert test_fail.status_code == 400
        assert test_fail.json()["error"]["code"] == ErrorCode.NOTIFICATION_SEND_FAILED

        # 5. 端到端验证：probe_service 检测到低余额时自动通过默认钩子推送到该通知渠道并写入 alert_logs
        should_fail["flag"] = False
        async with session_maker() as s:
            probe = Probe(
                name="DeepSeek 线上",
                probe_type="deepseek",
                mode="balance",
                target="",
                encrypted_secret=None,
                secret_mask="",
                currency="CNY",
                balance_type="official",
                threshold_value=Decimal("20.00"),
                check_interval_min=60,
            )
            s.add(probe)
            await s.commit()
            await s.refresh(probe)

            class _LowBalProbeAdapter(ProviderAdapter):
                capabilities = ProviderCapabilities(
                    probe_type="deepseek",
                    mode="balance",
                    balance_type="official",
                    default_currency="CNY",
                    requires_secret=False,
                    requires_target=False,
                    default_interval_min=60,
                )

                async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
                    return ProbeResult(
                        status="ok",
                        value=Decimal("3.50"),
                        balance_type="official",
                        currency="CNY",
                        latency_ms=80,
                    )

            await check_single_probe(s, probe.id, adapter_factory=lambda _t: _LowBalProbeAdapter())
            logs = (
                await s.execute(select(AlertLog).where(AlertLog.event_key == f"probe:{probe.id}:low_balance"))
            ).scalars().all()
            assert len(logs) == 1
            assert logs[0].status == "sent"


async def test_native_desktop_notification_channel_cooldown_and_drain_queue(
    init_schema: None,
) -> None:
    """验证原生操作系统级桌面弹窗渠道（`desktop`）零配置创建、测试推送、24h 冷却去重与原子队列拉取。"""
    desktop_popup_queue.clear()
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. 零敏感凭证一键创建 desktop 原生系统弹窗渠道
        create_resp = await client.post(
            "/api/v1/notifications",
            json={
                "channel_type": "desktop",
                "name": "本机系统桌面通知",
                "config": {"sound": False},
                "is_enabled": True,
            },
        )
        assert create_resp.status_code == 201
        ch_data = create_resp.json()
        ch_id = ch_data["id"]
        assert ch_data["channel_type"] == "desktop"
        assert ch_data["masked_fields"]["has_valid_credentials"] is True
        assert ch_data["masked_fields"]["sound"] is False

        # 2. 触发测试弹窗 -> 推入内存队列，由 Tauri 原生外壳通过 /desktop/drain 原子取走
        test_resp = await client.post(f"/api/v1/notifications/{ch_id}/test")
        assert test_resp.status_code == 200
        assert test_resp.json()["sent"] is True

        drain_1 = await client.post("/api/v1/notifications/desktop/drain?limit=10")
        assert drain_1.status_code == 200
        items_1 = drain_1.json()["items"]
        assert len(items_1) == 1
        assert items_1[0]["title"] == "【PingVault】连通性测试"
        assert items_1[0]["sound"] is False

        # 二次拉取已清空，不会重复弹窗
        drain_empty = await client.post("/api/v1/notifications/desktop/drain?limit=10")
        assert drain_empty.status_code == 200
        assert drain_empty.json()["items"] == []

        # 3. 真实业务告警进入冷却分发器：首次投递入队并写 sent 日志，24h 内重复触发自动冷却抑制
        session_maker = db_manager.get_session_maker()
        t0 = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
        evt = AlertEvent(
            event_key="sub:99:due_3d:2026-12-10",
            event_type="sub_expiring",
            level="warning",
            title="【PingVault】订阅续费临期提醒：Cursor Pro",
            content="将在 3 天后自动续费 $20.00",
        )
        async with session_maker() as s:
            sent_first = await dispatch_alert_events(s, [evt], now_utc=t0)
            sent_dup = await dispatch_alert_events(s, [evt], now_utc=t0 + timedelta(hours=2))
            assert sent_first == 1
            assert sent_dup == 0

        drain_2 = await client.post("/api/v1/notifications/desktop/drain?limit=10")
        items_2 = drain_2.json()["items"]
        assert len(items_2) == 1
        assert items_2[0]["event_key"] == "sub:99:due_3d:2026-12-10"

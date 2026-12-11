"""M4.2 定时调度器（APScheduler）、自定义背景 Magic Bytes 上传/旧文件清理与脱敏备份/异机密钥降级恢复集成测试。"""

from __future__ import annotations

import secrets
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import Base, db_manager
from app.core.exceptions import ErrorCode
from app.core.security import decrypt_str, security_manager
from app.main import create_app
from app.models.notification import NotificationChannel
from app.models.probe import Probe
from app.models.setting import AppSetting
from app.models.subscription import Subscription
from app.services import backup_service
from app.services import scheduler as scheduler_mod
from app.services.notifications import alert_dispatcher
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
    scheduler_mod.scheduler_manager.shutdown()
    await db_manager.dispose()


async def test_apscheduler_registers_all_four_jobs_and_runs_due_probes_accurately(
    init_schema: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证：
    1. `scheduler_manager.start()` 注册完整 4 个后台作业（`due_probes_scan`、`daily_maintenance_0005`、`daily_sub_expiry_alert_0900`、`startup_catchup_sub_alert`）；
    2. `run_due_probes_job` 精准按每条探针的 `check_interval_min`（API 60m vs Infra 720m）仅巡检已到期的已启用探针。
    """
    cfg = get_settings()
    scheduler_mod.scheduler_manager.start(cfg)
    assert scheduler_mod.scheduler_manager.is_running is True
    job_ids = set(scheduler_mod.scheduler_manager.get_job_ids())
    assert job_ids == {
        "due_probes_scan",
        "daily_maintenance_0005",
        "daily_sub_expiry_alert_0900",
        "startup_catchup_sub_alert",
    }
    scheduler_mod.scheduler_manager.shutdown()
    assert scheduler_mod.scheduler_manager.is_running is False

    now = datetime.now(UTC)
    session_maker = db_manager.get_session_maker()
    async with session_maker() as session:
        # 探针 1：API 间隔 60m，上次检测在 65m 前 -> 到期应执行
        p_due = Probe(
            name="Due API",
            probe_type="rdap",
            mode="infra",
            target="example.com",
            currency="DAYS",
            balance_type="expiry_days",
            threshold_value=Decimal("14"),
            is_enabled=True,
            check_interval_min=60,
            last_checked_at=now - timedelta(minutes=65),
        )
        # 探针 2：Infra 间隔 720m，上次检测在 120m 前 -> 未到期应跳过
        p_fresh = Probe(
            name="Fresh Infra",
            probe_type="ssl",
            mode="infra",
            target="fresh.example.com",
            currency="DAYS",
            balance_type="expiry_days",
            threshold_value=Decimal("14"),
            is_enabled=True,
            check_interval_min=720,
            last_checked_at=now - timedelta(minutes=120),
        )
        # 探针 3：已禁用 -> 应跳过
        p_disabled = Probe(
            name="Disabled Probe",
            probe_type="ssl",
            mode="infra",
            target="disabled.example.com",
            currency="DAYS",
            balance_type="expiry_days",
            threshold_value=Decimal("14"),
            is_enabled=False,
            check_interval_min=60,
            last_checked_at=None,
        )
        session.add_all([p_due, p_fresh, p_disabled])
        await session.commit()
        due_id = p_due.id

    checked_ids: list[int] = []

    async def _fake_check_single(sess: Any, pid: int, **_kwargs: Any) -> Any:
        checked_ids.append(pid)

    monkeypatch.setattr(scheduler_mod, "check_single_probe", _fake_check_single)

    executed = await scheduler_mod.run_due_probes_job(cfg, now_utc=now)
    assert executed == 1
    assert checked_ids == [due_id]


async def test_background_magic_bytes_validation_size_limit_and_old_file_cleanup(
    init_schema: None,
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证 `/api/v1/settings/background`：
    1. 伪造后缀（如把 HTML/JS 改名为 `.png`）被文件头魔数直接拦截（`422 VALIDATION_ERROR`）；
    2. 超出图片大小上限返回 `413 FILE_TOO_LARGE`；
    3. 合法 PNG 上传成功，随后上传 MP4 视频自动删除上一张旧 PNG 文件防磁盘泄漏；
    4. `DELETE /settings/background` 恢复默认 `video` 模式并清理自定义 MP4 文件。
    """
    app = create_app()
    transport = httpx.ASGITransport(app=app)

    valid_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    valid_mp4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 64
    fake_script_as_png = b"<script>alert('xss')</script>"

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. 伪造魔数拦截
        bad_resp = await client.post(
            "/api/v1/settings/background",
            files={"file": ("evil.png", fake_script_as_png, "image/png")},
        )
        assert bad_resp.status_code == 422
        assert bad_resp.json()["error"]["code"] == ErrorCode.VALIDATION_ERROR

        # 2. 上传第一张合法 PNG 图片
        up1 = await client.post(
            "/api/v1/settings/background",
            files={"file": ("ocean1.png", valid_png, "image/png")},
        )
        assert up1.status_code == 200
        app1 = up1.json()
        assert app1["bg_mode"] == "custom_image"
        assert app1["custom_bg_url"].startswith("/uploads/bg_")
        assert app1["custom_bg_url"].endswith(".png")

        uploads_dir = isolated_env / "uploads"
        first_file = uploads_dir / Path(app1["custom_bg_url"]).name
        assert first_file.is_file()

        # 3. 上传第二份合法 MP4 视频 -> 旧 PNG 必须被自动删除！
        up2 = await client.post(
            "/api/v1/settings/background",
            files={"file": ("waves.mp4", valid_mp4, "video/mp4")},
        )
        assert up2.status_code == 200
        app2 = up2.json()
        assert app2["bg_mode"] == "custom_video"
        assert app2["custom_bg_url"].endswith(".mp4")
        second_file = uploads_dir / Path(app2["custom_bg_url"]).name
        assert second_file.is_file()
        assert not first_file.exists()  # 旧背景已清理

        # 验证静态路由可正常读取该自定义视频
        serve_resp = await client.get(app2["custom_bg_url"])
        assert serve_resp.status_code == 200
        assert serve_resp.content == valid_mp4

        # 4. 超限测试（临时调小 MAX_BG_IMAGE_BYTES 模拟超 10MB 拦截，避免单测分配大内存）
        monkeypatch.setattr(backup_service, "MAX_BG_IMAGE_BYTES", 32)
        too_big = await client.post(
            "/api/v1/settings/background",
            files={"file": ("big.png", valid_png, "image/png")},
        )
        assert too_big.status_code == 413
        assert too_big.json()["error"]["code"] == ErrorCode.FILE_TOO_LARGE
        # 超限失败绝不破坏当前正在生效的第二份视频文件
        assert second_file.is_file()

        # 5. DELETE 恢复默认清爽液态玻璃主题并删除自定义文件
        del_resp = await client.delete("/api/v1/settings/background")
        assert del_resp.status_code == 200
        assert del_resp.json()["bg_mode"] == "liquid_glass"
        assert del_resp.json()["theme_preset"] == "glacial_sky"
        assert del_resp.json()["custom_bg_url"] == ""
        assert not second_file.exists()


async def test_backup_export_zero_plaintext_same_key_restore_and_cross_machine_key_degradation(
    init_schema: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """核心安全与容灾红线测试：
    1. 写入包含真实敏感凭证的探针、通知渠道与 AI Key，调用 `GET /api/v1/backup/export`；
    2. 断言导出的 JSON 文本中**零明文密钥泄露**（全部以 `v1:` 密文保存）；
    3. 非法备份 JSON 导入返回 `400 BACKUP_INVALID` 且事务回滚不破坏既有数据；
    4. **同主密钥恢复**：所有密文无损解密，探针与渠道保持 `is_enabled == True`，`degraded_credentials_count == 0`；
    5. **异机新主密钥恢复（捕获 `InvalidTag`）**：导入全程成功不报错！订阅与免 Key 域名探针 100% 正常启用，
       含密文的 API 探针、通知渠道与 AI Key 自动安全降级（密文置空、`is_enabled=False`、`last_status='error'` 并写入重填提示）。
    """
    raw_probe_secret = "sk-deepseek-super-secret-plaintext-112233"
    raw_webhook_url = "https://open.feishu.cn/open-apis/bot/v2/hook/secret_hook_token_445566"
    raw_ai_key = "sk-qwen-vision-plaintext-key-778899"

    # Mock SSRF 放行公网测试域名
    async def _allow_public_ssrf(url: str, **_kw: Any) -> tuple[str, int, list[str]]:
        return "open.feishu.cn", 443, ["93.184.216.34"]

    monkeypatch.setattr(alert_dispatcher, "validate_target_ssrf", _allow_public_ssrf)

    class _NoopAdapter(ProviderAdapter):
        capabilities = ProviderCapabilities(
            probe_type="deepseek",
            mode="balance",
            balance_type="official",
            default_currency="CNY",
            requires_secret=True,
            requires_target=False,
            default_interval_min=60,
        )

        async def _do_check(self, context: ProbeContext, started_perf: float) -> ProbeResult:
            return ProbeResult(
                status="ok",
                value=Decimal("88.00"),
                balance_type="official",
                currency="CNY",
                latency_ms=60,
            )

    from app.services import probe_service

    monkeypatch.setattr(probe_service, "get_probe_adapter", lambda _t: _NoopAdapter())
    monkeypatch.setattr(probe_service, "validate_target_ssrf", _allow_public_ssrf)

    app = create_app()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 准备订阅 + 带密钥 API 探针 + 免密钥 SSL 探针 + 飞书通知渠道 + AI 密钥
        await client.post("/api/v1/demo/seed")
        await client.post(
            "/api/v1/probes",
            json={
                "name": "DeepSeek 核心密钥",
                "probe_type": "deepseek",
                "secret": raw_probe_secret,
                "currency": "CNY",
                "threshold_value": 10.0,
            },
        )
        await client.post(
            "/api/v1/notifications",
            json={
                "channel_type": "feishu",
                "name": "个人飞书群",
                "config": {"webhook_url": raw_webhook_url},
            },
        )
        await client.put(
            "/api/v1/settings",
            json={"ai_api_key": raw_ai_key, "cooldown_hours": 18},
        )

        # 1. 导出备份并严格核验零明文泄露
        exp_resp = await client.get("/api/v1/backup/export")
        assert exp_resp.status_code == 200
        assert "attachment; filename=\"pingvault_backup_" in exp_resp.headers.get("content-disposition", "")
        exported_text = exp_resp.text
        assert raw_probe_secret not in exported_text
        assert raw_webhook_url not in exported_text
        assert raw_ai_key not in exported_text

        backup_json = exp_resp.json()
        assert backup_json["schema_version"] == "1.0"
        assert len(backup_json["subscriptions"]) == 5
        assert len(backup_json["probes"]) == 6  # 5 Demo + 1 DeepSeek 核心密钥
        assert len(backup_json["notification_channels"]) == 1

        # 2. 导入损坏版本号备份 -> 返回 400 BACKUP_INVALID 且原库数据丝毫无损
        bad_imp = await client.post(
            "/api/v1/backup/import",
            json={"schema_version": "99.0", "subscriptions": []},
        )
        assert bad_imp.status_code == 400
        assert bad_imp.json()["error"]["code"] == ErrorCode.BACKUP_INVALID

        session_maker = db_manager.get_session_maker()
        async with session_maker() as s:
            still_subs = (await s.execute(select(Subscription))).scalars().all()
            assert len(still_subs) == 5

        # 3. 清空数据库后执行【同主密钥】恢复 -> 0 降级，密文完全可用
        await client.request("DELETE", "/api/v1/demo/reset", json={"confirm_text": "RESET"})
        same_key_imp = await client.post("/api/v1/backup/import", json=backup_json)
        assert same_key_imp.status_code == 200
        same_res = same_key_imp.json()
        assert same_res["degraded_credentials_count"] == 0
        assert same_res["subscriptions_restored"] == 5
        assert same_res["probes_restored"] == 6

        async with session_maker() as s:
            ds_probe = (
                await s.execute(select(Probe).where(Probe.name == "DeepSeek 核心密钥"))
            ).scalar_one()
            assert ds_probe.is_enabled is True
            assert ds_probe.encrypted_secret is not None
            assert decrypt_str(ds_probe.encrypted_secret) == raw_probe_secret

        # 4. 切换为全新 32B 主密钥模拟【异机迁移未拷贝 .master_key】再执行导入恢复
        new_machine_hex_key = secrets.token_hex(32)
        monkeypatch.setenv("PINGVAULT_MASTER_KEY", new_machine_hex_key)
        get_settings.cache_clear()
        security_manager.reset_cache()

        cross_imp = await client.post(
            "/api/v1/backup/import",
            files={"file": ("backup.json", exported_text.encode("utf-8"), "application/json")},
        )
        assert cross_imp.status_code == 200
        cross_res = cross_imp.json()
        # 4 个带密钥探针（3 个 Demo API + 1 个 DeepSeek 核心密钥）+ 1 个飞书渠道 + 1 个 ai.api_key = 6 项安全降级
        assert cross_res["degraded_credentials_count"] == 6
        assert cross_res["subscriptions_restored"] == 5

        async with session_maker() as s:
            # 带密钥探针被安全降级停用并提示重新填 Key
            degraded_probe = (
                await s.execute(select(Probe).where(Probe.name == "DeepSeek 核心密钥"))
            ).scalar_one()
            assert degraded_probe.encrypted_secret is None
            assert degraded_probe.is_enabled is False
            assert degraded_probe.last_status == "error"
            assert degraded_probe.last_error == "备份来自不同主密钥环境，请重新填写 API Key"

            # 免密钥 SSL / RDAP 探针完全不受主密钥变更影响，保持正常启用！
            ssl_probe = (
                await s.execute(select(Probe).where(Probe.probe_type == "ssl"))
            ).scalar_one()
            assert ssl_probe.is_enabled is True
            assert ssl_probe.last_status == "warning"

            # 通知渠道密文清空并自动置为禁用
            ch_row = (await s.execute(select(NotificationChannel))).scalar_one()
            assert ch_row.encrypted_config == ""
            assert ch_row.is_enabled is False

            # AI Key 安全置空，非加密配置（如 cooldown_hours=18）完整保留
            ai_row = await s.get(AppSetting, "ai.api_key")
            cd_row = await s.get(AppSetting, "alert.cooldown_hours")
            assert ai_row is not None and ai_row.value == ""
            assert cd_row is not None and cd_row.value == "18"

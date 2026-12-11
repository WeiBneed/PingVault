"""M1.1 模板库、离线汇率、订阅 CRUD、大盘聚合与 Demo 种子/重置 API 集成测试。"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.database import Base, build_async_engine, db_manager
from app.main import create_app
from app.services.fx_service import (
    STATIC_FALLBACK_RATES,
    get_fx_snapshot,
    refresh_fx_rates_from_remote,
)
from app.services.subscription_service import get_local_today
from app.services.templates_data import match_template_by_name


@pytest.fixture()
async def init_isolated_schema() -> None:
    """在当前测试隔离库上创建全部 7 张核心表。"""
    engine = db_manager.get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


def test_templates_endpoint_and_alias_matching(init_isolated_schema: None) -> None:
    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/api/v1/templates")
        assert resp.status_code == 200
        items = resp.json()
        assert len(items) == 18

        for tpl in items:
            assert tpl["cancel_url"] == "" or tpl["cancel_url"].startswith(("http://", "https://"))
            assert len(tpl["cancel_guide"]) > 10

    # 验证中文商户长摘要与英文别名均可命中内置模板
    tx_tpl = match_template_by_name("深圳市腾讯计算机系统有限公司-腾讯视频VIP自动续费")
    assert tx_tpl is not None and tx_tpl.key == "tencent_video"
    cu_tpl = match_template_by_name("Anysphere Cursor Pro")
    assert cu_tpl is not None and cu_tpl.key == "cursor_pro"


async def test_fx_service_remote_refresh_and_offline_fallback(tmp_path: Path) -> None:
    settings = Settings(pingvault_data_dir=tmp_path / "fx_test")
    engine = build_async_engine(settings)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    from sqlalchemy.ext.asyncio import async_sessionmaker

    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    # 1. 初始空库直接回退内置 6 币种静态汇率
    async with session_factory() as session:
        snap_initial = await get_fx_snapshot(session)
        assert snap_initial.rates["USD"] == STATIC_FALLBACK_RATES["USD"]
        assert snap_initial.updated_at is None

    # 2. Mock 成功拉取远端汇率并持久化至 app_settings
    def _mock_ok_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "result": "success",
                "rates": {
                    "CNY": 1,
                    "USD": 0.14,
                    "EUR": 0.13,
                    "HKD": 1.08,
                    "JPY": 21.0,
                    "GBP": 0.11,
                },
            },
        )

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(_mock_ok_handler)) as ok_client,
        session_factory() as session,
    ):
        refreshed = await refresh_fx_rates_from_remote(session, http_client=ok_client)
        # 1 / 0.14 = 7.1429
        assert refreshed.rates["USD"] == Decimal("7.1429")
        assert refreshed.updated_at is not None

    # 3. 模拟断网超时：静默降级保留上次缓存值，绝不抛异常中断调用方
    def _mock_fail_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("Simulated offline network", request=req)

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(_mock_fail_handler)) as fail_client,
        session_factory() as session,
    ):
        fallback = await refresh_fx_rates_from_remote(session, http_client=fail_client)
        assert fallback.rates["USD"] == Decimal("7.1429")

    await engine.dispose()


def test_subscription_crud_xss_guard_and_active_only_dashboard(
    init_isolated_schema: None,
) -> None:
    today = get_local_today()
    app = create_app()

    with TestClient(app) as client:
        # 1. 拦截 javascript: XSS 退订外链与非法 0 金额（返回 422 VALIDATION_ERROR）
        xss_resp = client.post(
            "/api/v1/subscriptions",
            json={
                "name": "Evil Link",
                "category": "其他",
                "amount": 10,
                "currency": "CNY",
                "billing_cycle": "monthly",
                "next_billing_date": str(today + timedelta(days=5)),
                "cancel_url": "javascript:alert(1)",
            },
        )
        assert xss_resp.status_code == 422
        assert xss_resp.json()["error"]["code"] == "VALIDATION_ERROR"

        # 2. 新建 USD 月付订阅（自动继承模板图标码与退订指南）与 CNY 年付订阅
        create_usd = client.post(
            "/api/v1/subscriptions",
            json={
                "name": "Cursor Pro",
                "category": "AI 工具",
                "amount": 20,
                "currency": "USD",
                "billing_cycle": "monthly",
                "next_billing_date": str(today + timedelta(days=3)),
                "is_trial": True,
                "template_key": "cursor_pro",
                "notes": "work@pingvault.dev",
            },
        )
        assert create_usd.status_code == 201
        sub_usd = create_usd.json()
        assert sub_usd["icon_code"] == "CU"
        assert sub_usd["days_left"] == 3
        assert sub_usd["equivalent_cny"] == 145.0  # 20 * 7.25
        assert sub_usd["monthly_cny"] == 145.0
        assert "cursor.com" in sub_usd["cancel_url"]

        create_cny = client.post(
            "/api/v1/subscriptions",
            json={
                "name": "阿里云 ECS",
                "category": "云服务",
                "amount": 120,
                "currency": "CNY",
                "billing_cycle": "yearly",
                "next_billing_date": str(today + timedelta(days=12)),
                "is_trial": False,
            },
        )
        assert create_cny.status_code == 201
        sub_cny = create_cny.json()
        assert sub_cny["monthly_cny"] == 10.0  # 120 / 12

        # 3. 关键字与分类筛选
        q_resp = client.get("/api/v1/subscriptions", params={"q": "work@pingvault.dev"})
        assert q_resp.status_code == 200
        assert len(q_resp.json()) == 1

        # 4. 将 Cursor Pro 标记为已退订（status='cancelled'），验证大盘仅统计 active 项
        cancel_resp = client.patch(
            f"/api/v1/subscriptions/{sub_usd['id']}",
            json={"status": "cancelled"},
        )
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["status"] == "cancelled"

        dash = client.get("/api/v1/dashboard/summary").json()
        assert dash["badges"]["active_subscriptions"] == 1
        assert dash["kpis"]["monthly_spend_cny"] == 10.0
        assert dash["kpis"]["yearly_spend_cny"] == 120.0
        assert len(dash["upcoming_30d"]) == 1
        assert dash["upcoming_30d"][0]["name"] == "阿里云 ECS"

        # 5. 删除与 404 校验
        del_resp = client.delete(f"/api/v1/subscriptions/{sub_cny['id']}")
        assert del_resp.status_code == 200
        assert del_resp.json() == {"deleted": True, "id": sub_cny["id"]}

        del_again = client.delete(f"/api/v1/subscriptions/{sub_cny['id']}")
        assert del_again.status_code == 404
        assert del_again.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


def test_demo_seed_conflict_idempotency_and_reset(init_isolated_schema: None) -> None:
    app = create_app()
    with TestClient(app) as client:
        # 1. 空库首次注入 Demo 成功
        seed1 = client.post("/api/v1/demo/seed")
        assert seed1.status_code == 200
        assert seed1.json() == {
            "seeded": True,
            "subscriptions_added": 5,
            "pending_items_added": 3,
            "probes_added": 5,
        }

        # 2. 非空库未传 force=true 返回 409 DATA_NOT_EMPTY
        seed_conflict = client.post("/api/v1/demo/seed")
        assert seed_conflict.status_code == 409
        assert seed_conflict.json()["error"]["code"] == "DATA_NOT_EMPTY"

        # 3. 传 force=true 幂等不重复插入同名记录
        seed_force = client.post("/api/v1/demo/seed?force=true")
        assert seed_force.status_code == 200
        assert seed_force.json()["subscriptions_added"] == 0
        assert seed_force.json()["probes_added"] == 0

        # 4. 校验大盘聚合徽章、KPI、30天时间线、异常探针与分类占比
        summary = client.get("/api/v1/dashboard/summary").json()
        assert summary["badges"] == {
            "active_subscriptions": 5,
            "warning_probes": 2,
            "pending_inbox": 3,
        }
        assert summary["kpis"]["probes_healthy_count"] == 3
        assert summary["kpis"]["probes_total_count"] == 5
        assert len(summary["upcoming_30d"]) == 5
        assert len(summary["abnormal_probes"]) == 2
        assert len(summary["category_breakdown"]) == 3

        # 5. 清空重置校验 confirm_text == 'RESET'
        bad_reset = client.request(
            "DELETE",
            "/api/v1/demo/reset",
            json={"confirm_text": "NOPE"},
        )
        assert bad_reset.status_code == 422
        assert bad_reset.json()["error"]["code"] == "VALIDATION_ERROR"

        ok_reset = client.request(
            "DELETE",
            "/api/v1/demo/reset",
            json={"confirm_text": "RESET"},
        )
        assert ok_reset.status_code == 200
        assert ok_reset.json() == {"reset": True}

        after_summary = client.get("/api/v1/dashboard/summary").json()
        assert after_summary["badges"] == {
            "active_subscriptions": 0,
            "warning_probes": 0,
            "pending_inbox": 0,
        }
        assert after_summary["kpis"]["monthly_spend_cny"] == 0.0

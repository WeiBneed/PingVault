"""M2.2 视觉提取容错、AI 设置与 Ollama 豁免边界、收件箱两级查重合并/另存及批量确认测试。"""

from __future__ import annotations

import socket
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import APITimeoutError

from app.core.config import get_settings
from app.core.database import Base, db_manager
from app.main import create_app
from app.services import vision_import
from app.services.subscription_service import get_local_today

# 最小合法 PNG 文件头魔数样本
VALID_PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"


@pytest.fixture()
async def init_m2_schema() -> None:
    engine = db_manager.get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


def test_screenshot_and_ai_test_require_configured_key_and_valid_image(
    init_m2_schema: None,
) -> None:
    app = create_app()
    with TestClient(app) as client:
        # 1. 未配置 AI Key 时截图上传立即返回 400 AI_NOT_CONFIGURED
        res_unconf = client.post(
            "/api/v1/imports/screenshot",
            files={"file": ("sub.png", VALID_PNG_BYTES, "image/png")},
        )
        assert res_unconf.status_code == 400
        assert res_unconf.json()["error"]["code"] == "AI_NOT_CONFIGURED"

        # 2. 伪造图片后缀（非 PNG/JPEG/WebP 魔数）返回 422 VALIDATION_ERROR
        res_fake = client.post(
            "/api/v1/imports/screenshot",
            files={"file": ("fake.png", b"not-an-image-payload", "image/png")},
        )
        assert res_fake.status_code == 422
        assert res_fake.json()["error"]["code"] == "VALIDATION_ERROR"

        # 3. 未配置 AI Key 且未传临时 api_key 时连通测试返回 400 AI_NOT_CONFIGURED
        res_test_unconf = client.post("/api/v1/settings/ai/test", json={})
        assert res_test_unconf.status_code == 400
        assert res_test_unconf.json()["error"]["code"] == "AI_NOT_CONFIGURED"


def test_settings_ssrf_local_ollama_exemption_and_ai_connectivity(
    init_m2_schema: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app()
    with TestClient(app) as client:
        # 1. 默认 PINGVAULT_ALLOW_LOCAL_AI_URL=false 时拦截本地 127.0.0.1 Ollama 地址
        blocked = client.put(
            "/api/v1/settings",
            json={
                "ai_base_url": "http://127.0.0.1:11434/v1",
                "ai_model": "qwen2.5-vl",
                "ai_api_key": "sk-local-ollama-secret-9988",
            },
        )
        assert blocked.status_code == 400
        assert blocked.json()["error"]["code"] == "SSRF_BLOCKED"

    # 2. 开启 PINGVAULT_ALLOW_LOCAL_AI_URL=true 后允许保存本机 Ollama，且密钥加密脱敏存储
    monkeypatch.setenv("PINGVAULT_ALLOW_LOCAL_AI_URL", "true")
    get_settings.cache_clear()

    with TestClient(app) as client:
        saved = client.put(
            "/api/v1/settings",
            json={
                "ai_base_url": "http://127.0.0.1:11434/v1",
                "ai_model": "qwen2.5-vl",
                "ai_api_key": "sk-local-ollama-secret-9988",
            },
        )
        assert saved.status_code == 200
        body = saved.json()
        assert body["ai_configured"] is True
        assert body["ai_api_key_mask"] == "sk-loc****9988"
        assert "9988" in body["ai_api_key_mask"]
        assert "ollama-secret" not in str(body)

        # 3. 再次 PUT 且 ai_api_key 留空时，保留库中已加密密钥不丢失
        keep_key = client.put("/api/v1/settings", json={"ai_api_key": "", "cooldown_hours": 12})
        assert keep_key.status_code == 200
        assert keep_key.json()["ai_configured"] is True
        assert keep_key.json()["cooldown_hours"] == 12

        # 4. Mock OpenAI 客户端验证连通性测试成功与超时 502 映射
        class _FakeCompletions:
            async def create(self, **_kwargs: object) -> object:
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="OK"))])

        fake_ok_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
        monkeypatch.setattr(vision_import, "AsyncOpenAI", lambda **_kw: fake_ok_client)

        ok_probe = client.post("/api/v1/settings/ai/test", json={})
        assert ok_probe.status_code == 200
        assert ok_probe.json()["ok"] is True
        assert ok_probe.json()["model"] == "qwen2.5-vl"

        class _TimeoutCompletions:
            async def create(self, **_kwargs: object) -> object:
                raise APITimeoutError(request=httpx.Request("POST", "http://127.0.0.1:11434/v1/chat/completions"))

        timeout_client = SimpleNamespace(chat=SimpleNamespace(completions=_TimeoutCompletions()))
        monkeypatch.setattr(vision_import, "AsyncOpenAI", lambda **_kw: timeout_client)

        timeout_probe = client.post("/api/v1/settings/ai/test", json={})
        assert timeout_probe.status_code == 502
        assert timeout_probe.json()["error"]["code"] == "AI_UPSTREAM_ERROR"


def test_vision_markdown_fence_tolerance_and_inbox_merge_vs_save_as_new(
    init_m2_schema: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    today = get_local_today()
    due_date_str = str(today + timedelta(days=8))

    # 模拟公网 DNS 解析（防离线测试环境无法解析 dashscope.aliyuncs.com）
    monkeypatch.setattr(
        "asyncio.base_events.BaseEventLoop.getaddrinfo",
        AsyncMock(
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("47.96.100.10", 443))]
        ),
    )

    # 模拟视觉大模型返回带 ```json 围栏且夹杂 2 条脏数据 + 1 条无日期项 + 1 条涨价重复项
    fenced_llm_output = f"""```json
{{
  "items": [
    {{
      "service_name": "网易云音乐黑胶 VIP",
      "amount": 15.0,
      "currency": "CNY",
      "billing_cycle": "monthly",
      "next_billing_date": null,
      "is_trial": false,
      "confidence": 91,
      "note": "微信自动续费列表截图（未显示扣款日）"
    }},
    {{
      "service_name": "",
      "amount": 10.0,
      "currency": "CNY"
    }},
    {{
      "service_name": "脏金额噪声项",
      "amount": -5,
      "currency": "CNY"
    }},
    {{
      "service_name": "腾讯视频 VIP",
      "amount": 28.0,
      "currency": "CNY",
      "billing_cycle": "monthly",
      "next_billing_date": "{due_date_str}",
      "is_trial": false,
      "confidence": 89,
      "note": "检测到新价格 28 元"
    }}
  ]
}}
```"""

    class _VisionMockCompletions:
        async def create(self, **_kwargs: object) -> object:
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=fenced_llm_output))]
            )

    monkeypatch.setattr(
        vision_import,
        "AsyncOpenAI",
        lambda **_kw: SimpleNamespace(chat=SimpleNamespace(completions=_VisionMockCompletions())),
    )

    app = create_app()
    with TestClient(app) as client:
        # 1. 先配置 AI Key，并创建一条已有正式订阅（带自定义备注与退订说明）
        client.put(
            "/api/v1/settings",
            json={"ai_api_key": "sk-dashscope-vision-test-key-123456"},
        )
        orig_sub_res = client.post(
            "/api/v1/subscriptions",
            json={
                "name": "腾讯视频 VIP",
                "category": "影音娱乐",
                "amount": 25.0,
                "currency": "CNY",
                "billing_cycle": "monthly",
                "next_billing_date": str(today + timedelta(days=5)),
                "cancel_guide": "我自己的专属退订步骤",
                "notes": "家庭主账号",
                "template_key": "tencent_video",
            },
        )
        assert orig_sub_res.status_code == 201
        orig_sub_id = orig_sub_res.json()["id"]

        # 2. 上传截图：脏数据被跳过，成功创建 2 条草稿；二次上传保持幂等
        shot1 = client.post(
            "/api/v1/imports/screenshot",
            files={"file": ("wechat_subs.png", VALID_PNG_BYTES, "image/png")},
        )
        assert shot1.status_code == 200
        assert shot1.json()["created_count"] == 2
        assert shot1.json()["updated_count"] == 0

        shot2 = client.post(
            "/api/v1/imports/screenshot",
            files={"file": ("wechat_subs.png", VALID_PNG_BYTES, "image/png")},
        )
        assert shot2.status_code == 200
        assert shot2.json()["created_count"] == 0
        assert shot2.json()["updated_count"] == 2

        # 3. 查询 GET /api/v1/inbox 验证两级查重动态结果
        inbox_items = client.get("/api/v1/inbox").json()
        assert len(inbox_items) == 2
        by_name = {x["service_name"]: x for x in inbox_items}

        wy_draft = by_name["网易云音乐黑胶 VIP"]
        assert wy_draft["next_billing_date"] is None
        assert wy_draft["is_duplicate"] is False

        tx_draft = by_name["腾讯视频 VIP"]
        assert tx_draft["is_duplicate"] is True
        assert tx_draft["matched_subscription_id"] == orig_sub_id
        assert tx_draft["original_amount"] == 25.0

        # 4. 缺失 next_billing_date 直接确认返回 422 VALIDATION_ERROR
        missing_date_confirm = client.post(
            f"/api/v1/inbox/{wy_draft['id']}/confirm",
            json={
                "service_name": "网易云音乐黑胶 VIP",
                "category": "影音娱乐",
                "amount": 15.0,
                "currency": "CNY",
                "billing_cycle": "monthly",
                "next_billing_date": None,
            },
        )
        assert missing_date_confirm.status_code == 422
        assert missing_date_confirm.json()["error"]["code"] == "VALIDATION_ERROR"

        # 5. 测试批量确认 confirm-all：有日期的腾讯视频自动合并更新，缺日期的网易云自动跳过！
        batch_res = client.post("/api/v1/inbox/confirm-all")
        assert batch_res.status_code == 200
        assert batch_res.json() == {
            "confirmed_count": 1,
            "skipped_missing_date_count": 1,
        }

        # 验证原腾讯视频订阅价格已更新为 28.0，且原有的自定义备注与退订说明完整保留！
        subs_after_merge = client.get("/api/v1/subscriptions").json()
        assert len(subs_after_merge) == 1
        merged_tx = subs_after_merge[0]
        assert merged_tx["id"] == orig_sub_id
        assert merged_tx["amount"] == 28.0
        assert merged_tx["notes"] == "家庭主账号"
        assert merged_tx["cancel_guide"] == "我自己的专属退订步骤"

        # 6. 再次上传生成新草稿并测试 save_as_new=True（同平台多账号另存为独立新订阅）与 ignore
        client.post(
            "/api/v1/imports/screenshot",
            files={"file": ("wechat_subs2.png", VALID_PNG_BYTES, "image/png")},
        )
        inbox_round2 = {x["service_name"]: x for x in client.get("/api/v1/inbox").json()}

        save_new_res = client.post(
            f"/api/v1/inbox/{inbox_round2['腾讯视频 VIP']['id']}/confirm",
            json={
                "service_name": "腾讯视频 VIP",
                "category": "影音娱乐",
                "amount": 25.0,
                "currency": "CNY",
                "billing_cycle": "monthly",
                "next_billing_date": str(today + timedelta(days=15)),
                "is_trial": False,
                "save_as_new": True,
            },
        )
        assert save_new_res.status_code == 200
        assert save_new_res.json()["action"] == "created"

        # 忽略剩余的网易云草稿
        ignore_res = client.post(f"/api/v1/inbox/{inbox_round2['网易云音乐黑胶 VIP']['id']}/ignore")
        assert ignore_res.status_code == 200
        assert ignore_res.json()["ignored"] is True

        # 此时收件箱清零，正式订阅表拥有 2 条独立的腾讯视频订阅
        assert client.get("/api/v1/inbox").json() == []
        assert len(client.get("/api/v1/subscriptions").json()) == 2


def test_csv_upload_endpoint_integration(init_m2_schema: None) -> None:
    csv_content = "\n".join(
        [
            "交易时间,交易类型,交易对方,商品,收/支,金额(元),支付方式,当前状态,交易单号,商户单号,备注",
            f"{date.today() - timedelta(days=35)} 09:00:00,商户消费,WPS,WPS超级会员,支出,¥15.00,零钱,支付成功,t1,m1,/",
            f"{date.today() - timedelta(days=5)} 09:00:00,商户消费,WPS,WPS超级会员,支出,¥15.00,零钱,支付成功,t2,m2,/",
        ]
    ).encode("utf-8-sig")

    app = create_app()
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/imports/csv",
            files={"file": ("wechat_bill.csv", csv_content, "text/csv")},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["platform"] == "wechat"
        assert data["created_count"] == 1
        assert data["items"][0]["service_name"] == "WPS 超级会员"

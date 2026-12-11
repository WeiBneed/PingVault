"""微信/支付宝双编码 CSV 解析、周期扣费挖掘与幂等防重单元测试（工程规范 §11.2 第3条 / §12.2）。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.core.database import Base, build_async_engine
from app.core.exceptions import AppException, ErrorCode
from app.models.pending_item import PendingItem
from app.models.subscription import Subscription
from app.services.csv_import import (
    import_csv_bytes_to_inbox,
    parse_bill_csv,
)


def _build_wechat_utf8_sig_sample() -> bytes:
    """构造带真实顶部说明头、退款项、收入项、月度固定扣费、涨价项与单笔自动续费关键词的 UTF-8-SIG 微信账单。"""
    csv_text = "\n".join(
        [
            "微信支付账单明细,,,,,,,,,",
            "微信昵称：[PingVault测试用户],,,,,,,,,",
            "起始时间：[2026-09-01 00:00:00] 终止时间：[2026-12-05 23:59:59],,,,,,,,,",
            "导出类型：[全部],,,,,,,,,",
            "----------------------微信支付账单明细列表--------------------,,,,,,,,,",
            "交易时间,交易类型,交易对方,商品,收/支,金额(元),支付方式,当前状态,交易单号,商户单号,备注",
            # 1) 百度网盘：连续 3 个月每月 15 日固定 ¥18.00
            "2026-09-15 08:12:00,商户消费,北京百度网讯科技有限公司,百度网盘超级会员,支出,¥18.00,零钱,支付成功,wx001,m001,/",
            "2026-10-15 08:15:10,商户消费,北京百度网讯科技有限公司,百度网盘超级会员,支出,¥18.00,零钱,支付成功,wx002,m002,/",
            "2026-11-15 08:10:33,商户消费,北京百度网讯科技有限公司,百度网盘超级会员,支出,¥18.00,零钱,支付成功,wx003,m003,/",
            # 2) 腾讯视频 VIP：连续 2 个月扣款且发生涨价（¥25.00 -> ¥28.00）+ 含自动续费字样
            "2026-10-20 07:05:00,商户消费,深圳市腾讯计算机系统有限公司,腾讯视频VIP自动续费,支出,¥25.00,招商银行,支付成功,wx004,m004,自动扣款",
            "2026-11-20 07:05:12,商户消费,深圳市腾讯计算机系统有限公司,腾讯视频VIP自动续费,支出,¥28.00,招商银行,支付成功,wx005,m005,自动扣款",
            # 3) 干扰项：同商户但已全额退款（必须剔除）
            "2026-11-25 10:00:00,商户消费,某已退款视频会员,影视年卡自动续费,支出,¥198.00,零钱,已全额退款,wx006,m006,/",
            # 4) 干扰项：红包收入（必须剔除）
            "2026-11-26 12:00:00,微信红包,好友甲,微信红包,收入,¥88.00,/,已存入零钱,wx007,m007,/",
            # 5) 单笔强特征直提：仅出现 1 次但商品说明含“自动续费”（78% 置信度）
            "2026-11-28 09:30:00,商户消费,杭州网易云音乐科技有限公司,网易云音乐黑胶VIP自动续费,支出,¥15.00,零钱,支付成功,wx008,m008,/",
            # 6) 日常单次餐饮干扰项（不应被提取）
            "2026-11-29 18:20:00,商户消费,兰州牛肉拉面,晚餐扫码点餐,支出,¥26.00,零钱,支付成功,wx009,m009,/",
        ]
    )
    return csv_text.encode("utf-8-sig")


def _build_alipay_gb18030_sample() -> bytes:
    """构造带尾随空格填充、底部统计行、交易关闭项、免密支付单笔及周度防误判对比的 GB18030 支付宝账单。"""
    csv_text = "\r\n".join(
        [
            "------------------------------------------------------------------------------------",
            "支付宝交易记录明细查询",
            "账号:[demo@pingvault.dev]",
            "起始日期:[2026-01-01 00:00:00]    终止日期:[2026-12-05 23:59:59]",
            "---------------------------------交易记录明细列表------------------------------------",
            "交易时间              ,交易分类  ,交易对方            ,对方账号 ,商品说明                      ,收/支 ,金额      ,收/付款方式 ,交易状态    ,交易订单号 ,商家订单号 ,备注",
            # 1) 单笔命中“免密支付”关键词：夸克网盘 SVIP（78% 置信度）
            "2026-11-22 06:00:01 ,数码通信  ,广州市动景计算机科技  ,quark@ali,夸克网盘SVIP连续包月-免密支付  ,支出  ,19.80     ,余额宝      ,交易成功    ,ali001    ,m_ali001  ,",
            # 2) 年度规律间隔（365 天，千分位金额 1,099.00）：某云主机
            "2025-11-25 10:00:00 ,网络服务  ,极客云主机服务商      ,cloud@ali,香港轻量实例年付               ,支出  ,\"1,099.00\",花呗        ,交易成功    ,ali002    ,m_ali002  ,",
            "2026-11-25 10:02:00 ,网络服务  ,极客云主机服务商      ,cloud@ali,香港轻量实例年付               ,支出  ,\"1,099.00\",花呗        ,交易成功    ,ali003    ,m_ali003  ,",
            # 3) 干扰项：交易关闭（必须剔除）
            "2026-11-27 11:00:00 ,文化娱乐  ,哔哩哔哩              ,bili@ali ,大会员连续包年自动续费         ,支出  ,168.00    ,花呗        ,交易关闭    ,ali004    ,m_ali004  ,",
            # 4) 周度防误判：连续 3 周每周五买外卖，但金额不完全相等 -> 严禁误判为周付订阅！
            "2026-11-13 12:10:00 ,餐饮美食  ,麦当劳餐厅            ,mcd@ali  ,工作午餐                       ,支出  ,32.50     ,余额宝      ,交易成功    ,ali005    ,m_ali005  ,",
            "2026-11-20 12:15:00 ,餐饮美食  ,麦当劳餐厅            ,mcd@ali  ,工作午餐                       ,支出  ,35.00     ,余额宝      ,交易成功    ,ali006    ,m_ali006  ,",
            "2026-11-27 12:08:00 ,餐饮美食  ,麦当劳餐厅            ,mcd@ali  ,工作午餐                       ,支出  ,32.50     ,余额宝      ,交易成功    ,ali007    ,m_ali007  ,",
            # 5) 真正周度订阅：连续 3 周固定间隔 7 天且金额严格相等 ¥12.00 -> 应成功识别为 weekly
            "2026-11-14 09:00:00 ,效率办公  ,周刊生产力工具        ,wk@ali   ,专业版周卡                     ,支出  ,12.00     ,余额宝      ,交易成功    ,ali008    ,m_ali008  ,",
            "2026-11-21 09:00:00 ,效率办公  ,周刊生产力工具        ,wk@ali   ,专业版周卡                     ,支出  ,12.00     ,余额宝      ,交易成功    ,ali009    ,m_ali009  ,",
            "2026-11-28 09:00:00 ,效率办公  ,周刊生产力工具        ,wk@ali   ,专业版周卡                     ,支出  ,12.00     ,余额宝      ,交易成功    ,ali010    ,m_ali010  ,",
            "------------------------------------------------------------------------------------",
            "共 10 笔记录，已导出完毕",
        ]
    )
    return csv_text.encode("gb18030")


async def test_wechat_utf8_sig_mining_price_hike_and_idempotent_reupload(tmp_path: Path) -> None:
    settings = Settings(pingvault_data_dir=tmp_path / "csv_wx_test")
    engine = build_async_engine(settings)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    today_fixed = date(2026, 12, 5)

    async with session_factory() as session:
        # 预置一条正式订阅：腾讯视频 VIP 原价 ¥25.00，用于验证导入两级查重与涨价对比
        existing_tx = Subscription(
            name="腾讯视频 VIP",
            icon_code="TX",
            category="影音娱乐",
            amount=Decimal("25.0000"),
            currency="CNY",
            billing_cycle="monthly",
            next_billing_date=date(2026, 12, 20),
            status="active",
            template_key="tencent_video",
        )
        session.add(existing_tx)
        await session.commit()
        await session.refresh(existing_tx)

        raw_bytes = _build_wechat_utf8_sig_sample()
        res1 = await import_csv_bytes_to_inbox(session, raw_bytes, today_local=today_fixed)

        assert res1.platform == "wechat"
        assert res1.scanned_rows == 9
        # 应准确提取：百度网盘、腾讯视频 VIP、网易云音乐黑胶 VIP（退款项、红包收入与拉面均被过滤）
        assert res1.created_count == 3
        assert res1.updated_count == 0

        by_name = {item.service_name: item for item in res1.items}
        assert set(by_name.keys()) == {"百度网盘超级会员", "腾讯视频 VIP", "网易云音乐黑胶 VIP"}

        # 验证月度固定扣款推算下次扣费日（11月15日 + 1月 -> 12月15日）
        bd_item = by_name["百度网盘超级会员"]
        assert bd_item.amount == Decimal("18.0000")
        assert bd_item.billing_cycle == "monthly"
        assert bd_item.next_billing_date == date(2026, 12, 15)
        assert bd_item.confidence >= 95
        assert bd_item.is_duplicate is False

        # 验证腾讯视频涨价识别（¥25 -> ¥28）且命中正式表查重记录 original_amount=25.00
        tx_item = by_name["腾讯视频 VIP"]
        assert tx_item.amount == Decimal("28.0000")
        assert tx_item.is_duplicate is True
        assert tx_item.matched_subscription_id == existing_tx.id
        assert tx_item.original_amount == Decimal("25.0000")
        assert tx_item.confidence >= 96
        assert "25.00" in tx_item.raw_summary and "28.00" in tx_item.raw_summary

        # 验证单笔“自动续费”直提赋予 78% 置信度
        wy_item = by_name["网易云音乐黑胶 VIP"]
        assert wy_item.confidence == 78
        assert wy_item.amount == Decimal("15.0000")
        assert wy_item.next_billing_date == date(2026, 12, 28)

        # 验证二次重复上传完全相同的 CSV 保持幂等（0 新增，3 更新，总草稿数仍为 3）
        res2 = await import_csv_bytes_to_inbox(session, raw_bytes, today_local=today_fixed)
        assert res2.created_count == 0
        assert res2.updated_count == 3

        total_pending = (
            await session.execute(select(func.count(PendingItem.id)))
        ).scalar_one()
        assert total_pending == 3

    await engine.dispose()


async def test_alipay_gb18030_mining_and_weekly_takeout_guard(tmp_path: Path) -> None:
    settings = Settings(pingvault_data_dir=tmp_path / "csv_ali_test")
    engine = build_async_engine(settings)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    today_fixed = date(2026, 12, 5)

    async with session_factory() as session:
        raw_bytes = _build_alipay_gb18030_sample()
        res = await import_csv_bytes_to_inbox(session, raw_bytes, today_local=today_fixed)

        assert res.platform == "alipay"
        assert res.scanned_rows == 10
        by_name = {item.service_name: item for item in res.items}

        # 应包含：夸克网盘 SVIP（免密支付单笔）、极客云主机服务商（年付）、周刊生产力工具（等额周付）
        # 绝不包含：交易关闭的哔哩哔哩、金额不等的麦当劳周外卖
        assert set(by_name.keys()) == {"夸克网盘 SVIP", "极客云主机服务商", "周刊生产力工具"}

        quark = by_name["夸克网盘 SVIP"]
        assert quark.confidence == 78
        assert quark.amount == Decimal("19.8000")
        assert quark.billing_cycle == "monthly"

        cloud = by_name["极客云主机服务商"]
        assert cloud.billing_cycle == "yearly"
        assert cloud.amount == Decimal("1099.0000")
        assert cloud.next_billing_date == date(2027, 11, 25)

        weekly_tool = by_name["周刊生产力工具"]
        assert weekly_tool.billing_cycle == "weekly"
        assert weekly_tool.amount == Decimal("12.0000")
        assert weekly_tool.next_billing_date == date(2026, 12, 5)

    await engine.dispose()


@pytest.mark.parametrize(
    "bad_payload",
    [
        b"",
        b"   \r\n  ",
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR",
        "姓名,年龄,城市\n张三,28,上海".encode(),
        b"\x80\xff\xfe\xfd",
    ],
)
def test_invalid_csv_raises_400_csv_format_invalid(bad_payload: bytes) -> None:
    with pytest.raises(AppException) as exc_info:
        parse_bill_csv(bad_payload)
    assert exc_info.value.code == ErrorCode.CSV_FORMAT_INVALID
    assert exc_info.value.status_code == 400

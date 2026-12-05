"""总览大盘聚合响应 Schema（严格对齐工程规范 §5.1 snake_case 字段契约）。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from app.schemas.common import DecimalNumber


class DashboardBadges(BaseModel):
    """侧边栏三大导航实时计数徽章。"""

    active_subscriptions: int
    warning_probes: int
    pending_inbox: int


class DashboardKpis(BaseModel):
    """首页顶部 4 张机械翻页 KPI 卡片聚合指标。"""

    monthly_spend_cny: DecimalNumber
    yearly_spend_cny: DecimalNumber
    pending_inbox_count: int
    probes_healthy_count: int
    probes_total_count: int


class DashboardFxRates(BaseModel):
    """当前生效的多币种折合人民币汇率基准。"""

    CNY: DecimalNumber = Decimal("1.0000")
    USD: DecimalNumber
    EUR: DecimalNumber
    HKD: DecimalNumber
    JPY: DecimalNumber
    GBP: DecimalNumber
    updated_at: str | None = None


class UpcomingSubscriptionItem(BaseModel):
    """未来 30 天紧凑扣费时间线单项数据。"""

    id: int
    name: str
    icon_code: str
    category: str
    amount: DecimalNumber
    currency: str
    amount_cny: DecimalNumber
    billing_cycle: str
    next_billing_date: date
    days_left: int
    is_trial: bool


class AbnormalProbeItem(BaseModel):
    """首页异常/预警资产探针速览项。"""

    id: int
    name: str
    probe_type: str
    mode: str
    last_status: str
    last_value: DecimalNumber | None = None
    threshold_value: DecimalNumber
    currency: str
    last_error: str | None = None


class CategoryBreakdownItem(BaseModel):
    """月度分类支出环形图扇区与占比数据。"""

    category: str
    monthly_cny: DecimalNumber
    percentage: float


class DashboardSummaryResponse(BaseModel):
    """GET /api/v1/dashboard/summary 完整聚合响应结构。"""

    badges: DashboardBadges
    kpis: DashboardKpis
    fx_rates: DashboardFxRates
    upcoming_30d: list[UpcomingSubscriptionItem]
    abnormal_probes: list[AbnormalProbeItem]
    category_breakdown: list[CategoryBreakdownItem]

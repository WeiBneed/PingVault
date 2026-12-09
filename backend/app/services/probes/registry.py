"""统一资产探针适配器注册表工厂、目录查询与能力路由入口（V2 驱动 + 声明式模板目录架构）。"""

from __future__ import annotations

import httpx

from app.services.probes.base import ProviderAdapter, ProviderCapabilities
from app.services.probes.catalog import (
    DeclarativeRestAdapter,
    ProbeCatalogEntry,
    get_catalog_entry,
    list_probe_catalog,
)
from app.services.probes.cloud_billing_adapters import (
    AliyunBillingAdapter,
    TencentBillingAdapter,
    VolcengineBillingAdapter,
)
from app.services.probes.coding_quota_adapters import (
    ClaudeCodeQuotaAdapter,
    CodexCliQuotaAdapter,
    CursorQuotaAdapter,
    GitHubCopilotQuotaAdapter,
)
from app.services.probes.infra_adapters import RDAPDomainAdapter, SSLCertAdapter
from app.services.probes.mode_a_adapters import (
    DeepSeekAdapter,
    OneAPIAdapter,
    OpenRouterAdapter,
    SiliconFlowAdapter,
)
from app.services.probes.mode_b_adapters import AnthropicUsageAdapter, OpenAIUsageAdapter

_SPECIALIZED_ADAPTERS: dict[str, type[ProviderAdapter]] = {
    # 原有 8 大核心特化适配器（100% 保留原有精细充赠拆分与分页聚合逻辑）
    "deepseek": DeepSeekAdapter,
    "openrouter": OpenRouterAdapter,
    "siliconflow": SiliconFlowAdapter,
    "oneapi": OneAPIAdapter,
    "openai": OpenAIUsageAdapter,
    "anthropic": AnthropicUsageAdapter,
    "rdap": RDAPDomainAdapter,
    "ssl": SSLCertAdapter,
    # 三大公有云 AK/SK 财务余额适配器
    "aliyun_billing": AliyunBillingAdapter,
    "tencent_billing": TencentBillingAdapter,
    "volcengine_billing": VolcengineBillingAdapter,
    # 四大 AI 编程助手配额燃料表适配器
    "claude_code": ClaudeCodeQuotaAdapter,
    "github_copilot": GitHubCopilotQuotaAdapter,
    "cursor_quota": CursorQuotaAdapter,
    "codex_cli": CodexCliQuotaAdapter,
}


def list_supported_probe_types() -> tuple[str, ...]:
    """返回系统当前支持的全部探针类型标识（原 8 类核心探针固定位于前 8 项）。"""
    return tuple(entry.probe_type for entry in list_probe_catalog())


def get_probe_catalog_entries() -> tuple[ProbeCatalogEntry, ...]:
    """返回完整探针模板目录供 `/api/v1/probes/catalog` 动态驱动前端表单。"""
    return list_probe_catalog()


def get_probe_capabilities(probe_type: str) -> ProviderCapabilities:
    """获取指定探针类型的协议能力声明，未知类型抛出 422 VALIDATION_ERROR。"""
    entry = get_catalog_entry(probe_type)
    return entry.capabilities


def get_probe_adapter(
    probe_type: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ProviderAdapter:
    """实例化指定类型的探针协议适配器（自动按目录分发至特化驱动或通用 DeclarativeRestAdapter）。"""
    entry = get_catalog_entry(probe_type)
    specialized_cls = _SPECIALIZED_ADAPTERS.get(entry.probe_type)
    if specialized_cls is not None:
        return specialized_cls(transport=transport)
    return DeclarativeRestAdapter(entry, transport=transport)

"""八类资产探针适配器注册表工厂与能力查询入口（工程规范 §3 / §12.1）。"""

from __future__ import annotations

import httpx

from app.core.exceptions import AppException, ErrorCode
from app.services.probes.base import ProviderAdapter, ProviderCapabilities
from app.services.probes.infra_adapters import RDAPDomainAdapter, SSLCertAdapter
from app.services.probes.mode_a_adapters import (
    DeepSeekAdapter,
    OneAPIAdapter,
    OpenRouterAdapter,
    SiliconFlowAdapter,
)
from app.services.probes.mode_b_adapters import AnthropicUsageAdapter, OpenAIUsageAdapter

_ADAPTER_CLASSES: dict[str, type[ProviderAdapter]] = {
    "deepseek": DeepSeekAdapter,
    "openrouter": OpenRouterAdapter,
    "siliconflow": SiliconFlowAdapter,
    "oneapi": OneAPIAdapter,
    "openai": OpenAIUsageAdapter,
    "anthropic": AnthropicUsageAdapter,
    "rdap": RDAPDomainAdapter,
    "ssl": SSLCertAdapter,
}


def list_supported_probe_types() -> tuple[str, ...]:
    """返回系统支持的全部 8 类标准探针类型标识。"""
    return tuple(_ADAPTER_CLASSES.keys())


def get_probe_capabilities(probe_type: str) -> ProviderCapabilities:
    """获取指定探针类型的协议能力声明，非法类型抛出 422 VALIDATION_ERROR。"""
    key = probe_type.strip().lower()
    adapter_cls = _ADAPTER_CLASSES.get(key)
    if adapter_cls is None:
        raise AppException(
            code=ErrorCode.VALIDATION_ERROR,
            message=f"不支持的探针类型 `{probe_type}`，支持列表: {', '.join(_ADAPTER_CLASSES)}",
            status_code=422,
            detail={"field": "probe_type"},
        )
    return adapter_cls.capabilities


def get_probe_adapter(
    probe_type: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ProviderAdapter:
    """实例化指定类型的探针协议适配器（支持测试注入自定义 MockTransport）。"""
    key = probe_type.strip().lower()
    adapter_cls = _ADAPTER_CLASSES.get(key)
    if adapter_cls is None:
        raise AppException(
            code=ErrorCode.VALIDATION_ERROR,
            message=f"不支持的探针类型 `{probe_type}`，支持列表: {', '.join(_ADAPTER_CLASSES)}",
            status_code=422,
            detail={"field": "probe_type"},
        )
    return adapter_cls(transport=transport)

from __future__ import annotations

import logging

from django.conf import settings

from .base import LLMError, LLMImage, LLMMessage, LLMProvider, LLMResult, LLMUsageInfo
from .mock_provider import MockProvider

logger = logging.getLogger(__name__)

__all__ = [
    "LLMError",
    "LLMImage",
    "LLMMessage",
    "LLMProvider",
    "LLMResult",
    "LLMUsageInfo",
    "MockProvider",
    "build_provider",
    "build_tenant_provider",
    "generate_with_fallback",
    "get_llm_provider",
    "record_usage",
]


def _platform_provider(kind: str) -> LLMProvider:
    model = settings.LLM_MODEL_FAST if kind == "fast" else settings.LLM_MODEL_MAIN
    if settings.LLM_PROVIDER == "anthropic":
        from .anthropic_provider import AnthropicProvider

        return AnthropicProvider(
            settings.ANTHROPIC_API_KEY,
            default_model=model,
            timeout=float(settings.LLM_TIMEOUT_SECONDS),
            refusal_fallback=settings.LLM_REFUSAL_FALLBACK,
        )
    if settings.LLM_PROVIDER == "mock":
        return MockProvider(model=f"mock-{model}")
    raise LLMError(f"Unknown LLM_PROVIDER: {settings.LLM_PROVIDER}")


def build_provider(
    provider: str, api_key: str, *, base_url: str = "", model_name: str = ""
) -> LLMProvider:
    """Build a provider from raw fields (khách tự cắm khóa riêng, 28/12/2026) — used both to
    save a tenant's config and to try one before saving ("Kiểm tra kết nối").

    Raises ``LLMError`` (kind="auth"/"bad_request"/...) when the config cannot build a client
    at all (missing key, missing base_url for a compatible endpoint). A call-time error (wrong
    key, no credit) only shows up once ``generate()`` is actually called.
    """
    from apps.ai_engine.models import TenantLLMConfig

    from .anthropic_provider import AnthropicProvider
    from .openai_provider import OpenAIProvider

    if provider == TenantLLMConfig.Provider.ANTHROPIC:
        return AnthropicProvider(api_key, default_model=model_name or "claude-sonnet-5-5")
    if provider == TenantLLMConfig.Provider.OPENAI:
        return OpenAIProvider(api_key, default_model=model_name or "gpt-5.1")
    if provider == TenantLLMConfig.Provider.OPENAI_COMPATIBLE:
        if not base_url:
            raise LLMError(
                "Thiếu địa chỉ (base_url) cho cổng tương thích OpenAI", kind="bad_request"
            )
        if not model_name:
            raise LLMError("Thiếu tên model cho cổng tương thích OpenAI", kind="bad_request")
        return OpenAIProvider(api_key, default_model=model_name, base_url=base_url)
    raise LLMError(f"Nhà cung cấp chưa hỗ trợ: {provider}", kind="bad_request")


def build_tenant_provider(config) -> LLMProvider:
    """Build a provider from one saved ``TenantLLMConfig`` row.

    A non-Anthropic key is always asked for its own model. An Anthropic key is too once the
    tenant names one; with none named it follows the platform's model routing.
    """
    from apps.ai_engine.models import TenantLLMConfig

    provider = build_provider(
        config.provider, config.api_key, base_url=config.base_url, model_name=config.model_name
    )
    provider.pinned_model = config.provider != TenantLLMConfig.Provider.ANTHROPIC or bool(
        config.model_name
    )
    return provider


def get_llm_provider(kind: str = "main", tenant=None) -> LLMProvider:
    """Return the provider to use. ``kind`` = main (replies) | fast (classify/summarize).

    ``tenant``: when given and the tenant has an enabled "kết nối AI riêng" (28/12/2026), that
    key is used instead of the platform's own — unless building it fails, in which case this
    falls back to the platform provider exactly like a tenant who never configured one. The
    returned provider carries a ``key_source`` ("tenant"/"platform") attribute so a caller that
    keeps the instance can pass the right value to ``record_usage``. This only covers a
    build-time failure (missing/bad key); a call-time failure (wrong key, no credit) needs
    ``generate_with_fallback`` instead — see pipeline._reply.
    """
    if tenant is not None:
        from apps.ai_engine.models import TenantLLMConfig

        config = TenantLLMConfig.objects.filter(tenant=tenant, enabled=True).first()
        if config is not None:
            try:
                provider = build_tenant_provider(config)
            except LLMError:
                pass  # falls back to the platform provider below
            else:
                provider.key_source = "tenant"
                return provider
    provider = _platform_provider(kind)
    provider.key_source = "platform"
    return provider


def generate_with_fallback(kind: str, tenant, messages, **kwargs) -> tuple[LLMResult, str]:
    """Generate the main reply, trying the tenant's own "kết nối AI riêng" key first and
    falling back to the platform key on ANY failure — build-time (missing/bad key) OR
    call-time (wrong key, no credit at the provider). Quyết định anh Sơn 28/12/2026 #3: lỗi
    khóa khách thì rơi về khóa chung, lượt đó vẫn tính vào trần của khách (``key_source``
    stays "platform" on fallback, so ``apps.billing.usage`` still counts it).

    Returns ``(result, key_source)`` for ``record_usage``.
    """
    if tenant is not None:
        from apps.ai_engine.models import TenantLLMConfig

        config = TenantLLMConfig.objects.filter(tenant=tenant, enabled=True).first()
        if config is not None:
            try:
                provider = build_tenant_provider(config)
                return provider.generate(messages, **kwargs), "tenant"
            except LLMError as exc:
                # Kind only: a provider's error text can carry part of the key.
                logger.warning(
                    "Khóa AI riêng của tenant %s lỗi (%s), dùng khóa chung",
                    config.tenant_id,
                    exc.kind,
                )
    return _platform_provider(kind).generate(messages, **kwargs), "platform"


def record_usage(tenant, result: LLMResult, purpose: str = "", key_source: str = "platform"):
    from apps.ai_engine.models import LLMUsage

    return LLMUsage.objects.create(
        tenant=tenant,
        provider=result.provider,
        model=result.model,
        purpose=purpose,
        key_source=key_source,
        input_tokens=result.usage.input_tokens,
        output_tokens=result.usage.output_tokens,
        cache_read_input_tokens=result.usage.cache_read_input_tokens,
        cache_creation_input_tokens=result.usage.cache_creation_input_tokens,
    )

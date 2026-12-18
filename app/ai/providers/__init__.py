"""Provider-independent AI provider adapters and catalog."""

from .base import (
    ChatProvider,
    ConnectionTestResult,
    Message,
    ModelInfo,
    ProviderAuthError,
    ProviderCapabilities,
    ProviderConnectionError,
    ProviderError,
    ProviderModelNotFoundError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)
from .catalog import (
    PROVIDER_SPECS,
    ProviderCategory,
    ProviderSpec,
    get_provider_spec,
    list_provider_specs,
    provider_choices,
)
from .cloudflare_provider import CloudflareProvider
from .cohere_provider import CohereProvider
from .factory import ConnectionConfig, UnconfiguredProvider, create_provider_from_config
from .gemini_provider import GoogleGeminiProvider
from .groq_provider import DEFAULT_MODEL, GroqProvider
from .ollama_provider import OllamaProvider
from .openai_compatible_provider import OpenAICompatibleProvider

__all__ = [
    "ChatProvider",
    "CloudflareProvider",
    "CohereProvider",
    "ConnectionConfig",
    "ConnectionTestResult",
    "DEFAULT_MODEL",
    "GoogleGeminiProvider",
    "GroqProvider",
    "Message",
    "ModelInfo",
    "OllamaProvider",
    "OpenAICompatibleProvider",
    "PROVIDER_SPECS",
    "ProviderAuthError",
    "ProviderCapabilities",
    "ProviderCategory",
    "ProviderConnectionError",
    "ProviderError",
    "ProviderModelNotFoundError",
    "ProviderNotConfiguredError",
    "ProviderRateLimitError",
    "ProviderResponseError",
    "ProviderSpec",
    "ProviderTimeoutError",
    "UnconfiguredProvider",
    "create_provider_from_config",
    "get_provider_spec",
    "list_provider_specs",
    "provider_choices",
]

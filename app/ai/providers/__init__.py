"""AI provider adapters — Groq is the first provider."""

from .base import (
    ChatProvider,
    ProviderAuthError,
    ProviderConnectionError,
    ProviderError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)
from .groq_provider import DEFAULT_MODEL, GroqProvider

__all__ = [
    "ChatProvider",
    "DEFAULT_MODEL",
    "GroqProvider",
    "ProviderAuthError",
    "ProviderConnectionError",
    "ProviderError",
    "ProviderNotConfiguredError",
    "ProviderRateLimitError",
    "ProviderResponseError",
    "ProviderTimeoutError",
]

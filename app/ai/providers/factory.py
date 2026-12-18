"""Provider factory building concrete ChatProvider adapters from connection configs."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

import httpx

from .base import ChatProvider, ProviderCapabilities, ProviderNotConfiguredError
from .catalog import get_provider_spec
from .cloudflare_provider import CLOUDFLARE_API_BASE, CloudflareProvider
from .cohere_provider import COHERE_BASE_URL, CohereProvider
from .gemini_provider import GEMINI_BASE_URL, GoogleGeminiProvider
from .ollama_provider import DEFAULT_OLLAMA_URL, OllamaProvider
from .openai_compatible_provider import OpenAICompatibleProvider


@dataclass(frozen=True)
class ConnectionConfig:
    """Non-sensitive metadata for a saved or unsaved AI API connection."""

    id: str
    name: str
    category: str  # "online" | "local"
    provider_id: str
    model: str = ""
    base_url: str = ""
    account_id: str = ""
    options: dict[str, Any] = field(default_factory=dict)


class UnconfiguredProvider(ChatProvider):
    """Safe placeholder returned when no AI connection is configured or active."""

    name = "Unconfigured"
    model = ""

    def __init__(self, message: str | None = None) -> None:
        self._message = message or (
            "No AI connection is active. Open Settings → AI to add and activate an API connection."
        )

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_streaming=False,
            supports_model_discovery=False,
            requires_api_key=False,
            supports_system_prompt=False,
        )

    def is_configured(self) -> bool:
        return False

    def missing_configuration_message(self) -> str:
        return self._message

    def complete(self, messages) -> str:  # noqa: ARG002
        raise ProviderNotConfiguredError(self._message)


def create_provider_from_config(
    config: ConnectionConfig,
    api_key: str = "",
    *,
    transport: httpx.BaseTransport | None = None,
) -> ChatProvider:
    """Instantiate the appropriate :class:`ChatProvider` for ``config``."""
    spec = get_provider_spec(config.provider_id)
    if spec is None:
        return UnconfiguredProvider(f"Unknown AI provider: {config.provider_id!r}.")

    opts: Mapping[str, Any] = config.options or {}
    timeout = float(opts.get("timeout", 60.0 if spec.category == "local" else 45.0))
    base_url = (config.base_url or "").strip() or spec.default_base_url
    key = (api_key or "").strip()
    model = (config.model or "").strip()

    if spec.api_format == "gemini":
        return GoogleGeminiProvider(
            model=model,
            api_key=key,
            base_url=base_url or GEMINI_BASE_URL,
            timeout=timeout,
            transport=transport,
        )
    if spec.api_format == "cohere":
        return CohereProvider(
            model=model,
            api_key=key,
            base_url=base_url or COHERE_BASE_URL,
            timeout=timeout,
            transport=transport,
        )
    if spec.api_format == "cloudflare":
        return CloudflareProvider(
            account_id=config.account_id,
            model=model,
            api_key=key,
            base_url=base_url or CLOUDFLARE_API_BASE,
            timeout=timeout,
            transport=transport,
        )
    if spec.api_format == "ollama":
        return OllamaProvider(
            base_url=base_url or DEFAULT_OLLAMA_URL,
            model=model,
            api_key=key,
            timeout=timeout,
            transport=transport,
        )

    # OpenAI-compatible (Groq, Kilo, OpenRouter, SambaNova, Z.ai, NVIDIA,
    # ModelScope, LM Studio, Local OpenAI-Compatible, Custom Online/Local).
    extra_headers = opts.get("extra_headers")
    if not isinstance(extra_headers, Mapping):
        extra_headers = {}
    chat_path = str(opts.get("chat_path") or "/chat/completions")
    models_path = str(opts.get("models_path") or "/models")
    supports_streaming = bool(opts.get("supports_streaming", True))

    return OpenAICompatibleProvider(
        base_url=base_url,
        model=model,
        api_key=key,
        provider_name=config.name or spec.display_name,
        requires_api_key=spec.requires_api_key,
        supports_streaming=supports_streaming,
        supports_model_discovery=spec.supports_model_discovery,
        chat_path=chat_path,
        models_path=models_path,
        extra_headers=extra_headers,
        timeout=timeout,
        transport=transport,
    )

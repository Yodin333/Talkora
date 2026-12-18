"""Provider catalog separating Online and Local AI API providers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ProviderCategory = Literal["online", "local"]


@dataclass(frozen=True)
class ProviderSpec:
    """Metadata describing how to configure and instantiate a provider."""

    id: str
    display_name: str
    category: ProviderCategory
    api_format: str  # openai | gemini | cohere | cloudflare | ollama
    default_base_url: str = ""
    requires_api_key: bool = True
    supports_api_key: bool = True
    requires_base_url: bool = False
    requires_account_id: bool = False
    supports_model_discovery: bool = True
    supports_compatibility_options: bool = False
    is_custom: bool = False
    base_url_placeholder: str = ""
    model_placeholder: str = ""
    description: str = ""
    suggested_models: tuple[str, ...] = ()


PROVIDER_SPECS: tuple[ProviderSpec, ...] = (
    # ---- Online APIs ----
    ProviderSpec(
        id="groq",
        display_name="Groq",
        category="online",
        api_format="openai",
        default_base_url="https://api.groq.com/openai/v1",
        requires_api_key=True,
        supports_api_key=True,
        requires_base_url=False,
        supports_model_discovery=True,
        model_placeholder="openai/gpt-oss-20b",
        description="Fast cloud inference via Groq OpenAI-compatible API.",
        suggested_models=("openai/gpt-oss-20b", "llama-3.3-70b-versatile", "llama-3.1-8b-instant"),
    ),
    ProviderSpec(
        id="kilo",
        display_name="Kilo",
        category="online",
        api_format="openai",
        default_base_url="https://ai-gateway.kilo.ai/api/v1",
        requires_api_key=True,
        supports_api_key=True,
        requires_base_url=False,
        supports_model_discovery=True,
        model_placeholder="anthropic/claude-sonnet-4.5",
        description="Kilo AI Gateway OpenAI-compatible endpoint.",
    ),
    ProviderSpec(
        id="openrouter",
        display_name="OpenRouter",
        category="online",
        api_format="openai",
        default_base_url="https://openrouter.ai/api/v1",
        requires_api_key=True,
        supports_api_key=True,
        requires_base_url=False,
        supports_model_discovery=True,
        model_placeholder="openai/gpt-4o-mini",
        description="Unified gateway across multiple cloud AI models.",
    ),
    ProviderSpec(
        id="cohere",
        display_name="Cohere",
        category="online",
        api_format="cohere",
        default_base_url="https://api.cohere.com",
        requires_api_key=True,
        supports_api_key=True,
        requires_base_url=False,
        supports_model_discovery=True,
        model_placeholder="command-a-03-2025",
        description="Cohere native v2 Chat API.",
    ),
    ProviderSpec(
        id="google_gemini",
        display_name="Google Gemini",
        category="online",
        api_format="gemini",
        default_base_url="https://generativelanguage.googleapis.com/v1beta",
        requires_api_key=True,
        supports_api_key=True,
        requires_base_url=False,
        supports_model_discovery=True,
        model_placeholder="gemini-2.5-flash",
        description="Google Gemini native REST API.",
        suggested_models=("gemini-2.5-flash", "gemini-2.5-pro"),
    ),
    ProviderSpec(
        id="cloudflare",
        display_name="Cloudflare",
        category="online",
        api_format="cloudflare",
        default_base_url="https://api.cloudflare.com/client/v4",
        requires_api_key=True,
        supports_api_key=True,
        requires_base_url=False,
        requires_account_id=True,
        supports_model_discovery=True,
        model_placeholder="@cf/meta/llama-3.1-8b-instruct",
        description="Cloudflare Workers AI (requires Account ID and API token).",
    ),
    ProviderSpec(
        id="sambanova",
        display_name="SambaNova",
        category="online",
        api_format="openai",
        default_base_url="https://api.sambanova.ai/v1",
        requires_api_key=True,
        supports_api_key=True,
        requires_base_url=False,
        supports_model_discovery=True,
        model_placeholder="Meta-Llama-3.3-70B-Instruct",
        description="SambaNova Cloud OpenAI-compatible inference.",
    ),
    ProviderSpec(
        id="zai",
        display_name="Z.ai",
        category="online",
        api_format="openai",
        default_base_url="https://api.z.ai/api/paas/v4",
        requires_api_key=True,
        supports_api_key=True,
        requires_base_url=False,
        supports_model_discovery=True,
        model_placeholder="glm-4.5-flash",
        description="Z.ai (GLM) OpenAI-compatible API.",
    ),
    ProviderSpec(
        id="nvidia",
        display_name="NVIDIA",
        category="online",
        api_format="openai",
        default_base_url="https://integrate.api.nvidia.com/v1",
        requires_api_key=True,
        supports_api_key=True,
        requires_base_url=False,
        supports_model_discovery=True,
        model_placeholder="meta/llama-3.1-8b-instruct",
        description="NVIDIA NIM hosted API catalog.",
    ),
    ProviderSpec(
        id="modelscope",
        display_name="ModelScope",
        category="online",
        api_format="openai",
        default_base_url="https://api-inference.modelscope.cn/v1",
        requires_api_key=True,
        supports_api_key=True,
        requires_base_url=False,
        supports_model_discovery=True,
        model_placeholder="Qwen/Qwen2.5-72B-Instruct",
        description="ModelScope inference OpenAI-compatible API.",
    ),
    ProviderSpec(
        id="custom_online",
        display_name="Custom OpenAI-Compatible API",
        category="online",
        api_format="openai",
        default_base_url="",
        requires_api_key=False,
        supports_api_key=True,
        requires_base_url=True,
        supports_model_discovery=True,
        supports_compatibility_options=True,
        is_custom=True,
        base_url_placeholder="https://api.example.com/v1",
        model_placeholder="gpt-4o-mini",
        description="Any remote OpenAI-compatible endpoint.",
    ),
    # ---- Local APIs ----
    ProviderSpec(
        id="ollama",
        display_name="Ollama",
        category="local",
        api_format="ollama",
        default_base_url="http://localhost:11434",
        requires_api_key=False,
        supports_api_key=True,
        requires_base_url=True,
        supports_model_discovery=True,
        base_url_placeholder="http://localhost:11434",
        model_placeholder="llama3.2",
        description="Local Ollama server (discovers pulled models automatically).",
    ),
    ProviderSpec(
        id="lm_studio",
        display_name="LM Studio",
        category="local",
        api_format="openai",
        default_base_url="http://localhost:1234/v1",
        requires_api_key=False,
        supports_api_key=True,
        requires_base_url=True,
        supports_model_discovery=True,
        base_url_placeholder="http://localhost:1234/v1",
        model_placeholder="local-model",
        description="Local LM Studio OpenAI-compatible server.",
    ),
    ProviderSpec(
        id="local_openai",
        display_name="Local OpenAI-Compatible Server",
        category="local",
        api_format="openai",
        default_base_url="http://localhost:8000/v1",
        requires_api_key=False,
        supports_api_key=True,
        requires_base_url=True,
        supports_model_discovery=True,
        supports_compatibility_options=True,
        base_url_placeholder="http://localhost:8000/v1",
        model_placeholder="model-id",
        description="vLLM, llama.cpp server, LocalAI, or other local OpenAI server.",
    ),
    ProviderSpec(
        id="custom_local",
        display_name="Custom Local API",
        category="local",
        api_format="openai",
        default_base_url="http://127.0.0.1:8080/v1",
        requires_api_key=False,
        supports_api_key=True,
        requires_base_url=True,
        supports_model_discovery=True,
        supports_compatibility_options=True,
        is_custom=True,
        base_url_placeholder="http://127.0.0.1:8080/v1",
        model_placeholder="custom-local-model",
        description="Any custom local inference endpoint.",
    ),
)

_SPECS_BY_ID: dict[str, ProviderSpec] = {spec.id: spec for spec in PROVIDER_SPECS}


def get_provider_spec(provider_id: str) -> ProviderSpec | None:
    """Return the ProviderSpec for ``provider_id``, or None if unknown."""
    return _SPECS_BY_ID.get((provider_id or "").strip().lower())


def list_provider_specs(category: ProviderCategory | None = None) -> tuple[ProviderSpec, ...]:
    """Return all provider specs, optionally filtered by 'online' or 'local'."""
    if category is None:
        return PROVIDER_SPECS
    return tuple(spec for spec in PROVIDER_SPECS if spec.category == category)


def provider_choices(category: ProviderCategory) -> list[tuple[str, str]]:
    """Return (provider_id, display_name) pairs for UI dropdowns."""
    return [(spec.id, spec.display_name) for spec in list_provider_specs(category)]

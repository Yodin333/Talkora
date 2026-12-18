"""Local Ollama adapter (native /api/tags discovery + OpenAI-compatible chat)."""

from __future__ import annotations

import httpx

from .base import ModelInfo, ProviderNotConfiguredError, ProviderResponseError
from .http_utils import (
    extract_error_detail,
    is_valid_http_url,
    map_http_status_error,
    map_httpx_exception,
    normalize_base_url,
)
from .openai_compatible_provider import OpenAICompatibleProvider

DEFAULT_OLLAMA_URL = "http://localhost:11434"


class OllamaProvider(OpenAICompatibleProvider):
    """Local Ollama adapter supporting ``http://localhost:11434`` (or ``.../v1``)."""

    def __init__(
        self,
        base_url: str = DEFAULT_OLLAMA_URL,
        model: str = "",
        api_key: str = "",
        *,
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        normalized = normalize_base_url(base_url) or DEFAULT_OLLAMA_URL
        if normalized.endswith("/v1"):
            self._ollama_root = normalized[:-3].rstrip("/")
            openai_base = normalized
        else:
            self._ollama_root = normalized
            openai_base = f"{normalized}/v1" if is_valid_http_url(normalized) else normalized

        super().__init__(
            base_url=openai_base,
            model=model,
            api_key=api_key,
            provider_name="Ollama",
            requires_api_key=False,
            supports_streaming=True,
            supports_model_discovery=True,
            timeout=timeout,
            transport=transport,
        )

    def list_models(self, *, timeout: float = 10.0) -> list[ModelInfo]:
        if not is_valid_http_url(self._ollama_root):
            raise ProviderNotConfiguredError(self.missing_configuration_message())

        client = httpx.Client(
            base_url=self._ollama_root,
            headers=self._headers(),
            timeout=timeout,
            transport=self._transport,
        )
        try:
            resp = client.get("/api/tags")
            if resp.status_code == 404:
                return super().list_models(timeout=timeout)
            if not resp.is_success:
                detail = extract_error_detail(resp, self._secrets())
                raise map_http_status_error(resp.status_code, detail, self.name)
            payload = resp.json()
        except Exception as exc:
            if isinstance(exc, ProviderResponseError):
                raise
            raise map_httpx_exception(exc, self.name, self._secrets()) from exc
        finally:
            client.close()

        models: list[ModelInfo] = []
        seen: set[str] = set()
        for item in payload.get("models", []) if isinstance(payload, dict) else []:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("name") or item.get("model") or "").strip()
            if mid and mid not in seen:
                seen.add(mid)
                models.append(ModelInfo(id=mid, label=mid))
        models.sort(key=lambda m: m.id.lower())
        return models

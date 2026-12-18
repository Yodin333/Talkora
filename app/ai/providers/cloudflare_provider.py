"""Cloudflare Workers AI adapter (OpenAI-compatible chat + model search)."""

from __future__ import annotations

import httpx

from .base import ConnectionTestResult, ModelInfo, ProviderNotConfiguredError, ProviderResponseError
from .http_utils import extract_error_detail, map_http_status_error, map_httpx_exception, normalize_base_url
from .openai_compatible_provider import OpenAICompatibleProvider

CLOUDFLARE_API_BASE = "https://api.cloudflare.com/client/v4"


class CloudflareProvider(OpenAICompatibleProvider):
    """Cloudflare Workers AI adapter requiring Account ID + API token."""

    def __init__(
        self,
        account_id: str,
        model: str,
        api_key: str,
        *,
        base_url: str = CLOUDFLARE_API_BASE,
        timeout: float = 45.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._account_id = (account_id or "").strip()
        root = normalize_base_url(base_url) or CLOUDFLARE_API_BASE
        self._cf_root = root
        openai_base = f"{root}/accounts/{self._account_id}/ai/v1" if self._account_id else ""
        super().__init__(
            base_url=openai_base,
            model=model,
            api_key=api_key,
            provider_name="Cloudflare",
            requires_api_key=True,
            supports_streaming=True,
            supports_model_discovery=True,
            timeout=timeout,
            transport=transport,
        )

    def is_configured(self) -> bool:
        return bool(self._account_id and self._api_key and self.model)

    def missing_configuration_message(self) -> str:
        if not self._account_id:
            return "Cloudflare Account ID is missing. Add it in Settings → AI."
        if not self._api_key:
            return "Cloudflare API token is missing. Add it in Settings → AI."
        if not self.model:
            return "No Cloudflare Workers AI model is selected. Select or enter a model in Settings → AI."
        return "Cloudflare is not configured."

    def list_models(self, *, timeout: float = 10.0) -> list[ModelInfo]:
        if not self._account_id:
            raise ProviderNotConfiguredError("Cloudflare Account ID is missing.")
        if not self._api_key:
            raise ProviderNotConfiguredError("Cloudflare API token is missing.")
        client = httpx.Client(
            base_url=self._cf_root,
            headers=self._headers(),
            timeout=timeout,
            transport=self._transport,
        )
        try:
            resp = client.get(
                f"/accounts/{self._account_id}/ai/models/search",
                params={"task": "Text Generation", "per_page": 100},
            )
        except Exception as exc:
            raise map_httpx_exception(exc, self.name, self._secrets()) from exc
        finally:
            client.close()

        if not resp.is_success:
            detail = extract_error_detail(resp, self._secrets())
            raise map_http_status_error(resp.status_code, detail, self.name)

        try:
            data = resp.json()
        except Exception as exc:
            raise ProviderResponseError("Cloudflare returned an invalid model list.") from exc
        models: list[ModelInfo] = []
        seen: set[str] = set()
        for item in data.get("result", []) if isinstance(data, dict) else []:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("name") or item.get("id") or "").strip()
            if mid and mid not in seen:
                seen.add(mid)
                models.append(ModelInfo(id=mid, label=mid))
        models.sort(key=lambda m: m.id.lower())
        return models

    def test_connection(self, *, timeout: float = 10.0) -> ConnectionTestResult:
        if not self._account_id:
            return ConnectionTestResult(
                ok=False,
                status="not_configured",
                message="Cloudflare Account ID is required.",
            )
        return super().test_connection(timeout=timeout)

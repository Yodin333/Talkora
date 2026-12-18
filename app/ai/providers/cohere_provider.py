"""Cohere native v2 Chat API adapter."""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Iterator, Sequence

import httpx

from .base import (
    ChatProvider,
    ConnectionTestResult,
    Message,
    ModelInfo,
    ProviderCapabilities,
    ProviderError,
    ProviderNotConfiguredError,
    ProviderResponseError,
)
from .http_utils import (
    extract_error_detail,
    iter_sse_events,
    map_http_status_error,
    map_httpx_exception,
    normalize_base_url,
)
from .openai_compatible_provider import _result_from_provider_error

logger = logging.getLogger(__name__)

COHERE_BASE_URL = "https://api.cohere.com"


class CohereProvider(ChatProvider):
    """Cohere native v2 Chat API adapter (``https://api.cohere.com``)."""

    name = "Cohere"

    def __init__(
        self,
        model: str,
        api_key: str,
        *,
        base_url: str = COHERE_BASE_URL,
        timeout: float = 45.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = (model or "").strip()
        self._api_key = (api_key or "").strip()
        self._base_url = normalize_base_url(base_url) or COHERE_BASE_URL
        self._timeout = max(1.0, float(timeout))
        self._transport = transport
        self._lock = threading.Lock()
        self._client: httpx.Client | None = None

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_streaming=True,
            supports_model_discovery=True,
            requires_api_key=True,
            supports_system_prompt=True,
        )

    def is_configured(self) -> bool:
        return bool(self._api_key and self.model)

    def missing_configuration_message(self) -> str:
        if not self._api_key:
            return "Cohere API key is missing. Add it in Settings → AI."
        if not self.model:
            return "No Cohere model is selected. Select one in Settings → AI."
        return "Cohere is not configured."

    def _secrets(self) -> tuple[str, ...]:
        return (self._api_key,) if self._api_key else ()

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _get_client(self, timeout: float | None = None) -> httpx.Client:
        if timeout is not None:
            return httpx.Client(
                base_url=self._base_url,
                headers=self._headers(),
                timeout=timeout,
                transport=self._transport,
            )
        with self._lock:
            if self._client is None or self._client.is_closed:
                self._client = httpx.Client(
                    base_url=self._base_url,
                    headers=self._headers(),
                    timeout=self._timeout,
                    transport=self._transport,
                )
            return self._client

    def complete(self, messages: Sequence[Message]) -> str:
        if not self.is_configured():
            raise ProviderNotConfiguredError(self.missing_configuration_message())
        client = self._get_client()
        payload = {
            "model": self.model,
            "messages": list(messages),
            "stream": False,
        }
        try:
            resp = client.post("/v2/chat", json=payload)
        except Exception as exc:
            raise map_httpx_exception(exc, self.name, self._secrets()) from exc

        if not resp.is_success:
            detail = extract_error_detail(resp, self._secrets())
            raise map_http_status_error(resp.status_code, detail, self.name)

        try:
            text = _extract_cohere_text(resp.json())
        except Exception as exc:
            logger.warning("Cohere response parse failed: %s", type(exc).__name__)
            raise ProviderResponseError("Cohere returned an unexpected response.") from exc
        if not text:
            raise ProviderResponseError("Cohere returned an empty response. Please try again.")
        return text

    def stream_chat(
        self,
        messages: Sequence[Message],
        *,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        if not self.is_configured():
            raise ProviderNotConfiguredError(self.missing_configuration_message())
        if cancel_event is not None and cancel_event.is_set():
            return

        client = self._get_client()
        payload = {
            "model": self.model,
            "messages": list(messages),
            "stream": True,
        }
        produced = False
        try:
            with client.stream("POST", "/v2/chat", json=payload) as resp:
                if not resp.is_success:
                    resp.read()
                    detail = extract_error_detail(resp, self._secrets())
                    raise map_http_status_error(resp.status_code, detail, self.name)
                for event_name, data_str in iter_sse_events(resp):
                    if cancel_event is not None and cancel_event.is_set():
                        return
                    try:
                        chunk = json.loads(data_str)
                    except Exception:
                        continue
                    etype = event_name or (chunk.get("type") if isinstance(chunk, dict) else "")
                    if etype == "content-delta":
                        delta = _extract_cohere_delta(chunk)
                        if delta:
                            produced = True
                            yield delta
        except ProviderError:
            raise
        except Exception as exc:
            raise map_httpx_exception(exc, self.name, self._secrets()) from exc

        if cancel_event is not None and cancel_event.is_set():
            return
        if not produced:
            raise ProviderResponseError("Cohere returned an empty response. Please try again.")

    def list_models(self, *, timeout: float = 10.0) -> list[ModelInfo]:
        if not self._api_key:
            raise ProviderNotConfiguredError("Cohere API key is missing.")
        client = self._get_client(timeout=timeout)
        try:
            resp = client.get("/v1/models", params={"endpoint": "chat", "page_size": 100})
        except Exception as exc:
            raise map_httpx_exception(exc, self.name, self._secrets()) from exc
        finally:
            client.close()

        if not resp.is_success:
            detail = extract_error_detail(resp, self._secrets())
            raise map_http_status_error(resp.status_code, detail, self.name)

        data = resp.json()
        models: list[ModelInfo] = []
        for item in data.get("models", []) if isinstance(data, dict) else []:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("name") or item.get("id") or "").strip()
            if mid:
                models.append(ModelInfo(id=mid, label=mid))
        models.sort(key=lambda m: m.id.lower())
        return models

    def test_connection(self, *, timeout: float = 10.0) -> ConnectionTestResult:
        if not self._api_key:
            return ConnectionTestResult(ok=False, status="not_configured", message="Cohere API key is required.")
        if not self.model:
            return ConnectionTestResult(ok=False, status="not_configured", message="Select or enter a Cohere model.")

        t0 = time.monotonic()
        models_count: int | None = None
        try:
            models_count = len(self.list_models(timeout=timeout))
        except ProviderError as exc:
            return _result_from_provider_error(exc)

        client = self._get_client(timeout=timeout)
        try:
            resp = client.post(
                "/v2/chat",
                json={
                    "model": self.model,
                    "messages": [{"role": "user", "content": "Reply with OK."}],
                    "max_tokens": 8,
                    "stream": False,
                },
            )
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            if not resp.is_success:
                detail = extract_error_detail(resp, self._secrets())
                return _result_from_provider_error(
                    map_http_status_error(resp.status_code, detail, self.name),
                    models_count,
                )
            if not _extract_cohere_text(resp.json()):
                return ConnectionTestResult(
                    ok=False,
                    status="unsupported_format",
                    message="Cohere returned an empty reply.",
                    latency_ms=elapsed_ms,
                    models_found=models_count,
                )
            return ConnectionTestResult(
                ok=True,
                status="connected",
                message="Connected successfully.",
                latency_ms=elapsed_ms,
                models_found=models_count,
            )
        except Exception as exc:
            return _result_from_provider_error(map_httpx_exception(exc, self.name, self._secrets()), models_count)
        finally:
            client.close()

    def close(self) -> None:
        with self._lock:
            if self._client is not None and not self._client.is_closed:
                try:
                    self._client.close()
                except Exception:
                    pass
                self._client = None


def _extract_cohere_text(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    msg = data.get("message")
    if not isinstance(msg, dict):
        return ""
    content = msg.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [str(item.get("text", "")) for item in content if isinstance(item, dict) and item.get("text")]
        return "".join(parts).strip()
    return ""


def _extract_cohere_delta(chunk: Any) -> str:
    if not isinstance(chunk, dict):
        return ""
    delta = chunk.get("delta")
    if not isinstance(delta, dict):
        return ""
    msg = delta.get("message")
    if not isinstance(msg, dict):
        return ""
    content = msg.get("content")
    if isinstance(content, dict):
        text = content.get("text")
        return text if isinstance(text, str) else ""
    if isinstance(content, str):
        return content
    return ""

"""Google Gemini native REST API adapter."""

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
    ProviderAuthError,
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

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class GoogleGeminiProvider(ChatProvider):
    """Native Google Gemini REST API provider (``generativelanguage.googleapis.com``)."""

    name = "Google Gemini"

    def __init__(
        self,
        model: str,
        api_key: str,
        *,
        base_url: str = GEMINI_BASE_URL,
        timeout: float = 45.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = _normalize_gemini_model(model)
        self._api_key = (api_key or "").strip()
        self._base_url = normalize_base_url(base_url) or GEMINI_BASE_URL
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
            return "Google Gemini API key is missing. Add it in Settings → AI."
        if not self.model:
            return "No Google Gemini model is selected. Select one in Settings → AI."
        return "Google Gemini is not configured."

    def _secrets(self) -> tuple[str, ...]:
        return (self._api_key,) if self._api_key else ()

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self._api_key:
            headers["x-goog-api-key"] = self._api_key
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
        payload = _build_gemini_payload(messages)
        try:
            resp = client.post(f"/models/{self.model}:generateContent", json=payload)
        except Exception as exc:
            raise map_httpx_exception(exc, self.name, self._secrets()) from exc

        if not resp.is_success:
            detail = extract_error_detail(resp, self._secrets())
            raise map_http_status_error(resp.status_code, detail, self.name)

        try:
            text = _extract_gemini_text(resp.json())
        except Exception as exc:
            logger.warning("Gemini response parse failed: %s", type(exc).__name__)
            raise ProviderResponseError("Google Gemini returned an unexpected response.") from exc
        if not text:
            raise ProviderResponseError("Google Gemini returned an empty response. Please try again.")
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
        payload = _build_gemini_payload(messages)
        produced = False
        try:
            with client.stream(
                "POST",
                f"/models/{self.model}:streamGenerateContent",
                params={"alt": "sse"},
                json=payload,
            ) as resp:
                if not resp.is_success:
                    resp.read()
                    detail = extract_error_detail(resp, self._secrets())
                    raise map_http_status_error(resp.status_code, detail, self.name)
                for _event, data_str in iter_sse_events(resp):
                    if cancel_event is not None and cancel_event.is_set():
                        return
                    try:
                        chunk = json.loads(data_str)
                    except Exception:
                        continue
                    delta = _extract_gemini_text(chunk, strip=False)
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
            raise ProviderResponseError("Google Gemini returned an empty response. Please try again.")

    def list_models(self, *, timeout: float = 10.0) -> list[ModelInfo]:
        if not self._api_key:
            raise ProviderNotConfiguredError("Google Gemini API key is missing.")
        client = self._get_client(timeout=timeout)
        try:
            resp = client.get("/models")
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
            methods = item.get("supportedGenerationMethods") or []
            if methods and "generateContent" not in methods:
                continue
            raw_name = str(item.get("name") or "").strip()
            mid = _normalize_gemini_model(raw_name)
            if not mid:
                continue
            label = str(item.get("displayName") or mid).strip()
            models.append(ModelInfo(id=mid, label=label))
        models.sort(key=lambda m: m.id.lower())
        return models

    def test_connection(self, *, timeout: float = 10.0) -> ConnectionTestResult:
        if not self._api_key:
            return ConnectionTestResult(ok=False, status="not_configured", message="Google Gemini API key is required.")
        if not self.model:
            return ConnectionTestResult(ok=False, status="not_configured", message="Select or enter a Gemini model.")

        t0 = time.monotonic()
        models_count: int | None = None
        try:
            models = self.list_models(timeout=timeout)
            models_count = len(models)
        except ProviderError as exc:
            # Gemini returns HTTP 400 with API_KEY_INVALID for invalid keys.
            msg = str(exc)
            if "api key" in msg.lower() or "api_key" in msg.lower():
                return ConnectionTestResult(ok=False, status="auth_failed", message="Google Gemini rejected the API key.")
            return _result_from_provider_error(exc)

        client = self._get_client(timeout=timeout)
        try:
            payload = _build_gemini_payload([{"role": "user", "content": "Reply with OK."}])
            payload["generationConfig"] = {"maxOutputTokens": 8}
            resp = client.post(f"/models/{self.model}:generateContent", json=payload)
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            if not resp.is_success:
                detail = extract_error_detail(resp, self._secrets())
                err = map_http_status_error(resp.status_code, detail, self.name)
                if isinstance(err, ProviderAuthError) or "api key" in detail.lower():
                    return ConnectionTestResult(ok=False, status="auth_failed", message="Google Gemini rejected the API key.")
                return _result_from_provider_error(err, models_count)
            text = _extract_gemini_text(resp.json())
            if not text:
                return ConnectionTestResult(
                    ok=False,
                    status="unsupported_format",
                    message="Google Gemini returned an empty reply.",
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


def _normalize_gemini_model(model: str) -> str:
    cleaned = (model or "").strip()
    if cleaned.startswith("models/"):
        cleaned = cleaned[len("models/") :]
    return cleaned


def _build_gemini_payload(messages: Sequence[Message]) -> dict[str, Any]:
    system_parts: list[dict[str, str]] = []
    contents: list[dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role", "")
        content = str(msg.get("content", "")).strip()
        if not content:
            continue
        if role == "system":
            system_parts.append({"text": content})
        elif role == "assistant":
            contents.append({"role": "model", "parts": [{"text": content}]})
        elif role == "user":
            contents.append({"role": "user", "parts": [{"text": content}]})
    if not contents:
        contents.append({"role": "user", "parts": [{"text": "Hello"}]})
    payload: dict[str, Any] = {"contents": contents}
    if system_parts:
        payload["systemInstruction"] = {"parts": system_parts}
    return payload


def _extract_gemini_text(data: Any, *, strip: bool = True) -> str:
    if not isinstance(data, dict):
        return ""
    candidates = data.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return ""
    content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        return ""
    texts = [str(part["text"]) for part in parts if isinstance(part, dict) and isinstance(part.get("text"), str)]
    joined = "".join(texts)
    return joined.strip() if strip else joined

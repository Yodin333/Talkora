"""Synchronous OpenAI-compatible chat provider (online and local endpoints).

Supports standard ``/chat/completions`` (with SSE streaming and cooperative
cancellation) and ``/models`` discovery via ``httpx``.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Iterator, Mapping, Sequence

import httpx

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
    ProviderResponseError,
    ProviderTimeoutError,
)
from .http_utils import (
    extract_error_detail,
    is_valid_http_url,
    iter_sse_events,
    map_http_status_error,
    map_httpx_exception,
    normalize_base_url,
)

logger = logging.getLogger(__name__)


class OpenAICompatibleProvider(ChatProvider):
    """ChatProvider for any OpenAI-compatible HTTP API endpoint."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        *,
        provider_name: str = "OpenAI-Compatible API",
        requires_api_key: bool = False,
        supports_streaming: bool = True,
        supports_model_discovery: bool = True,
        chat_path: str = "/chat/completions",
        models_path: str = "/models",
        extra_headers: Mapping[str, str] | None = None,
        timeout: float = 45.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = normalize_base_url(base_url)
        self.model = (model or "").strip()
        self._api_key = (api_key or "").strip()
        self.name = provider_name
        self._requires_api_key = bool(requires_api_key)
        self._supports_streaming = bool(supports_streaming)
        self._supports_model_discovery = bool(supports_model_discovery)
        self._chat_path = "/" + chat_path.lstrip("/") if chat_path else "/chat/completions"
        self._models_path = "/" + models_path.lstrip("/") if models_path else "/models"
        self._extra_headers = {str(k): str(v) for k, v in (extra_headers or {}).items() if k}
        self._timeout = max(1.0, float(timeout))
        self._transport = transport
        self._lock = threading.Lock()
        self._client: httpx.Client | None = None

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_streaming=self._supports_streaming,
            supports_model_discovery=self._supports_model_discovery,
            requires_api_key=self._requires_api_key,
            supports_system_prompt=True,
        )

    def is_configured(self) -> bool:
        if not is_valid_http_url(self._base_url):
            return False
        if not self.model:
            return False
        if self._requires_api_key and not self._api_key:
            return False
        return True

    def missing_configuration_message(self) -> str:
        if not self._base_url:
            return f"{self.name} endpoint URL is not set. Configure it in Settings → AI."
        if not is_valid_http_url(self._base_url):
            return f"{self.name} endpoint URL must start with http:// or https://."
        if self._requires_api_key and not self._api_key:
            return f"{self.name} API key is missing. Add credentials in Settings → AI."
        if not self.model:
            return f"No model is selected for {self.name}. Select or enter a model in Settings → AI."
        return f"{self.name} is not configured."

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        headers.update(self._extra_headers)
        return headers

    def _secrets(self) -> tuple[str, ...]:
        return (self._api_key,) if self._api_key else ()

    def _get_client(self, timeout: float | None = None) -> httpx.Client:
        if not is_valid_http_url(self._base_url):
            raise ProviderNotConfiguredError(self.missing_configuration_message())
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

    def _ensure_ready_for_request(self) -> None:
        if not self.is_configured():
            raise ProviderNotConfiguredError(self.missing_configuration_message())

    # --------------------------------------------------------------- chat API
    def complete(self, messages: Sequence[Message]) -> str:
        self._ensure_ready_for_request()
        client = self._get_client()
        payload = {
            "model": self.model,
            "messages": list(messages),
            "stream": False,
        }
        try:
            resp = client.post(self._chat_path, json=payload)
        except ProviderError:
            raise
        except Exception as exc:
            raise map_httpx_exception(exc, self.name, self._secrets()) from exc

        if not resp.is_success:
            detail = extract_error_detail(resp, self._secrets())
            raise map_http_status_error(resp.status_code, detail, self.name)

        try:
            data = resp.json()
            text = _extract_chat_text(data)
        except Exception as exc:
            logger.warning("%s response parse failed: %s", self.name, type(exc).__name__)
            raise ProviderResponseError(
                f"{self.name} returned an unexpected response format."
            ) from exc

        if not text:
            raise ProviderResponseError(
                f"{self.name} returned an empty response. Please try again."
            )
        return text

    def stream_chat(
        self,
        messages: Sequence[Message],
        *,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        self._ensure_ready_for_request()
        if cancel_event is not None and cancel_event.is_set():
            return
        if not self._supports_streaming:
            yield from super().stream_chat(messages, cancel_event=cancel_event)
            return

        client = self._get_client()
        payload = {
            "model": self.model,
            "messages": list(messages),
            "stream": True,
        }
        produced = False
        try:
            with client.stream("POST", self._chat_path, json=payload) as resp:
                if not resp.is_success:
                    resp.read()
                    detail = extract_error_detail(resp, self._secrets())
                    raise map_http_status_error(resp.status_code, detail, self.name)
                for _event, data_str in iter_sse_events(resp):
                    if cancel_event is not None and cancel_event.is_set():
                        return
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except Exception:
                        continue
                    if isinstance(chunk, dict) and isinstance(chunk.get("error"), dict):
                        err_msg = str(chunk["error"].get("message") or "Stream error")
                        raise ProviderResponseError(f"{self.name} error: {err_msg}")
                    delta_text = _extract_stream_delta(chunk)
                    if delta_text:
                        produced = True
                        yield delta_text
        except ProviderError:
            raise
        except Exception as exc:
            raise map_httpx_exception(exc, self.name, self._secrets()) from exc

        if cancel_event is not None and cancel_event.is_set():
            return
        if not produced:
            raise ProviderResponseError(
                f"{self.name} returned an empty response. Please try again."
            )

    # -------------------------------------------------------- model discovery
    def list_models(self, *, timeout: float = 10.0) -> list[ModelInfo]:
        if not is_valid_http_url(self._base_url):
            raise ProviderNotConfiguredError(self.missing_configuration_message())
        if self._requires_api_key and not self._api_key:
            raise ProviderNotConfiguredError(self.missing_configuration_message())

        client = self._get_client(timeout=timeout)
        try:
            resp = client.get(self._models_path)
        except Exception as exc:
            raise map_httpx_exception(exc, self.name, self._secrets()) from exc
        finally:
            client.close()

        if not resp.is_success:
            detail = extract_error_detail(resp, self._secrets())
            raise map_http_status_error(resp.status_code, detail, self.name)

        try:
            payload = resp.json()
        except Exception as exc:
            raise ProviderResponseError(
                f"{self.name} returned an invalid model list format."
            ) from exc
        return _parse_openai_models(payload)

    # -------------------------------------------------------- connection test
    def test_connection(self, *, timeout: float = 10.0) -> ConnectionTestResult:
        if not self._base_url:
            return ConnectionTestResult(
                ok=False,
                status="not_configured",
                message=f"{self.name} endpoint URL is required.",
            )
        if not is_valid_http_url(self._base_url):
            return ConnectionTestResult(
                ok=False,
                status="invalid_endpoint",
                message="Invalid endpoint URL. It must start with http:// or https://.",
            )
        if self._requires_api_key and not self._api_key:
            return ConnectionTestResult(
                ok=False,
                status="not_configured",
                message=f"{self.name} API key is required.",
            )
        if not self.model:
            return ConnectionTestResult(
                ok=False,
                status="not_configured",
                message="Select or enter a model ID before testing.",
            )

        t0 = time.monotonic()
        models_count: int | None = None
        if self._supports_model_discovery:
            try:
                models = self.list_models(timeout=timeout)
                models_count = len(models)
            except ProviderAuthError as exc:
                return ConnectionTestResult(ok=False, status="auth_failed", message=str(exc))
            except ProviderTimeoutError as exc:
                return ConnectionTestResult(ok=False, status="timeout", message=str(exc))
            except ProviderConnectionError as exc:
                return ConnectionTestResult(ok=False, status="server_unavailable", message=str(exc))
            except ProviderError:
                # Some custom servers do not implement /models; still test /chat/completions.
                models_count = None

        client = self._get_client(timeout=timeout)
        try:
            resp = client.post(
                self._chat_path,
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
                err = map_http_status_error(resp.status_code, detail, self.name)
                return _result_from_provider_error(err, models_count)
            try:
                data = resp.json()
                text = _extract_chat_text(data)
            except Exception:
                return ConnectionTestResult(
                    ok=False,
                    status="unsupported_format",
                    message=f"{self.name} responded, but the response format is not OpenAI-compatible.",
                    latency_ms=elapsed_ms,
                    models_found=models_count,
                )
            if not text:
                return ConnectionTestResult(
                    ok=False,
                    status="unsupported_format",
                    message=f"{self.name} returned an empty reply.",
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
            err = map_httpx_exception(exc, self.name, self._secrets())
            return _result_from_provider_error(err, models_count)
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


def _extract_chat_text(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError("Missing choices")
    msg = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(msg, dict):
        raise ValueError("Missing message")
    content = msg.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [
            str(part.get("text", ""))
            for part in content
            if isinstance(part, dict) and part.get("text")
        ]
        return "".join(parts).strip()
    return ""


def _extract_stream_delta(chunk: Any) -> str:
    if not isinstance(chunk, dict):
        return ""
    choices = chunk.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    if not isinstance(first, dict):
        return ""
    delta = first.get("delta")
    if isinstance(delta, dict):
        content = delta.get("content")
        if isinstance(content, str):
            return content
    return ""


def _parse_openai_models(payload: Any) -> list[ModelInfo]:
    items: list[Any] = []
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            items = payload["data"]
        elif isinstance(payload.get("models"), list):
            items = payload["models"]
    elif isinstance(payload, list):
        items = payload

    result: list[ModelInfo] = []
    seen: set[str] = set()
    for item in items:
        if isinstance(item, str):
            mid = item.strip()
            label = mid
        elif isinstance(item, dict):
            mid = str(item.get("id") or item.get("name") or "").strip()
            label = str(item.get("name") or item.get("display_name") or mid).strip()
        else:
            continue
        if mid and mid not in seen:
            seen.add(mid)
            result.append(ModelInfo(id=mid, label=label))
    result.sort(key=lambda m: m.id.lower())
    return result


def _result_from_provider_error(
    err: ProviderError,
    models_found: int | None = None,
) -> ConnectionTestResult:
    if isinstance(err, ProviderAuthError):
        status = "auth_failed"
    elif isinstance(err, ProviderModelNotFoundError):
        status = "model_not_found"
    elif isinstance(err, ProviderTimeoutError):
        status = "timeout"
    elif isinstance(err, ProviderConnectionError):
        status = "server_unavailable"
    elif isinstance(err, ProviderNotConfiguredError):
        status = "not_configured"
    else:
        status = "error"
    return ConnectionTestResult(
        ok=False,
        status=status,
        message=str(err),
        models_found=models_found,
    )

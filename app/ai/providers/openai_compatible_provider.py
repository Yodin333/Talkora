"""OpenAI-compatible provider for custom endpoints (Ollama, LM Studio, etc.)."""

from __future__ import annotations

import json
from typing import Any, AsyncGenerator, Optional

import httpx

from .base import ChatProvider, ProviderError, ProviderAuthError, ProviderNetworkError, ProviderRateLimitError, ProviderUnavailableError


class OpenAICompatibleProvider(ChatProvider):
    """ChatProvider for any OpenAI-compatible API endpoint."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout: float = 60.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None

    @property
    def name(self) -> str:
        return "openai_compatible"

    def is_configured(self) -> bool:
        return bool(self._base_url and self._model)

    def missing_configuration_message(self) -> str:
        if not self._base_url:
            return "Custom API base URL not set. Configure it in Settings → AI."
        if not self._model:
            return "Custom model name not set. Configure it in Settings → AI."
        return "Custom provider not configured."

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            headers = {"Content-Type": "application/json"}
            if self._api_key:
                headers["Authorization"] = f"Bearer {self._api_key}"
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                headers=headers,
                timeout=self._timeout,
            )
        return self._client

    def complete(self, messages: list[dict[str, str]], *, temperature: float = 0.7) -> str:
        import asyncio
        return asyncio.run(self._complete_async(messages, temperature))

    async def _complete_async(self, messages: list[dict[str, str]], temperature: float) -> str:
        client = await self._get_client()
        payload = {
            "model": self._model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        try:
            resp = await client.post("/chat/completions", json=payload)
            await self._handle_error_response(resp)
            data = resp.json()
            return data["choices"][0]["message"]["content"]
        except httpx.RequestError as e:
            raise ProviderNetworkError(f"Request failed: {e}") from e
        except ProviderError:
            raise
        except Exception as e:
            raise ProviderError(f"Unexpected error: {e}") from e

    def stream_chat(self, messages: list[dict[str, str]], *, cancel_event: Optional[Any] = None, temperature: float = 0.7) -> AsyncGenerator[str, None]:
        import asyncio
        async def _agen():
            async for chunk in self._stream_chat_async(messages, cancel_event, temperature):
                yield chunk
        return _agen()

    async def _stream_chat_async(
        self,
        messages: list[dict[str, str]],
        cancel_event: Optional[Any],
        temperature: float,
    ) -> AsyncGenerator[str, None]:
        client = await self._get_client()
        payload = {
            "model": self._model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        try:
            async with client.stream("POST", "/chat/completions", json=payload) as resp:
                await self._handle_error_response(resp)
                async for line in resp.aiter_lines():
                    if cancel_event and cancel_event.is_set():
                        break
                    if not line or not line.startswith("data: "):
                        continue
                    data_str = line[6:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                        delta = data["choices"][0]["delta"].get("content")
                        if delta:
                            yield delta
                    except Exception:
                        continue
        except httpx.RequestError as e:
            raise ProviderNetworkError(f"Stream request failed: {e}") from e
        except ProviderError:
            raise
        except Exception as e:
            raise ProviderError(f"Unexpected stream error: {e}") from e

    async def _handle_error_response(self, resp: httpx.Response) -> None:
        if resp.is_success:
            return
        try:
            error_data = resp.json()
            msg = error_data.get("error", {}).get("message", resp.text)
        except Exception:
            msg = resp.text

        if resp.status_code == 401:
            raise ProviderAuthError(msg)
        elif resp.status_code == 429:
            raise ProviderRateLimitError(msg)
        elif resp.status_code >= 500:
            raise ProviderUnavailableError(msg)
        else:
            raise ProviderError(f"HTTP {resp.status_code}: {msg}")

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None
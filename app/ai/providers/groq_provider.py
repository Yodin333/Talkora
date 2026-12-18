"""Groq chat provider (``openai/gpt-oss-20b``), ported from the prototype.

The API key is read lazily from ``GROQ_API_KEY`` (loaded from the project
``.env`` via :func:`app.core.config.load_env`) and is never logged or copied.
Stage 3 performs one complete, non-streaming reply per request; Stage 4 adds
streaming (:meth:`GroqProvider.stream_chat`) and cancellation.
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Callable, Iterator, Sequence

from .base import (
    ChatProvider,
    Message,
    ProviderAuthError,
    ProviderConnectionError,
    ProviderError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "openai/gpt-oss-20b"
API_KEY_ENV = "GROQ_API_KEY"

_MISSING_KEY_MESSAGE = (
    "Groq API key is missing. Add GROQ_API_KEY to the .env file in the project "
    "folder and restart Personal AI."
)


class GroqProvider(ChatProvider):
    """Groq implementation of :class:`ChatProvider`.

    ``api_key`` can be passed explicitly (tests); otherwise the environment
    variable is read each time a client is first needed. ``client_factory``
    exists so unit tests can inject a fake Groq client without network access.
    """

    name = "Groq"

    def __init__(
        self,
        api_key: str | None = None,
        model: str = DEFAULT_MODEL,
        *,
        timeout: float = 30.0,
        max_retries: int = 1,
        client_factory: Callable[[str, float, int], object] | None = None,
    ) -> None:
        self._explicit_key = (api_key or "").strip() or None
        self.model = model
        self._timeout = timeout
        self._max_retries = max_retries
        self._client_factory = client_factory or self._default_client_factory
        self._client: object | None = None
        self._lock = threading.Lock()

    # ----------------------------------------------------------------- config
    def _resolve_key(self) -> str | None:
        if self._explicit_key:
            return self._explicit_key
        key = os.environ.get(API_KEY_ENV, "").strip()
        return key or None

    def is_configured(self) -> bool:
        return self._resolve_key() is not None

    def missing_configuration_message(self) -> str:
        return _MISSING_KEY_MESSAGE

    @staticmethod
    def _default_client_factory(api_key: str, timeout: float, max_retries: int) -> object:
        from groq import Groq

        return Groq(api_key=api_key, timeout=timeout, max_retries=max_retries)

    def _get_client(self) -> object:
        with self._lock:
            if self._client is not None:
                return self._client
            key = self._resolve_key()
            if not key:
                raise ProviderNotConfiguredError(_MISSING_KEY_MESSAGE)
            self._client = self._client_factory(key, self._timeout, self._max_retries)
            return self._client

    # ---------------------------------------------------------------- request
    def complete(self, messages: Sequence[Message]) -> str:
        client = self._get_client()
        try:
            response = client.chat.completions.create(  # type: ignore[attr-defined]
                model=self.model,
                messages=list(messages),
            )
        except ProviderError:
            raise
        except Exception as exc:  # mapped below; never log the API key
            raise self._map_exception(exc) from exc

        try:
            choices = getattr(response, "choices", None) or []
            message = getattr(choices[0], "message", None)
            content = getattr(message, "content", None)
            text = content.strip() if isinstance(content, str) else ""
        except Exception as exc:
            logger.warning("Groq response could not be parsed: %s", type(exc).__name__)
            raise ProviderResponseError("Groq returned an unexpected response.") from exc

        if not text:
            raise ProviderResponseError("Groq returned an empty response. Please try again.")
        return text

    def stream_chat(
        self,
        messages: Sequence[Message],
        *,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        """Stream Groq reply deltas with cooperative cancellation."""
        client = self._get_client()
        if cancel_event is not None and cancel_event.is_set():
            return
        stream = None
        produced = False
        try:
            stream = client.chat.completions.create(  # type: ignore[attr-defined]
                model=self.model,
                messages=list(messages),
                stream=True,
            )
            for chunk in stream:
                if cancel_event is not None and cancel_event.is_set():
                    return
                try:
                    choices = getattr(chunk, "choices", None) or []
                    if not choices:
                        continue
                    delta = getattr(choices[0], "delta", None)
                    content = getattr(delta, "content", None)
                except Exception as exc:
                    logger.warning("Groq stream chunk could not be parsed: %s", type(exc).__name__)
                    raise ProviderResponseError("Groq returned an unexpected response.") from exc
                if isinstance(content, str) and content:
                    produced = True
                    yield content
            if cancel_event is not None and cancel_event.is_set():
                return
            if not produced:
                raise ProviderResponseError(
                    "Groq returned an empty response. Please try again."
                )
        except ProviderError:
            raise
        except Exception as exc:  # mapped below; never log the API key
            raise self._map_exception(exc) from exc
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass

    # ----------------------------------------------------------- error mapping
    @staticmethod
    def _map_exception(exc: Exception) -> ProviderError:
        """Translate Groq SDK / network exceptions into friendly typed errors."""
        try:
            import groq
        except Exception:  # pragma: no cover - groq is a hard dependency
            groq = None  # type: ignore[assignment]

        if groq is not None:
            if isinstance(exc, groq.AuthenticationError):
                return ProviderAuthError(
                    "Groq rejected the API key. Check GROQ_API_KEY in the .env file."
                )
            if isinstance(exc, groq.PermissionDeniedError):
                return ProviderAuthError(
                    "This Groq API key does not have permission for the selected model."
                )
            if isinstance(exc, groq.RateLimitError):
                return ProviderRateLimitError(
                    "Groq rate limit reached. Wait a moment and try again."
                )
            if isinstance(exc, groq.APITimeoutError):
                return ProviderTimeoutError("Groq took too long to respond. Please try again.")
            if isinstance(exc, groq.APIConnectionError):
                return ProviderConnectionError(
                    "Could not reach Groq. Check your internet connection and try again."
                )
            if isinstance(exc, groq.NotFoundError):
                return ProviderResponseError(
                    "The configured Groq model was not found. Check the model name in Settings."
                )
            if isinstance(exc, groq.BadRequestError):
                return ProviderResponseError("Groq could not process this request.")
            if isinstance(exc, groq.APIStatusError):
                status = getattr(exc, "status_code", None)
                if status in (401, 403):
                    return ProviderAuthError(
                        "Groq rejected the request credentials. Check GROQ_API_KEY in the .env file."
                    )
                if status == 429:
                    return ProviderRateLimitError(
                        "Groq rate limit reached. Wait a moment and try again."
                    )
                if status is not None and status >= 500:
                    return ProviderResponseError(
                        "Groq is having trouble right now. Please try again shortly."
                    )
                return ProviderResponseError(
                    "Groq could not process this request. Please try again."
                )
            if isinstance(exc, groq.APIResponseValidationError):
                return ProviderResponseError("Groq returned an unexpected response.")

        # Network-level errors that are not wrapped by the SDK.
        name = type(exc).__name__
        if name in ("APITimeoutError", "TimeoutException", "ReadTimeout", "ConnectTimeout"):
            return ProviderTimeoutError("Groq took too long to respond. Please try again.")
        if name in ("APIConnectionError", "ConnectError", "NetworkError", "OSError"):
            return ProviderConnectionError(
                "Could not reach Groq. Check your internet connection and try again."
            )

        logger.warning("Unexpected Groq error: %s", name)
        return ProviderResponseError("The AI request failed. Please try again.")

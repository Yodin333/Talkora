"""Provider-independent chat interface, capabilities, and typed errors.

Core services depend on this module only; all concrete providers live behind
:class:`ChatProvider`. No PySide6 imports here.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
import threading
import time
from typing import Iterator, Sequence

Message = dict[str, str]


class ProviderError(Exception):
    """Base class for AI provider failures.

    The exception message is always safe to show to the user (no secrets, no
    raw request dumps). Technical details belong in logs only.
    """


class ProviderNotConfiguredError(ProviderError):
    """No API key / endpoint / model configuration available."""


class ProviderAuthError(ProviderError):
    """Authentication credentials were rejected."""


class ProviderRateLimitError(ProviderError):
    """Too many requests / quota exceeded."""


class ProviderTimeoutError(ProviderError):
    """The provider did not answer in time."""


class ProviderConnectionError(ProviderError):
    """Network / DNS / server reachability failure."""


class ProviderResponseError(ProviderError):
    """The provider answered with something unusable (empty, blocked, 4xx/5xx)."""


class ProviderModelNotFoundError(ProviderResponseError):
    """The requested model was not found on the provider."""


@dataclass(frozen=True)
class ProviderCapabilities:
    """Declares what a provider adapter supports."""

    supports_streaming: bool = True
    supports_model_discovery: bool = False
    requires_api_key: bool = True
    supports_system_prompt: bool = True


@dataclass(frozen=True)
class ModelInfo:
    """A model returned by provider discovery."""

    id: str
    label: str = ""

    def display_name(self) -> str:
        return self.label or self.id


@dataclass(frozen=True)
class ConnectionTestResult:
    """Result of testing an AI connection (never mutates active connection)."""

    ok: bool
    status: str  # connected | auth_failed | server_unavailable | model_not_found | invalid_endpoint | unsupported_format | timeout | not_configured | error
    message: str
    latency_ms: float | None = None
    models_found: int | None = None


class ChatProvider(ABC):
    """Interface every AI provider adapter implements."""

    name: str = "provider"
    model: str = ""

    def capabilities(self) -> ProviderCapabilities:
        """Describe provider capabilities so callers degrade gracefully."""
        return ProviderCapabilities()

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True when the provider has minimum config to be called."""

    def missing_configuration_message(self) -> str:
        """User-facing hint shown when :meth:`is_configured` is False."""
        return (
            "No active AI connection is configured. Open Settings → AI to add "
            "or activate an API connection."
        )

    @abstractmethod
    def complete(self, messages: Sequence[Message]) -> str:
        """Return one complete assistant reply for ``messages``.

        Raises a :class:`ProviderError` subclass on failure.
        """

    def stream_chat(
        self,
        messages: Sequence[Message],
        *,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        """Yield reply text deltas for ``messages``.

        Providers that cannot stream fall back to :meth:`complete` and yield the
        full reply as one delta. Cancellation is cooperative: implementations
        check ``cancel_event`` between chunks and stop promptly when set.
        Raises a :class:`ProviderError` subclass on failure.
        """
        if cancel_event is not None and cancel_event.is_set():
            return
        text = self.complete(messages)
        if cancel_event is not None and cancel_event.is_set():
            return
        if text:
            yield str(text)

    def list_models(self, *, timeout: float = 10.0) -> list[ModelInfo]:  # noqa: ARG002
        """Discover models available on this provider (empty if unsupported)."""
        return []

    def test_connection(self, *, timeout: float = 10.0) -> ConnectionTestResult:
        """Verify reachability, auth, and model availability without altering state."""
        if not self.is_configured():
            return ConnectionTestResult(
                ok=False,
                status="not_configured",
                message=self.missing_configuration_message(),
            )
        t0 = time.monotonic()
        try:
            reply = self.complete([{"role": "user", "content": "Reply with OK."}])
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            if not str(reply).strip():
                return ConnectionTestResult(
                    ok=False,
                    status="unsupported_format",
                    message="Connected, but the provider returned an empty response.",
                    latency_ms=elapsed_ms,
                )
            return ConnectionTestResult(
                ok=True,
                status="connected",
                message="Connected successfully.",
                latency_ms=elapsed_ms,
            )
        except ProviderAuthError as exc:
            return ConnectionTestResult(ok=False, status="auth_failed", message=str(exc))
        except ProviderModelNotFoundError as exc:
            return ConnectionTestResult(ok=False, status="model_not_found", message=str(exc))
        except ProviderTimeoutError as exc:
            return ConnectionTestResult(ok=False, status="timeout", message=str(exc))
        except ProviderConnectionError as exc:
            return ConnectionTestResult(ok=False, status="server_unavailable", message=str(exc))
        except ProviderNotConfiguredError as exc:
            return ConnectionTestResult(ok=False, status="not_configured", message=str(exc))
        except ProviderError as exc:
            return ConnectionTestResult(ok=False, status="error", message=str(exc))

    def close(self) -> None:
        """Release underlying HTTP clients or resources."""
        return None

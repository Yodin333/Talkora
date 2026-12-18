"""Provider-independent chat interface and typed errors.

Core services depend on this module only; Groq (or any future compatible
provider) lives behind :class:`ChatProvider`. No PySide6 imports here.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
import threading
from typing import Iterator, Sequence

Message = dict[str, str]


class ProviderError(Exception):
    """Base class for AI provider failures.

    The exception message is always safe to show to the user (no secrets, no
    raw request dumps). Technical details belong in logs only.
    """


class ProviderNotConfiguredError(ProviderError):
    """No API key / provider settings available."""


class ProviderAuthError(ProviderError):
    """The API key was rejected."""


class ProviderRateLimitError(ProviderError):
    """Too many requests / quota exceeded."""


class ProviderTimeoutError(ProviderError):
    """The provider did not answer in time."""


class ProviderConnectionError(ProviderError):
    """Network / DNS / connection failure."""


class ProviderResponseError(ProviderError):
    """The provider answered with something unusable (empty, blocked, 4xx/5xx)."""


class ChatProvider(ABC):
    """Interface every AI provider implements.

    Stage 3 uses :meth:`complete` (one full reply, matching the existing
    prototype). Stage 4 adds token streaming + cooperative cancellation.
    """

    name: str = "provider"
    model: str = ""

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True when the provider can be called (e.g. API key present)."""

    def missing_configuration_message(self) -> str:
        """User-facing hint shown when :meth:`is_configured` is False."""
        return (
            "The AI provider is not configured. Add the API key to the .env file "
            "in the project folder and restart Personal AI."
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

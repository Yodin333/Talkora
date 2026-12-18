"""Unified AI Service and Active Connection Manager (PySide6-free).

Decouples the assistant/orchestrator from individual AI providers, enables
runtime hot-switching without restart, and implements optional single-hop
backup fallback (disabled by default).
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Callable, Iterator, Sequence

from .providers.base import (
    ChatProvider,
    ConnectionTestResult,
    Message,
    ModelInfo,
    ProviderCapabilities,
    ProviderError,
)
from .providers.factory import UnconfiguredProvider

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ActiveConnectionInfo:
    """Snapshot of a configured runtime connection slot."""

    connection_id: str | None
    label: str
    provider_id: str = ""
    model: str = ""
    category: str = ""
    is_configured: bool = False


class ActiveConnectionManager:
    """Thread-safe holder for the active and optional backup AI providers."""

    def __init__(
        self,
        provider: ChatProvider | None = None,
        *,
        connection_id: str | None = None,
        label: str = "",
        provider_id: str = "",
        category: str = "",
    ) -> None:
        self._lock = threading.RLock()
        self._active_provider: ChatProvider = provider or UnconfiguredProvider()
        self._active_info = ActiveConnectionInfo(
            connection_id=connection_id,
            label=label or getattr(self._active_provider, "name", ""),
            provider_id=provider_id,
            model=getattr(self._active_provider, "model", ""),
            category=category,
            is_configured=self._active_provider.is_configured(),
        )
        self._fallback_enabled = False
        self._fallback_provider: ChatProvider | None = None
        self._fallback_info: ActiveConnectionInfo | None = None

    def set_active(
        self,
        provider: ChatProvider,
        *,
        connection_id: str | None = None,
        label: str = "",
        provider_id: str = "",
        category: str = "",
    ) -> None:
        old: ChatProvider | None = None
        with self._lock:
            if self._active_provider is not provider:
                old = self._active_provider
            self._active_provider = provider
            self._active_info = ActiveConnectionInfo(
                connection_id=connection_id,
                label=label or getattr(provider, "name", ""),
                provider_id=provider_id,
                model=getattr(provider, "model", ""),
                category=category,
                is_configured=provider.is_configured(),
            )
        if old is not None and old is not self._fallback_provider:
            try:
                old.close()
            except Exception:
                pass

    def set_fallback(
        self,
        enabled: bool,
        provider: ChatProvider | None = None,
        *,
        connection_id: str | None = None,
        label: str = "",
        provider_id: str = "",
        category: str = "",
    ) -> None:
        old: ChatProvider | None = None
        with self._lock:
            self._fallback_enabled = bool(enabled)
            if not self._fallback_enabled or provider is None:
                if self._fallback_provider is not None and self._fallback_provider is not self._active_provider:
                    old = self._fallback_provider
                self._fallback_provider = None
                self._fallback_info = None
            else:
                if self._fallback_provider is not None and self._fallback_provider is not provider and self._fallback_provider is not self._active_provider:
                    old = self._fallback_provider
                self._fallback_provider = provider
                self._fallback_info = ActiveConnectionInfo(
                    connection_id=connection_id,
                    label=label or getattr(provider, "name", ""),
                    provider_id=provider_id,
                    model=getattr(provider, "model", ""),
                    category=category,
                    is_configured=provider.is_configured(),
                )
        if old is not None:
            try:
                old.close()
            except Exception:
                pass

    def active(self) -> tuple[ChatProvider, ActiveConnectionInfo]:
        with self._lock:
            return self._active_provider, self._active_info

    def fallback(self) -> tuple[bool, ChatProvider | None, ActiveConnectionInfo | None]:
        with self._lock:
            return self._fallback_enabled, self._fallback_provider, self._fallback_info

    def close(self) -> None:
        with self._lock:
            active = self._active_provider
            fb = self._fallback_provider
            self._active_provider = UnconfiguredProvider()
            self._fallback_provider = None
        for prov in {active, fb}:
            if prov is not None:
                try:
                    prov.close()
                except Exception:
                    pass


class UnifiedAIService(ChatProvider):
    """Common AI service implementing :class:`ChatProvider` over ActiveConnectionManager."""

    def __init__(
        self,
        manager: ActiveConnectionManager | None = None,
        *,
        on_fallback_used: Callable[[str, str, str], None] | None = None,
    ) -> None:
        self._manager = manager or ActiveConnectionManager()
        self._on_fallback_used = on_fallback_used
        self._callback_lock = threading.Lock()

    @property
    def manager(self) -> ActiveConnectionManager:
        return self._manager

    @property
    def name(self) -> str:  # type: ignore[override]
        provider, info = self._manager.active()
        return info.label or getattr(provider, "name", "AI Service")

    @property
    def model(self) -> str:  # type: ignore[override]
        provider, info = self._manager.active()
        return info.model or getattr(provider, "model", "")

    def set_fallback_listener(self, callback: Callable[[str, str, str], None] | None) -> None:
        with self._callback_lock:
            self._on_fallback_used = callback

    def _notify_fallback(self, primary_label: str, backup_label: str, reason: str) -> None:
        with self._callback_lock:
            cb = self._on_fallback_used
        if cb is not None:
            try:
                cb(primary_label, backup_label, reason)
            except Exception:
                logger.debug("Fallback listener failed", exc_info=True)

    def capabilities(self) -> ProviderCapabilities:
        provider, _ = self._manager.active()
        return provider.capabilities()

    def is_configured(self) -> bool:
        provider, _ = self._manager.active()
        if provider.is_configured():
            return True
        enabled, fb_provider, _ = self._manager.fallback()
        return bool(enabled and fb_provider is not None and fb_provider.is_configured())

    def missing_configuration_message(self) -> str:
        provider, _ = self._manager.active()
        return provider.missing_configuration_message()

    def _can_try_fallback(
        self,
        primary_info: ActiveConnectionInfo,
    ) -> tuple[ChatProvider, ActiveConnectionInfo] | None:
        enabled, fb_provider, fb_info = self._manager.fallback()
        if not enabled or fb_provider is None or fb_info is None:
            return None
        if primary_info.connection_id and fb_info.connection_id == primary_info.connection_id:
            return None
        if not fb_provider.is_configured():
            return None
        return fb_provider, fb_info

    def complete(self, messages: Sequence[Message]) -> str:
        provider, info = self._manager.active()
        try:
            return provider.complete(messages)
        except ProviderError as exc:
            fb = self._can_try_fallback(info)
            if fb is None:
                raise
            fb_provider, fb_info = fb
            self._notify_fallback(info.label or provider.name, fb_info.label or fb_provider.name, str(exc))
            return fb_provider.complete(messages)

    def stream_chat(
        self,
        messages: Sequence[Message],
        *,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        provider, info = self._manager.active()
        emitted = False
        try:
            for delta in provider.stream_chat(messages, cancel_event=cancel_event):
                if delta:
                    emitted = True
                    yield delta
            return
        except ProviderError as exc:
            if emitted or (cancel_event is not None and cancel_event.is_set()):
                raise
            fb = self._can_try_fallback(info)
            if fb is None:
                raise
            fb_provider, fb_info = fb
            self._notify_fallback(info.label or provider.name, fb_info.label or fb_provider.name, str(exc))
            yield from fb_provider.stream_chat(messages, cancel_event=cancel_event)

    def list_models(self, *, timeout: float = 10.0) -> list[ModelInfo]:
        provider, _ = self._manager.active()
        return provider.list_models(timeout=timeout)

    def test_connection(self, *, timeout: float = 10.0) -> ConnectionTestResult:
        provider, _ = self._manager.active()
        return provider.test_connection(timeout=timeout)

    def close(self) -> None:
        self._manager.close()

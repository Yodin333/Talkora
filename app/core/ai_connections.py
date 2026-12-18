"""PySide6-free coordinator for saved AI connections and runtime switching."""

from __future__ import annotations

import os
from typing import Any, Mapping

import httpx

from app.ai.providers.base import ChatProvider, ConnectionTestResult, ModelInfo
from app.ai.providers.catalog import (
    ProviderCategory,
    ProviderSpec,
    get_provider_spec,
    list_provider_specs,
)
from app.ai.providers.factory import (
    ConnectionConfig,
    UnconfiguredProvider,
    create_provider_from_config,
)
from app.ai.service import ActiveConnectionInfo, ActiveConnectionManager, UnifiedAIService
from app.storage.connections import AIConnectionStore, SavedConnection


class AIConnectionService:
    """Manages saved AI connections, testing, discovery, and live runtime switching."""

    def __init__(
        self,
        store: AIConnectionStore,
        manager: ActiveConnectionManager | None = None,
        provider: UnifiedAIService | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._store = store
        self._manager = manager or ActiveConnectionManager()
        self._provider = provider or UnifiedAIService(self._manager)
        self._transport = transport

    @property
    def store(self) -> AIConnectionStore:
        return self._store

    @property
    def manager(self) -> ActiveConnectionManager:
        return self._manager

    @property
    def provider(self) -> UnifiedAIService:
        return self._provider

    # --------------------------------------------------------------- catalog
    @staticmethod
    def list_provider_specs(category: ProviderCategory | None = None) -> tuple[ProviderSpec, ...]:
        return list_provider_specs(category)

    @staticmethod
    def get_provider_spec(provider_id: str) -> ProviderSpec | None:
        return get_provider_spec(provider_id)

    # -------------------------------------------------------------- queries
    def list_connections(self, category: ProviderCategory | None = None) -> list[SavedConnection]:
        return self._store.list_connections(category)

    def get_connection(self, connection_id: str) -> SavedConnection | None:
        return self._store.get_connection(connection_id)

    def active_connection_id(self) -> str | None:
        return self._store.get_active_connection_id()

    def active_connection_info(self) -> ActiveConnectionInfo:
        _, info = self._manager.active()
        return info

    def fallback_settings(self) -> tuple[bool, str | None]:
        return self._store.get_fallback_settings()

    # --------------------------------------------------------- key resolution
    def _resolve_api_key(self, saved: SavedConnection, override_key: str = "") -> str:
        clean_override = (override_key or "").strip()
        if clean_override:
            return clean_override
        stored = self._store.get_api_key(saved.id)
        if stored:
            return stored
        if saved.provider_id == "groq":
            return os.environ.get("GROQ_API_KEY", "").strip()
        return ""

    def _build_provider(self, saved: SavedConnection) -> ChatProvider:
        api_key = self._resolve_api_key(saved)
        return create_provider_from_config(
            saved.to_connection_config(),
            api_key=api_key,
            transport=self._transport,
        )

    # ---------------------------------------------------- runtime activation
    def apply_runtime_connections(self) -> None:
        """Synchronize ActiveConnectionManager with the persisted store state."""
        active_conn = self._store.get_active_connection()
        if active_conn is None:
            self._manager.set_active(
                UnconfiguredProvider(),
                connection_id=None,
                label="Unconfigured",
                provider_id="",
                category="",
            )
        else:
            runtime_provider = self._build_provider(active_conn)
            self._manager.set_active(
                runtime_provider,
                connection_id=active_conn.id,
                label=active_conn.name,
                provider_id=active_conn.provider_id,
                category=active_conn.category,
            )

        fb_enabled, fb_id = self._store.get_fallback_settings()
        fb_conn = self._store.get_connection(fb_id) if (fb_enabled and fb_id) else None
        if fb_enabled and fb_conn is not None:
            fb_provider = self._build_provider(fb_conn)
            self._manager.set_fallback(
                True,
                fb_provider,
                connection_id=fb_conn.id,
                label=fb_conn.name,
                provider_id=fb_conn.provider_id,
                category=fb_conn.category,
            )
        else:
            self._manager.set_fallback(False, None)

    # ------------------------------------------------------------------ CRUD
    def add_connection(
        self,
        *,
        name: str,
        provider_id: str,
        category: ProviderCategory | None = None,
        model: str = "",
        base_url: str = "",
        account_id: str = "",
        api_key: str = "",
        options: Mapping[str, Any] | None = None,
        activate: bool = False,
        last_status: str = "",
        last_status_message: str = "",
    ) -> SavedConnection:
        saved = self._store.add_connection(
            name=name,
            provider_id=provider_id,
            category=category,
            model=model,
            base_url=base_url,
            account_id=account_id,
            api_key=api_key,
            options=options,
            activate=activate,
            last_status=last_status,
            last_status_message=last_status_message,
        )
        if activate:
            self.apply_runtime_connections()
        return saved

    def update_connection(
        self,
        connection_id: str,
        *,
        name: str | None = None,
        provider_id: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        account_id: str | None = None,
        api_key: str | None = None,
        clear_api_key: bool = False,
        options: Mapping[str, Any] | None = None,
        last_status: str | None = None,
        last_status_message: str | None = None,
    ) -> SavedConnection:
        saved = self._store.update_connection(
            connection_id,
            name=name,
            provider_id=provider_id,
            model=model,
            base_url=base_url,
            account_id=account_id,
            api_key=api_key,
            clear_api_key=clear_api_key,
            options=options,
            last_status=last_status,
            last_status_message=last_status_message,
        )
        active_id = self._store.get_active_connection_id()
        _, fb_id = self._store.get_fallback_settings()
        if connection_id in (active_id, fb_id):
            self.apply_runtime_connections()
        return saved

    def delete_connection(self, connection_id: str) -> bool:
        active_id = self._store.get_active_connection_id()
        _, fb_id = self._store.get_fallback_settings()
        deleted = self._store.delete_connection(connection_id)
        if deleted and connection_id in (active_id, fb_id):
            self.apply_runtime_connections()
        return deleted

    def activate_connection(self, connection_id: str) -> SavedConnection:
        self._store.set_active_connection(connection_id)
        self.apply_runtime_connections()
        conn = self._store.get_connection(connection_id)
        assert conn is not None
        return conn

    def set_fallback(self, enabled: bool, connection_id: str | None = None) -> None:
        self._store.set_fallback_settings(enabled, connection_id)
        self.apply_runtime_connections()

    # ---------------------------------------------------- testing & discovery
    def _temporary_provider(
        self,
        config: ConnectionConfig,
        *,
        api_key: str = "",
        existing_connection_id: str | None = None,
    ) -> ChatProvider:
        key = (api_key or "").strip()
        if not key and existing_connection_id:
            existing = self._store.get_connection(existing_connection_id)
            if existing is not None:
                key = self._resolve_api_key(existing)
        if not key and config.provider_id == "groq":
            key = os.environ.get("GROQ_API_KEY", "").strip()
        return create_provider_from_config(
            config,
            api_key=key,
            transport=self._transport,
        )

    def test_unsaved_connection(
        self,
        config: ConnectionConfig,
        *,
        api_key: str = "",
        existing_connection_id: str | None = None,
        timeout: float = 10.0,
    ) -> ConnectionTestResult:
        """Test arbitrary connection fields without mutating the active connection."""
        temp = self._temporary_provider(
            config,
            api_key=api_key,
            existing_connection_id=existing_connection_id,
        )
        try:
            return temp.test_connection(timeout=timeout)
        finally:
            temp.close()

    def test_saved_connection(
        self,
        connection_id: str,
        *,
        timeout: float = 10.0,
    ) -> ConnectionTestResult:
        """Test a saved connection and record its status without mutating active connection."""
        saved = self._store.get_connection(connection_id)
        if saved is None:
            return ConnectionTestResult(
                ok=False,
                status="not_configured",
                message="Saved connection was not found.",
            )
        temp = self._build_provider(saved)
        try:
            result = temp.test_connection(timeout=timeout)
        finally:
            temp.close()
        self._store.record_test_result(connection_id, result.status, result.message)
        return result

    def discover_models(
        self,
        config: ConnectionConfig,
        *,
        api_key: str = "",
        existing_connection_id: str | None = None,
        timeout: float = 10.0,
    ) -> list[ModelInfo]:
        """Discover models for a provider config without mutating the active connection."""
        temp = self._temporary_provider(
            config,
            api_key=api_key,
            existing_connection_id=existing_connection_id,
        )
        try:
            return temp.list_models(timeout=timeout)
        finally:
            temp.close()

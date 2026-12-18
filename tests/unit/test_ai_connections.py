"""Tests for AI connection storage, migration, service, and hot-swap/fallback."""

from __future__ import annotations

from pathlib import Path

import httpx

from app.ai.providers.base import (
    ChatProvider,
    ConnectionTestResult,
    ModelInfo,
    ProviderCapabilities,
    ProviderConnectionError,
)
from app.ai.providers.factory import ConnectionConfig
from app.ai.service import ActiveConnectionManager, UnifiedAIService
from app.core.ai_connections import AIConnectionService
from app.storage.connections import create_connection_store
from app.storage.database import Database
from app.storage.secrets import SecretProtector, mask_secret


class _FakeProtector:
    """Deterministic protector for assertions (not real DPAPI)."""

    def protect(self, plaintext: str) -> str:
        secret = (plaintext or "").strip()
        if not secret:
            return ""
        return "dpapi:ENC:" + secret[::-1]

    def unprotect(self, token: str) -> str:
        raw = (token or "").strip()
        if not raw:
            return ""
        if not raw.startswith("dpapi:ENC:"):
            raise ValueError("bad token")
        return raw.removeprefix("dpapi:ENC:")[::-1]


class _FakeProvider(ChatProvider):
    name = "Fake"

    def __init__(self, label: str, *, fail: bool = False, configured: bool = True):
        self._label = label
        self._fail = fail
        self._configured = configured
        self.closed = False

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(streaming=False, model_discovery=True)

    def is_configured(self) -> bool:
        return self._configured

    def complete(self, messages, *, model=None, temperature=0.7, max_tokens=1024, timeout=60.0, cancel_event=None):
        if self._fail:
            raise ProviderConnectionError(f"{self._label} failed")
        return f"{self._label}:{messages[-1]['content']}"

    def list_models(self, *, timeout=10.0):
        return [ModelInfo(id=self._label)]

    def test_connection(self, *, timeout=10.0):
        return ConnectionTestResult(ok=True, status="connected", message=self._label)

    def close(self) -> None:
        self.closed = True


def _make_store(tmp_path: Path):
    db = Database(tmp_path / "app.db")
    store = create_connection_store(db, protector=_FakeProtector())
    return store, db


def test_mask_secret() -> None:
    assert mask_secret("") == ""
    masked = mask_secret("sk-1234567890")
    assert masked != "sk-1234567890"
    assert "7890" in masked
    assert mask_secret("abcd") != "abcd"


def test_secret_protector_roundtrip_windows() -> None:
    protector = SecretProtector()
    blob = protector.protect("my-secret-value")
    assert blob != "my-secret-value"
    assert "my-secret-value" not in blob
    assert protector.unprotect(blob) == "my-secret-value"
    assert protector.unprotect("") == ""


def test_connection_store_crud_and_no_plaintext_key(tmp_path: Path) -> None:
    store, db = _make_store(tmp_path)
    saved = store.add_connection(
        name="Groq",
        category="online",
        provider_id="groq",
        model="openai/gpt-oss-20b",
        api_key="super-secret-key",
        activate=True,
    )
    assert saved.has_api_key is True
    assert saved.model == "openai/gpt-oss-20b"

    rows = db.fetchall("SELECT encrypted_api_key FROM ai_connections")
    assert rows
    blob = rows[0]["encrypted_api_key"]
    raw = str(blob)
    assert "super-secret-key" not in raw
    assert raw.startswith("dpapi:")

    assert store.get_api_key(saved.id) == "super-secret-key"

    listed = store.list_connections()
    assert len(listed) == 1
    assert listed[0].name == "Groq"
    assert store.get_active_connection_id() == saved.id

    updated = store.update_connection(saved.id, name="Groq Main", model="llama-3.3-70b-versatile")
    assert updated.name == "Groq Main"
    assert updated.model == "llama-3.3-70b-versatile"

    updated2 = store.update_connection(saved.id, clear_api_key=True)
    assert updated2.has_api_key is False
    assert store.get_api_key(saved.id) == ""

    assert store.delete_connection(saved.id) is True
    assert store.list_connections() == []
    assert store.get_active_connection_id() is None


def test_connection_store_migrate_legacy_groq_from_env(tmp_path: Path) -> None:
    store, _db = _make_store(tmp_path)
    store.migrate_legacy_if_needed(
        legacy_settings={"ai.provider": "groq", "ai.groq_model": "openai/gpt-oss-20b"},
        env_groq_key="env-groq-key",
    )
    listed = store.list_connections()
    assert len(listed) == 1
    created = listed[0]
    assert created.provider_id == "groq"
    assert created.has_api_key is True
    assert store.get_api_key(created.id) == "env-groq-key"
    assert store.get_active_connection_id() == created.id

    store.migrate_legacy_if_needed(
        legacy_settings={"ai.provider": "groq", "ai.groq_model": "openai/gpt-oss-20b"},
        env_groq_key="env-groq-key",
    )
    assert len(store.list_connections()) == 1


def test_unified_ai_service_hot_switch_and_fallback() -> None:
    manager = ActiveConnectionManager()
    active = _FakeProvider("active")
    backup = _FakeProvider("backup")
    manager.set_active(active, connection_id="a", label="Active", provider_id="groq", category="online")
    manager.set_fallback(True, backup, connection_id="b", label="Backup", provider_id="openai_compatible", category="local")

    service = UnifiedAIService(manager)
    assert service.complete([{"role": "user", "content": "ping"}]) == "active:ping"
    assert service.name == "Active"

    active2 = _FakeProvider("active2")
    manager.set_active(active2, connection_id="a2", label="Active2")
    assert service.complete([{"role": "user", "content": "ping"}]) == "active2:ping"
    assert active.closed is True

    events = []
    manager2 = ActiveConnectionManager()
    service2 = UnifiedAIService(manager2, on_fallback_used=lambda *args: events.append(args))
    manager2.set_active(_FakeProvider("bad", fail=True), connection_id="a", label="Bad", provider_id="groq", category="online")
    manager2.set_fallback(True, _FakeProvider("good"), connection_id="b", label="Good", provider_id="ollama", category="local")
    assert service2.complete([{"role": "user", "content": "hello"}]) == "good:hello"
    assert len(events) == 1
    # on_fallback_used receives (active_label, fallback_label, error_message)
    assert events[0][0] == "Bad"
    assert events[0][1] == "Good"
    assert "bad failed" in events[0][2]


def test_ai_connection_service_add_update_activate_delete_and_test(tmp_path: Path) -> None:
    store, _db = _make_store(tmp_path)
    manager = ActiveConnectionManager()
    provider = UnifiedAIService(manager)
    service = AIConnectionService(store, manager=manager, provider=provider)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "gpt-test"}]})
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
        return httpx.Response(404)

    service._transport = httpx.MockTransport(handler)
    cfg = ConnectionConfig(
        id="tmp",
        name="tmp",
        provider_id="custom_online",
        category="online",
        model="gpt-test",
        base_url="https://example.test/v1",
    )
    result = service.test_unsaved_connection(cfg, api_key="k")
    assert result.ok is True

    saved = service.add_connection(
        name="My OpenAI",
        provider_id="custom_online",
        category="online",
        model="gpt-test",
        base_url="https://example.test/v1",
        api_key="k",
        activate=True,
    )
    assert store.get_active_connection_id() == saved.id
    assert service.active_connection_id() == saved.id
    assert service.provider.name

    models = service.discover_models(cfg, api_key="k")
    assert [m.id for m in models] == ["gpt-test"]

    updated = service.update_connection(saved.id, name="Renamed")
    assert updated is not None and updated.name == "Renamed"

    test_result = service.test_saved_connection(saved.id)
    assert test_result.ok is True
    reloaded = service.get_connection(saved.id)
    assert reloaded is not None
    assert reloaded.last_status == "connected"

    service.set_fallback(True, saved.id)
    assert service.fallback_settings() == (True, saved.id)

    deleted = service.delete_connection(saved.id)
    assert deleted is True
    assert service.list_connections() == []

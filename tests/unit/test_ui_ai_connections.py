"""UI smoke tests for Settings AI connection management (no network)."""

from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QCoreApplication, QEvent, Signal
from PySide6.QtWidgets import QApplication

from app.ai.providers.base import ConnectionTestResult, ModelInfo
from app.ai.providers.catalog import get_provider_spec, list_provider_specs
from app.interface.pages.settings_page import SettingsPage
from app.interface.themes.manager import ThemeManager


def _process(ms: int = 50) -> None:
    app = QApplication.instance()
    assert app is not None
    deadline = time.monotonic() + (ms / 1000)
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


class _FakeBridge(QObject):
    mic_status_changed = Signal(str, str, str)
    wake_state_changed = Signal(str, str)
    ai_connections_changed = Signal()
    ai_test_finished = Signal(str, object)
    ai_models_discovered = Signal(str, object, str)

    def __init__(self) -> None:
        super().__init__()
        self._conns = {}
        self._active_id = None
        self._fallback = (False, None)
        self._counter = 0

    def get_all_settings(self):
        return {}

    def get_setting(self, key, default=None):
        return default

    def set_setting(self, key, value):
        return None

    def has_ai_service(self):
        return True

    def ai_provider_specs(self, category=None):
        return list_provider_specs(category)

    def ai_provider_spec(self, provider_id):
        return get_provider_spec(provider_id)

    def ai_connections(self, category=None):
        conns = list(self._conns.values())
        if category:
            conns = [c for c in conns if c.category == category]
        return conns

    def ai_connection(self, connection_id):
        return self._conns.get(connection_id)

    def active_ai_connection_id(self):
        return self._active_id

    def ai_fallback_settings(self):
        return self._fallback

    def add_ai_connection(self, *, name, provider_id, category=None, model="", base_url="", account_id="", api_key="", options=None, activate=False, last_status="", last_status_message=""):
        from app.storage.connections import SavedConnection

        self._counter += 1
        cid = f"c{self._counter}"
        spec = get_provider_spec(provider_id)
        conn = SavedConnection(
            id=cid,
            name=name,
            category=category or (spec.category if spec else "online"),
            provider_id=provider_id,
            model=model,
            base_url=base_url or (spec.default_base_url if spec else ""),
            account_id=account_id,
            has_api_key=bool(api_key),
            options=options or {},
            last_status=last_status,
            last_status_message=last_status_message,
            last_tested_at=None,
            created_at="now",
            updated_at="now",
        )
        self._conns[cid] = conn
        if activate or self._active_id is None:
            self._active_id = cid
        self.ai_connections_changed.emit()
        return conn

    def update_ai_connection(self, connection_id, **kwargs):
        conn = self._conns[connection_id]
        data = {
            "id": conn.id,
            "name": conn.name,
            "category": conn.category,
            "provider_id": conn.provider_id,
            "model": conn.model,
            "base_url": conn.base_url,
            "account_id": conn.account_id,
            "has_api_key": conn.has_api_key,
            "options": dict(conn.options),
            "last_status": conn.last_status,
            "last_status_message": conn.last_status_message,
            "last_tested_at": conn.last_tested_at,
            "created_at": conn.created_at,
            "updated_at": conn.updated_at,
        }
        for k, v in kwargs.items():
            if k == "clear_api_key" and v:
                data["has_api_key"] = False
            elif k == "api_key":
                if v:
                    data["has_api_key"] = True
            elif k in data:
                data[k] = v
        from app.storage.connections import SavedConnection

        self._conns[connection_id] = SavedConnection(**data)
        self.ai_connections_changed.emit()
        return self._conns[connection_id]

    def delete_ai_connection(self, connection_id):
        self._conns.pop(connection_id, None)
        if self._active_id == connection_id:
            self._active_id = next(iter(self._conns), None)
        _enabled, fb = self._fallback
        if fb == connection_id:
            self._fallback = (False, None)
        self.ai_connections_changed.emit()
        return True

    def activate_ai_connection(self, connection_id):
        if connection_id in self._conns:
            self._active_id = connection_id
        self.ai_connections_changed.emit()
        return self._conns.get(connection_id)

    def set_ai_fallback(self, enabled, connection_id=None):
        self._fallback = (bool(enabled), connection_id)
        self.ai_connections_changed.emit()

    def start_ai_connection_test(self, config, *, api_key="", existing_connection_id=None, timeout=10.0):
        rid = "t1"
        self.ai_test_finished.emit(rid, ConnectionTestResult(ok=True, status="connected", message="Connected."))
        return rid

    def start_ai_saved_test(self, connection_id, *, timeout=10.0):
        rid = "t2"
        conn = self._conns.get(connection_id)
        if conn is not None:
            from app.storage.connections import SavedConnection

            data = conn.__dict__.copy()
            data["last_status"] = "connected"
            data["last_status_message"] = "Connected."
            self._conns[connection_id] = SavedConnection(**data)
        self.ai_test_finished.emit(rid, ConnectionTestResult(ok=True, status="connected", message="Connected."))
        self.ai_connections_changed.emit()
        return rid

    def start_ai_model_discovery(self, config, *, api_key="", existing_connection_id=None, timeout=10.0):
        rid = "m1"
        self.ai_models_discovered.emit(rid, [ModelInfo(id="model-a"), ModelInfo(id="model-b")], "")
        return rid


class _SignalStore(QObject):
    memory_enabled_changed = Signal(bool)
    conversations_changed = Signal()

    def __init__(self):
        super().__init__()
        self.memory_enabled = True
        self.conversations = []

    def set_memory_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if self.memory_enabled != enabled:
            self.memory_enabled = enabled
            self.memory_enabled_changed.emit(enabled)


def test_settings_ai_connections_add_activate_fallback():
    app = QApplication.instance() or QApplication([])
    theme = ThemeManager("dark", app)
    theme.apply(app)
    store = _SignalStore()
    bridge = _FakeBridge()
    page = SettingsPage(theme, store, bridge=bridge)
    page.resize(1100, 800)
    page.show()
    _process()

    page.show_section("ai")
    _process()
    assert page.add_online_button().isEnabled()
    assert page.connection_cards("online") == []

    bridge.add_ai_connection(name="Groq main", provider_id="groq", category="online", model="openai/gpt-oss-20b", api_key="k", activate=True)
    _process()
    cards = page.connection_cards("online")
    assert len(cards) == 1
    assert cards[0].connection().name == "Groq main"
    assert cards[0].is_active()

    bridge.add_ai_connection(name="Local Ollama", provider_id="ollama", category="local", model="llama3:latest", base_url="http://localhost:11434", activate=False)
    _process()
    assert len(page.connection_cards("local")) == 1
    assert len(page.connection_cards("online")) == 1

    assert page.fallback_toggle().isEnabled()
    page.fallback_toggle().setChecked(True)
    _process()
    combo = page.fallback_combo()
    idx = None
    for i in range(combo.count()):
        if combo.itemData(i) == "c2":
            idx = i
            break
    assert idx is not None
    combo.setCurrentIndex(idx)
    _process()
    enabled, fid = bridge.ai_fallback_settings()
    assert enabled is True
    assert fid == "c2"

    local_cards = page.connection_cards("local")
    local_cards[0].activate_button().click()
    _process()
    assert bridge.active_ai_connection_id() == "c2"

    bridge.delete_ai_connection("c1")
    _process()
    assert len(page.connection_cards("online")) == 0

    page.close()
    page.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    _process()

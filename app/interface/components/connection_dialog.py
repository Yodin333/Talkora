"""Add/Edit AI connection dialog (Settings → AI).

Lets the user pick a provider, enter provider-specific fields, discover
models from the endpoint, and test the connection asynchronously through
the engine bridge. API keys are never displayed back once saved.
"""

from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.ai.providers.base import ConnectionTestResult, ModelInfo
from app.ai.providers.catalog import ProviderSpec, list_provider_specs
from app.ai.providers.factory import ConnectionConfig

from ..components.status_pill import StatusPill
from ..themes.manager import ThemeManager

_RESULT_PRESENTATION: dict[str, tuple[str, str]] = {
    "connected": ("Connected", "success"),
    "auth_failed": ("Auth failed", "error"),
    "server_unavailable": ("Server unavailable", "error"),
    "model_not_found": ("Model not found", "warning"),
    "invalid_endpoint": ("Invalid endpoint", "error"),
    "unsupported_format": ("Unexpected response", "warning"),
    "timeout": ("Timed out", "warning"),
    "not_configured": ("Not configured", "warning"),
    "error": ("Error", "error"),
}

_CATEGORY_TITLE = {"online": "Online API", "local": "Local API"}


class ConnectionDialog(QDialog):
    """Step-by-step dialog to add or edit a saved AI API connection."""

    def __init__(
        self,
        theme: ThemeManager,
        bridge,
        category: str,
        *,
        existing=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._bridge = bridge
        self._category = "local" if category == "local" else "online"
        self._existing = existing
        self._specs: tuple[ProviderSpec, ...] = list_provider_specs(self._category)
        self._pending_test_id: str | None = None
        self._expecting_test = False
        self._pending_models_id: str | None = None
        self._expecting_models = False
        self._last_result: ConnectionTestResult | None = None
        self._values: dict | None = None

        noun = _CATEGORY_TITLE[self._category]
        self.setWindowTitle(f"{'Edit' if existing else 'Add'} {noun}")
        self.setModal(True)
        self.setMinimumWidth(540)

        self._build_ui()
        self._fill_initial_values()

        if bridge is not None:
            bridge.ai_test_finished.connect(self._on_test_finished)
            bridge.ai_models_discovered.connect(self._on_models_discovered)

    # ------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)

        noun = _CATEGORY_TITLE[self._category]
        title = QLabel(
            f"{'Edit' if self._existing else 'Add'} {noun} connection", self
        )
        title.setObjectName("SectionTitle")
        layout.addWidget(title)

        hint = QLabel(
            "Saved API keys are encrypted for this Windows user (DPAPI) and are "
            "never shown again or written to logs.",
            self,
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # Connection name
        self._name_edit = QLineEdit(self)
        self._name_edit.setAccessibleName("Connection name")
        layout.addWidget(self._field("Connection name", self._name_edit))

        # Provider selector
        self._provider_combo = QComboBox(self)
        self._provider_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        for spec in self._specs:
            self._provider_combo.addItem(spec.display_name, spec.id)
        if self._existing is not None:
            self._provider_combo.setEnabled(False)
            self._provider_combo.setToolTip(
                "Provider cannot be changed for a saved connection. Create a new "
                "connection to use a different provider."
            )
        self._provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        layout.addWidget(self._field("Provider", self._provider_combo))

        # Base URL
        self._base_url_edit = QLineEdit(self)
        self._base_url_edit.setAccessibleName("Base URL")
        self._base_url_edit.setClearButtonEnabled(True)
        self._base_url_wrap = self._field(
            "Base URL",
            self._base_url_edit,
            "Leave blank to use the provider's default endpoint.",
        )
        layout.addWidget(self._base_url_wrap)

        # Account ID (Cloudflare only)
        self._account_id_edit = QLineEdit(self)
        self._account_id_edit.setAccessibleName("Account ID")
        self._account_id_wrap = self._field(
            "Account ID",
            self._account_id_edit,
            "Required by Cloudflare Workers AI.",
        )
        layout.addWidget(self._account_id_wrap)

        # API key
        key_container = QWidget(self)
        key_layout = QVBoxLayout(key_container)
        key_layout.setContentsMargins(0, 0, 0, 0)
        key_layout.setSpacing(6)
        self._api_key_edit = QLineEdit(key_container)
        self._api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._api_key_edit.setAccessibleName("API key")
        self._api_key_edit.setClearButtonEnabled(False)
        key_layout.addWidget(self._api_key_edit)
        self._clear_key_check = QCheckBox("Remove saved API key", key_container)
        self._clear_key_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_key_check.setVisible(False)
        key_layout.addWidget(self._clear_key_check)
        self._key_hint = QLabel("", self)
        self._key_hint.setObjectName("Caption")
        self._key_hint.setWordWrap(True)
        key_layout.addWidget(self._key_hint)
        layout.addWidget(self._field("API key", key_container))

        # Model discovery + manual entry
        model_row = QWidget(self)
        model_layout = QHBoxLayout(model_row)
        model_layout.setContentsMargins(0, 0, 0, 0)
        model_layout.setSpacing(8)
        self._model_combo = QComboBox(model_row)
        self._model_combo.setEditable(True)
        self._model_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._model_combo.setMinimumWidth(260)
        self._model_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._model_combo.setAccessibleName("Model")
        model_layout.addWidget(self._model_combo, 1)

        self._refresh_btn = QPushButton("Refresh models", model_row)
        self._refresh_btn.setProperty("variant", "secondary")
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.clicked.connect(self._on_refresh_models)
        model_layout.addWidget(self._refresh_btn, 0)
        layout.addWidget(
            self._field(
                "Model",
                model_row,
                "Type a model name manually or refresh the list from the endpoint.",
            )
        )
        self._models_status = QLabel("", self)
        self._models_status.setObjectName("Caption")
        self._models_status.setWordWrap(True)
        self._models_status.setVisible(False)
        layout.addWidget(self._models_status)

        # Compatibility options (custom endpoints)
        self._extra_headers_edit = QLineEdit(self)
        self._extra_headers_edit.setAccessibleName("Extra headers")
        self._extra_headers_edit.setPlaceholderText('{"Header-Name": "value"}')
        self._extra_headers_wrap = self._field(
            "Extra headers (JSON, optional)",
            self._extra_headers_edit,
            "Additional HTTP headers sent with every request.",
        )
        layout.addWidget(self._extra_headers_wrap)

        # Test connection
        test_row = QWidget(self)
        test_layout = QHBoxLayout(test_row)
        test_layout.setContentsMargins(0, 2, 0, 0)
        test_layout.setSpacing(10)
        self._test_btn = QPushButton("Test connection", test_row)
        self._test_btn.setProperty("variant", "secondary")
        self._test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._test_btn.clicked.connect(self._on_test_connection)
        test_layout.addWidget(self._test_btn, 0)
        self._test_pill = StatusPill(self._theme, "Not tested", "neutral", test_row)
        test_layout.addWidget(self._test_pill, 0)
        test_layout.addStretch(1)
        layout.addWidget(test_row)

        self._test_message = QLabel("", self)
        self._test_message.setObjectName("Caption")
        self._test_message.setWordWrap(True)
        self._test_message.setVisible(False)
        layout.addWidget(self._test_message)

        self._error_label = QLabel("", self)
        self._error_label.setProperty("notice", "error")
        self._error_label.setWordWrap(True)
        self._error_label.setVisible(False)
        layout.addWidget(self._error_label)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        self._cancel_btn = QPushButton("Cancel", self)
        self._cancel_btn.setProperty("variant", "secondary")
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(self._cancel_btn)
        self._save_btn = QPushButton("Save connection", self)
        self._save_btn.setProperty("variant", "primary")
        self._save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_btn.setDefault(True)
        self._save_btn.clicked.connect(self._on_save)
        buttons.addWidget(self._save_btn)
        layout.addLayout(buttons)

    def _field(self, title: str, widget: QWidget, hint: str = "") -> QWidget:
        wrap = QWidget(self)
        box = QVBoxLayout(wrap)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(3)
        label = QLabel(title, wrap)
        label.setObjectName("CaptionStrong")
        box.addWidget(label)
        box.addWidget(widget)
        if hint:
            note = QLabel(hint, wrap)
            note.setObjectName("Caption")
            note.setWordWrap(True)
            box.addWidget(note)
        return wrap

    # -------------------------------------------------------------- initial
    def _fill_initial_values(self) -> None:
        existing = self._existing
        if existing is not None:
            index = self._provider_combo.findData(existing.provider_id)
            if index >= 0:
                self._provider_combo.blockSignals(True)
                self._provider_combo.setCurrentIndex(index)
                self._provider_combo.blockSignals(False)

        self._update_provider_fields()
        spec = self._current_spec()

        if existing is not None:
            self._name_edit.setText(str(existing.name or ""))
            self._base_url_edit.setText(str(existing.base_url or ""))
            self._account_id_edit.setText(str(existing.account_id or ""))
            self._model_combo.setEditText(str(existing.model or ""))
            if existing.has_api_key:
                self._api_key_edit.setPlaceholderText(
                    "Saved key is encrypted — leave blank to keep it"
                )
                self._clear_key_check.setVisible(True)
            else:
                self._api_key_edit.setPlaceholderText(self._key_placeholder(spec))
            extra = (existing.options or {}).get("extra_headers")
            if isinstance(extra, dict) and extra:
                self._extra_headers_edit.setText(json.dumps(extra, ensure_ascii=False))
        else:
            self._api_key_edit.setPlaceholderText(self._key_placeholder(spec))

    # ---------------------------------------------------------------- state
    def _current_spec(self) -> ProviderSpec:
        spec_id = self._provider_combo.currentData()
        for spec in self._specs:
            if spec.id == spec_id:
                return spec
        return self._specs[0]

    def _existing_id(self) -> str | None:
        return str(self._existing.id) if self._existing is not None else None

    @staticmethod
    def _key_placeholder(spec: ProviderSpec) -> str:
        if spec.api_format == "cloudflare":
            return "Workers AI API token"
        if spec.requires_api_key:
            return "Paste API key"
        return "Optional API key (local servers usually need none)"

    def _on_provider_changed(self, _index: int) -> None:
        spec = self._current_spec()
        self._clear_error()
        self._update_provider_fields()
        if self._existing is None:
            self._name_edit.setPlaceholderText(spec.display_name)
            self._api_key_edit.setPlaceholderText(self._key_placeholder(spec))
            self._model_combo.clear()
            self._model_combo.setEditText("")
            self._models_status.setVisible(False)

    def _update_provider_fields(self) -> None:
        spec = self._current_spec()
        self._name_edit.setPlaceholderText(spec.display_name)
        placeholder = (
            spec.base_url_placeholder
            or spec.default_base_url
            or "https://api.example.com/v1"
        )
        self._base_url_edit.setPlaceholderText(placeholder)
        self._account_id_wrap.setVisible(bool(spec.requires_account_id))
        self._extra_headers_wrap.setVisible(bool(spec.supports_compatibility_options))

        if spec.requires_api_key:
            hint = "Required. Stored encrypted with Windows DPAPI; never logged or displayed."
        else:
            hint = "Optional for this provider. Stored encrypted with Windows DPAPI."
        self._key_hint.setText(hint)

        # Suggested models populate the editable dropdown.
        current_text = self._model_combo.currentText().strip()
        self._model_combo.blockSignals(True)
        self._model_combo.clear()
        for model_id in spec.suggested_models:
            self._model_combo.addItem(model_id)
        self._model_combo.setEditText(current_text)
        self._model_combo.blockSignals(False)
        if self._model_combo.lineEdit() is not None:
            self._model_combo.lineEdit().setPlaceholderText(
                spec.model_placeholder or "model-id"
            )

    # ----------------------------------------------------------- validation
    def _current_config(self) -> ConnectionConfig:
        spec = self._current_spec()
        return ConnectionConfig(
            id=self._existing_id() or "",
            name=self._name_edit.text().strip() or spec.display_name,
            category=self._category,
            provider_id=spec.id,
            model=self._model_combo.currentText().strip(),
            base_url=self._base_url_edit.text().strip(),
            account_id=self._account_id_edit.text().strip(),
        )

    def _has_saved_key(self) -> bool:
        return bool(
            self._existing is not None
            and self._existing.has_api_key
            and not self._clear_key_check.isChecked()
        )

    def _validate_endpoint(self, *, require_model: bool) -> str:
        spec = self._current_spec()
        base_url = self._base_url_edit.text().strip()
        if spec.requires_base_url and not base_url and not spec.default_base_url:
            return f"Base URL is required for {spec.display_name}."
        if base_url and not base_url.lower().startswith(("http://", "https://")):
            return "Base URL must start with http:// or https://."
        if spec.requires_account_id and not self._account_id_edit.text().strip():
            return f"Account ID is required for {spec.display_name}."
        entered_key = self._api_key_edit.text().strip()
        if (
            spec.requires_api_key
            and spec.id != "groq"
            and not entered_key
            and not self._has_saved_key()
        ):
            return f"API key is required for {spec.display_name}."
        if require_model and not self._model_combo.currentText().strip():
            return "Choose or enter a model first."
        return ""

    def _parse_extra_headers(self) -> tuple[dict | None, str]:
        spec = self._current_spec()
        if not spec.supports_compatibility_options:
            return None, ""
        raw = self._extra_headers_edit.text().strip()
        if not raw:
            return {}, ""
        try:
            parsed = json.loads(raw)
        except Exception:
            return None, 'Extra headers must be valid JSON, e.g. {"X-Api-Version": "1"}.'
        if not isinstance(parsed, dict):
            return None, "Extra headers must be a JSON object of header names to values."
        cleaned = {str(k): str(v) for k, v in parsed.items()}
        return cleaned, ""

    # ------------------------------------------------------------- feedback
    def _show_error(self, message: str) -> None:
        self._error_label.setText(message)
        self._error_label.setVisible(bool(message))

    def _clear_error(self) -> None:
        self._error_label.setText("")
        self._error_label.setVisible(False)

    def _set_test_message(self, message: str, visible: bool = True) -> None:
        self._test_message.setText(message)
        self._test_message.setVisible(bool(visible and message))

    # ---------------------------------------------------------- async: test
    def _on_test_connection(self) -> None:
        self._clear_error()
        if self._bridge is None or not self._bridge.has_ai_service():
            self._show_error("AI connection management is not available.")
            return
        error = self._validate_endpoint(require_model=True)
        if error:
            self._show_error(error)
            return

        config = self._current_config()
        key = self._api_key_edit.text().strip()
        self._expecting_test = True
        self._pending_test_id = None
        self._test_btn.setEnabled(False)
        self._test_btn.setText("Testing…")
        self._test_pill.set_status("Testing…", "info")
        self._test_pill.setToolTip("Contacting the provider…")
        self._set_test_message("Contacting the provider…")
        self._last_result = None
        self._pending_test_id = self._bridge.start_ai_connection_test(
            config,
            api_key=key,
            existing_connection_id=(
                None if (key or not self._has_saved_key()) else self._existing_id()
            ),
            timeout=10.0,
        )

    def _on_test_finished(self, req_id: str, result: ConnectionTestResult) -> None:
        if not self._expecting_test:
            return
        if req_id != self._pending_test_id:
            return
        self._expecting_test = False
        self._pending_test_id = None
        self._last_result = result
        self._test_btn.setEnabled(True)
        self._test_btn.setText("Test connection")
        label, tone = _RESULT_PRESENTATION.get(
            str(result.status or "").lower(),
            ("Error", "error"),
        )
        if result.ok:
            label, tone = "Connected", "success"
        self._test_pill.set_status(label, tone)
        self._test_pill.setToolTip(result.message or label)
        message = str(result.message or label)
        if result.latency_ms is not None:
            message = f"{message} ({result.latency_ms:.0f} ms)"
        self._set_test_message(message)
        if result.ok:
            self._show_error("")
        else:
            self._show_error(result.message or "Connection test failed.")

    # -------------------------------------------------------- async: models
    def _on_refresh_models(self) -> None:
        self._clear_error()
        if self._bridge is None or not self._bridge.has_ai_service():
            self._show_error("AI connection management is not available.")
            return
        error = self._validate_endpoint(require_model=False)
        if error:
            self._show_error(error)
            return

        config = self._current_config()
        key = self._api_key_edit.text().strip()
        self._expecting_models = True
        self._pending_models_id = None
        self._refresh_btn.setEnabled(False)
        self._refresh_btn.setText("Loading…")
        self._models_status.setText("Loading models from the endpoint…")
        self._models_status.setVisible(True)
        self._pending_models_id = self._bridge.start_ai_model_discovery(
            config,
            api_key=key,
            existing_connection_id=(
                None if (key or not self._has_saved_key()) else self._existing_id()
            ),
            timeout=10.0,
        )

    def _on_models_discovered(
        self, req_id: str, models: list[ModelInfo], error_message: str
    ) -> None:
        if not self._expecting_models:
            return
        if req_id != self._pending_models_id:
            return
        self._expecting_models = False
        self._pending_models_id = None
        self._refresh_btn.setEnabled(True)
        self._refresh_btn.setText("Refresh models")
        if error_message:
            self._models_status.setText(f"Model discovery failed: {error_message}")
            self._models_status.setVisible(True)
            return
        items = list(models or [])
        if not items:
            self._models_status.setText(
                "No models were returned. Enter the model name manually."
            )
            self._models_status.setVisible(True)
            return
        current = self._model_combo.currentText().strip()
        self._model_combo.blockSignals(True)
        self._model_combo.clear()
        for model in items:
            model_id = str(model.id)
            if not model_id:
                continue
            self._model_combo.addItem(model_id)
            label = model.display_name()
            if label and label != model_id:
                index = self._model_combo.count() - 1
                self._model_combo.setItemData(index, label, Qt.ItemDataRole.ToolTipRole)
        if current:
            self._model_combo.setEditText(current)
        elif self._model_combo.count():
            self._model_combo.setCurrentIndex(0)
        self._model_combo.blockSignals(False)
        self._models_status.setText(f"Found {len(items)} model(s). Pick one or keep typing.")
        self._models_status.setVisible(True)

    # ----------------------------------------------------------------- save
    def _on_save(self) -> None:
        self._clear_error()
        error = self._validate_endpoint(require_model=True)
        if error:
            self._show_error(error)
            return
        extra_headers, headers_error = self._parse_extra_headers()
        if headers_error:
            self._show_error(headers_error)
            return

        spec = self._current_spec()
        typed_key = self._api_key_edit.text().strip()
        clear_key = bool(
            self._existing is not None
            and self._clear_key_check.isChecked()
            and not typed_key
        )

        options: dict = {}
        if self._existing is not None:
            options.update(dict(self._existing.options or {}))
        if spec.supports_compatibility_options:
            if extra_headers:
                options["extra_headers"] = extra_headers
            else:
                options.pop("extra_headers", None)

        self._values = {
            "name": self._name_edit.text().strip() or spec.display_name,
            "provider_id": spec.id,
            "category": self._category,
            "model": self._model_combo.currentText().strip(),
            "base_url": self._base_url_edit.text().strip(),
            "account_id": self._account_id_edit.text().strip(),
            "api_key": typed_key,
            "clear_api_key": clear_key,
            "options": options,
        }
        self.accept()

    # ------------------------------------------------------------ accessors
    def values(self) -> dict | None:
        return dict(self._values) if self._values is not None else None

    def name_edit(self) -> QLineEdit:
        return self._name_edit

    def provider_combo(self) -> QComboBox:
        return self._provider_combo

    def base_url_edit(self) -> QLineEdit:
        return self._base_url_edit

    def account_id_edit(self) -> QLineEdit:
        return self._account_id_edit

    def api_key_edit(self) -> QLineEdit:
        return self._api_key_edit

    def model_combo(self) -> QComboBox:
        return self._model_combo

    def refresh_button(self) -> QPushButton:
        return self._refresh_btn

    def test_button(self) -> QPushButton:
        return self._test_btn

    def save_button(self) -> QPushButton:
        return self._save_btn

    def test_pill(self) -> StatusPill:
        return self._test_pill

    def error_text(self) -> str:
        return self._error_label.text()

    def models_status_text(self) -> str:
        return self._models_status.text()

    def test_message_text(self) -> str:
        return self._test_message.text()

    def clear_key_checkbox(self) -> QCheckBox:
        return self._clear_key_check

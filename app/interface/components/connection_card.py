"""Saved AI connection card for the Settings -> AI page."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..themes.manager import ThemeManager
from .status_pill import StatusPill

# last_status -> (pill label, pill tone)
STATUS_PRESENTATION: dict[str, tuple[str, str]] = {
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


def status_presentation(last_status: str) -> tuple[str, str]:
    """Return (label, tone) for a persisted connection test status."""
    key = (last_status or "").strip().lower()
    if not key:
        return "Not tested", "neutral"
    return STATUS_PRESENTATION.get(key, ("Error", "error"))


class ConnectionCard(QFrame):
    """Card showing one saved AI connection with Edit / Test / Activate / Delete."""

    edit_requested = Signal(str)
    test_requested = Signal(str)
    activate_requested = Signal(str)
    delete_requested = Signal(str)

    def __init__(
        self,
        theme: ThemeManager,
        connection,
        *,
        provider_label: str = "",
        active: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._connection = connection
        self._active = bool(active)
        self.setProperty("card", "true")
        self.setObjectName("ConnectionCard")

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)

        self._name_label = QLabel(str(getattr(connection, "name", "") or "Unnamed connection"), self)
        self._name_label.setObjectName("RowTitle")
        self._name_label.setWordWrap(True)
        top.addWidget(self._name_label, 0)

        self._active_pill = StatusPill(theme, "Active", "accent", self)
        self._active_pill.setVisible(self._active)
        top.addWidget(self._active_pill, 0)

        label, tone = status_presentation(getattr(connection, "last_status", ""))
        self._status_pill = StatusPill(theme, label, tone, self)
        self._status_pill.setToolTip(str(getattr(connection, "last_status_message", "") or label))
        top.addWidget(self._status_pill, 0)
        top.addStretch(1)
        root.addLayout(top)

        provider_text = provider_label or str(getattr(connection, "provider_id", "") or "")
        model_text = str(getattr(connection, "model", "") or "").strip() or "No model set"
        detail = f"{provider_text} ? {model_text}"
        base_url = str(getattr(connection, "base_url", "") or "").strip()
        if base_url:
            detail = f"{detail} ? {base_url}"
        self._detail_label = QLabel(detail, self)
        self._detail_label.setObjectName("Caption")
        self._detail_label.setWordWrap(True)
        root.addWidget(self._detail_label)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)

        self._edit_btn = self._button("Edit", "secondary")
        self._edit_btn.clicked.connect(self._emit_edit)
        actions.addWidget(self._edit_btn)

        self._test_btn = self._button("Test", "secondary")
        self._test_btn.clicked.connect(self._emit_test)
        actions.addWidget(self._test_btn)

        self._activate_btn = self._button("Active" if self._active else "Activate", "primary")
        self._activate_btn.setEnabled(not self._active)
        self._activate_btn.clicked.connect(self._emit_activate)
        actions.addWidget(self._activate_btn)

        self._delete_btn = self._button("Delete", "danger")
        self._delete_btn.clicked.connect(self._emit_delete)
        actions.addWidget(self._delete_btn)

        root.addLayout(actions)

    def _button(self, text: str, variant: str) -> QPushButton:
        btn = QPushButton(text, self)
        btn.setProperty("variant", variant)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    # --------------------------------------------------------------- accessors
    def connection_id(self) -> str:
        return str(getattr(self._connection, "id", ""))

    def connection(self):
        return self._connection

    def is_active(self) -> bool:
        return self._active

    def status_text(self) -> str:
        return self._status_pill.text()

    def edit_button(self) -> QPushButton:
        return self._edit_btn

    def test_button(self) -> QPushButton:
        return self._test_btn

    def activate_button(self) -> QPushButton:
        return self._activate_btn

    def delete_button(self) -> QPushButton:
        return self._delete_btn

    def set_testing(self, testing: bool = True) -> None:
        self._test_btn.setEnabled(not testing)
        self._test_btn.setText("Testing..." if testing else "Test")
        if testing:
            self._status_pill.set_status("Testing...", "warning")

    # ----------------------------------------------------------------- signals
    def _emit_edit(self) -> None:
        self.edit_requested.emit(self.connection_id())

    def _emit_test(self) -> None:
        self.test_requested.emit(self.connection_id())

    def _emit_activate(self) -> None:
        self.activate_requested.emit(self.connection_id())

    def _emit_delete(self) -> None:
        self.delete_requested.emit(self.connection_id())

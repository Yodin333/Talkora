"""Rounded status pill with a colored dot and short label."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from ..style_utils import repolish
from ..themes.manager import ThemeManager

_TONE_COLOR_ATTR = {
    "neutral": "text_muted",
    "accent": "accent",
    "info": "info",
    "success": "success",
    "warning": "warning",
    "error": "error",
}


class StatusPill(QFrame):
    """Compact status indicator: ``● Text``."""

    def __init__(
        self,
        theme: ThemeManager,
        text: str = "",
        tone: str = "neutral",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._text = text
        self._tone = tone

        self.setObjectName("StatusPill")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 5, 11, 5)
        layout.setSpacing(6)

        self._dot = QLabel(self)
        self._dot.setFixedSize(8, 8)
        self._dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._label = QLabel(self)
        self._label.setObjectName("StatusPillLabel")

        layout.addWidget(self._dot, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.set_status(text, tone)
        # Bound method so Qt auto-disconnects if this pill is deleted.
        theme.theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _mode: str) -> None:
        self._apply_theme()

    def text(self) -> str:
        return self._text

    def tone(self) -> str:
        return self._tone

    def set_status(self, text: str, tone: str = "neutral") -> None:
        self._text = text
        self._tone = tone
        self._label.setText(text)
        self._label.setVisible(bool(text))
        self._dot.setVisible(bool(text))
        self.setProperty("tone", tone)
        repolish(self)
        self._apply_theme()

    def set_status_text(self, text: str) -> None:
        """Update only the text, keeping the current tone."""
        self._text = text
        self._label.setText(text)
        self._label.setVisible(bool(text))
        self._dot.setVisible(bool(text))
        repolish(self)

    def _apply_theme(self) -> None:
        palette = self._theme.palette
        attr = _TONE_COLOR_ATTR.get(self._tone, "text_muted")
        self._dot.setStyleSheet(
            f"background-color: {getattr(palette, attr)}; border-radius: 4px; border: none;"
        )
        repolish(self)

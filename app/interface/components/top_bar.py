"""Top bar: page title/subtitle, preview status pill and theme toggle."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..icons import apply_button_icon
from ..themes.manager import ThemeManager
from .status_pill import StatusPill


class TopBar(QWidget):
    theme_toggle_requested = Signal()

    def __init__(self, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme

        self.setObjectName("TopBar")
        self.setFixedHeight(72)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(28, 12, 22, 12)
        layout.setSpacing(12)

        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(1)
        self._title = QLabel("Chat", self)
        self._title.setObjectName("PageTitle")
        self._subtitle = QLabel("", self)
        self._subtitle.setObjectName("PageSubtitle")
        titles.addWidget(self._title)
        titles.addWidget(self._subtitle)
        layout.addLayout(titles)

        layout.addStretch(1)

        self._status = StatusPill(theme, "UI preview · mock data", "neutral", self)
        layout.addWidget(self._status, 0, Qt.AlignmentFlag.AlignVCenter)

        self._theme_btn = QPushButton(self)
        self._theme_btn.setProperty("variant", "icon")
        self._theme_btn.setFixedSize(36, 36)
        self._theme_btn.setIconSize(QSize(18, 18))
        self._theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_btn.clicked.connect(self.theme_toggle_requested)
        layout.addWidget(self._theme_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        theme.theme_changed.connect(self._on_theme_changed)
        self._update_theme_button()

    def set_page(self, title: str, subtitle: str = "") -> None:
        self._title.setText(title)
        self._subtitle.setText(subtitle)

    def set_status(self, text: str, tone: str = "neutral") -> None:
        self._status.set_status(text, tone)

    def theme_button(self) -> QPushButton:
        return self._theme_btn

    def _update_theme_button(self) -> None:
        if self._theme.mode == "dark":
            apply_button_icon(self._theme_btn, "sun", "secondary", self._theme, 18)
            self._theme_btn.setToolTip("Switch to light theme")
        else:
            apply_button_icon(self._theme_btn, "moon", "secondary", self._theme, 18)
            self._theme_btn.setToolTip("Switch to dark theme")

    def _on_theme_changed(self, _mode: str) -> None:
        self._update_theme_button()

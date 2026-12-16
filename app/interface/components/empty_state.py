"""Centered empty-state placeholder with optional action button."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..icons import render_icon
from ..themes.manager import ThemeManager


class EmptyState(QWidget):
    action_clicked = Signal()

    def __init__(
        self,
        theme: ThemeManager,
        icon_name: str,
        title: str,
        description: str,
        action_text: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._icon_name = icon_name

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 32, 24, 24)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._icon = QLabel(self)
        self._icon.setObjectName("EmptyIcon")
        self._icon.setFixedSize(64, 64)
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignHCenter)

        self._title = QLabel(title, self)
        self._title.setObjectName("EmptyTitle")
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setWordWrap(True)
        layout.addWidget(self._title, 0, Qt.AlignmentFlag.AlignHCenter)

        # Wrapped inside a stretch row (no alignment flag on the label itself) so
        # Qt gives the label the full height for its wrapped lines.
        desc_row = QHBoxLayout()
        desc_row.setContentsMargins(0, 0, 0, 0)
        desc_row.addStretch(1)
        self._description = QLabel(description, self)
        self._description.setObjectName("EmptyDescription")
        self._description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._description.setWordWrap(True)
        self._description.setFixedWidth(440)
        desc_row.addWidget(self._description)
        desc_row.addStretch(1)
        layout.addLayout(desc_row)

        self._action: QPushButton | None = None
        if action_text:
            self._action = QPushButton(action_text, self)
            self._action.setProperty("variant", "primary")
            self._action.setCursor(Qt.CursorShape.PointingHandCursor)
            self._action.clicked.connect(self.action_clicked)
            layout.addSpacing(6)
            layout.addWidget(self._action, 0, Qt.AlignmentFlag.AlignHCenter)

        self._update_icon()
        # Bound method so Qt auto-disconnects if this widget is deleted.
        theme.theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _mode: str) -> None:
        self._update_icon()

    def _update_icon(self) -> None:
        self._icon.setPixmap(render_icon(self._icon_name, self._theme.palette.accent, 28))

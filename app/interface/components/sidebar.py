"""Left navigation sidebar: brand, New conversation, workspace pages."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..icons import apply_button_icon
from ..themes.manager import ThemeManager
from ..themes.tokens import SIDEBAR_WIDTH
from .brand_mark import BrandMark
from .nav_item import NavItem
from .status_pill import StatusPill


class Sidebar(QWidget):
    page_selected = Signal(str)
    new_conversation_requested = Signal()

    NAV_ITEMS: tuple[tuple[str, str, str], ...] = (
        ("chat", "Chat", "chat"),
        ("voice", "Voice mode", "audio-lines"),
        ("translation", "Translation", "languages"),
        ("history", "Chat history", "history"),
        ("memory", "Memory", "bookmark"),
        ("activity", "Activity", "activity"),
        ("settings", "Settings", "settings"),
    )

    def __init__(self, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._buttons: dict[str, NavItem] = {}

        self.setObjectName("Sidebar")
        self.setFixedWidth(SIDEBAR_WIDTH)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 18, 14, 14)
        layout.setSpacing(6)

        # Brand row
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 0, 0, 0)
        brand_row.setSpacing(10)
        self._brand_mark = BrandMark(theme.palette, 36, self)
        brand_row.addWidget(self._brand_mark)

        brand_text = QVBoxLayout()
        brand_text.setContentsMargins(0, 0, 0, 0)
        brand_text.setSpacing(0)
        name = QLabel("Personal AI", self)
        name.setObjectName("BrandName")
        sub = QLabel("Voice assistant", self)
        sub.setObjectName("BrandSub")
        brand_text.addWidget(name)
        brand_text.addWidget(sub)
        brand_row.addLayout(brand_text)
        brand_row.addStretch(1)
        layout.addLayout(brand_row)
        layout.addSpacing(12)

        # New conversation
        self._new_btn = QPushButton("New conversation", self)
        self._new_btn.setProperty("variant", "primary")
        self._new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_btn.setToolTip("Start a new conversation (Ctrl+N)")
        self._new_btn.setMinimumHeight(40)
        self._new_btn.clicked.connect(self.new_conversation_requested)
        apply_button_icon(self._new_btn, "plus", "on_accent", theme, 16)
        layout.addWidget(self._new_btn)
        layout.addSpacing(12)

        section = QLabel("WORKSPACE", self)
        section.setObjectName("NavSection")
        section.setContentsMargins(6, 0, 0, 2)
        layout.addWidget(section)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for key, label, icon_name in self.NAV_ITEMS:
            btn = NavItem(theme, label, icon_name, "nav", 18, self)
            btn.clicked.connect(lambda _checked=False, k=key: self.page_selected.emit(k))
            self._group.addButton(btn)
            self._buttons[key] = btn
            layout.addWidget(btn)

        layout.addStretch(1)

        # Footer info card
        info = QFrame(self)
        info.setProperty("card", "flat")
        info_layout = QVBoxLayout(info)
        info_layout.setContentsMargins(12, 10, 12, 10)
        info_layout.setSpacing(6)
        info_layout.addWidget(StatusPill(theme, "Local voice · Groq AI", "accent", info))
        note = QLabel(
            "Speech and offline translation stay on this device. AI replies use Groq.",
            info,
        )
        note.setObjectName("Caption")
        note.setWordWrap(True)
        info_layout.addWidget(note)
        layout.addWidget(info)
        layout.addSpacing(4)

        version = QLabel("v0.1.0 · Stage 3.5 offline translation", self)
        version.setObjectName("BrandSub")
        version.setContentsMargins(4, 0, 0, 0)
        layout.addWidget(version)

        theme.theme_changed.connect(self._on_theme_changed)

    # ------------------------------------------------------------------ API
    def set_active(self, key: str) -> None:
        for page_key, btn in self._buttons.items():
            active = page_key == key
            btn.setChecked(active)
            btn.set_active_style(active)

    def button_for(self, key: str) -> NavItem:
        return self._buttons[key]

    # -------------------------------------------------------------- internal
    def _on_theme_changed(self, _mode: str) -> None:
        self._brand_mark.set_palette(self._theme.palette)
        for btn in self._buttons.values():
            btn.set_active_style(btn.isChecked())
        apply_button_icon(self._new_btn, "plus", "on_accent", self._theme, 16)

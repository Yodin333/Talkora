"""Chat message bubble with avatar, timestamp, copy and retry actions."""

from __future__ import annotations

import unicodedata

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..icons import apply_button_icon
from ..themes.manager import ThemeManager


class MessageBubble(QWidget):
    """One chat message (role is ``"user"`` or ``"assistant"``)."""

    retry_requested = Signal()

    def __init__(
        self,
        theme: ThemeManager,
        role: str,
        content: str,
        timestamp: str,
        show_retry: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if role not in ("user", "assistant"):
            raise ValueError(f"Unknown role: {role!r}")
        self._theme = theme
        self._role = role
        self._content = content
        self._copied = False

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        avatar = QLabel("AI" if role == "assistant" else "You", self)
        avatar.setObjectName("Avatar")
        avatar.setProperty("role", role)
        avatar.setFixedSize(30, 30)
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)

        bubble = QFrame(self)
        bubble.setObjectName("MessageBubble")
        bubble.setProperty("role", role)
        bubble.setMaximumWidth(580)
        bubble_layout = QVBoxLayout(bubble)
        bubble_layout.setContentsMargins(14, 10, 12, 8)
        bubble_layout.setSpacing(6)

        self._text = QLabel(content, bubble)
        self._text.setObjectName("MessageText")
        self._text.setWordWrap(True)
        self._text.setTextFormat(Qt.TextFormat.PlainText)
        self._text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._apply_width_hint(content)
        bubble_layout.addWidget(self._text)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(2)
        self._time = QLabel(timestamp, bubble)
        self._time.setObjectName("MessageTime")
        footer.addWidget(self._time)
        footer.addStretch(1)

        self._copy_btn = QPushButton(bubble)
        self._copy_btn.setProperty("variant", "icon")
        self._copy_btn.setFixedSize(26, 26)
        self._copy_btn.setIconSize(QSize(15, 15))
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_btn.setToolTip("Copy message")
        self._copy_btn.clicked.connect(self._copy)
        footer.addWidget(self._copy_btn)

        self._retry_btn = QPushButton(bubble)
        self._retry_btn.setProperty("variant", "icon")
        self._retry_btn.setFixedSize(26, 26)
        self._retry_btn.setIconSize(QSize(15, 15))
        self._retry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._retry_btn.setToolTip("Retry response")
        self._retry_btn.clicked.connect(self.retry_requested)
        self._retry_btn.setVisible(show_retry)
        footer.addWidget(self._retry_btn)

        bubble_layout.addLayout(footer)

        if role == "assistant":
            root.addWidget(avatar, 0, Qt.AlignmentFlag.AlignTop)
            root.addWidget(bubble, 0)
            root.addStretch(1)
        else:
            root.addStretch(1)
            root.addWidget(bubble, 0)
            root.addWidget(avatar, 0, Qt.AlignmentFlag.AlignTop)

        self._copy_timer = QTimer(self)
        self._copy_timer.setSingleShot(True)
        self._copy_timer.setInterval(1400)
        self._copy_timer.timeout.connect(self._reset_copy_state)

        self._refresh_icons()
        # Bound method (not a lambda) so Qt auto-disconnects when the bubble is deleted.
        theme.theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _mode: str) -> None:
        self._refresh_icons()

    # ------------------------------------------------------------------ API
    def role(self) -> str:
        return self._role

    def content(self) -> str:
        return self._content

    def set_content(self, text: str) -> None:
        self._content = text
        self._text.setText(text)
        self._apply_width_hint(text)

    def _apply_width_hint(self, text: str) -> None:
        """Keep short replies compact while giving longer ones room to breathe.

        Counts wide CJK characters as two columns so Japanese/Nepali lines get
        a comfortable bubble width instead of wrapping into a narrow column.
        """
        visual_length = sum(
            2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
            for ch in text
        )
        if visual_length > 80:
            self._text.setMinimumWidth(440)
        elif visual_length > 30:
            self._text.setMinimumWidth(300)
        else:
            self._text.setMinimumWidth(0)

    def set_retry_visible(self, visible: bool) -> None:
        self._retry_btn.setVisible(visible)

    def set_timestamp(self, text: str) -> None:
        self._time.setText(text)

    # -------------------------------------------------------------- actions
    def _copy(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._content)
        self._copied = True
        self._copy_btn.setToolTip("Copied!")
        self._refresh_icons()
        self._copy_timer.start()

    def _reset_copy_state(self) -> None:
        self._copied = False
        self._copy_btn.setToolTip("Copy message")
        self._refresh_icons()

    def _refresh_icons(self) -> None:
        if self._copied:
            apply_button_icon(self._copy_btn, "check", "success", self._theme, 15)
        else:
            apply_button_icon(self._copy_btn, "copy", "secondary", self._theme, 15)
        apply_button_icon(self._retry_btn, "retry", "secondary", self._theme, 15)

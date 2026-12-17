"""Message composer: auto-focused input, mic, voice mode, reply mode, send and stop.

Besides opening Voice mode, typed messages can be answered either as text only
(default) or as text + spoken voice using the reply-mode toggle.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QTextEdit, QVBoxLayout, QWidget

from ..icons import apply_button_icon
from ..style_utils import repolish
from ..themes.manager import ThemeManager


class _ComposerInput(QTextEdit):
    """Enter sends, Shift+Enter inserts a newline."""

    submitted = Signal()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.submitted.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class ChatComposer(QFrame):
    send_requested = Signal(str)
    stop_requested = Signal()
    voice_mode_requested = Signal()
    speak_replies_changed = Signal(bool)

    def __init__(self, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._busy = False

        self.setObjectName("Composer")
        self.setProperty("focused", False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 12, 10)
        layout.setSpacing(6)

        self._input = _ComposerInput(self)
        self._input.setObjectName("ComposerInput")
        self._input.setPlaceholderText("Message Personal AI…  (Enter to send, Shift+Enter for a new line)")
        self._input.setFixedHeight(46)
        self._input.setTabChangesFocus(True)
        self._input.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._input.installEventFilter(self)
        self._input.textChanged.connect(self._update_send_enabled)
        self._input.submitted.connect(self._submit)
        layout.addWidget(self._input)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        self._mic_btn = QPushButton(self)
        self._mic_btn.setProperty("variant", "icon")
        self._mic_btn.setFixedSize(34, 34)
        self._mic_btn.setIconSize(QSize(18, 18))
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.setToolTip("Microphone — opens Voice mode")
        self._mic_btn.clicked.connect(self.voice_mode_requested)
        apply_button_icon(self._mic_btn, "mic", "secondary", theme, 18)
        row.addWidget(self._mic_btn)

        self._voice_btn = QPushButton("Voice mode", self)
        self._voice_btn.setProperty("variant", "secondary")
        self._voice_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._voice_btn.setToolTip("Switch to the dedicated voice screen")
        self._voice_btn.setIconSize(QSize(16, 16))
        self._voice_btn.clicked.connect(self.voice_mode_requested)
        apply_button_icon(self._voice_btn, "audio-lines", "secondary", theme, 16)
        row.addWidget(self._voice_btn)

        # Reply mode for typed messages: text only (default) or text + spoken voice.
        self._speak_btn = QPushButton("Text only", self)
        self._speak_btn.setProperty("variant", "secondary")
        self._speak_btn.setCheckable(True)
        self._speak_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._speak_btn.setIconSize(QSize(16, 16))
        self._speak_btn.setAccessibleName("Speak replies aloud")
        self._speak_btn.toggled.connect(self._on_speak_toggled)
        self._configure_speak_button(False)
        row.addWidget(self._speak_btn)

        row.addStretch(1)

        self._stop_btn = QPushButton("Stop", self)
        self._stop_btn.setProperty("variant", "secondary")
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._stop_btn.setToolTip("Stop the current reply or speech")
        self._stop_btn.setIconSize(QSize(14, 14))
        self._stop_btn.clicked.connect(self.stop_requested)
        apply_button_icon(self._stop_btn, "stop", "error", theme, 14)
        self._stop_btn.setVisible(False)
        row.addWidget(self._stop_btn)

        self._send_btn = QPushButton("Send", self)
        self._send_btn.setProperty("variant", "primary")
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send_btn.setToolTip("Send message (Enter)")
        self._send_btn.setIconSize(QSize(15, 15))
        self._send_btn.clicked.connect(self._submit)
        apply_button_icon(self._send_btn, "send", "on_accent", theme, 15)
        row.addWidget(self._send_btn)

        layout.addLayout(row)
        self._update_send_enabled()

    # ------------------------------------------------------------------ API
    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._stop_btn.setVisible(busy)
        self._send_btn.setVisible(not busy)
        # The reply mode is captured when a message is sent.
        self._speak_btn.setEnabled(not busy)
        self._update_send_enabled()

    def is_busy(self) -> bool:
        return self._busy

    def speak_replies(self) -> bool:
        """True when typed replies should also be spoken aloud."""
        return self._speak_btn.isChecked()

    def speak_button(self) -> QPushButton:
        return self._speak_btn

    def text(self) -> str:
        return self._input.toPlainText()

    def clear(self) -> None:
        self._input.clear()

    def focus_input(self) -> None:
        self._input.setFocus(Qt.FocusReason.OtherFocusReason)

    def start_stop_button(self) -> QPushButton:
        return self._stop_btn

    def send_button(self) -> QPushButton:
        return self._send_btn

    # -------------------------------------------------------------- internal
    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self._input:
            if event.type() == QEvent.Type.FocusIn:
                self.setProperty("focused", True)
                repolish(self)
            elif event.type() == QEvent.Type.FocusOut:
                self.setProperty("focused", False)
                repolish(self)
        return super().eventFilter(watched, event)

    def _on_speak_toggled(self, checked: bool) -> None:
        self._configure_speak_button(checked)
        self.speak_replies_changed.emit(checked)

    def _configure_speak_button(self, checked: bool) -> None:
        if checked:
            self._speak_btn.setText("Text + voice")
            self._speak_btn.setToolTip("Replies are shown as text and spoken aloud. Click for text only.")
            self._speak_btn.setAccessibleDescription("Replies are shown as text and spoken aloud.")
        else:
            self._speak_btn.setText("Text only")
            self._speak_btn.setToolTip("Replies are text only. Click to also hear them spoken aloud.")
            self._speak_btn.setAccessibleDescription("Replies are shown as text only.")
        apply_button_icon(
            self._speak_btn,
            "volume-2" if checked else "volume-x",
            "accent" if checked else "secondary",
            self._theme,
            16,
        )

    def _update_send_enabled(self) -> None:
        has_text = bool(self._input.toPlainText().strip())
        self._send_btn.setEnabled(has_text and not self._busy)

    def _submit(self) -> None:
        if self._busy:
            return
        text = self._input.toPlainText().strip()
        if not text:
            return
        self.send_requested.emit(text)

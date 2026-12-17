"""Voice mode page: live assistant state, waveform and voice controls.

The page contains no audio or AI logic: it renders state events forwarded by
the ``EngineBridge`` and emits signals for user actions (stop, mute, retry,
switch to chat). The microphone is opened by the engine while this page is
active.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..components.status_pill import StatusPill
from ..components.waveform import VOICE_STATES, Waveform
from ..icons import apply_button_icon
from ..themes.manager import ThemeManager

_STOP_ENABLED_STATES = ("thinking", "generating_speech", "speaking")
_RETRY_VISIBLE_STATES = ("error", "offline")


class VoicePage(QWidget):
    chat_requested = Signal()
    stop_requested = Signal()
    restart_requested = Signal()
    mute_changed = Signal(bool)

    def __init__(self, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._state = "idle"
        self._muted = False

        self._build_ui()
        self.set_state("idle")
        theme.theme_changed.connect(self._on_theme_changed)

        self._mute_shortcut = QShortcut(QKeySequence("Ctrl+M"), self)
        self._mute_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._mute_shortcut.activated.connect(self._toggle_mute)

    # ------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 18, 28, 18)
        layout.setSpacing(12)

        # Info chips row
        chips = QHBoxLayout()
        chips.setSpacing(8)
        self._chip_input = self._make_chip("Input · Auto-detect (日本語 / English / नेपाली)", "neutral")
        self._chip_output = self._make_chip("Output · 日本語 (default)", "accent")
        self._chip_voice = self._make_chip("Voice · Kokoro jf_alpha · 1.0×", "neutral")
        chips.addWidget(self._chip_input)
        chips.addWidget(self._chip_output)
        chips.addWidget(self._chip_voice)
        chips.addStretch(1)
        layout.addLayout(chips)

        # Voice stage card
        stage = QFrame(self)
        stage.setProperty("card", "true")
        stage_layout = QVBoxLayout(stage)
        stage_layout.setContentsMargins(28, 22, 28, 22)
        stage_layout.setSpacing(8)

        pill_row = QHBoxLayout()
        pill_row.addStretch(1)
        self._state_pill = StatusPill(self._theme, "Idle", "neutral", stage)
        pill_row.addWidget(self._state_pill)
        pill_row.addStretch(1)
        stage_layout.addLayout(pill_row)

        self._waveform = Waveform(self._theme, "idle", stage)
        self._waveform.setMinimumHeight(150)
        self._waveform.setFixedHeight(170)
        stage_layout.addWidget(self._waveform)

        self._title = QLabel("Ready when you are", stage)
        self._title.setObjectName("StateTitle")
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setWordWrap(True)
        stage_layout.addWidget(self._title)

        # Stretch row without an alignment flag on the label itself, so wrapped
        # multi-line descriptions get their full height from the layout.
        desc_row = QHBoxLayout()
        desc_row.setContentsMargins(0, 0, 0, 0)
        desc_row.addStretch(1)
        self._description = QLabel("", stage)
        self._description.setObjectName("Muted")
        self._description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._description.setWordWrap(True)
        self._description.setFixedWidth(560)
        desc_row.addWidget(self._description)
        desc_row.addStretch(1)
        stage_layout.addLayout(desc_row)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)
        meta_row.addStretch(1)
        self._meta_language = QLabel("Current language · 日本語 (Japanese)", stage)
        self._meta_language.setObjectName("Caption")
        dot1 = QLabel("•", stage)
        dot1.setObjectName("Caption")
        self._meta_voice = QLabel("Current voice · Kokoro jf_alpha · speed 1.0×", stage)
        self._meta_voice.setObjectName("Caption")
        meta_row.addWidget(self._meta_language)
        meta_row.addWidget(dot1)
        meta_row.addWidget(self._meta_voice)
        meta_row.addStretch(1)
        stage_layout.addSpacing(2)
        stage_layout.addLayout(meta_row)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addStretch(1)

        self._mute_btn = QPushButton("Mute microphone", stage)
        self._mute_btn.setProperty("variant", "secondary")
        self._mute_btn.setCheckable(True)
        self._mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mute_btn.setToolTip("Mute the microphone (Ctrl+M)")
        self._mute_btn.setIconSize(QSize(16, 16))
        self._mute_btn.toggled.connect(self._on_mute_toggled)
        apply_button_icon(self._mute_btn, "mic", "secondary", self._theme, 16)
        controls.addWidget(self._mute_btn)

        self._stop_btn = QPushButton("Stop speaking", stage)
        self._stop_btn.setProperty("variant", "secondary")
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._stop_btn.setToolTip("Stop the current reply or spoken response")
        self._stop_btn.setIconSize(QSize(14, 14))
        self._stop_btn.clicked.connect(self.stop_requested)
        apply_button_icon(self._stop_btn, "stop", "error", self._theme, 14)
        controls.addWidget(self._stop_btn)

        self._retry_btn = QPushButton("Try again", stage)
        self._retry_btn.setProperty("variant", "primary")
        self._retry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._retry_btn.setToolTip("Restart the voice session and try again")
        self._retry_btn.setIconSize(QSize(15, 15))
        self._retry_btn.clicked.connect(self.restart_requested)
        apply_button_icon(self._retry_btn, "retry", "on_accent", self._theme, 15)
        self._retry_btn.setVisible(False)
        controls.addWidget(self._retry_btn)

        self._chat_btn = QPushButton("Switch to chat", stage)
        self._chat_btn.setProperty("variant", "ghost")
        self._chat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_btn.setIconSize(QSize(16, 16))
        self._chat_btn.clicked.connect(self.chat_requested)
        apply_button_icon(self._chat_btn, "chat", "secondary", self._theme, 16)
        controls.addWidget(self._chat_btn)
        controls.addStretch(1)

        stage_layout.addSpacing(8)
        stage_layout.addLayout(controls)
        layout.addWidget(stage, 1)

    @staticmethod
    def _make_chip(text: str, tone: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("chip", tone)
        return label

    # ------------------------------------------------------------ public API
    @property
    def state(self) -> str:
        return self._state

    def set_state(self, key: str, detail: str = "") -> None:
        """Render an engine state. ``detail`` (e.g. an error message) replaces the generic description."""
        if key not in VOICE_STATES:
            raise ValueError(f"Unknown voice state: {key!r}")
        self._state = key
        info = VOICE_STATES[key]

        self._waveform.set_state(key)
        self._state_pill.set_status(info["label"], info["tone"])
        self._title.setText(info["title"])
        self._description.setText(detail or info["description"])
        self._stop_btn.setEnabled(key in _STOP_ENABLED_STATES)
        self._retry_btn.setVisible(key in _RETRY_VISIBLE_STATES)

    def is_muted(self) -> bool:
        return self._muted

    def is_waveform_animating(self) -> bool:
        return self._waveform.is_animating()

    def waveform(self) -> Waveform:
        return self._waveform

    # -------------------------------------------------------------- internals
    def _toggle_mute(self) -> None:
        self._mute_btn.toggle()

    def _on_mute_toggled(self, checked: bool) -> None:
        self._muted = checked
        self._mute_btn.setText("Microphone muted" if checked else "Mute microphone")
        self._mute_btn.setToolTip("Unmute the microphone (Ctrl+M)" if checked else "Mute the microphone (Ctrl+M)")
        apply_button_icon(self._mute_btn, "mic", "accent" if checked else "secondary", self._theme, 16)
        self.mute_changed.emit(checked)

    def _on_theme_changed(self, _mode: str) -> None:
        # Re-apply state-colored icons after the palette changed.
        self._mute_btn.setIconSize(QSize(16, 16))
        apply_button_icon(self._mute_btn, "mic", "accent" if self._muted else "secondary", self._theme, 16)
        apply_button_icon(self._stop_btn, "stop", "error", self._theme, 14)
        apply_button_icon(self._retry_btn, "retry", "on_accent", self._theme, 15)
        apply_button_icon(self._chat_btn, "chat", "secondary", self._theme, 16)

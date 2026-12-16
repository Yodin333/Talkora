"""Voice mode page: waveform, state indicators and demo state preview.

Stage 2 shows the visual voice experience with an interactive state preview.
The real microphone/VAD/STT/TTS state machine arrives in Stage 3.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..components.status_pill import StatusPill
from ..components.waveform import STATE_ORDER, VOICE_STATES, Waveform
from ..icons import apply_button_icon
from ..themes.manager import ThemeManager

_STOP_ENABLED_STATES = ("generating_speech", "speaking")
_PREVIEW_COLUMNS = 5


class VoicePage(QWidget):
    chat_requested = Signal()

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
        self._stop_btn.setToolTip("Stop the current spoken response")
        self._stop_btn.setIconSize(QSize(14, 14))
        self._stop_btn.clicked.connect(self._stop_speaking)
        apply_button_icon(self._stop_btn, "stop", "error", self._theme, 14)
        controls.addWidget(self._stop_btn)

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

        # Demo state preview card
        preview = QFrame(self)
        preview.setProperty("card", "flat")
        preview_layout = QVBoxLayout(preview)
        preview_layout.setContentsMargins(16, 12, 16, 14)
        preview_layout.setSpacing(10)

        preview_header = QHBoxLayout()
        preview_title = QLabel("Preview assistant states", preview)
        preview_title.setObjectName("RowTitle")
        preview_header.addWidget(preview_title)
        preview_header.addStretch(1)
        demo_chip = QLabel("Demo controls", preview)
        demo_chip.setProperty("chip", "neutral")
        preview_header.addWidget(demo_chip)
        preview_layout.addLayout(preview_header)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        self._state_group = QButtonGroup(self)
        self._state_group.setExclusive(True)
        self._state_buttons: dict[str, QPushButton] = {}
        for index, key in enumerate(STATE_ORDER):
            btn = QPushButton(VOICE_STATES[key]["label"], preview)
            btn.setProperty("variant", "chip")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(VOICE_STATES[key]["description"])
            btn.clicked.connect(lambda _checked=False, k=key: self.set_state(k))
            self._state_group.addButton(btn)
            self._state_buttons[key] = btn
            grid.addWidget(btn, index // _PREVIEW_COLUMNS, index % _PREVIEW_COLUMNS)
        for column in range(_PREVIEW_COLUMNS):
            grid.setColumnStretch(column, 1)
        preview_layout.addLayout(grid)
        layout.addWidget(preview, 0)

    @staticmethod
    def _make_chip(text: str, tone: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("chip", tone)
        return label

    # ------------------------------------------------------------ public API
    @property
    def state(self) -> str:
        return self._state

    def set_state(self, key: str) -> None:
        if key not in VOICE_STATES:
            raise ValueError(f"Unknown voice state: {key!r}")
        self._state = key
        info = VOICE_STATES[key]

        self._waveform.set_state(key)
        self._state_pill.set_status(info["label"], info["tone"])
        self._title.setText(info["title"])
        self._description.setText(info["description"])
        self._stop_btn.setEnabled(key in _STOP_ENABLED_STATES)

        button = self._state_buttons.get(key)
        if button is not None and not button.isChecked():
            button.setChecked(True)

    def is_muted(self) -> bool:
        return self._muted

    def is_waveform_animating(self) -> bool:
        return self._waveform.is_animating()

    def waveform(self) -> Waveform:
        return self._waveform

    # -------------------------------------------------------------- internals
    def _stop_speaking(self) -> None:
        self.set_state("interrupted")
        QTimer.singleShot(1600, self._return_to_idle_if_interrupted)

    def _return_to_idle_if_interrupted(self) -> None:
        if self._state == "interrupted":
            self.set_state("idle")

    def _toggle_mute(self) -> None:
        self._mute_btn.toggle()

    def _on_mute_toggled(self, checked: bool) -> None:
        self._muted = checked
        self._mute_btn.setText("Microphone muted" if checked else "Mute microphone")
        self._mute_btn.setToolTip("Unmute the microphone (Ctrl+M)" if checked else "Mute the microphone (Ctrl+M)")
        apply_button_icon(self._mute_btn, "mic", "accent" if checked else "secondary", self._theme, 16)

    def _on_theme_changed(self, _mode: str) -> None:
        # Re-apply state-colored icons after the palette changed.
        self._mute_btn.setIconSize(QSize(16, 16))
        apply_button_icon(self._mute_btn, "mic", "accent" if self._muted else "secondary", self._theme, 16)
        apply_button_icon(self._stop_btn, "stop", "error", self._theme, 14)
        apply_button_icon(self._chat_btn, "chat", "secondary", self._theme, 16)

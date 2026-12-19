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
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..components.status_pill import StatusPill
from ..components.toggle_switch import ToggleSwitch
from ..components.waveform import VOICE_STATES, Waveform
from ..icons import apply_button_icon
from ..themes.manager import ThemeManager

_STOP_ENABLED_STATES = ("thinking", "generating_speech", "speaking")
_RETRY_VISIBLE_STATES = ("error", "offline")

_DEFAULT_WAKE_PHRASES: tuple[tuple[str, str], ...] = (
    ("hey_jarvis", "Hey Jarvis"),
    ("alexa", "Alexa"),
    ("hey_mycroft", "Hey Mycroft"),
    ("hey_rhasspy", "Hey Rhasspy"),
)


class VoicePage(QWidget):
    chat_requested = Signal()
    stop_requested = Signal()
    restart_requested = Signal()
    mute_changed = Signal(bool)
    wake_enabled_changed = Signal(bool)
    wake_phrase_changed = Signal(str)
    push_to_talk_requested = Signal()
    continuous_listen_changed = Signal(bool)

    def __init__(
        self,
        theme: ThemeManager,
        parent: QWidget | None = None,
        *,
        wake_phrases: tuple[tuple[str, str], ...] | list[tuple[str, str]] | None = None,
        wake_enabled: bool = True,
        wake_phrase: str = "hey_jarvis",
        continuous_listen: bool = False,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._state = "idle"
        self._muted = False
        self._wake_phrases = tuple(wake_phrases) if wake_phrases else _DEFAULT_WAKE_PHRASES
        self._wake_enabled = bool(wake_enabled)
        self._wake_phrase_key = str(wake_phrase)
        self._wake_label = next(
            (label for key, label in self._wake_phrases if key == self._wake_phrase_key),
            self._wake_phrase_key,
        )
        self._wake_available = True
        self._wake_detail = ""
        self._mic_active = False
        self._mic_muted = False
        self._continuous_listen = bool(continuous_listen)
        self._last_detected_wake: tuple[str, float] = ("", 0.0)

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
        self._mic_pill = StatusPill(self._theme, "Microphone off", "neutral", self)
        self._mic_pill.setAccessibleName("Microphone status")
        chips.addWidget(self._mic_pill)
        self._chip_input = self._make_chip("Input · Auto-detect (日本語 / English / नेपाली)", "neutral")
        self._chip_output = self._make_chip("Output · 日本語 (default)", "accent")
        self._chip_voice = self._make_chip("Voice · Kokoro jf_alpha · 1.0×", "neutral")
        self._wake_chip = self._make_chip("Wake word: " + self._wake_label, "neutral")
        chips.addWidget(self._wake_chip)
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

        wake_row = QHBoxLayout()
        wake_row.setSpacing(8)
        wake_row.addStretch(1)
        wake_caption = QLabel("Wake word", stage)
        wake_caption.setObjectName("Caption")
        wake_row.addWidget(wake_caption)
        self._wake_toggle = ToggleSwitch(self._theme, self._wake_enabled, stage)
        self._wake_toggle.setAccessibleName("Wake word enabled")
        self._wake_toggle.setToolTip(
            "Listen only for the selected phrase; turn off to keep the microphone "
            "closed until Push to talk"
        )
        self._wake_toggle.toggled.connect(self._on_wake_toggled)
        wake_row.addWidget(self._wake_toggle)
        self._wake_combo = QComboBox(stage)
        for key, label in self._wake_phrases:
            self._wake_combo.addItem(label, key)
        self._wake_combo.blockSignals(True)
        self._wake_combo.setCurrentIndex(
            max(0, self._wake_combo.findData(self._wake_phrase_key))
        )
        self._wake_combo.blockSignals(False)
        self._wake_combo.setMaximumWidth(170)
        self._wake_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wake_combo.setToolTip("Built-in local wake phrases")
        self._wake_combo.currentIndexChanged.connect(self._on_wake_phrase_changed)
        wake_row.addWidget(self._wake_combo)

        cont_caption = QLabel("Continuous listen", stage)
        cont_caption.setObjectName("Caption")
        cont_caption.setToolTip(
            "After the wake word is detected once, keep listening for follow-up "
            "utterances without saying the wake word again (until muted or wake word is turned off)."
        )
        wake_row.addSpacing(10)
        wake_row.addWidget(cont_caption)
        self._continuous_toggle = ToggleSwitch(self._theme, self._continuous_listen, stage)
        self._continuous_toggle.setAccessibleName("Continuous listening")
        self._continuous_toggle.setToolTip(
            "Say the wake word once, then keep talking without repeating it."
        )
        self._continuous_toggle.toggled.connect(self._on_continuous_toggled)
        wake_row.addWidget(self._continuous_toggle)

        self._ptt_btn = QPushButton("Push to talk", stage)
        self._ptt_btn.setProperty("variant", "secondary")
        self._ptt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ptt_btn.setToolTip(
            "Open the microphone and listen for one utterance without the wake phrase"
        )
        self._ptt_btn.setIconSize(QSize(16, 16))
        self._ptt_btn.clicked.connect(self.push_to_talk_requested)
        apply_button_icon(self._ptt_btn, "mic", "secondary", self._theme, 16)
        wake_row.addWidget(self._ptt_btn)
        wake_row.addStretch(1)
        stage_layout.addLayout(wake_row)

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

    def is_mic_active(self) -> bool:
        return self._mic_active

    def mic_status_text(self) -> str:
        return self._mic_pill.text()

    def mic_pill(self) -> StatusPill:
        return self._mic_pill

    def is_wake_enabled(self) -> bool:
        return self._wake_enabled

    def wake_phrase_key(self) -> str:
        return self._wake_phrase_key

    def wake_toggle(self) -> ToggleSwitch:
        return self._wake_toggle

    def wake_selector(self) -> QComboBox:
        return self._wake_combo

    def push_to_talk_button(self) -> QPushButton:
        return self._ptt_btn

    def last_detected_wake(self) -> tuple[str, float]:
        return self._last_detected_wake

    def is_waveform_animating(self) -> bool:
        return self._waveform.is_animating()

    def waveform(self) -> Waveform:
        return self._waveform

    # ------------------------------------------------------- engine statuses
    def set_mic_status(self, active: bool, muted: bool = False, detail: str = "") -> None:
        """Render the engine's live microphone indicator."""
        self._mic_active = bool(active)
        self._mic_muted = bool(muted)
        if self._mic_muted:
            text, tone = "Microphone muted", "warning"
        elif self._mic_active:
            text, tone = "Microphone active", "info"
        else:
            text, tone = "Microphone off", "neutral"
        self._mic_pill.set_status(text, tone)
        self._mic_pill.setToolTip(detail or text)
        self._mic_pill.setAccessibleName(text)

    def set_wake_state(
        self,
        enabled: bool,
        phrase_key: str,
        label: str = "",
        available: bool = True,
        detail: str = "",
    ) -> None:
        """Sync the wake toggle, selected phrase and status chip."""
        self._wake_enabled = bool(enabled)
        if self._wake_toggle.isChecked() != self._wake_enabled:
            self._wake_toggle.set_checked_silently(self._wake_enabled)
        key = str(phrase_key or self._wake_phrase_key)
        index = self._wake_combo.findData(key)
        if index >= 0:
            if self._wake_combo.currentIndex() != index:
                self._wake_combo.blockSignals(True)
                self._wake_combo.setCurrentIndex(index)
                self._wake_combo.blockSignals(False)
            self._wake_phrase_key = key
            if not label:
                label = self._wake_combo.itemText(index)
        if label:
            self._wake_label = label
        self._wake_available = bool(available)
        self._wake_detail = detail
        self._update_wake_texts()

    def on_wake_detected(self, phrase: str, score: float = 0.0) -> None:
        self._last_detected_wake = (str(phrase), float(score))
        self._mic_pill.setToolTip(
            f"Wake phrase detected: {phrase}" if phrase else "Microphone status"
        )

    def _update_wake_texts(self) -> None:
        if not self._wake_enabled:
            chip = "Wake word: Off"
        elif not self._wake_available:
            chip = f"Wake word: {self._wake_label} (unavailable)"
        else:
            chip = f"Wake word: {self._wake_label}"
        if self._continuous_listen and self._wake_enabled:
            chip += " · continuous"
        self._wake_chip.setText(chip)
        self._wake_toggle.setToolTip(
            f"Listening for \"{self._wake_label}\"; turn off to keep the microphone "
            "closed until Push to talk"
            if self._wake_enabled
            else "Wake word is off; the microphone stays closed until Push to talk"
        )
        if self._wake_detail:
            self._wake_chip.setToolTip(self._wake_detail)
        else:
            extra = " Continuous listen keeps the mic open after the first wake word." if self._continuous_listen else ""
            self._wake_chip.setToolTip(
                "Local wake-word detection only; audio is never uploaded" + extra
            )
        self._ptt_btn.setEnabled(True)

    # -------------------------------------------------------------- internals
    def _on_wake_toggled(self, checked: bool) -> None:
        self._wake_enabled = bool(checked)
        self._update_wake_texts()
        self.wake_enabled_changed.emit(bool(checked))

    def _on_wake_phrase_changed(self, index: int) -> None:
        key = self._wake_combo.itemData(index)
        if not key:
            return
        self._wake_phrase_key = str(key)
        self._wake_label = self._wake_combo.itemText(index)
        self._update_wake_texts()
        self.wake_phrase_changed.emit(str(key))

    def _on_continuous_toggled(self, checked: bool) -> None:
        self._continuous_listen = bool(checked)
        self._update_wake_texts()
        self.continuous_listen_changed.emit(bool(checked))

    def set_continuous_listen(self, enabled: bool) -> None:
        self._continuous_listen = bool(enabled)
        if hasattr(self, "_continuous_toggle") and self._continuous_toggle.isChecked() != self._continuous_listen:
            self._continuous_toggle.set_checked_silently(self._continuous_listen)
        self._update_wake_texts()

    def is_continuous_listen(self) -> bool:
        return bool(self._continuous_listen)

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
        apply_button_icon(self._ptt_btn, "mic", "secondary", self._theme, 16)
        apply_button_icon(self._stop_btn, "stop", "error", self._theme, 14)
        apply_button_icon(self._retry_btn, "retry", "on_accent", self._theme, 15)
        apply_button_icon(self._chat_btn, "chat", "secondary", self._theme, 16)

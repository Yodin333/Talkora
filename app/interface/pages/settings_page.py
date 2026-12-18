"""Settings page shell.

Stage 2 preview: every control is real and interactive, but only two settings
are wired to live behaviour (appearance theme and the memory on/off switch,
which is shared with the Memory page). Persistence for everything else arrives
in Stage 7 — the page says so in its preview banner.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..components.confirm_dialog import ConfirmDialog
from ..components.nav_item import NavItem
from ..components.status_pill import StatusPill
from ..components.toggle_switch import ToggleSwitch
from ..icons import apply_button_icon
from ..mock_data import MockStore
from ..themes.manager import ThemeManager
from ..themes.tokens import THEME_LABELS

_SECTIONS: tuple[tuple[str, str], ...] = (
    ("general", "General"),
    ("ai", "AI"),
    ("voice", "Voice"),
    ("performance", "Performance"),
    ("privacy", "Privacy"),
)

_DEFAULT_WAKE_PHRASES: tuple[tuple[str, str], ...] = (
    ("hey_jarvis", "Hey Jarvis"),
    ("alexa", "Alexa"),
    ("hey_mycroft", "Hey Mycroft"),
    ("hey_rhasspy", "Hey Rhasspy"),
)


class SettingsPage(QWidget):
    theme_requested = Signal(str)
    wake_enabled_changed = Signal(bool)
    wake_phrase_changed = Signal(str)

    def __init__(
        self,
        theme: ThemeManager,
        store: MockStore,
        parent: QWidget | None = None,
        *,
        wake_phrases: Sequence[tuple[str, str]] | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._store = store
        self._wake_phrases = tuple(wake_phrases) if wake_phrases else _DEFAULT_WAKE_PHRASES
        self._wake_enabled = True
        self._wake_phrase_key = "hey_jarvis"
        self._section_buttons: dict[str, NavItem] = {}
        self._pages: dict[str, QWidget] = {}

        self._build_ui()
        self.show_section("general")
        self._update_delete_button()
        store.memory_enabled_changed.connect(self._on_store_memory_changed)
        store.conversations_changed.connect(self._update_delete_button)
        theme.theme_changed.connect(self._on_theme_changed)

    # ------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 18, 28, 16)
        root.setSpacing(12)

        # Preview banner
        banner = QFrame(self)
        banner.setProperty("card", "flat")
        banner_layout = QHBoxLayout(banner)
        banner_layout.setContentsMargins(14, 10, 14, 10)
        banner_layout.setSpacing(10)
        banner_layout.addWidget(StatusPill(self._theme, "Settings preview", "accent", banner))
        banner_text = QLabel(
            "Appearance and the memory switch are live in this preview. Other controls are visual "
            "placeholders — saved preferences arrive in Stage 7.",
            banner,
        )
        banner_text.setObjectName("Caption")
        banner_text.setWordWrap(True)
        banner_layout.addWidget(banner_text, 1)
        root.addWidget(banner)

        body = QHBoxLayout()
        body.setSpacing(16)

        # Sub navigation
        nav = QWidget(self)
        nav.setFixedWidth(186)
        nav_layout = QVBoxLayout(nav)
        nav_layout.setContentsMargins(0, 2, 0, 0)
        nav_layout.setSpacing(4)
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        for key, label in _SECTIONS:
            btn = NavItem(self._theme, label, None, "subnav", 0, nav)
            btn.clicked.connect(lambda _checked=False, k=key: self.show_section(k))
            self._nav_group.addButton(btn)
            self._section_buttons[key] = btn
            nav_layout.addWidget(btn)
        nav_layout.addStretch(1)
        body.addWidget(nav, 0)

        # Stacked pages
        self._stack = QStackedWidget(self)
        self._pages["general"] = self._build_general_page()
        self._pages["ai"] = self._build_ai_page()
        self._pages["voice"] = self._build_voice_page()
        self._pages["performance"] = self._build_performance_page()
        self._pages["privacy"] = self._build_privacy_page()
        for key, _label in _SECTIONS:
            self._stack.addWidget(self._pages[key])
        body.addWidget(self._stack, 1)

        root.addLayout(body, 1)

    # -------------------------------------------------------- page builders
    def _scroll_page(self) -> tuple[QScrollArea, QVBoxLayout]:
        scroll = QScrollArea(self)
        scroll.setObjectName("ScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)

        content = QWidget(scroll)
        content.setObjectName("ScrollContent")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 2, 8, 12)
        content_layout.setSpacing(12)
        scroll.setWidget(content)
        return scroll, content_layout

    def _build_general_page(self) -> QWidget:
        scroll, layout = self._scroll_page()

        card, card_layout = self._group(
            "Appearance",
            "Choose how Personal AI looks. Switching here is live and also updates the top bar button.",
        )
        self._theme_combo = self._combo(
            [THEME_LABELS["dark"], THEME_LABELS["light"]],
            data=["dark", "light"],
        )
        self._theme_combo.setCurrentIndex(0 if self._theme.mode == "dark" else 1)
        self._theme_combo.currentIndexChanged.connect(self._on_theme_combo_changed)
        self._theme_combo.setAccessibleName("Appearance theme")
        card_layout.addWidget(
            self._row(
                card,
                "Appearance",
                "Dark is the default. Light uses the same layout with brighter surfaces.",
                self._theme_combo,
            )
        )
        layout.addWidget(card)

        card, card_layout = self._group("Startup & language")
        self._startup_combo = self._combo(["Open the main window", "Start minimized to tray (planned)"])
        self._startup_combo.setCurrentIndex(0)
        card_layout.addWidget(
            self._row(card, "When Windows starts", "Startup registration is added in Stage 7.", self._startup_combo)
        )
        self._language_combo = self._combo(["English", "日本語", "नेपाली"])
        card_layout.addWidget(
            self._row(
                card,
                "App language",
                "Interface language. Replies and speech follow the Voice settings instead.",
                self._language_combo,
            )
        )
        layout.addWidget(card)

        card, card_layout = self._group("Notifications")
        self._notify_toggle = self._toggle(True)
        card_layout.addWidget(
            self._row(
                card,
                "Desktop notifications",
                "Show a small notification when a long reply finishes while the window is in the background.",
                self._notify_toggle,
            )
        )
        self._sound_toggle = self._toggle(False)
        card_layout.addWidget(
            self._row(card, "Completion chime", "Play a soft sound when a response is ready.", self._sound_toggle)
        )
        layout.addWidget(card)

        layout.addStretch(1)
        return scroll

    def _build_ai_page(self) -> QWidget:
        scroll, layout = self._scroll_page()

        card, card_layout = self._group(
            "AI provider",
            "Groq is the only provider wired for this project. The API key is read from the local .env file and never shown in the UI.",
        )
        self._provider_combo = self._combo(["Groq (cloud, streaming)"])
        card_layout.addWidget(self._row(card, "Provider", "Fast cloud inference with a free tier.", self._provider_combo))

        self._model_combo = self._combo(["openai/gpt-oss-20b"])
        card_layout.addWidget(
            self._row(card, "Model", "Default model from the project spec. Other models can be added later.", self._model_combo)
        )

        self._key_pill = StatusPill(self._theme, "API key not configured", "warning", card)
        card_layout.addWidget(
            self._row(
                card,
                "API key status",
                "Add GROQ_API_KEY to .env to connect. Keys are stored locally and never logged.",
                self._key_pill,
            )
        )
        layout.addWidget(card)

        card, card_layout = self._group("Response style")
        self._style_combo = self._combo(["Balanced", "Short and direct", "Detailed and explanatory"])
        card_layout.addWidget(
            self._row(card, "Default style", "How much detail replies usually include.", self._style_combo)
        )
        slider, self._max_tokens_slider, self._max_tokens_label = self._slider(
            512, 4096, 1024, step=256, formatter=lambda v: f"{v} tokens"
        )
        card_layout.addWidget(
            self._row(
                card,
                "Maximum reply length",
                "Caps the length of a single AI response.",
                slider,
                stack=True,
            )
        )
        layout.addWidget(card)

        layout.addStretch(1)
        return scroll

    def _build_voice_page(self) -> QWidget:
        scroll, layout = self._scroll_page()

        card, card_layout = self._group(
            "Audio devices",
            "Device lists are read from Windows when the voice engine starts in Stage 3. Only the default system devices are listed for now.",
        )
        self._mic_combo = self._combo(["System default microphone"])
        card_layout.addWidget(
            self._row(card, "Microphone", "Input device for speech recognition. Device names load in Stage 3.", self._mic_combo)
        )
        self._speaker_combo = self._combo(["System default speaker"])
        card_layout.addWidget(
            self._row(card, "Speaker", "Playback device for spoken replies. Device names load in Stage 3.", self._speaker_combo)
        )
        layout.addWidget(card)

        card, card_layout = self._group("Languages & voice")
        self._input_language_combo = self._combo(["Auto-detect (日本語 / English / नेपाली)", "日本語", "English", "नेपाली"])
        card_layout.addWidget(
            self._row(card, "Input language", "Automatic detection uses Faster-Whisper on your speech.", self._input_language_combo)
        )
        self._output_language_combo = self._combo(["日本語 (default)", "English", "नेपाली"])
        card_layout.addWidget(
            self._row(card, "Output language", "Kokoro speaks Japanese with jf_alpha. More voices arrive after verification.", self._output_language_combo)
        )
        self._voice_combo = self._combo(["jf_alpha · Japanese female (verified)"])
        card_layout.addWidget(
            self._row(card, "Kokoro voice", "Only the verified voice from the prototype is offered for now.", self._voice_combo)
        )
        speed, self._speed_slider, self._speed_label = self._slider(
            70, 130, 100, step=5, formatter=lambda v: f"{v / 100:.2f}×"
        )
        card_layout.addWidget(self._row(card, "Speech speed", "0.70× – 1.30×. 1.00× matches the prototype.", speed, stack=True))
        layout.addWidget(card)

        card, card_layout = self._group("Listening")
        vad, self._vad_slider, self._vad_label = self._slider(
            10, 90, 50, step=5, formatter=lambda v: f"{v / 100:.2f}"
        )
        card_layout.addWidget(
            self._row(card, "Voice activity sensitivity", "Lower values need louder speech to trigger detection.", vad, stack=True)
        )
        timeout, self._timeout_slider, self._timeout_label = self._slider(
            30, 200, 80, step=10, formatter=lambda v: f"{v / 100:.1f} s"
        )
        card_layout.addWidget(
            self._row(card, "Silence timeout", "How long a pause ends your turn.", timeout, stack=True)
        )
        layout.addWidget(card)

        card, card_layout = self._group("Wake word & microphone")
        self._wake_toggle = self._toggle(True)
        self._wake_toggle.setAccessibleName("Wake word enabled")
        self._wake_toggle.toggled.connect(self._on_wake_toggled)
        card_layout.addWidget(
            self._row(
                card,
                "Wake word",
                "Local wake-word listening while Voice mode is open. Off closes the microphone until Push to talk.",
                self._wake_toggle,
            )
        )
        self._wake_phrase = self._combo(
            [label for _key, label in self._wake_phrases],
            data=[key for key, _label in self._wake_phrases],
        )
        self._wake_phrase.setMaximumWidth(220)
        self._wake_phrase.setToolTip("Built-in local wake phrases")
        self._wake_phrase.currentIndexChanged.connect(self._on_wake_phrase_changed)
        card_layout.addWidget(
            self._row(
                card,
                "Wake phrase",
                "Select the built-in phrase detected locally on this device.",
                self._wake_phrase,
            )
        )
        self._mute_toggle = self._toggle(False)
        card_layout.addWidget(
            self._row(card, "Mute microphone", "Temporarily stop listening without closing Voice mode.", self._mute_toggle)
        )
        layout.addWidget(card)

        layout.addStretch(1)
        return scroll

    def _build_performance_page(self) -> QWidget:
        scroll, layout = self._scroll_page()

        card, card_layout = self._group(
            "Speech recognition model",
            "Faster-Whisper runs on CPU with int8 quantization. Larger models are slower and use more RAM.",
        )
        self._whisper_combo = self._combo(
            ["base — recommended (default)", "tiny — fastest, less accurate", "small — more accurate, slower"],
            data=["base", "tiny", "small"],
        )
        card_layout.addWidget(
            self._row(card, "Whisper model", "Changes apply after the settings store is wired in Stage 7.", self._whisper_combo)
        )
        layout.addWidget(card)

        card, card_layout = self._group("System resources")
        cpu_pill = StatusPill(self._theme, "Not measured yet", "neutral", card)
        card_layout.addWidget(
            self._row(card, "CPU usage", "Live CPU readings appear once the voice engine is running (Stage 8 profiling).", cpu_pill)
        )
        ram_pill = StatusPill(self._theme, "Not measured yet", "neutral", card)
        card_layout.addWidget(
            self._row(card, "Memory usage", "RAM for the app and loaded models is sampled per response from Stage 4.", ram_pill)
        )
        layout.addWidget(card)

        card, card_layout = self._group("Diagnostics")
        self._timing_toggle = self._toggle(True)
        card_layout.addWidget(
            self._row(card, "Show response timings", "Display STT, AI and speech timings on the Activity page.", self._timing_toggle)
        )
        self._debug_check = QCheckBox(card)
        self._debug_check.setAccessibleName("Enable debug logging")
        self._debug_check.setToolTip("Enable debug logging")
        self._debug_check.setCursor(Qt.CursorShape.PointingHandCursor)
        card_layout.addWidget(
            self._row(card, "Debug logging", "Writes extra diagnostic details to a local log file. Never logs API keys.", self._debug_check)
        )
        layout.addWidget(card)

        layout.addStretch(1)
        return scroll

    def _build_privacy_page(self) -> QWidget:
        scroll, layout = self._scroll_page()

        card, card_layout = self._group(
            "Personal memory",
            "Memory is separate from chat history. Turning it off keeps existing memories but stops new ones being saved.",
        )
        self._memory_toggle = self._toggle(self._store.memory_enabled)
        self._memory_toggle.setAccessibleName("Personal memory enabled")
        self._memory_toggle.toggled.connect(self._store.set_memory_enabled)
        card_layout.addWidget(
            self._row(
                card,
                "Personal memory",
                "Shared live with the Memory page in this preview.",
                self._memory_toggle,
            )
        )
        layout.addWidget(card)

        card, card_layout = self._group("Conversation storage")
        self._save_conversations_toggle = self._toggle(True)
        card_layout.addWidget(
            self._row(card, "Save conversations", "Store chat history locally in SQLite (Stage 6).", self._save_conversations_toggle)
        )
        self._auto_delete_combo = self._combo(["Never", "After 7 days", "After 30 days", "After 90 days"])
        card_layout.addWidget(
            self._row(card, "Auto-delete history", "Older conversations are removed automatically once storage exists.", self._auto_delete_combo)
        )
        self._delete_btn = QPushButton("Delete all history", card)
        self._delete_btn.setProperty("variant", "danger")
        self._delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._delete_btn.setIconSize(QSize(15, 15))
        self._delete_btn.clicked.connect(self._delete_all_history)
        apply_button_icon(self._delete_btn, "trash", "on_danger", self._theme, 15)
        card_layout.addWidget(
            self._row(
                card,
                "Clear preview history",
                "Removes every mock conversation from this preview session. Cannot be undone.",
                self._delete_btn,
            )
        )
        layout.addWidget(card)

        card, card_layout = self._group("Microphone & wake word")
        self._privacy_mic_pill = StatusPill(self._theme, "Microphone off", "neutral", card)
        card_layout.addWidget(
            self._row(
                card,
                "Microphone status",
                "Live microphone state from the voice engine. Audio is never uploaded for wake detection.",
                self._privacy_mic_pill,
            )
        )
        self._privacy_wake_toggle = self._toggle(True)
        self._privacy_wake_toggle.setAccessibleName("Background wake word")
        self._privacy_wake_toggle.toggled.connect(self._on_privacy_wake_toggled)
        card_layout.addWidget(
            self._row(
                card,
                "Wake word listening",
                "Disabled means the microphone stays closed until Push to talk.",
                self._privacy_wake_toggle,
            )
        )
        layout.addWidget(card)

        card, card_layout = self._group("API key handling")
        key_pill = StatusPill(self._theme, "Stored locally in .env", "success", card)
        card_layout.addWidget(
            self._row(
                card,
                "Groq API key",
                "Read from the local .env file at startup. Never displayed, logged or sent anywhere except Groq.",
                key_pill,
            )
        )
        layout.addWidget(card)

        layout.addStretch(1)
        return scroll

    # ------------------------------------------------------- builder helpers
    def _group(self, title: str, subtitle: str | None = None) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(self)
        card.setProperty("card", "true")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(8)

        heading = QLabel(title, card)
        heading.setObjectName("CardTitle")
        layout.addWidget(heading)
        if subtitle:
            caption = QLabel(subtitle, card)
            caption.setObjectName("Caption")
            caption.setWordWrap(True)
            layout.addWidget(caption)
        return card, layout

    def _row(
        self,
        parent: QWidget,
        title: str,
        description: str,
        control: QWidget,
        stack: bool = False,
    ) -> QWidget:
        row = QWidget(parent)
        if stack:
            layout = QVBoxLayout(row)
            layout.setContentsMargins(0, 4, 0, 4)
            layout.setSpacing(6)
            texts = QVBoxLayout()
            texts.setSpacing(2)
            title_label = QLabel(title, row)
            title_label.setObjectName("RowTitle")
            texts.addWidget(title_label)
            desc_label = QLabel(description, row)
            desc_label.setObjectName("Caption")
            desc_label.setWordWrap(True)
            texts.addWidget(desc_label)
            layout.addLayout(texts)
            layout.addWidget(control)
            return row

        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(14)

        texts = QVBoxLayout()
        texts.setSpacing(2)
        title_label = QLabel(title, row)
        title_label.setObjectName("RowTitle")
        texts.addWidget(title_label)
        desc_label = QLabel(description, row)
        desc_label.setObjectName("Caption")
        desc_label.setWordWrap(True)
        texts.addWidget(desc_label)
        layout.addLayout(texts, 1)
        layout.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _combo(self, items: list[str], data: list[str] | None = None) -> QComboBox:
        combo = QComboBox(self)
        combo.addItems(items)
        if data is not None:
            for index, value in enumerate(data):
                combo.setItemData(index, value)
        combo.setMinimumWidth(220)
        combo.setMaximumWidth(340)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        combo.setCursor(Qt.CursorShape.PointingHandCursor)
        return combo

    def _toggle(self, checked: bool) -> ToggleSwitch:
        return ToggleSwitch(self._theme, checked, self)

    def _slider(
        self,
        minimum: int,
        maximum: int,
        value: int,
        step: int = 1,
        formatter: Callable[[int], str] | None = None,
    ) -> tuple[QWidget, QSlider, QLabel]:
        wrap = QWidget(self)
        layout = QHBoxLayout(wrap)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        slider = QSlider(Qt.Orientation.Horizontal, wrap)
        slider.setRange(minimum, maximum)
        slider.setSingleStep(step)
        slider.setPageStep(step * 4)
        slider.setValue(value)
        slider.setMinimumWidth(260)
        slider.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(slider, 1)

        label = QLabel("", wrap)
        label.setObjectName("CaptionStrong")
        label.setMinimumWidth(78)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        def _update(raw: int) -> None:
            shown = int(round(raw / step) * step)
            label.setText(formatter(shown) if formatter else str(shown))

        slider.valueChanged.connect(_update)
        _update(value)
        layout.addWidget(label, 0)
        return wrap, slider, label

    # ------------------------------------------------------------ public API
    def show_section(self, key: str) -> None:
        if key not in self._pages:
            raise ValueError(f"Unknown settings section: {key!r}")
        self._stack.setCurrentWidget(self._pages[key])
        button = self._section_buttons[key]
        if not button.isChecked():
            button.setChecked(True)

    def current_section(self) -> str:
        current = self._stack.currentWidget()
        for key, page in self._pages.items():
            if page is current:
                return key
        return "general"

    def set_theme(self, mode: str) -> None:
        """Sync the theme combo without emitting ``theme_requested``."""
        index = 0 if mode == "dark" else 1
        if self._theme_combo.currentIndex() != index:
            self._theme_combo.blockSignals(True)
            self._theme_combo.setCurrentIndex(index)
            self._theme_combo.blockSignals(False)

    def theme_combo(self) -> QComboBox:
        return self._theme_combo

    def memory_toggle(self) -> ToggleSwitch:
        return self._memory_toggle

    def delete_button(self) -> QPushButton:
        return self._delete_btn

    def wake_toggle(self) -> ToggleSwitch:
        return self._wake_toggle

    def wake_selector(self) -> QComboBox:
        return self._wake_phrase

    def privacy_mic_status_text(self) -> str:
        return self._privacy_mic_pill.text()

    def set_wake_state(
        self,
        enabled: bool,
        phrase_key: str,
        label: str = "",
        available: bool = True,
        detail: str = "",
    ) -> None:
        self._wake_enabled = bool(enabled)
        if self._wake_toggle.isChecked() != self._wake_enabled:
            self._wake_toggle.set_checked_silently(self._wake_enabled)
        if self._privacy_wake_toggle.isChecked() != self._wake_enabled:
            self._privacy_wake_toggle.set_checked_silently(self._wake_enabled)
        index = self._wake_phrase.findData(str(phrase_key))
        if index >= 0:
            if self._wake_phrase.currentIndex() != index:
                self._wake_phrase.blockSignals(True)
                self._wake_phrase.setCurrentIndex(index)
                self._wake_phrase.blockSignals(False)
            self._wake_phrase_key = str(phrase_key)
        tooltip = detail or (
            f"Listening for {label}" if label else "Built-in local wake phrases"
        )
        self._wake_phrase.setToolTip(tooltip)

    def set_mic_status(self, active: bool, muted: bool = False, detail: str = "") -> None:
        if muted:
            text, tone = "Microphone muted", "warning"
        elif active:
            text, tone = "Microphone active", "info"
        else:
            text, tone = "Microphone off", "neutral"
        self._privacy_mic_pill.set_status(text, tone)
        self._privacy_mic_pill.setToolTip(detail or text)

    # -------------------------------------------------------------- internals
    def _on_wake_toggled(self, checked: bool) -> None:
        self._wake_enabled = bool(checked)
        if self._privacy_wake_toggle.isChecked() != self._wake_enabled:
            self._privacy_wake_toggle.set_checked_silently(self._wake_enabled)
        self.wake_enabled_changed.emit(bool(checked))

    def _on_privacy_wake_toggled(self, checked: bool) -> None:
        self._wake_enabled = bool(checked)
        if self._wake_toggle.isChecked() != self._wake_enabled:
            self._wake_toggle.set_checked_silently(self._wake_enabled)
        self.wake_enabled_changed.emit(bool(checked))

    def _on_wake_phrase_changed(self, index: int) -> None:
        key = self._wake_phrase.itemData(index)
        if key:
            self._wake_phrase_key = str(key)
            self.wake_phrase_changed.emit(str(key))

    # -------------------------------------------------------------- internals
    def _on_theme_combo_changed(self, index: int) -> None:
        mode = self._theme_combo.itemData(index)
        if mode in ("dark", "light"):
            self.theme_requested.emit(str(mode))

    def _on_store_memory_changed(self, enabled: bool) -> None:
        if self._memory_toggle.isChecked() != enabled:
            self._memory_toggle.set_checked_silently(enabled)

    def _on_theme_changed(self, _mode: str) -> None:
        apply_button_icon(self._delete_btn, "trash", "on_danger", self._theme, 15)

    def _update_delete_button(self) -> None:
        has_conversations = bool(self._store.conversations)
        self._delete_btn.setEnabled(has_conversations)
        self._delete_btn.setToolTip(
            "Delete every mock conversation in this preview session"
            if has_conversations
            else "No conversations left to delete"
        )

    def _delete_all_history(self) -> None:
        if not self._store.conversations:
            return
        count = len(self._store.conversations)
        confirmed = ConfirmDialog.ask(
            self,
            "Delete all history?",
            f"All {count} mock conversation{'s' if count != 1 else ''} will be removed from this preview "
            "session. This cannot be undone.",
            confirm_text="Delete all",
        )
        if confirmed:
            self._store.clear_conversations()

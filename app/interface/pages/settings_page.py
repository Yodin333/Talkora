"""Settings page with persistent settings (Stage 7)."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..bridge import EngineBridge
from ..components.connection_card import ConnectionCard
from ..components.connection_dialog import ConnectionDialog
from ..components.confirm_dialog import ConfirmDialog
from ..components.nav_item import NavItem
from ..components.status_pill import StatusPill
from ..components.toggle_switch import ToggleSwitch
from ..icons import apply_button_icon
from ..stores import StoreInterface
from ..themes.manager import ThemeManager
from ..themes.tokens import THEME_LABELS

logger = logging.getLogger(__name__)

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

_TTS_VOICES: tuple[tuple[str, str, str], ...] = (
    # (voice_id, label, lang_code)
    ("jf_alpha", "Japanese (jf_alpha)", "j"),
    ("jf_gongitsune", "Japanese (jf_gongitsune)", "j"),
    ("jf_nezumi", "Japanese (jf_nezumi)", "j"),
    ("jf_tebukuro", "Japanese (jf_tebukuro)", "j"),
    ("jm_kumo", "Japanese (jm_kumo)", "j"),
    ("af_heart", "English (af_heart)", "a"),
    ("af_alloy", "English (af_alloy)", "a"),
    ("af_aoede", "English (af_aoede)", "a"),
    ("af_bella", "English (af_bella)", "a"),
    ("af_jessica", "English (af_jessica)", "a"),
    ("af_kore", "English (af_kore)", "a"),
    ("af_nicole", "English (af_nicole)", "a"),
    ("af_nova", "English (af_nova)", "a"),
    ("af_river", "English (af_river)", "a"),
    ("af_sarah", "English (af_sarah)", "a"),
    ("af_sky", "English (af_sky)", "a"),
)

_WHISPER_MODELS: tuple[tuple[str, str], ...] = (
    ("tiny", "Tiny (fastest, least accurate)"),
    ("base", "Base (balanced)"),
    ("small", "Small (more accurate)"),
    ("medium", "Medium (most accurate, slower)"),
)


class SettingsPage(QWidget):
    theme_requested = Signal(str)
    wake_enabled_changed = Signal(bool)
    wake_phrase_changed = Signal(str)
    settings_changed = Signal(str, object)
    timings_visibility_changed = Signal(bool)

    def __init__(
        self,
        theme: ThemeManager,
        store: StoreInterface,
        parent: QWidget | None = None,
        *,
        bridge: EngineBridge | None = None,
        wake_phrases: Sequence[tuple[str, str]] | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._store = store
        self._bridge = bridge
        self._section_buttons: dict[str, NavItem] = {}
        self._pages: dict[str, QWidget] = {}
        self._connection_cards: dict[str, ConnectionCard] = {}
        self._fallback_syncing = False

        # Load settings from bridge
        self._settings = bridge.get_all_settings() if bridge else {}

        base = list(wake_phrases) if wake_phrases else list(_DEFAULT_WAKE_PHRASES)
        # Merge persisted custom phrases (if any) into the selector list.
        custom_raw = self._settings.get("voice.custom_wake_phrases", []) if isinstance(self._settings, dict) else []
        if not isinstance(custom_raw, list):
            custom_raw = []
        seen = {k for k, _ in base}
        for item in custom_raw:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key", "")).strip()
            label = str(item.get("label", "")).strip()
            if key and label and key not in seen:
                base.append((key, label))
                seen.add(key)
        self._wake_phrases = list(base)
        self._apply_settings_to_ui()

        self._build_ui()
        self.show_section("general")
        self._update_delete_button()
        self._refresh_ai_connections()
        store.memory_enabled_changed.connect(self._on_store_memory_changed)
        store.conversations_changed.connect(self._update_delete_button)
        theme.theme_changed.connect(self._on_theme_changed)

        # Connect bridge signals if available
        if bridge:
            bridge.wake_state_changed.connect(self.set_wake_state)
            bridge.mic_status_changed.connect(self.set_mic_status)
            bridge.ai_connections_changed.connect(self._refresh_ai_connections)
            bridge.ai_test_finished.connect(self._on_ai_test_finished)

    # ------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 18, 28, 16)
        root.setSpacing(12)

        # Preview banner (updated for Stage 7)
        banner = QFrame(self)
        banner.setProperty("card", "flat")
        banner_layout = QHBoxLayout(banner)
        banner_layout.setContentsMargins(14, 10, 14, 10)
        banner_layout.setSpacing(10)
        banner_layout.addWidget(StatusPill(self._theme, "Settings", "accent", banner))
        banner_text = QLabel(
            "All settings are now persistent and apply immediately. Changes are saved automatically.",
            banner,
        )
        banner_text.setObjectName("Caption")
        banner_text.setWordWrap(True)
        banner_layout.addWidget(banner_text, 1)
        root.addWidget(banner)

        # Sidebar + stacked pages
        splitter = QHBoxLayout()
        splitter.setSpacing(16)

        # Section list
        sidebar = QVBoxLayout()
        sidebar.setSpacing(4)
        for key, label in _SECTIONS:
            btn = NavItem(self._theme, label, None, "subnav", 16, self)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _checked=False, k=key: self.show_section(k))
            self._section_buttons[key] = btn
            sidebar.addWidget(btn)
        sidebar.addStretch(1)

        # Pages stack
        self._stack = QStackedWidget(self)
        self._pages = {
            "general": self._build_general_page(),
            "ai": self._build_ai_page(),
            "voice": self._build_voice_page(),
            "performance": self._build_performance_page(),
            "privacy": self._build_privacy_page(),
        }
        for key in [k for k, _ in _SECTIONS]:
            self._stack.addWidget(self._pages[key])

        splitter.addLayout(sidebar, 0)
        splitter.addWidget(self._stack, 1)
        root.addLayout(splitter, 1)

    def _apply_settings_to_ui(self) -> None:
        """Apply loaded settings to UI controls (called after _build_ui)."""
        # This will be called after _build_ui creates the controls
        pass

    def _build_general_page(self) -> QWidget:
        scroll, layout = self._scroll_page()

        card, card_layout = self._group("Appearance")
        self._theme_combo = self._combo(["Dark", "Light"], ["dark", "light"])
        self._theme_combo.currentIndexChanged.connect(self._on_theme_combo_changed)
        self._theme_combo.setAccessibleName("Theme")
        # Load saved theme
        theme = self._settings.get("general.theme", "dark")
        self._theme_combo.setCurrentIndex(0 if theme == "dark" else 1)
        card_layout.addWidget(
            self._row(card, "Theme", "Choose the application colour scheme.", self._theme_combo)
        )

        self._startup_combo = self._combo(
            ["Chat", "Voice mode", "Translation"], ["chat", "voice", "translation"]
        )
        startup = self._settings.get("general.startup_page", "chat")
        idx = self._startup_combo.findData(startup)
        if idx >= 0:
            self._startup_combo.setCurrentIndex(idx)
        card_layout.addWidget(
            self._row(card, "Start page", "Page shown when the app launches.", self._startup_combo)
        )

        self._lang_combo = self._combo(["English", "日本語", "नेपाली"], ["en", "ja", "ne"])
        lang = self._settings.get("general.app_language", "en")
        idx = self._lang_combo.findData(lang)
        if idx >= 0:
            self._lang_combo.setCurrentIndex(idx)
        card_layout.addWidget(
            self._row(card, "App language", "Interface language (requires restart).", self._lang_combo)
        )
        layout.addWidget(card)

        card, card_layout = self._group("Notifications")
        self._notify_check = QCheckBox(card)
        self._notify_check.setChecked(self._settings.get("general.notifications", True))
        self._notify_check.setAccessibleName("Enable desktop notifications")
        self._notify_check.setToolTip("Show notifications for completed replies, errors, etc.")
        self._notify_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self._notify_check.stateChanged.connect(self._on_notify_changed)
        card_layout.addWidget(
            self._row(card, "Desktop notifications", "Receive system notifications for events.", self._notify_check)
        )
        layout.addWidget(card)

        layout.addStretch(1)
        return scroll

    def _build_ai_page(self) -> QWidget:
        scroll, layout = self._scroll_page()

        # ---- Online APIs ------------------------------------------------
        online_card, online_layout = self._group(
            "Online APIs",
            "Cloud AI providers. Saved API keys are encrypted for this Windows "
            "user with DPAPI and never displayed again.",
        )
        self._online_empty = QLabel(
            "No online APIs saved yet. Add one to chat with cloud providers "
            "such as Groq, Google Gemini, OpenRouter, or Cohere.",
            online_card,
        )
        self._online_empty.setObjectName("Caption")
        self._online_empty.setWordWrap(True)
        online_layout.addWidget(self._online_empty)
        self._online_list = QVBoxLayout()
        self._online_list.setSpacing(8)
        online_layout.addLayout(self._online_list)
        self._add_online_btn = QPushButton("Add online API", online_card)
        self._add_online_btn.setProperty("variant", "secondary")
        self._add_online_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_online_btn.clicked.connect(
            lambda _checked=False: self._open_connection_dialog("online")
        )
        online_layout.addWidget(self._add_online_btn, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(online_card)

        # ---- Local APIs -------------------------------------------------
        local_card, local_layout = self._group(
            "Local APIs",
            "Connect to a model server running on this computer (Ollama, LM Studio, "
            "or another OpenAI-compatible endpoint). Personal AI does not bundle a "
            "local model runtime.",
        )
        self._local_empty = QLabel(
            "No local APIs saved yet. Add Ollama, LM Studio, or a custom local "
            "OpenAI-compatible server.",
            local_card,
        )
        self._local_empty.setObjectName("Caption")
        self._local_empty.setWordWrap(True)
        local_layout.addWidget(self._local_empty)
        self._local_list = QVBoxLayout()
        self._local_list.setSpacing(8)
        local_layout.addLayout(self._local_list)
        self._add_local_btn = QPushButton("Add local API", local_card)
        self._add_local_btn.setProperty("variant", "secondary")
        self._add_local_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_local_btn.clicked.connect(
            lambda _checked=False: self._open_connection_dialog("local")
        )
        local_layout.addWidget(self._add_local_btn, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(local_card)

        # ---- Backup fallback --------------------------------------------
        fb_card, fb_layout = self._group(
            "Backup fallback",
            "Optional: if the active connection fails while replying, try one "
            "backup connection once. Disabled by default.",
        )
        self._fallback_toggle = self._toggle(False)
        self._fallback_toggle.setAccessibleName("Backup fallback enabled")
        self._fallback_toggle.toggled.connect(self._on_fallback_toggled)
        fb_layout.addWidget(
            self._row(
                fb_card,
                "Use backup connection",
                "Single retry when the active AI connection returns an error.",
                self._fallback_toggle,
            )
        )
        self._fallback_combo = self._combo([], [])
        self._fallback_combo.setEnabled(False)
        self._fallback_combo.currentIndexChanged.connect(self._on_fallback_combo_changed)
        fb_layout.addWidget(
            self._row(
                fb_card,
                "Backup connection",
                "Only used after the active connection fails.",
                self._fallback_combo,
            )
        )
        self._fallback_hint = QLabel("", fb_card)
        self._fallback_hint.setObjectName("Caption")
        self._fallback_hint.setWordWrap(True)
        fb_layout.addWidget(self._fallback_hint)
        layout.addWidget(fb_card)

        card, card_layout = self._group("Response style")
        self._style_combo = self._combo(
            ["Concise", "Balanced", "Detailed"], ["concise", "balanced", "detailed"]
        )
        style = self._settings.get("ai.response_style", "balanced")
        idx = self._style_combo.findData(style)
        if idx >= 0:
            self._style_combo.setCurrentIndex(idx)
        self._style_combo.currentIndexChanged.connect(self._on_style_changed)
        card_layout.addWidget(
            self._row(card, "Response style", "Controls verbosity and tone of replies.", self._style_combo)
        )

        self._length_wrap, self._length_slider, self._length_label = self._slider(50, 8000, 300, 50, lambda v: f"{v} tokens")
        self._length_slider.setValue(self._settings.get("ai.max_reply_tokens", 300))
        self._length_slider.setToolTip("Approximate max tokens per reply.")
        self._length_slider.valueChanged.connect(self._on_length_changed)
        card_layout.addWidget(
            self._row(card, "Max reply length", "Approximate maximum tokens per response.", self._length_wrap)
        )
        layout.addWidget(card)

        card, card_layout = self._group("Custom instructions")
        self._instructions_input = QTextEdit(self)
        self._instructions_input.setPlaceholderText(
            "Optional: Add persistent instructions that apply to every conversation.\n"
            "Example: \"Always reply in Japanese. Keep responses under 3 sentences.\""
        )
        self._instructions_input.setPlainText(self._settings.get("ai.custom_instructions", ""))
        self._instructions_input.setMaximumHeight(100)
        self._instructions_input.setAccessibleName("Custom instructions")
        self._instructions_input.textChanged.connect(self._on_instructions_changed)
        card_layout.addWidget(self._instructions_input)

        self._reply_lang_combo = self._combo(
            ["Auto (match user)", "English", "日本語", "नेपाली", "Custom rule"],
            ["auto", "en", "ja", "ne", "custom"]
        )
        reply_lang = self._settings.get("ai.reply_language", "auto")
        idx = self._reply_lang_combo.findData(reply_lang)
        if idx >= 0:
            self._reply_lang_combo.setCurrentIndex(idx)
        self._reply_lang_combo.currentIndexChanged.connect(self._on_reply_lang_changed)
        card_layout.addWidget(
            self._row(card, "Reply language", "Force replies in a specific language.", self._reply_lang_combo)
        )
        layout.addWidget(card)

        layout.addStretch(1)
        return scroll

    def _build_voice_page(self) -> QWidget:
        scroll, layout = self._scroll_page()

        card, card_layout = self._group("Audio devices")
        self._mic_combo = self._combo(["Default"], ["default"])
        self._spk_combo = self._combo(["Default"], ["default"])
        card_layout.addWidget(
            self._row(card, "Microphone", "Input device for voice capture.", self._mic_combo)
        )
        card_layout.addWidget(
            self._row(card, "Speaker", "Output device for speech playback.", self._spk_combo)
        )
        layout.addWidget(card)

        card, card_layout = self._group("Voice")
        self._voice_combo = QComboBox(self)
        self._voice_combo.setMinimumWidth(220)
        self._voice_combo.setMaximumWidth(340)
        self._voice_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        for voice_id, label, lang_code in _TTS_VOICES:
            self._voice_combo.addItem(label, voice_id)
        saved_voice = self._settings.get("voice.tts_voice", "jf_alpha")
        idx = self._voice_combo.findData(saved_voice)
        if idx >= 0:
            self._voice_combo.setCurrentIndex(idx)
        self._voice_combo.currentIndexChanged.connect(self._on_voice_changed)
        card_layout.addWidget(
            self._row(card, "Voice", "Kokoro voice for speech synthesis.", self._voice_combo)
        )

        self._speed_wrap, self._speed_slider, self._speed_label = self._slider(25, 400, 100, 5, lambda v: f"{v/100:.2f}x")
        self._speed_slider.setValue(int(self._settings.get("voice.tts_speed", 1.0) * 100))
        self._speed_slider.setToolTip("Speech speed multiplier.")
        self._speed_slider.valueChanged.connect(self._on_speed_changed)
        card_layout.addWidget(
            self._row(card, "Speed", "Playback speed for generated speech.", self._speed_wrap)
        )

        self._tts_lang_combo = self._combo(["Japanese (j)", "English (a)"], ["j", "a"])
        tts_lang = self._settings.get("voice.tts_lang", "j")
        idx = self._tts_lang_combo.findData(tts_lang)
        if idx >= 0:
            self._tts_lang_combo.setCurrentIndex(idx)
        self._tts_lang_combo.currentIndexChanged.connect(self._on_tts_lang_changed)
        card_layout.addWidget(
            self._row(card, "Language", "Kokoro language code for voice selection.", self._tts_lang_combo)
        )
        layout.addWidget(card)

        card, card_layout = self._group("VAD & wake word")
        self._vad_sens_wrap, self._vad_sens_slider, self._vad_sens_label = self._slider(0, 100, 50, 5, lambda v: f"{v}%")
        self._vad_sens_slider.setValue(int(self._settings.get("voice.vad_sensitivity", 0.5) * 100))
        self._vad_sens_slider.setToolTip("Voice activity detection sensitivity.")
        self._vad_sens_slider.valueChanged.connect(self._on_vad_sens_changed)
        card_layout.addWidget(
            self._row(card, "VAD sensitivity", "How easily the mic detects speech.", self._vad_sens_wrap)
        )

        self._silence_wrap, self._silence_slider, self._silence_label = self._slider(100, 5000, 800, 50, lambda v: f"{v/1000:.1f}s")
        self._silence_slider.setValue(self._settings.get("voice.silence_timeout_ms", 800))
        self._silence_slider.setToolTip("Silence duration before ending capture.")
        self._silence_slider.valueChanged.connect(self._on_silence_changed)
        card_layout.addWidget(
            self._row(card, "Silence timeout", "Seconds of silence before stopping capture.", self._silence_wrap)
        )

        self._wake_toggle = self._toggle(self._settings.get("voice.wake_enabled", True))
        self._wake_toggle.setAccessibleName("Wake word enabled")
        self._wake_toggle.toggled.connect(self._on_wake_toggled)
        card_layout.addWidget(
            self._row(card, "Wake word", "Listen for wake phrase when Voice mode is open.", self._wake_toggle)
        )

        # Wake phrase selector with add/edit/delete buttons
        self._wake_phrase = self._combo([label for _, label in self._wake_phrases], [key for key, _ in self._wake_phrases])
        wake_phrase = self._settings.get("voice.wake_phrase", "hey_jarvis")
        idx = self._wake_phrase.findData(wake_phrase)
        if idx >= 0:
            self._wake_phrase.setCurrentIndex(idx)
        self._wake_phrase.currentIndexChanged.connect(self._on_wake_phrase_changed)

        # Wake phrase management buttons
        wake_btn_row = QHBoxLayout()
        wake_btn_row.setSpacing(8)
        self._wake_add_btn = QPushButton("Add", card)
        self._wake_add_btn.setProperty("variant", "secondary")
        self._wake_add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wake_add_btn.setToolTip("Add a custom wake phrase")
        self._wake_add_btn.setIconSize(QSize(15, 15))
        self._wake_add_btn.clicked.connect(self._add_wake_phrase)
        apply_button_icon(self._wake_add_btn, "plus", "secondary", self._theme, 15)

        self._wake_edit_btn = QPushButton("Edit", card)
        self._wake_edit_btn.setProperty("variant", "secondary")
        self._wake_edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wake_edit_btn.setToolTip("Edit the selected wake phrase label")
        self._wake_edit_btn.setIconSize(QSize(15, 15))
        self._wake_edit_btn.clicked.connect(self._edit_wake_phrase)
        apply_button_icon(self._wake_edit_btn, "edit", "secondary", self._theme, 15)

        self._wake_delete_btn = QPushButton("Delete", card)
        self._wake_delete_btn.setProperty("variant", "danger")
        self._wake_delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wake_delete_btn.setToolTip("Delete the selected custom wake phrase")
        self._wake_delete_btn.setIconSize(QSize(15, 15))
        self._wake_delete_btn.clicked.connect(self._delete_wake_phrase)
        apply_button_icon(self._wake_delete_btn, "trash", "on_danger", self._theme, 15)

        wake_btn_row.addWidget(self._wake_add_btn)
        wake_btn_row.addWidget(self._wake_edit_btn)
        wake_btn_row.addWidget(self._wake_delete_btn)
        wake_btn_row.addStretch(1)

        card_layout.addWidget(
            self._row(card, "Wake phrase", "Phrase that activates the assistant.", self._wake_phrase)
        )
        card_layout.addLayout(wake_btn_row)

        self._update_wake_buttons()

        self._mute_on_start = self._toggle(self._settings.get("voice.mute_on_start", False))
        self._mute_on_start.setAccessibleName("Mute on start")
        self._mute_on_start.toggled.connect(self._on_mute_on_start_changed)
        card_layout.addWidget(
            self._row(card, "Mute on start", "Start Voice mode with microphone muted.", self._mute_on_start)
        )
        layout.addWidget(card)

        layout.addStretch(1)
        return scroll

    def _build_performance_page(self) -> QWidget:
        scroll, layout = self._scroll_page()

        card, card_layout = self._group("Model settings")
        self._whisper_combo = self._combo([label for _, label in _WHISPER_MODELS], [key for key, _ in _WHISPER_MODELS])
        whisper = self._settings.get("performance.whisper_model", "base")
        idx = self._whisper_combo.findData(whisper)
        if idx >= 0:
            self._whisper_combo.setCurrentIndex(idx)
        self._whisper_combo.currentIndexChanged.connect(self._on_whisper_changed)
        card_layout.addWidget(
            self._row(card, "Whisper model", "Changes apply after the next voice session starts.", self._whisper_combo)
        )

        from ..components.status_pill import StatusPill
        self._ram_pill = StatusPill(self._theme, "—", "neutral", card)
        card_layout.addWidget(
            self._row(card, "Memory usage", "RAM for the app and loaded models is sampled per response from Stage 4.", self._ram_pill)
        )
        layout.addWidget(card)

        card, card_layout = self._group("Timing & logging")
        self._timing_toggle = self._toggle(self._settings.get("performance.show_timings", True))
        self._timing_toggle.toggled.connect(self._on_timing_changed)
        card_layout.addWidget(
            self._row(card, "Show response timings", "Display STT, AI and speech timings on the Activity page.", self._timing_toggle)
        )
        self._debug_check = QCheckBox(card)
        self._debug_check.setChecked(self._settings.get("performance.debug_logging", False))
        self._debug_check.setAccessibleName("Enable debug logging")
        self._debug_check.setToolTip("Enable debug logging")
        self._debug_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self._debug_check.stateChanged.connect(self._on_debug_changed)
        card_layout.addWidget(
            self._row(card, "Debug logging", "Writes extra diagnostic details to a local log file. Never logs API keys.", self._debug_check)
        )
        layout.addWidget(card)

        layout.addStretch(1)
        return scroll

    def _build_privacy_page(self) -> QWidget:
        from ..components.status_pill import StatusPill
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
                "Shared live with the Memory page.",
                self._memory_toggle,
            )
        )
        layout.addWidget(card)

        card, card_layout = self._group("Conversation storage")
        self._save_conversations_toggle = self._toggle(self._settings.get("privacy.save_conversations", True))
        self._save_conversations_toggle.toggled.connect(self._on_save_conversations_changed)
        card_layout.addWidget(
            self._row(card, "Save conversations", "Store chat history locally in SQLite.", self._save_conversations_toggle)
        )
        self._auto_delete_combo = self._combo(["Never", "After 7 days", "After 30 days", "After 90 days"], [0, 7, 30, 90])
        auto_delete = self._settings.get("privacy.auto_delete_days", 0)
        idx = self._auto_delete_combo.findData(auto_delete)
        if idx >= 0:
            self._auto_delete_combo.setCurrentIndex(idx)
        self._auto_delete_combo.currentIndexChanged.connect(self._on_auto_delete_changed)
        card_layout.addWidget(
            self._row(card, "Auto-delete history", "Older conversations are removed automatically.", self._auto_delete_combo)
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
                "Delete all history",
                "Removes every conversation from this session. Cannot be undone.",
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
        self._privacy_wake_toggle = self._toggle(self._settings.get("voice.wake_enabled", True))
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
        key_pill = StatusPill(self._theme, "DPAPI encrypted", "success", card)
        card_layout.addWidget(
            self._row(
                card,
                "AI API keys",
                "Keys saved per connection are encrypted for this Windows user (DPAPI) and never shown or logged. A local .env file is still read at startup if present.",
                key_pill,
            )
        )
        layout.addWidget(card)

        layout.addStretch(1)
        return scroll

    # ------------------------------------------------------- builder helpers
    def _scroll_page(self) -> tuple[QScrollArea, QVBoxLayout]:
        scroll = QScrollArea(self)
        scroll.setObjectName("ScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)

        content = QWidget(scroll)
        content.setObjectName("ScrollContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        scroll.setWidget(content)
        return scroll, layout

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

    def connection_cards(self, category: str | None = None) -> list[ConnectionCard]:
        cards = list(self._connection_cards.values())
        if category in ("online", "local"):
            cards = [
                card
                for card in cards
                if str(getattr(card.connection(), "category", "")) == category
            ]
        return cards

    def add_online_button(self) -> QPushButton:
        return self._add_online_btn

    def add_local_button(self) -> QPushButton:
        return self._add_local_btn

    def fallback_toggle(self) -> ToggleSwitch:
        return self._fallback_toggle

    def fallback_combo(self) -> QComboBox:
        return self._fallback_combo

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
    def _on_theme_combo_changed(self, index: int) -> None:
        mode = self._theme_combo.itemData(index)
        if mode in ("dark", "light"):
            self.theme_requested.emit(str(mode))
            self._save_setting("general.theme", mode)

    def _on_notify_changed(self, state: int) -> None:
        self._save_setting("general.notifications", bool(state))

    # ------------------------------------------------- AI connection manager
    def _clear_layout(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _ai_service_available(self) -> bool:
        bridge = self._bridge
        if bridge is None:
            return False
        check = getattr(bridge, "has_ai_service", None)
        return bool(check()) if callable(check) else False

    def _refresh_ai_connections(self) -> None:
        """Rebuild saved connection cards and backup fallback controls from the store."""
        available = self._ai_service_available()
        for btn in (self._add_online_btn, self._add_local_btn):
            btn.setEnabled(available)
            btn.setToolTip(
                "" if available else "AI connection management is not available."
            )

        bridge = self._bridge
        self._connection_cards = {}
        for category, list_layout, empty_label in (
            ("online", self._online_list, self._online_empty),
            ("local", self._local_list, self._local_empty),
        ):
            self._clear_layout(list_layout)
            conns = list(bridge.ai_connections(category)) if available else []
            active_id = bridge.active_ai_connection_id() if available else None
            empty_label.setVisible(not conns)
            for saved in conns:
                spec = bridge.ai_provider_spec(saved.provider_id)
                card = ConnectionCard(
                    self._theme,
                    saved,
                    provider_label=getattr(spec, "display_name", "") or saved.provider_id,
                    active=(saved.id == active_id),
                    parent=self,
                )
                card.edit_requested.connect(self._on_connection_edit)
                card.test_requested.connect(self._on_connection_test)
                card.activate_requested.connect(self._on_connection_activate)
                card.delete_requested.connect(self._on_connection_delete)
                list_layout.addWidget(card)
                self._connection_cards[str(saved.id)] = card
        self._refresh_fallback_controls(available)

    def _refresh_fallback_controls(self, available: bool) -> None:
        bridge = self._bridge
        self._fallback_combo.blockSignals(True)
        self._fallback_combo.clear()
        self._fallback_hint.setText("")

        if not available:
            self._fallback_toggle.blockSignals(True)
            self._fallback_toggle.set_checked_silently(False)
            self._fallback_toggle.blockSignals(False)
            self._fallback_toggle.setEnabled(False)
            self._fallback_combo.setEnabled(False)
            self._fallback_combo.addItem("No saved connections", None)
            self._fallback_hint.setText("Backup fallback is unavailable.")
            self._fallback_combo.blockSignals(False)
            return

        enabled, fb_id = bridge.ai_fallback_settings()
        active_id = bridge.active_ai_connection_id()
        conns = list(bridge.ai_connections())
        selected_index = -1
        for saved in conns:
            spec = bridge.ai_provider_spec(saved.provider_id)
            label = f"{saved.name} ({getattr(spec, 'display_name', '') or saved.provider_id})"
            if saved.id == active_id:
                label += " — active"
            self._fallback_combo.addItem(label, saved.id)
            if saved.id == fb_id:
                selected_index = self._fallback_combo.count() - 1

        has_connections = bool(conns)
        if not has_connections:
            self._fallback_combo.addItem("No saved connections", None)
            selected_index = 0
        elif selected_index < 0:
            for index in range(self._fallback_combo.count()):
                data = self._fallback_combo.itemData(index)
                if data and data != active_id:
                    selected_index = index
                    break
            if selected_index < 0:
                selected_index = 0

        self._fallback_toggle.blockSignals(True)
        self._fallback_toggle.set_checked_silently(bool(enabled) and has_connections)
        self._fallback_toggle.blockSignals(False)
        self._fallback_toggle.setEnabled(has_connections)
        self._fallback_combo.setCurrentIndex(selected_index)
        self._fallback_combo.setEnabled(bool(enabled) and has_connections)
        self._fallback_combo.blockSignals(False)

        if not has_connections:
            self._fallback_hint.setText(
                "Save at least one AI connection to enable backup fallback."
            )
        elif enabled:
            self._fallback_hint.setText(
                "The selected backup is tried once when the active connection fails."
            )
        else:
            self._fallback_hint.setText(
                "Off — failures are reported directly without trying a backup."
            )

    def _open_connection_dialog(self, category: str, existing=None) -> None:
        if not self._ai_service_available():
            return
        dialog = ConnectionDialog(
            self._theme,
            self._bridge,
            category,
            existing=existing,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values() or {}
        try:
            if existing is not None:
                self._bridge.update_ai_connection(
                    existing.id,
                    name=values.get("name"),
                    model=values.get("model"),
                    base_url=values.get("base_url"),
                    account_id=values.get("account_id"),
                    api_key=(values.get("api_key") or None),
                    clear_api_key=bool(values.get("clear_api_key")),
                    options=values.get("options"),
                )
            else:
                activate = self._bridge.active_ai_connection_id() is None
                self._bridge.add_ai_connection(
                    name=values.get("name", ""),
                    provider_id=values.get("provider_id", ""),
                    category=category,
                    model=values.get("model", ""),
                    base_url=values.get("base_url", ""),
                    account_id=values.get("account_id", ""),
                    api_key=values.get("api_key", ""),
                    options=values.get("options") or {},
                    activate=activate,
                )
        except Exception as exc:
            logger.warning("Could not save AI connection: %s", exc)
        self._refresh_ai_connections()

    def _on_connection_edit(self, connection_id: str) -> None:
        if not self._ai_service_available():
            return
        saved = self._bridge.ai_connection(connection_id)
        if saved is None:
            self._refresh_ai_connections()
            return
        self._open_connection_dialog(saved.category, existing=saved)

    def _on_connection_test(self, connection_id: str) -> None:
        if not self._ai_service_available():
            return
        card = self._connection_cards.get(connection_id)
        if card is not None:
            card.set_testing()
        try:
            self._bridge.start_ai_saved_test(connection_id, timeout=10.0)
        except Exception as exc:
            logger.warning("Could not test AI connection: %s", exc)
            self._refresh_ai_connections()

    def _on_ai_test_finished(self, _request_id: str, _result) -> None:
        self._refresh_ai_connections()

    def _on_connection_activate(self, connection_id: str) -> None:
        if not self._ai_service_available():
            return
        try:
            self._bridge.activate_ai_connection(connection_id)
        except Exception as exc:
            logger.warning("Could not activate AI connection: %s", exc)
        self._refresh_ai_connections()

    def _on_connection_delete(self, connection_id: str) -> None:
        if not self._ai_service_available():
            return
        saved = self._bridge.ai_connection(connection_id)
        if saved is None:
            self._refresh_ai_connections()
            return
        confirmed = ConfirmDialog.ask(
            self,
            "Delete AI connection?",
            f'Remove "{saved.name}" and its saved API key from this computer? '
            "This cannot be undone.",
            confirm_text="Delete",
        )
        if confirmed:
            try:
                self._bridge.delete_ai_connection(connection_id)
            except Exception as exc:
                logger.warning("Could not delete AI connection: %s", exc)
            self._refresh_ai_connections()

    def _on_fallback_toggled(self, checked: bool) -> None:
        if not self._ai_service_available():
            return
        connection_id = self._fallback_combo.currentData()
        try:
            self._bridge.set_ai_fallback(bool(checked), connection_id or None)
        except Exception as exc:
            logger.warning("Could not update backup fallback: %s", exc)
        self._refresh_ai_connections()

    def _on_fallback_combo_changed(self, index: int) -> None:
        if self._fallback_syncing or not self._ai_service_available():
            return
        if not self._fallback_toggle.isChecked():
            return
        connection_id = self._fallback_combo.itemData(index)
        if not connection_id:
            return
        try:
            self._bridge.set_ai_fallback(True, connection_id)
        except Exception as exc:
            logger.warning("Could not update backup selection: %s", exc)
        self._refresh_ai_connections()

    def _on_style_changed(self, index: int) -> None:
        style = self._style_combo.itemData(index)
        if style:
            self._save_setting("ai.response_style", str(style))

    def _on_length_changed(self, value: int) -> None:
        shown = int(round(value / 50) * 50)
        self._length_label.setText(f"{shown} tokens")
        self._save_setting("ai.max_reply_tokens", shown)

    def _on_instructions_changed(self) -> None:
        # Debounce: only save when user stops typing
        # For simplicity, save immediately
        self._save_setting("ai.custom_instructions", self._instructions_input.toPlainText())
        self._rebuild_system_prompt()

    def _on_reply_lang_changed(self, index: int) -> None:
        lang = self._reply_lang_combo.itemData(index)
        if lang:
            self._save_setting("ai.reply_language", str(lang))
            self._rebuild_system_prompt()

    def _on_voice_changed(self, index: int) -> None:
        voice = self._voice_combo.itemData(index)
        if voice:
            self._save_setting("voice.tts_voice", str(voice))
            self._bridge.set_tts_voice(str(voice))

    def _on_speed_changed(self, value: int) -> None:
        shown = int(round(value / 5) * 5)
        self._speed_label.setText(f"{shown/100:.2f}x")
        speed = shown / 100.0
        self._save_setting("voice.tts_speed", speed)
        self._bridge.set_tts_speed(speed)

    def _on_tts_lang_changed(self, index: int) -> None:
        lang = self._tts_lang_combo.itemData(index)
        if lang:
            self._save_setting("voice.tts_lang", str(lang))
            self._bridge.set_tts_lang(str(lang))

    def _on_vad_sens_changed(self, value: int) -> None:
        shown = int(round(value / 5) * 5)
        self._vad_sens_label.setText(f"{shown}%")
        sens = shown / 100.0
        self._save_setting("voice.vad_sensitivity", sens)
        self._bridge.set_vad_sensitivity(sens)

    def _on_silence_changed(self, value: int) -> None:
        shown = int(round(value / 50) * 50)
        self._silence_label.setText(f"{shown/1000:.1f}s")
        self._save_setting("voice.silence_timeout_ms", shown)
        self._bridge.set_silence_timeout(shown)

    def _on_wake_phrase_changed(self, index: int) -> None:
        key = self._wake_phrase.itemData(index)
        if key:
            self._wake_phrase_key = str(key)
            self._save_setting("voice.wake_phrase", str(key))
            self.wake_phrase_changed.emit(str(key))
            self._bridge.set_wake_phrase(str(key))
            self._update_wake_buttons()

    def _on_wake_toggled(self, checked: bool) -> None:
        self._wake_enabled = bool(checked)
        if self._privacy_wake_toggle.isChecked() != self._wake_enabled:
            self._privacy_wake_toggle.set_checked_silently(self._wake_enabled)
        self._save_setting("voice.wake_enabled", bool(checked))
        self.wake_enabled_changed.emit(bool(checked))
        self._bridge.set_wake_word_enabled(bool(checked))

    def _on_privacy_wake_toggled(self, checked: bool) -> None:
        self._wake_enabled = bool(checked)
        if self._wake_toggle.isChecked() != self._wake_enabled:
            self._wake_toggle.set_checked_silently(self._wake_enabled)
        self._save_setting("voice.wake_enabled", bool(checked))
        self.wake_enabled_changed.emit(bool(checked))
        self._bridge.set_wake_word_enabled(bool(checked))

    def _builtin_wake_keys(self) -> set[str]:
        return {"hey_jarvis", "alexa", "hey_mycroft", "hey_rhasspy"}

    def _custom_wake_entries(self) -> list[dict[str, str]]:
        """Return custom (non-built-in) wake phrase records for persistence."""
        builtins = self._builtin_wake_keys()
        entries: list[dict[str, str]] = []
        for key, label in self._wake_phrases:
            if key in builtins:
                continue
            entries.append({"key": key, "label": label, "model_file": f"{key}.onnx"})
        return entries

    def _persist_custom_wake_phrases(self) -> None:
        self._save_setting("voice.custom_wake_phrases", self._custom_wake_entries())
        sync = getattr(self._bridge, "set_custom_wake_phrases", None)
        if callable(sync):
            sync(self._custom_wake_entries())

    def _rebuild_wake_phrase_combo(self, select_key: str | None = None) -> None:
        """Rebuild combo items in-place (keeps the existing widget/layout)."""
        target = select_key or self._settings.get("voice.wake_phrase", "hey_jarvis")
        self._wake_phrase.blockSignals(True)
        self._wake_phrase.clear()
        for key, label in self._wake_phrases:
            self._wake_phrase.addItem(label, key)
        idx = self._wake_phrase.findData(target)
        if idx < 0:
            idx = 0
        self._wake_phrase.setCurrentIndex(max(0, idx))
        self._wake_phrase.blockSignals(False)
        current = self._wake_phrase.currentData()
        if current:
            self._wake_phrase_key = str(current)
        self._update_wake_buttons()

    def _update_wake_buttons(self) -> None:
        """Enable/disable Edit/Delete for custom phrases only."""
        selected_data = self._wake_phrase.currentData()
        is_custom = selected_data is not None and str(selected_data) not in self._builtin_wake_keys()
        self._wake_edit_btn.setEnabled(is_custom)
        self._wake_delete_btn.setEnabled(is_custom)

    def _add_wake_phrase(self) -> None:
        """Add a custom wake phrase record.

        Note: custom phrases require a matching openWakeWord ONNX model file named
        ``<key>.onnx`` in the app's wakeword models directory. Built-in phrases
        are downloaded automatically; custom ones are only selectable when their
        model file is present.
        """
        from PySide6.QtWidgets import QInputDialog, QMessageBox

        key, ok = QInputDialog.getText(
            self,
            "Add custom wake phrase",
            "Wake phrase key (used as model filename <key>.onnx):",
        )
        if not ok or not key.strip():
            return
        key = key.strip().lower().replace(" ", "_")
        if not key:
            return
        if any(k == key for k, _ in self._wake_phrases):
            QMessageBox.warning(self, "Duplicate key", f"A wake phrase with key '{key}' already exists.")
            return
        label, ok = QInputDialog.getText(
            self,
            "Add custom wake phrase",
            "Display label:",
        )
        if not ok or not label.strip():
            return
        label = label.strip()
        self._wake_phrases = [*self._wake_phrases, (key, label)]
        self._persist_custom_wake_phrases()
        self._rebuild_wake_phrase_combo(select_key=key)
        idx = self._wake_phrase.findData(key)
        if idx >= 0:
            self._on_wake_phrase_changed(idx)

    def _edit_wake_phrase(self) -> None:
        """Edit the label of the currently selected custom wake phrase."""
        from PySide6.QtWidgets import QInputDialog

        key = str(self._wake_phrase.currentData() or "")
        if not key or key in self._builtin_wake_keys():
            return
        old_label = self._wake_phrase.currentText()
        new_label, ok = QInputDialog.getText(
            self,
            "Edit wake phrase",
            f"Edit label for '{key}':",
            QLineEdit.Normal,
            old_label,
        )
        if not ok or not new_label.strip():
            return
        new_label = new_label.strip()
        updated: list[tuple[str, str]] = []
        for k, l in self._wake_phrases:
            if k == key:
                updated.append((k, new_label))
            else:
                updated.append((k, l))
        self._wake_phrases = updated
        self._persist_custom_wake_phrases()
        self._rebuild_wake_phrase_combo(select_key=key)
        self._on_wake_phrase_changed(self._wake_phrase.currentIndex())

    def _delete_wake_phrase(self) -> None:
        """Delete the currently selected custom wake phrase entry."""
        from PySide6.QtWidgets import QMessageBox

        key = str(self._wake_phrase.currentData() or "")
        if not key:
            return
        if key in self._builtin_wake_keys():
            QMessageBox.warning(self, "Cannot delete", "Built-in wake phrases cannot be deleted.")
            return
        confirm = ConfirmDialog(
            self,
            "Delete wake phrase",
            f"Delete custom wake phrase '{self._wake_phrase.currentText()}'?",
            confirm_text="Delete",
            danger=True,
        )
        if confirm.exec() != QDialog.DialogCode.Accepted:
            return
        self._wake_phrases = [(k, l) for k, l in self._wake_phrases if k != key]
        self._persist_custom_wake_phrases()
        fallback = "hey_jarvis"
        self._save_setting("voice.wake_phrase", fallback)
        self._rebuild_wake_phrase_combo(select_key=fallback)
        self._on_wake_phrase_changed(self._wake_phrase.currentIndex())

    def _on_wake_add(self) -> None:
        self._add_wake_phrase()

    def _on_wake_edit(self) -> None:
        self._edit_wake_phrase()

    def _on_wake_delete(self) -> None:
        self._delete_wake_phrase()

    def _on_mute_on_start_changed(self, checked: bool) -> None:
        self._save_setting("voice.mute_on_start", bool(checked))

    def _on_whisper_changed(self, index: int) -> None:
        model = self._whisper_combo.itemData(index)
        if model:
            self._save_setting("performance.whisper_model", str(model))

    def _on_timing_changed(self, checked: bool) -> None:
        enabled = bool(checked)
        self._save_setting("performance.show_timings", enabled)
        self.timings_visibility_changed.emit(enabled)

    def _on_debug_changed(self, state: int) -> None:
        self._save_setting("performance.debug_logging", bool(state))

    def _on_save_conversations_changed(self, checked: bool) -> None:
        self._save_setting("privacy.save_conversations", bool(checked))

    def _on_auto_delete_changed(self, index: int) -> None:
        days = self._auto_delete_combo.itemData(index)
        if days is not None:
            self._save_setting("privacy.auto_delete_days", int(days))

    # -------------------------------------------------------------- internals
    def _on_theme_changed(self, _mode: str) -> None:
        apply_button_icon(self._delete_btn, "trash", "on_danger", self._theme, 15)

    def _on_store_memory_changed(self, enabled: bool) -> None:
        if self._memory_toggle.isChecked() != enabled:
            self._memory_toggle.set_checked_silently(enabled)
        if self._settings.get("privacy.memory_enabled") != bool(enabled):
            self._save_setting("privacy.memory_enabled", bool(enabled))

    def _update_delete_button(self) -> None:
        has_conversations = bool(self._store.conversations)
        self._delete_btn.setEnabled(has_conversations)
        self._delete_btn.setToolTip(
            "Delete every conversation in this session"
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
            f"All {count} conversation{'s' if count != 1 else ''} will be removed from this session. This cannot be undone.",
            confirm_text="Delete all",
        )
        if confirmed:
            self._store.clear_conversations()

    def _save_setting(self, key: str, value) -> None:
        """Save a setting to the persistent store and update local cache."""
        if self._bridge:
            ok, err = self._bridge.set_setting(key, value)
            if not ok:
                logger.warning("Failed to save setting %s: %s", key, err)
        self._settings[key] = value
        self.settings_changed.emit(str(key), value)

    def _rebuild_system_prompt(self) -> None:
        """Rebuild system prompt from custom instructions and reply language."""
        from app.core.assistant import DEFAULT_SYSTEM_PROMPT
        custom = self._settings.get("ai.custom_instructions", "")
        reply_lang = self._settings.get("ai.reply_language", "auto")
        
        parts = [DEFAULT_SYSTEM_PROMPT]
        
        if reply_lang == "en":
            parts.append("\nAlways reply in English.")
        elif reply_lang == "ja":
            parts.append("\n常に日本語で返答してください。")
        elif reply_lang == "ne":
            parts.append("\nसधै नेपालीमा उत्तर दिनुहोस्।")
        
        if custom and custom.strip():
            parts.append(f"\nAdditional instructions: {custom.strip()}")
        
        new_prompt = "".join(parts)
        if self._bridge:
            self._bridge.set_system_prompt(new_prompt)
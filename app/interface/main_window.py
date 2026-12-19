"""Main application window: sidebar + top bar + stacked pages.

Stage 3 wires the live engine through :class:`EngineBridge`: chat text and
Voice mode talk to the Assistant, which owns all AI/audio services.
Stage 6: History/Memory pages use SQLite-backed stores via EngineBridge.
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QEasingCurve, Qt, QVariantAnimation
from PySide6.QtGui import QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .bridge import EngineBridge
from .components.brand_mark import brand_icon
from .components.sidebar import Sidebar
from .components.top_bar import TopBar
from .icons import refresh_button_icons
from .mock_data import MockStore
from .pages.activity_page import ActivityPage
from .pages.chat_page import ChatPage
from .pages.history_page import HistoryPage
from .pages.memory_page import MemoryPage
from .pages.settings_page import SettingsPage
from .pages.translation_page import TranslationPage
from .pages.voice_page import VoicePage
from .stores import CombinedStoreAdapter, MockStoreAdapter
from .themes.manager import ThemeManager
from .themes.tokens import DEFAULT_THEME, WINDOW_DEFAULT_SIZE, WINDOW_MINIMUM_SIZE

PAGE_KEYS: tuple[str, ...] = (
    "chat",
    "voice",
    "translation",
    "history",
    "memory",
    "activity",
    "settings",
)

PAGE_META: dict[str, tuple[str, str]] = {
    "chat": ("Chat", "Text and voice conversations in one timeline"),
    "voice": ("Voice mode", "Hands-free conversation with interruption"),
    "translation": ("Translation", "Offline English ↔ Japanese translation and speech"),
    "history": ("Chat history", "Browse, search and manage saved conversations"),
    "memory": ("Memory", "Preferences Personal AI remembers about you"),
    "activity": ("Activity", "Model status, timings and system health"),
    "settings": ("Settings", "Customize appearance, voice, AI and privacy"),
}


class MainWindow(QMainWindow):
    def __init__(
        self,
        theme: ThemeManager,
        store: MockStore | None = None,
        bridge: EngineBridge | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if bridge is None:
            raise ValueError("MainWindow requires an EngineBridge (see app.core.bootstrap).")
        self._theme = theme
        # Stage 6: Use real stores from bridge if available, fall back to MockStore
        self._history_store = bridge.history_store()
        self._memory_store = bridge.memory_store()

        if self._history_store is not None or self._memory_store is not None:
            self._store = CombinedStoreAdapter(self._history_store, self._memory_store, self)
        else:
            self._store = store if store is not None else MockStoreAdapter(MockStore(self), self)

        self._bridge = bridge
        self._current_page = "chat"
        self._fade_anim: QVariantAnimation | None = None

        self.setWindowTitle("Personal AI")
        self.setWindowIcon(brand_icon(theme.palette, 64))
        self.setMinimumSize(*WINDOW_MINIMUM_SIZE)
        self.resize(*WINDOW_DEFAULT_SIZE)

        self._build_ui()
        self._wire_signals()
        self._register_shortcuts()
        self._size_to_screen()

        theme.theme_changed.connect(self._on_theme_changed)

        # Honor general.startup_page setting
        startup_page = "chat"
        settings_store = bridge.settings_store()
        if settings_store:
            startup_page = settings_store.get("general.startup_page")
        if startup_page not in self._pages:
            startup_page = "chat"
        self.show_page(startup_page, animate=False)

        # Restore last conversation if on chat page
        if startup_page == "chat":
            chat: ChatPage = self._pages["chat"]  # type: ignore[assignment]
            chat.restore_last_conversation()

    # ------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("AppRoot")
        self.setCentralWidget(root)

        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._sidebar = Sidebar(self._theme, root)
        layout.addWidget(self._sidebar)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)

        self._top_bar = TopBar(self._theme, root)
        right.addWidget(self._top_bar)

        self._stack = QStackedWidget(root)
        self._stack.setObjectName("PageStack")
        self._pages: dict[str, QWidget] = {
            "chat": ChatPage(self._theme, self._store, self._bridge, self._stack),
            "voice": VoicePage(
                self._theme,
                self._stack,
                wake_phrases=self._bridge.wake_phrase_choices(),
            ),
            "translation": TranslationPage(self._theme, self._bridge, self._stack),
            "history": HistoryPage(self._theme, self._store, self._stack),
            "memory": MemoryPage(self._theme, self._store, self._stack),
            "activity": ActivityPage(self._theme, self._stack, bridge=self._bridge),
            "settings": SettingsPage(
                self._theme,
                self._store,  # Settings shares memory toggle with Memory page
                self._stack,
                bridge=self._bridge,
                wake_phrases=self._bridge.wake_phrase_choices(),
            ),
        }
        self._page_order: list[str] = []
        for key in PAGE_KEYS:
            self._stack.addWidget(self._pages[key])
            self._page_order.append(key)
        right.addWidget(self._stack, 1)

        layout.addLayout(right, 1)

    def _wire_signals(self) -> None:
        self._sidebar.page_selected.connect(self.show_page)
        self._sidebar.new_conversation_requested.connect(self._new_conversation)
        self._top_bar.theme_toggle_requested.connect(self._toggle_theme)

        chat: ChatPage = self._pages["chat"]  # type: ignore[assignment]
        voice: VoicePage = self._pages["voice"]  # type: ignore[assignment]
        translation: TranslationPage = self._pages["translation"]  # type: ignore[assignment]
        history: HistoryPage = self._pages["history"]  # type: ignore[assignment]
        activity: ActivityPage = self._pages["activity"]  # type: ignore[assignment]
        settings: SettingsPage = self._pages["settings"]  # type: ignore[assignment]

        chat.voice_mode_requested.connect(self._show_voice_page)
        voice.chat_requested.connect(self._show_chat_page)
        history.open_requested.connect(self._open_conversation)
        history.new_conversation_requested.connect(self._new_conversation)
        settings.theme_requested.connect(self._set_theme_mode)
        settings.timings_visibility_changed.connect(activity.set_timings_visible)
        settings.settings_changed.connect(self._refresh_activity)

        # Activity page <-> engine
        self._bridge.timing.connect(activity.on_timing_event)
        self._bridge.error_occurred.connect(activity.on_error)
        self._bridge.ai_connections_changed.connect(self._refresh_activity)
        self._bridge.translation_models_changed.connect(self._refresh_activity)
        self._bridge.wake_state_changed.connect(self._refresh_activity)
        timings_setting = self._bridge.get_setting("performance.show_timings")
        activity.set_timings_visible(True if timings_setting is None else bool(timings_setting))

        # Chat page <-> engine
        chat.history_changed.connect(self._bridge.set_history)
        chat.speak_replies_changed.connect(self._on_speak_replies_changed)
        self._bridge.user_utterance.connect(chat.on_user_utterance)
        self._bridge.reply_started.connect(chat.on_reply_started)
        self._bridge.reply_delta.connect(chat.on_reply_delta)
        self._bridge.reply_finished.connect(chat.on_reply_finished)
        self._bridge.error_occurred.connect(chat.on_error_occurred)
        self._bridge.state_changed.connect(chat.on_engine_state)

        # Voice page <-> engine
        self._bridge.state_changed.connect(voice.set_state)
        voice.stop_requested.connect(self._bridge.stop_response)
        voice.restart_requested.connect(self._bridge.restart_session)
        voice.mute_changed.connect(self._bridge.set_muted)
        voice.wake_enabled_changed.connect(self._bridge.set_wake_word_enabled)
        voice.wake_phrase_changed.connect(self._bridge.set_wake_phrase)
        voice.continuous_listen_changed.connect(self._on_voice_continuous_listen_changed)
        voice.end_conversation_requested.connect(self._bridge.end_conversation)
        voice.push_to_talk_requested.connect(self._bridge.push_to_talk)
        self._bridge.mic_status_changed.connect(voice.set_mic_status)
        self._bridge.wake_state_changed.connect(voice.set_wake_state)
        self._bridge.wake_detected.connect(voice.on_wake_detected)
        # Apply persisted continuous-listen setting.
        try:
            continuous = bool(self._bridge.get_setting("voice.continuous_listen"))
        except Exception:
            continuous = False
        voice.set_continuous_listen(continuous)
        settings.set_continuous_listen(continuous)
        # continuous_listen is already applied to Assistant in bootstrap.py, don't send duplicate command

        # Apply persisted barge-in setting (NOT in Assistant constructor, must apply via bridge)
        barge_in_setting = self._bridge.get_setting("voice.barge_in")
        barge_in = True if barge_in_setting is None else bool(barge_in_setting)
        voice.set_barge_in(barge_in)
        self._bridge.set_barge_in(barge_in)

        # Apply persisted input language setting (NOT in Assistant constructor, must apply via bridge)
        input_lang_setting = self._bridge.get_setting("voice.input_language")
        input_lang = "auto" if input_lang_setting is None else str(input_lang_setting)
        voice.set_input_language(input_lang)
        self._bridge.set_input_language(input_lang)

        # Settings voice controls <-> engine (settings calls bridge directly; only sync state from engine)
        self._bridge.wake_state_changed.connect(settings.set_wake_state)
        self._bridge.mic_status_changed.connect(settings.set_mic_status)
        settings.continuous_listen_changed.connect(voice.set_continuous_listen)
        settings.barge_in_changed.connect(self._bridge.set_barge_in)
        settings.input_language_changed.connect(self._bridge.set_input_language)

        # VoicePage direct controls -> engine
        voice.barge_in_changed.connect(self._bridge.set_barge_in)
        voice.input_language_changed.connect(self._bridge.set_input_language)

        # Sidebar dynamic status
        self._sidebar.set_bridge(self._bridge)
        self._bridge.ai_connections_changed.connect(self._sidebar._refresh_status)

        # Voice page dynamic engine info
        self._bridge.ai_connections_changed.connect(self._on_ai_connections_changed)

        # Translation page <-> engine
        self._bridge.translation_started.connect(translation.on_translation_started)
        self._bridge.translation_completed.connect(translation.on_translation_completed)
        self._bridge.translation_failed.connect(translation.on_translation_failed)
        self._bridge.translation_speech.connect(translation.on_speech_state)
        self._bridge.translation_models_changed.connect(translation.on_models_changed)
        self._bridge.translation_model_progress.connect(translation.on_model_progress)
        self._bridge.translation_model_operation.connect(translation.on_model_operation)
        self._bridge.translation_catalog_changed.connect(translation.on_catalog_changed)

        self._bridge.set_history(chat.history())

    def _register_shortcuts(self) -> None:
        self._shortcuts: list[QShortcut] = []

        def add(sequence: str, callback) -> None:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)

        add("Ctrl+N", self._new_conversation)
        for index, key in enumerate(PAGE_KEYS, start=1):
            add(f"Ctrl+{index}", lambda k=key: self.show_page(k))

    def _size_to_screen(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        width = min(WINDOW_DEFAULT_SIZE[0], max(WINDOW_MINIMUM_SIZE[0], available.width() - 60))
        height = min(WINDOW_DEFAULT_SIZE[1], max(WINDOW_MINIMUM_SIZE[1], available.height() - 60))
        self.resize(width, height)
        frame = self.frameGeometry()
        frame.moveCenter(available.center())
        self.move(frame.topLeft())

    # ------------------------------------------------------------ navigation
    def show_page(self, key: str, animate: bool = True) -> None:
        if key not in self._pages:
            raise ValueError(f"Unknown page: {key!r}")
        page = self._pages[key]
        previous = self._current_page
        changed = key != self._current_page or self._stack.currentWidget() is not page
        self._current_page = key
        if changed:
            self._stack.setCurrentWidget(page)
        if changed and key != previous:
            # Keep the voice session alive across navigation so in-progress TTS
            # replies are not cut off when the user switches pages. The session
            # is started when Voice is opened and stopped explicitly by the user
            # (or on app shutdown).
            if key == "voice":
                self._bridge.start_session()
            # Translation speech is click-only and must never keep playing on
            # another page; the replay cache stays until Clear or a new result.
            if previous == "translation":
                self._bridge.stop_translation_speech()
            if key == "translation" and isinstance(page, TranslationPage):
                page.refresh_models()
        self._sidebar.set_active(key)
        title, subtitle = PAGE_META[key]
        self._top_bar.set_page(title, subtitle)
        if changed and animate:
            self._fade_in_stack()

    def current_page_key(self) -> str:
        return self._current_page

    def _new_conversation(self) -> None:
        chat: ChatPage = self._pages["chat"]  # type: ignore[assignment]
        chat.new_conversation()
        self.show_page("chat")

    def _open_conversation(self, conversation_id: str) -> None:
        chat: ChatPage = self._pages["chat"]  # type: ignore[assignment]
        chat.load_conversation(conversation_id)
        self.show_page("chat")

    def _refresh_activity(self, *_args) -> None:
        """Refresh Activity status after a relevant setting/service change."""
        activity = self._pages.get("activity")
        if activity is not None:
            activity.refresh_status()  # type: ignore[attr-defined]

    def _on_speak_replies_changed(self, enabled: bool) -> None:
        # Pre-start the speech worker so the first spoken text reply loads faster.
        if enabled:
            self._bridge.warmup_tts()

    def _on_voice_continuous_listen_changed(self, enabled: bool) -> None:
        enabled = bool(enabled)
        settings: SettingsPage = self._pages["settings"]  # type: ignore[assignment]
        settings.set_continuous_listen(enabled, save=True)
        self._bridge.set_continuous_listen(enabled)

    def _on_ai_connections_changed(self) -> None:
        """Update VoicePage with dynamic AI provider/model info."""
        voice: VoicePage = self._pages["voice"]  # type: ignore[assignment]
        try:
            snapshot = self._bridge.engine_status_snapshot()
            voice.update_engine_info(snapshot)
        except Exception:
            pass

    def _show_voice_page(self) -> None:
        self.show_page("voice")

    def _show_chat_page(self) -> None:
        self.show_page("chat")

    # ----------------------------------------------------------------- theme
    def _toggle_theme(self) -> None:
        new_mode = "light" if self._theme.mode == "dark" else "dark"
        self._set_theme_mode(new_mode)

    def _set_theme_mode(self, mode: str) -> None:
        app = QApplication.instance()
        if self._theme.mode == mode:
            self._pages["settings"].set_theme(mode)  # type: ignore[attr-defined]
            return
        self._theme.set_mode(mode, app)

    def _on_theme_changed(self, mode: str) -> None:
        settings: SettingsPage = self._pages["settings"]  # type: ignore[assignment]
        settings.set_theme(mode)
        self.setWindowIcon(brand_icon(self._theme.palette, 64))
        refresh_button_icons(self, self._theme)

    def _fade_in_stack(self) -> None:
        if not self.isVisible():
            return
        previous = self._fade_anim
        self._fade_anim = None
        if previous is not None:
            # A finished animation deletes itself; drop it before a new fade.
            previous.stop()
            previous.deleteLater()
        effect = QGraphicsOpacityEffect(self._stack)
        effect.setOpacity(0.0)
        self._stack.setGraphicsEffect(effect)

        anim = QVariantAnimation(self)
        anim.setDuration(160)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def on_value(value, e=effect) -> None:
            if self._stack.graphicsEffect() is e:
                e.setOpacity(float(value))

        def on_finished(e=effect, a=anim) -> None:
            # The animation is deleted here, so forget the Python reference too.
            if self._fade_anim is a:
                self._fade_anim = None
            if self._stack.graphicsEffect() is e:
                self._stack.setGraphicsEffect(None)
            a.deleteLater()

        anim.valueChanged.connect(on_value)
        anim.finished.connect(on_finished)
        self._fade_anim = anim
        anim.start()

    def closeEvent(self, event) -> None:  # noqa: N802
        # Stop the worker thread, audio devices and the speech worker process.
        try:
            self._bridge.shutdown()
        except Exception:
            pass
        super().closeEvent(event)

    # ------------------------------------------------------------- accessors
    def bridge(self) -> EngineBridge:
        return self._bridge

    def theme_manager(self) -> ThemeManager:
        return self._theme

    def store(self) -> MockStore:
        return self._store

    def sidebar(self) -> Sidebar:
        return self._sidebar

    def top_bar(self) -> TopBar:
        return self._top_bar

    def page(self, key: str) -> QWidget:
        return self._pages[key]

    def chat_page(self) -> ChatPage:
        return self._pages["chat"]  # type: ignore[return-value]

    def voice_page(self) -> VoicePage:
        return self._pages["voice"]  # type: ignore[return-value]

    def translation_page(self) -> TranslationPage:
        return self._pages["translation"]  # type: ignore[return-value]

    def history_page(self) -> HistoryPage:
        return self._pages["history"]  # type: ignore[return-value]

    def memory_page(self) -> MemoryPage:
        return self._pages["memory"]  # type: ignore[return-value]

    def activity_page(self) -> ActivityPage:
        return self._pages["activity"]  # type: ignore[return-value]

    def settings_page(self) -> SettingsPage:
        return self._pages["settings"]  # type: ignore[return-value]


# ---------------------------------------------------------------- app startup
def configure_application(app: QApplication) -> None:
    """Apply app-wide style and font settings."""
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(["Segoe UI Variable Text", "Segoe UI", "Yu Gothic UI", "Nirmala UI"])
    font.setPointSize(10)
    app.setFont(font)
    app.setApplicationName("Personal AI")
    app.setApplicationDisplayName("Personal AI")
    app.setOrganizationName("Personal AI")


def run(argv: list[str] | None = None) -> int:
    """Create the QApplication and main window, then enter the event loop."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(argv if argv is not None else sys.argv)
    configure_application(app)

    theme = ThemeManager(DEFAULT_THEME, app)
    theme.apply(app)

    # Imported lazily so the UI module itself stays free of AI/audio imports.
    from app.core.config import configure_cpu_environment

    configure_cpu_environment()
    from app.core.bootstrap import create_assistant

    assistant = create_assistant()
    bridge = EngineBridge(assistant)
    window = MainWindow(theme, bridge=bridge)
    window.show()
    try:
        return int(app.exec())
    finally:
        bridge.shutdown()

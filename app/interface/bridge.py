"""Qt adapter between the PySide6-free :class:`Assistant` and the widgets.

The bridge is a ``QObject`` living in the GUI thread. It converts Assistant
events (emitted on the worker thread) into Qt signals — Qt queues them to the
GUI thread automatically — and forwards UI commands to the Assistant. It also
owns the conversation history snapshot the engine reads for voice turns
(thread-safe, so the worker can take a snapshot at any time).

Stage 6: Exposes HistoryStore and MemoryStore for persistent storage access.
Stage 7: Exposes SettingsStore for persistent settings access.
"""

from __future__ import annotations

import threading
from typing import Sequence

from PySide6.QtCore import QObject, Signal

from app.core.events import (
    AssistantEvent,
    ErrorOccurred,
    MicStatusChanged,
    ReplyDelta,
    ReplyFinished,
    ReplyStarted,
    StateChanged,
    TimingEvent,
    UserUtterance,
    WakeStateChanged,
    WakeWordDetected,
)
from app.core.settings import SettingsStore
from app.storage import HistoryStore, MemoryStore
from app.voice.wake_word import wake_phrase_choices
from app.translation.language_detector import LANGUAGES, SUPPORTED_PAIRS
from app.translation.translation_manager import (
    MAX_TEXT_CHARS,
    ModelInstallProgress,
    ModelOperationFinished,
    ModelStatusChanged,
    SpeechStateChanged,
    TranslationCompleted,
    TranslationFailed,
    TranslationStarted,
)


class EngineBridge(QObject):
    state_changed = Signal(str, str)  # state key, detail
    user_utterance = Signal(str, str, str)  # text, language, source
    reply_started = Signal()
    reply_delta = Signal(str)
    reply_finished = Signal(str, bool)  # text, cancelled
    error_occurred = Signal(str)
    timing = Signal(object)  # TimingEvent (see app.core.events)
    wake_state_changed = Signal(bool, str, str, bool, str)  # enabled, key, label, available, detail
    wake_detected = Signal(str, float)  # phrase label, score
    mic_status_changed = Signal(bool, bool, str)  # active, muted, detail

    # Offline translation events (queued to the GUI thread automatically).
    translation_started = Signal(str, str, str)  # request id, from code, to code
    translation_completed = Signal(
        str, str, str, str, str, float
    )  # request id, source, translated, from, to, elapsed
    translation_failed = Signal(str, str, str)  # request id, message, code
    translation_speech = Signal(str, str)  # state, detail
    translation_models_changed = Signal(object)  # tuple of ModelStatus
    translation_model_progress = Signal(object)  # InstallProgress
    translation_model_operation = Signal(
        str, str, str, bool, str, bool, object
    )  # action, from, to, ok, message, cancelled, statuses

    def __init__(self, assistant, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._assistant = assistant
        self._history_lock = threading.Lock()
        self._history: list[dict[str, str]] = []
        self._translation = getattr(assistant, "translation", None)
        # Stage 6: History and Memory stores (attached by bootstrap)
        self._history_store: HistoryStore | None = getattr(assistant, "_history_store", None)
        self._memory_store: MemoryStore | None = getattr(assistant, "_memory_store", None)
        # Stage 7: Settings store (attached by bootstrap)
        self._settings_store: SettingsStore | None = getattr(assistant, "_settings_store", None)

        assistant.add_listener(self._on_event)
        setter = getattr(assistant, "set_history_provider", None)
        if callable(setter):
            setter(self.snapshot_history)
        translation_adder = getattr(self._translation, "add_listener", None)
        if callable(translation_adder):
            translation_adder(self._on_translation_event)

    # ---------------------------------------------------- engine -> Qt signals
    def _on_event(self, event: AssistantEvent) -> None:
        if isinstance(event, StateChanged):
            state = event.state.value if hasattr(event.state, "value") else str(event.state)
            self.state_changed.emit(state, event.detail)
        elif isinstance(event, UserUtterance):
            self.user_utterance.emit(event.text, event.language, event.source)
        elif isinstance(event, ReplyStarted):
            self.reply_started.emit()
        elif isinstance(event, ReplyDelta):
            self.reply_delta.emit(event.text)
        elif isinstance(event, ReplyFinished):
            self.reply_finished.emit(event.text, bool(event.cancelled))
        elif isinstance(event, ErrorOccurred):
            self.error_occurred.emit(event.message)
        elif isinstance(event, TimingEvent):
            self.timing.emit(event)
        elif isinstance(event, WakeWordDetected):
            self.wake_detected.emit(event.phrase, float(event.score))
        elif isinstance(event, WakeStateChanged):
            self.wake_state_changed.emit(
                bool(event.enabled),
                event.phrase,
                event.label,
                bool(event.available),
                event.detail,
            )
        elif isinstance(event, MicStatusChanged):
            self.mic_status_changed.emit(
                bool(event.active), bool(event.muted), event.detail
            )

    # ------------------------------------------ translation events/commands
    def _on_translation_event(self, event) -> None:
        if isinstance(event, TranslationStarted):
            self.translation_started.emit(
                event.request_id, event.from_code, event.to_code
            )
        elif isinstance(event, TranslationCompleted):
            self.translation_completed.emit(
                event.request_id,
                event.source_text,
                event.translated_text,
                event.from_code,
                event.to_code,
                float(event.elapsed_s),
            )
        elif isinstance(event, TranslationFailed):
            self.translation_failed.emit(event.request_id, event.message, event.code)
        elif isinstance(event, SpeechStateChanged):
            self.translation_speech.emit(event.state, event.detail)
        elif isinstance(event, ModelStatusChanged):
            self.translation_models_changed.emit(tuple(event.statuses))
        elif isinstance(event, ModelInstallProgress):
            self.translation_model_progress.emit(event.progress)
        elif isinstance(event, ModelOperationFinished):
            self.translation_model_operation.emit(
                event.action,
                event.from_code,
                event.to_code,
                bool(event.ok),
                event.message,
                bool(event.cancelled),
                tuple(event.statuses),
            )

    def _call_translation(self, name: str, *args, default=None):
        translation = self._translation
        if translation is None:
            return default
        method = getattr(translation, name, None)
        if not callable(method):
            return default
        try:
            return method(*args)
        except Exception:
            return default

    def has_translation(self) -> bool:
        return self._translation is not None

    def translate_text(self, text: str, source: str = "auto", target: str = "ja") -> str | None:
        return self._call_translation("translate", text, source, target)

    def speak_translation(self, text: str, lang: str) -> None:
        self._call_translation("speak_translation", text, lang)

    def stop_translation_speech(self) -> None:
        self._call_translation("stop_speech")

    def discard_translation_speech(self) -> None:
        self._call_translation("discard_speech")

    def install_translation_model(self, from_code: str, to_code: str) -> None:
        self._call_translation("install_model", from_code, to_code)

    def cancel_translation_install(self, from_code: str, to_code: str) -> None:
        self._call_translation("cancel_install", from_code, to_code)

    def remove_translation_model(self, from_code: str, to_code: str) -> None:
        self._call_translation("remove_model", from_code, to_code)

    def refresh_translation_models(self) -> None:
        self._call_translation("refresh_models")

    def translation_model_statuses(self) -> tuple:
        result = self._call_translation("model_statuses", default=())
        return tuple(result or ())

    @staticmethod
    def translation_languages() -> tuple[tuple[str, str], ...]:
        return tuple((code, language.label) for code, language in LANGUAGES.items())

    @staticmethod
    def translation_pairs() -> tuple[tuple[str, str], ...]:
        return tuple(SUPPORTED_PAIRS)

    @staticmethod
    def translation_max_chars() -> int:
        return MAX_TEXT_CHARS

    @staticmethod
    def wake_phrase_choices() -> tuple[tuple[str, str], ...]:
        return wake_phrase_choices()

    # ------------------------------------------------------------- storage (Stage 6)
    def history_store(self) -> HistoryStore | None:
        return self._history_store

    def memory_store(self) -> MemoryStore | None:
        return self._memory_store

    # ------------------------------------------------------------- settings (Stage 7)
    def settings_store(self) -> SettingsStore | None:
        return self._settings_store

    def get_setting(self, key: str) -> Any:
        """Get a setting value (returns default if not set)."""
        store = self._settings_store
        if store is None:
            return None
        return store.get(key)

    def get_all_settings(self) -> dict:
        """Get all settings as a flat dict."""
        store = self._settings_store
        if store is None:
            return {}
        return store.get_all()

    def set_setting(self, key: str, value: Any) -> tuple[bool, str]:
        """Set a setting value with validation. Returns (success, error_message)."""
        store = self._settings_store
        if store is None:
            return False, "Settings store not available"
        return store.set(key, value)

    def set_settings(self, values: dict) -> tuple[bool, str]:
        """Set multiple settings atomically. Returns (success, error_message)."""
        store = self._settings_store
        if store is None:
            return False, "Settings store not available"
        return store.set_many(values)

    def reset_settings_to_defaults(self, prefix: str | None = None) -> None:
        """Reset settings to defaults (optionally only a section)."""
        store = self._settings_store
        if store is not None:
            store.reset_to_defaults(prefix)

    # ------------------------------------------------------------- history
    def set_history(self, history: Sequence[dict]) -> None:
        cleaned = [
            {"role": str(item.get("role", "")), "content": str(item.get("content", ""))}
            for item in history
            if isinstance(item, dict)
        ]
        with self._history_lock:
            self._history = cleaned

    def snapshot_history(self) -> list[dict[str, str]]:
        with self._history_lock:
            return [dict(item) for item in self._history]

    # -------------------------------------------------------------- commands
    def start_session(self) -> None:
        self._assistant.start_session()

    def stop_session(self) -> None:
        self._assistant.stop_session()

    def restart_session(self) -> None:
        self._assistant.restart_session()

    def send_text(self, text: str, history: Sequence[dict] | None = None, *, speak: bool = False) -> None:
        data = self.snapshot_history() if history is None else list(history)
        self._assistant.send_text(text, data, speak=bool(speak))

    def regenerate(self, history: Sequence[dict] | None = None, *, speak: bool = False) -> None:
        data = self.snapshot_history() if history is None else list(history)
        self._assistant.regenerate(data, speak=bool(speak))

    def warmup_tts(self) -> None:
        self._assistant.warmup_tts()

    def stop_response(self) -> None:
        self._assistant.stop_response()

    def set_muted(self, muted: bool) -> None:
        self._assistant.set_muted(bool(muted))

    def set_wake_word_enabled(self, enabled: bool) -> None:
        self._assistant.set_wake_word_enabled(bool(enabled))

    def set_wake_phrase(self, phrase: str) -> None:
        self._assistant.set_wake_phrase(str(phrase))

    def push_to_talk(self) -> None:
        self._assistant.push_to_talk()

    # --- Settings that affect runtime behavior ---
    def set_vad_sensitivity(self, sensitivity: float) -> None:
        self._assistant.set_vad_sensitivity(float(sensitivity))

    def set_silence_timeout(self, timeout_ms: int) -> None:
        self._assistant.set_silence_timeout(int(timeout_ms))

    def set_tts_voice(self, voice: str) -> None:
        self._assistant.set_tts_voice(str(voice))

    def set_tts_speed(self, speed: float) -> None:
        self._assistant.set_tts_speed(float(speed))

    def set_tts_lang(self, lang: str) -> None:
        self._assistant.set_tts_lang(str(lang))

    def set_system_prompt(self, system_prompt: str) -> None:
        self._assistant.set_system_prompt(str(system_prompt))

    def shutdown(self) -> None:
        translation_remover = getattr(self._translation, "remove_listener", None)
        if callable(translation_remover):
            try:
                translation_remover(self._on_translation_event)
            except Exception:
                pass
        remover = getattr(self._assistant, "remove_listener", None)
        if callable(remover):
            try:
                remover(self._on_event)
            except Exception:
                pass
        self._assistant.shutdown()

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

from concurrent.futures import ThreadPoolExecutor
import threading
from typing import Any, Sequence
import uuid

from PySide6.QtCore import QObject, Signal

from app.ai.providers.base import ConnectionTestResult
from app.ai.providers.catalog import get_provider_spec, list_provider_specs
from app.ai.providers.factory import ConnectionConfig
from app.core.ai_connections import AIConnectionService
from app.core.events import (
    AssistantEvent,
    BackupFallbackUsed,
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
    CatalogChanged,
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
    translation_catalog_changed = Signal(object)  # CatalogSnapshot | None
    # Multi-provider AI connection management signals.
    ai_connections_changed = Signal()
    ai_fallback_used = Signal(str, str, str)  # primary_label, backup_label, reason
    ai_test_finished = Signal(str, object)  # request_id, ConnectionTestResult
    ai_models_discovered = Signal(str, object, str)  # request_id, list[ModelInfo], error_message

    # Settings change signal
    settings_changed = Signal(str, object)  # key, value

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
        # Stage 7.5: Multi-provider AI connection service (attached by bootstrap)
        self._ai_service: AIConnectionService | None = getattr(assistant, "_ai_service", None)
        self._closing = False
        self._ai_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ai-conn")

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
        elif isinstance(event, BackupFallbackUsed):
            self.ai_fallback_used.emit(
                event.primary_label, event.backup_label, event.reason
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
        elif isinstance(event, CatalogChanged):
            self.translation_catalog_changed.emit(event.snapshot)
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

    def install_translation_model(self, from_code: str, to_code: str, package=None) -> None:
        self._call_translation("install_model", from_code, to_code, package)

    def cancel_translation_install(self, from_code: str, to_code: str) -> None:
        self._call_translation("cancel_install", from_code, to_code)

    def remove_translation_model(self, from_code: str, to_code: str) -> None:
        self._call_translation("remove_model", from_code, to_code)

    def refresh_translation_models(self) -> None:
        self._call_translation("refresh_models")

    def refresh_translation_catalog(self) -> None:
        self._call_translation("refresh_catalog")

    def translation_catalog_snapshot(self):
        return self._call_translation("catalog_snapshot", default=None)

    def translation_model_statuses(self) -> tuple:
        result = self._call_translation("model_statuses", default=())
        return tuple(result or ())

    def translation_languages(self) -> tuple[tuple[str, str], ...]:
        labels: dict[str, str] = {code: lang.label for code, lang in LANGUAGES.items()}
        snapshot = self.translation_catalog_snapshot()
        if snapshot is not None:
            for code, name in snapshot.languages():
                labels.setdefault(code, name)
        for status in self.translation_model_statuses():
            for code in (str(getattr(status, "from_code", "")), str(getattr(status, "to_code", ""))):
                if code and code not in labels:
                    labels[code] = code
        # Keep stable common languages first, then others alphabetically.
        order = ["en", "ja"]
        ordered = [(code, labels[code]) for code in order if code in labels]
        ordered.extend(
            sorted(
                ((code, name) for code, name in labels.items() if code not in order),
                key=lambda item: (str(item[1]).casefold(), item[0]),
            )
        )
        return tuple(ordered)

    def translation_pairs(self) -> tuple[tuple[str, str], ...]:
        snapshot = self.translation_catalog_snapshot()
        if snapshot is not None:
            pairs = tuple(snapshot.pairs())
            if pairs:
                return pairs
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
        ok, err = store.set(key, value)
        if ok:
            self.settings_changed.emit(key, value)
        return ok, err

    def set_settings(self, values: dict) -> tuple[bool, str]:
        """Set multiple settings atomically. Returns (success, error_message)."""
        store = self._settings_store
        if store is None:
            return False, "Settings store not available"
        ok, err = store.set_many(values)
        if ok:
            for key, value in values.items():
                self.settings_changed.emit(key, value)
        return ok, err

    def reset_settings_to_defaults(self, prefix: str | None = None) -> None:
        """Reset settings to defaults (optionally only a section)."""
        store = self._settings_store
        if store is not None:
            store.reset_to_defaults(prefix)
            # Emit for all reset keys
            for spec in store._get_all_specs():
                if prefix is None or spec.key.startswith(prefix):
                    self.settings_changed.emit(spec.key, spec.default)

    def engine_status_snapshot(self) -> dict:
        """Return safe, generic service status for the Activity page.

        No credentials, endpoints or engine-specific library names are exposed.
        Missing components degrade to neutral defaults instead of raising.
        """
        store = self._settings_store

        def setting(key: str, default):
            if store is None:
                return default
            try:
                value = store.get(key)
            except Exception:
                return default
            return default if value is None else value

        active_label = "Unconfigured"
        ai_ready = False
        svc = self._ai_service
        if svc is not None:
            try:
                info = svc.active_connection_info()
                label = str(getattr(info, "label", "") or "").strip()
                if label:
                    active_label = label
                    ai_ready = label.lower() != "unconfigured"
            except Exception:
                pass

        installed = 0
        try:
            for status in self.translation_model_statuses():
                if getattr(status, "installed", False):
                    installed += 1
        except Exception:
            pass

        svc = self._ai_service
        active_provider = ""
        active_model = ""
        if svc is not None:
            try:
                info = svc.active_connection_info()
                active_provider = str(getattr(info, "provider_id", "") or "")
                active_model = str(getattr(info, "model", "") or "")
            except Exception:
                pass

        return {
            "ai_label": active_label,
            "ai_ready": ai_ready,
            "ai_provider": active_provider,
            "ai_model": active_model,
            "stt_model": str(setting("performance.whisper_model", "base")),
            "tts_voice": str(setting("voice.tts_voice", "jf_alpha")),
            "tts_speed": float(setting("voice.tts_speed", 1.0)),
            "tts_lang": str(setting("voice.tts_lang", "j")),
            "wake_enabled": bool(setting("voice.wake_enabled", True)),
            "translation_installed": installed,
        }

    # ------------------------------------------------- AI connection manager
    def has_ai_service(self) -> bool:
        return self._ai_service is not None

    @staticmethod
    def ai_provider_specs(category: str | None = None) -> tuple:
        return list_provider_specs(category)  # type: ignore[arg-type]

    @staticmethod
    def ai_provider_spec(provider_id: str):
        return get_provider_spec(provider_id)

    def ai_connections(self, category: str | None = None) -> list:
        svc = self._ai_service
        if svc is None:
            return []
        return svc.list_connections(category)  # type: ignore[arg-type]

    def ai_connection(self, connection_id: str):
        svc = self._ai_service
        if svc is None:
            return None
        return svc.get_connection(connection_id)

    def active_ai_connection_id(self) -> str | None:
        svc = self._ai_service
        if svc is None:
            return None
        return svc.active_connection_id()

    def ai_fallback_settings(self) -> tuple[bool, str | None]:
        svc = self._ai_service
        if svc is None:
            return False, None
        return svc.fallback_settings()

    def add_ai_connection(
        self,
        *,
        name: str,
        provider_id: str,
        category: str | None = None,
        model: str = "",
        base_url: str = "",
        account_id: str = "",
        api_key: str = "",
        options: dict | None = None,
        activate: bool = False,
        last_status: str = "",
        last_status_message: str = "",
    ):
        svc = self._ai_service
        if svc is None:
            raise RuntimeError("AI connection service is not available.")
        saved = svc.add_connection(
            name=name,
            provider_id=provider_id,
            category=category,  # type: ignore[arg-type]
            model=model,
            base_url=base_url,
            account_id=account_id,
            api_key=api_key,
            options=options,
            activate=activate,
            last_status=last_status,
            last_status_message=last_status_message,
        )
        self.ai_connections_changed.emit()
        return saved

    def update_ai_connection(
        self,
        connection_id: str,
        *,
        name: str | None = None,
        provider_id: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        account_id: str | None = None,
        api_key: str | None = None,
        clear_api_key: bool = False,
        options: dict | None = None,
    ):
        svc = self._ai_service
        if svc is None:
            raise RuntimeError("AI connection service is not available.")
        saved = svc.update_connection(
            connection_id,
            name=name,
            provider_id=provider_id,
            model=model,
            base_url=base_url,
            account_id=account_id,
            api_key=api_key,
            clear_api_key=clear_api_key,
            options=options,
        )
        self.ai_connections_changed.emit()
        return saved

    def delete_ai_connection(self, connection_id: str) -> bool:
        svc = self._ai_service
        if svc is None:
            return False
        ok = svc.delete_connection(connection_id)
        if ok:
            self.ai_connections_changed.emit()
        return ok

    def activate_ai_connection(self, connection_id: str):
        svc = self._ai_service
        if svc is None:
            raise RuntimeError("AI connection service is not available.")
        saved = svc.activate_connection(connection_id)
        self.ai_connections_changed.emit()
        return saved

    def set_ai_fallback(self, enabled: bool, connection_id: str | None = None) -> None:
        svc = self._ai_service
        if svc is None:
            return
        svc.set_fallback(enabled, connection_id)
        self.ai_connections_changed.emit()

    def start_ai_connection_test(
        self,
        config: ConnectionConfig,
        *,
        api_key: str = "",
        existing_connection_id: str | None = None,
        timeout: float = 10.0,
    ) -> str:
        req_id = uuid.uuid4().hex[:10]
        svc = self._ai_service
        if svc is None or self._closing:
            self.ai_test_finished.emit(
                req_id,
                ConnectionTestResult(
                    ok=False,
                    status="not_configured",
                    message="AI connection service is not available.",
                ),
            )
            return req_id

        def _work() -> None:
            try:
                res = svc.test_unsaved_connection(
                    config,
                    api_key=api_key,
                    existing_connection_id=existing_connection_id,
                    timeout=timeout,
                )
            except Exception as exc:
                res = ConnectionTestResult(
                    ok=False,
                    status="error",
                    message=f"Connection test failed ({type(exc).__name__}).",
                )
            if not self._closing:
                self.ai_test_finished.emit(req_id, res)

        self._ai_executor.submit(_work)
        return req_id

    def start_ai_saved_test(self, connection_id: str, *, timeout: float = 10.0) -> str:
        req_id = uuid.uuid4().hex[:10]
        svc = self._ai_service
        if svc is None or self._closing:
            self.ai_test_finished.emit(
                req_id,
                ConnectionTestResult(
                    ok=False,
                    status="not_configured",
                    message="AI connection service is not available.",
                ),
            )
            return req_id

        def _work() -> None:
            try:
                res = svc.test_saved_connection(connection_id, timeout=timeout)
            except Exception as exc:
                res = ConnectionTestResult(
                    ok=False,
                    status="error",
                    message=f"Connection test failed ({type(exc).__name__}).",
                )
            if not self._closing:
                self.ai_connections_changed.emit()
                self.ai_test_finished.emit(req_id, res)

        self._ai_executor.submit(_work)
        return req_id

    def start_ai_model_discovery(
        self,
        config: ConnectionConfig,
        *,
        api_key: str = "",
        existing_connection_id: str | None = None,
        timeout: float = 10.0,
    ) -> str:
        req_id = uuid.uuid4().hex[:10]
        svc = self._ai_service
        if svc is None or self._closing:
            self.ai_models_discovered.emit(req_id, [], "AI connection service is not available.")
            return req_id

        def _work() -> None:
            try:
                models = svc.discover_models(
                    config,
                    api_key=api_key,
                    existing_connection_id=existing_connection_id,
                    timeout=timeout,
                )
                err_msg = ""
            except Exception as exc:
                models = []
                err_msg = str(exc) or f"Could not load models ({type(exc).__name__})."
            if not self._closing:
                self.ai_models_discovered.emit(req_id, models, err_msg)

        self._ai_executor.submit(_work)
        return req_id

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

    def set_continuous_listen(self, enabled: bool) -> None:
        setter = getattr(self._assistant, "set_continuous_listen", None)
        if callable(setter):
            setter(bool(enabled))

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

    def set_barge_in(self, enabled: bool) -> None:
        setter = getattr(self._assistant, "set_barge_in", None)
        if callable(setter):
            setter(bool(enabled))

    def set_input_language(self, language: str) -> None:
        setter = getattr(self._assistant, "set_input_language", None)
        if callable(setter):
            setter(str(language))

    def end_conversation(self) -> None:
        setter = getattr(self._assistant, "end_conversation", None)
        if callable(setter):
            setter()

    def shutdown(self) -> None:
        self._closing = True
        try:
            self._ai_executor.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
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

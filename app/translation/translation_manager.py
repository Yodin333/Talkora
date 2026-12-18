"""Orchestrator for offline translation and click-only speech.

PySide6-free. Mirrors the threading model used by :class:`app.core.assistant.Assistant`:

* One daemon worker thread (``translation-worker``) owns all mutable state and
  listens on a bounded command queue. It never blocks: translation, model
  install/remove and speech synthesis each run on short-lived helper threads
  and report back through an internal event queue. Playback and translation
  progress are polled from the worker loop, so Stop / Clear / a new request are
  handled within one poll interval.
* Translation is text-first: results are delivered as
  :class:`TranslationCompleted` events and speech is **never** generated or
  played automatically. Only an explicit :meth:`speak_translation` (the speaker
  button) synthesizes audio, using the shared ``TTSManager`` and
  ``AudioManager`` instances owned by the application.
* The last synthesized WAV is kept as a replay cache until the result changes,
  speech is discarded, or shutdown. Replays reuse the cached file without
  calling the speech worker again.
* Cross-feature preemption: before translation speech starts, the
  ``stop_other_speech`` callback (e.g. ``Assistant.stop_speech_if_active``) is
  invoked so chat/voice audio is released first. The Assistant calls
  :meth:`stop_speech` before synthesizing its own replies.
* :meth:`shutdown` stops only translation threads, playback and its cache - it
  never shuts down the shared speech worker or closes the shared audio manager.
"""

from __future__ import annotations

import inspect
import itertools
import logging
import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Union

from app.voice.errors import PlaybackError, TTSCancelled, TTSError, VoiceError

from .catalog import CatalogPackage, CatalogSnapshot, PackageCatalog
from .errors import (
    EmptyTextError,
    ModelNotInstalledError,
    ModelOperationCancelled,
    ModelOperationError,
    TranslationError,
    UnsupportedLanguageError,
)
from .language_detector import SUPPORTED_CODES, detect_language, pair_label
from .translator import (
    MODEL_BROKEN,
    InstallProgress,
    ModelStatus,
    TranslatorBackend,
)

logger = logging.getLogger(__name__)

MAX_TEXT_CHARS = 2000

SPEECH_IDLE = "idle"
SPEECH_GENERATING = "generating"
SPEECH_SPEAKING = "speaking"
SPEECH_ERROR = "error"

MODEL_OP_INSTALL = "install"
MODEL_OP_REMOVE = "remove"

# language code -> speech profile used with the shared speech worker
SPEECH_PROFILES: dict[str, dict[str, Any]] = {
    "ja": {"voice": "jf_alpha", "lang": "j", "speed": 1.0},
    "en": {"voice": "af_heart", "lang": "a", "speed": 1.0},
}

_CMD_TRANSLATE = "translate"
_CMD_SPEAK = "speak"
_CMD_STOP_SPEECH = "stop_speech"
_CMD_DISCARD_SPEECH = "discard_speech"
_CMD_INSTALL_MODEL = "install_model"
_CMD_CANCEL_INSTALL = "cancel_install"
_CMD_REMOVE_MODEL = "remove_model"
_CMD_REFRESH_MODELS = "refresh_models"
_CMD_REFRESH_CATALOG = "refresh_catalog"
_CMD_SHUTDOWN = "shutdown"

_PLAYBACK_START_GRACE_S = 0.15


# --------------------------------------------------------------------- events
@dataclass(frozen=True)
class TranslationStarted:
    """A valid translation request started running on the local engine."""

    request_id: str
    from_code: str
    to_code: str


@dataclass(frozen=True)
class TranslationCompleted:
    """Text result. Delivered before any speech could ever be requested."""

    request_id: str
    source_text: str
    translated_text: str
    from_code: str
    to_code: str
    elapsed_s: float = 0.0


@dataclass(frozen=True)
class TranslationFailed:
    """Validation or engine failure; ``message`` is safe to display."""

    request_id: str
    message: str
    code: str = "failed"


@dataclass(frozen=True)
class SpeechStateChanged:
    """Speech state for the translation result: idle/generating/speaking/error."""

    state: str
    detail: str = ""


@dataclass(frozen=True)
class ModelStatusChanged:
    statuses: tuple[ModelStatus, ...] = ()


@dataclass(frozen=True)
class ModelInstallProgress:
    progress: InstallProgress


@dataclass(frozen=True)
class ModelOperationFinished:
    action: str
    from_code: str
    to_code: str
    ok: bool
    message: str
    cancelled: bool = False
    statuses: tuple[ModelStatus, ...] = ()


@dataclass(frozen=True)
class CatalogChanged:
    """Result of a lazy Argos package-index refresh (may be cached/offline)."""

    snapshot: CatalogSnapshot | None


TranslationEvent = Union[
    TranslationStarted,
    TranslationCompleted,
    TranslationFailed,
    SpeechStateChanged,
    ModelStatusChanged,
    ModelInstallProgress,
    ModelOperationFinished,
    CatalogChanged,
]


@dataclass
class _SpeechCache:
    text: str
    lang: str
    path: Path


@dataclass
class _ModelJob:
    action: str
    from_code: str
    to_code: str
    cancel_event: threading.Event


class TranslationManager:
    """Offline translation + explicit speech + model management behind one event API."""

    def __init__(
        self,
        *,
        translator: TranslatorBackend,
        audio: Any,
        tts: Any,
        catalog: PackageCatalog | None = None,
        stop_other_speech: Callable[[], None] | None = None,
        poll_interval_s: float = 0.02,
        command_queue_size: int = 32,
        max_text_chars: int = MAX_TEXT_CHARS,
    ) -> None:
        self._translator = translator
        self._audio = audio
        self._tts = tts
        self._catalog = catalog
        self._stop_other_speech = stop_other_speech
        self._poll_interval_s = max(0.005, float(poll_interval_s))
        self._max_text_chars = max(1, int(max_text_chars))

        self._listeners: list[Callable[[TranslationEvent], None]] = []
        self._listener_lock = threading.Lock()

        self._commands: queue.Queue[tuple] = queue.Queue(
            maxsize=max(4, int(command_queue_size))
        )
        self._job_events: queue.Queue[tuple] = queue.Queue()
        self._thread_lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._shutdown = False
        self._shutdown_event = threading.Event()

        self._request_counter = itertools.count(1)
        self._request_lock = threading.Lock()

        # Speech coordination (shared with public, thread-safe methods).
        self._speech_lock = threading.Lock()
        self._active_synth_cancel: threading.Event | None = None
        self._stop_pending = threading.Event()
        # True only while translation playback owns the shared speaker. The
        # queued stop/discard commands must never clip audio that another
        # feature started after translation stopped (or never played).
        self._owns_playback = False
        self._temp_paths_lock = threading.Lock()
        self._temp_paths: set[Path] = set()

        # Model job handle (read by shutdown to cancel an active install).
        self._model_lock = threading.Lock()
        self._model_job: _ModelJob | None = None
        self._model_thread: threading.Thread | None = None

        # Worker-thread state.
        self._active_translate_id: str | None = None
        self._active_translate_text = ""
        self._active_translate_from = ""
        self._active_translate_to = ""
        self._speech_seq = 0
        self._speech_text = ""
        self._speech_lang = ""
        self._speech_phase = SPEECH_IDLE  # idle | generating | playing
        self._playback_started = 0.0
        self._playback_saw_playing = False
        self._speech_state = SPEECH_IDLE
        self._speech_detail = ""
        self._cache: _SpeechCache | None = None

        # Catalog state (cached only; network access is always explicit).
        self._catalog_snapshot: CatalogSnapshot | None = None
        self._catalog_job: tuple[threading.Event, threading.Thread] | None = None
        if self._catalog is not None:
            try:
                self._catalog_snapshot = self._catalog.cached_snapshot()
                self._sync_translator_codes(self._catalog_snapshot)
            except Exception:
                logger.debug("Could not read the cached translation catalog", exc_info=True)

    # ------------------------------------------------------------- public API
    def add_listener(self, listener: Callable[[TranslationEvent], None]) -> None:
        with self._listener_lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove_listener(self, listener: Callable[[TranslationEvent], None]) -> None:
        with self._listener_lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    def model_statuses(self) -> tuple[ModelStatus, ...]:
        """Filesystem-only model status (never imports the engine or network)."""
        return self._safe_statuses()

    def catalog_snapshot(self) -> CatalogSnapshot | None:
        """Cached catalog snapshot; this never performs network I/O."""
        return self._catalog_snapshot

    def refresh_catalog(self) -> None:
        """Explicitly refresh the package index on a helper thread."""
        if self._shutdown or self._catalog is None:
            if self._catalog is None:
                self._emit(CatalogChanged(self._catalog_snapshot))
            return
        self._ensure_worker()
        self._submit((_CMD_REFRESH_CATALOG,))

    def _sync_translator_codes(self, snapshot: CatalogSnapshot | None) -> None:
        if snapshot is None:
            return
        setter = getattr(self._translator, "set_known_codes", None)
        if not callable(setter):
            return
        try:
            setter([code for code, _name in snapshot.languages()])
        except Exception:
            logger.debug("Could not extend translator language codes", exc_info=True)

    def translate(self, text: str, source: str = "auto", target: str = "ja") -> str:
        """Queue a translation request and return its request id.

        ``source`` is ``"auto"`` or an explicit installed/catalog language code;
        auto-detection only claims scripts it can verify (English/Japanese) and
        unsupported languages are always reported as errors, never guessed.
        """
        with self._request_lock:
            request_id = f"tr-{next(self._request_counter)}"
        if self._shutdown:
            return request_id
        self._ensure_worker()
        self._submit(
            (
                _CMD_TRANSLATE,
                request_id,
                str(text or ""),
                str(source or "auto").strip().lower() or "auto",
                str(target or "ja").strip().lower(),
            )
        )
        return request_id

    def speak_translation(self, text: str, lang: str) -> None:
        """Explicit, click-only speech for a translation result."""
        if self._shutdown:
            return
        self._ensure_worker()
        self._submit((_CMD_SPEAK, str(text or ""), str(lang or "").strip().lower()))

    def stop_speech(self) -> None:
        """Ask translation speech to stop (non-blocking; safe from any thread).

        Used by the Assistant before it synthesizes its own reply so two
        features can never play over each other.
        """
        with self._speech_lock:
            self._stop_pending.set()
            cancel = self._active_synth_cancel
            owns_playback = self._owns_playback
            if owns_playback:
                self._owns_playback = False
        if cancel is not None:
            cancel.set()
        if owns_playback:
            # Stop our own audio now, synchronously, so a caller about to
            # synthesize its own reply (Assistant) can never be clipped later
            # when the queued stop command is processed on the worker thread.
            try:
                self._audio.stop_playback()
            except Exception:
                pass
        if self._shutdown:
            return
        self._ensure_worker()
        self._submit((_CMD_STOP_SPEECH,))

    def discard_speech(self) -> None:
        """Stop translation speech and delete the replay cache (Clear button)."""
        if self._shutdown:
            return
        self._ensure_worker()
        self._submit((_CMD_DISCARD_SPEECH,))

    def install_model(
        self, from_code: str, to_code: str, package: Any | None = None
    ) -> None:
        """Install a pinned model or a catalog-selected package."""
        if self._shutdown:
            return
        self._ensure_worker()
        self._submit(
            (_CMD_INSTALL_MODEL, str(from_code), str(to_code), package)
        )

    def cancel_install(self, from_code: str, to_code: str) -> None:
        if self._shutdown:
            return
        self._ensure_worker()
        self._submit((_CMD_CANCEL_INSTALL, str(from_code), str(to_code)))

    def remove_model(self, from_code: str, to_code: str) -> None:
        if self._shutdown:
            return
        self._ensure_worker()
        self._submit((_CMD_REMOVE_MODEL, str(from_code), str(to_code)))

    def refresh_models(self) -> None:
        if self._shutdown:
            return
        self._ensure_worker()
        self._submit((_CMD_REFRESH_MODELS,))

    def shutdown(self, timeout: float = 3.0) -> None:
        """Stop translation workers, playback and cache.

        Does **not** shut down the shared speech worker or close the shared
        audio manager - the application owner closes those exactly once.
        """
        self._shutdown = True
        self._shutdown_event.set()
        with self._speech_lock:
            self._stop_pending.set()
            cancel = self._active_synth_cancel
            self._active_synth_cancel = None
            owns_playback = self._owns_playback
            self._owns_playback = False
        if cancel is not None:
            cancel.set()
        with self._model_lock:
            job = self._model_job
            model_thread = self._model_thread
            catalog_job = self._catalog_job
            self._catalog_job = None
        if job is not None:
            job.cancel_event.set()
        if catalog_job is not None:
            catalog_job[0].set()
        if owns_playback:
            try:
                self._audio.stop_playback()
            except Exception:
                pass
        if not self._commands.full():
            try:
                self._commands.put_nowait((_CMD_SHUTDOWN,))
            except queue.Full:
                pass
        worker = self._worker
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=timeout)
        for helper in (model_thread, catalog_job[1] if catalog_job is not None else None):
            if (
                helper is not None
                and helper.is_alive()
                and helper is not threading.current_thread()
            ):
                helper.join(timeout=2.0)
        # Clean up any synthesized audio that never reached the cache.
        try:
            while True:
                event = self._job_events.get_nowait()
                if len(event) >= 3 and event[0] == "speech_ready":
                    self._unlink(Path(str(event[2])))
        except queue.Empty:
            pass
        with self._temp_paths_lock:
            leftovers = list(self._temp_paths)
            self._temp_paths.clear()
        for path in leftovers:
            self._unlink(path)
        self._discard_cache_file()

    # ------------------------------------------------------------ worker loop
    def _ensure_worker(self) -> None:
        with self._thread_lock:
            if self._shutdown:
                return
            worker = self._worker
            if worker is not None and worker.is_alive():
                return
            worker = threading.Thread(
                target=self._worker_loop, name="translation-worker", daemon=True
            )
            self._worker = worker
            worker.start()

    def _submit(self, command: tuple) -> bool:
        if self._shutdown:
            return False
        try:
            self._commands.put_nowait(command)
        except queue.Full:
            try:
                self._commands.get_nowait()
            except queue.Empty:
                pass
            try:
                self._commands.put_nowait(command)
            except queue.Full:
                logger.warning("Translation command queue full; dropped %s", command[0])
                return False
        return True

    def _worker_loop(self) -> None:
        while not self._shutdown:
            self._drain_job_events()
            self._tick_playback()
            try:
                command = self._commands.get(timeout=self._poll_interval_s)
            except queue.Empty:
                continue
            if command[0] == _CMD_SHUTDOWN:
                break
            try:
                self._dispatch(command)
            except Exception:
                logger.exception("Translation command failed: %s", command[0])

    def _dispatch(self, command: tuple) -> None:
        kind = command[0]
        if kind == _CMD_TRANSLATE:
            self._handle_translate(command[1], command[2], command[3], command[4])
        elif kind == _CMD_SPEAK:
            self._handle_speak(command[1], command[2])
        elif kind == _CMD_STOP_SPEECH:
            self._handle_stop_speech()
        elif kind == _CMD_DISCARD_SPEECH:
            self._handle_discard_speech()
        elif kind == _CMD_INSTALL_MODEL:
            self._handle_install_model(command[1], command[2], command[3])
        elif kind == _CMD_REFRESH_CATALOG:
            self._handle_refresh_catalog()
        elif kind == _CMD_CANCEL_INSTALL:
            self._handle_cancel_install(command[1], command[2])
        elif kind == _CMD_REMOVE_MODEL:
            self._handle_remove_model(command[1], command[2])
        elif kind == _CMD_REFRESH_MODELS:
            self._emit(ModelStatusChanged(self._safe_statuses()))

    # ------------------------------------------------------------ events/util
    def _emit(self, event: TranslationEvent) -> None:
        with self._listener_lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception:
                logger.exception("Translation listener failed")

    def _safe_statuses(self) -> tuple[ModelStatus, ...]:
        try:
            return tuple(self._translator.statuses())
        except Exception:
            logger.exception("Could not read offline model status")
            return ()

    def _set_speech_state(self, state: str, detail: str = "", *, force: bool = False) -> None:
        if not force and self._speech_state == state and self._speech_detail == detail:
            return
        self._speech_state = state
        self._speech_detail = detail
        self._emit(SpeechStateChanged(state, detail))

    def _preempt_other_speech(self) -> None:
        callback = self._stop_other_speech
        if callback is None:
            return
        try:
            callback()
        except Exception:
            logger.exception("Failed to stop other speech before translation speech")

    @staticmethod
    def _unlink(path: Path) -> None:
        try:
            Path(path).unlink(missing_ok=True)
        except Exception:
            pass

    def _register_temp_path(self, path: Path) -> None:
        with self._temp_paths_lock:
            self._temp_paths.add(path)

    def _take_temp_path(self, path: Path) -> bool:
        with self._temp_paths_lock:
            if path in self._temp_paths:
                self._temp_paths.remove(path)
                return True
        return False

    def _discard_cache_file(self) -> None:
        cache = self._cache
        self._cache = None
        if cache is not None:
            self._unlink(cache.path)

    # ------------------------------------------------------------- translation
    def _handle_translate(self, request_id: str, text: str, source: str, target: str) -> None:
        # The visible result is changing: stop its speech and drop the replay cache.
        self._cancel_speech_job(stop_audio=True, emit_idle=False)
        self._discard_cache_file()
        if self._speech_state != SPEECH_IDLE:
            self._set_speech_state(SPEECH_IDLE, "")

        self._active_translate_id = request_id
        cleaned = (text or "").strip()
        if not cleaned:
            self._fail_translation(request_id, "Enter text to translate.", "empty")
            return
        if len(cleaned) > self._max_text_chars:
            self._fail_translation(
                request_id,
                "Text is too long for offline translation. "
                f"The limit is {self._max_text_chars:,} characters.",
                "too_long",
            )
            return
        known = self._known_codes()
        if target not in known:
            self._fail_translation(
                request_id,
                "That target language is not available. Refresh the model catalog "
                "or choose an installed language.",
                "unsupported",
            )
            return

        try:
            if source in ("auto", ""):
                from_code = detect_language(cleaned)
            elif source in known:
                from_code = source
            else:
                raise UnsupportedLanguageError(
                    "That source language is not available. Refresh the model "
                    "catalog or choose an installed language."
                )
        except EmptyTextError as exc:
            self._fail_translation(request_id, str(exc), "empty")
            return
        except UnsupportedLanguageError as exc:
            self._fail_translation(request_id, str(exc), "unsupported")
            return

        if from_code == target:
            self._fail_translation(
                request_id,
                "Source and target languages are the same. Choose a different "
                "target language or use Swap.",
                "same_language",
            )
            return

        try:
            status = self._translator.status(from_code, target)
        except Exception:
            logger.exception("Could not check offline model status")
            self._fail_translation(
                request_id,
                "Could not check the offline translation model. Try again.",
                "failed",
            )
            return
        if not status.installed:
            error = ModelNotInstalledError(
                from_code, target, broken=(status.status == MODEL_BROKEN)
            )
            self._emit(ModelStatusChanged(self._safe_statuses()))
            self._fail_translation(request_id, str(error), "missing_model")
            return

        self._active_translate_text = cleaned
        self._active_translate_from = from_code
        self._active_translate_to = target
        self._emit(TranslationStarted(request_id, from_code, target))
        started = time.monotonic()

        def runner() -> None:
            try:
                translated = self._translator.translate(cleaned, from_code, target)
            except TranslationError as exc:
                self._job_events.put(
                    ("translate_done", request_id, False, str(exc), "failed", 0.0)
                )
            except Exception:
                logger.exception("Unexpected offline translation error")
                self._job_events.put(
                    (
                        "translate_done",
                        request_id,
                        False,
                        "Offline translation failed. Please try again.",
                        "failed",
                        0.0,
                    )
                )
            else:
                self._job_events.put(
                    (
                        "translate_done",
                        request_id,
                        True,
                        str(translated),
                        "",
                        time.monotonic() - started,
                    )
                )

        threading.Thread(target=runner, name="translation-runner", daemon=True).start()

    def _fail_translation(self, request_id: str, message: str, code: str) -> None:
        if self._active_translate_id == request_id:
            self._active_translate_id = None
        self._emit(TranslationFailed(request_id, message, code))

    # ------------------------------------------------------------- speech flow
    def _handle_speak(self, text: str, lang: str) -> None:
        cleaned = (text or "").strip()
        if not cleaned:
            self._set_speech_state(SPEECH_ERROR, "There is no text to speak.")
            return
        lang = (lang or "").strip().lower()
        profile = SPEECH_PROFILES.get(lang)
        if profile is None:
            self._set_speech_state(SPEECH_ERROR, "This language cannot be spoken aloud.")
            return

        with self._speech_lock:
            self._stop_pending.clear()

        # A new speak request always stops the previous playback/synthesis first
        # (prevents overlapping speech; clicks replay from the start).
        self._cancel_speech_job(stop_audio=True, emit_idle=False)

        cache = self._cache
        if (
            cache is not None
            and cache.text == cleaned
            and cache.lang == lang
            and Path(cache.path).is_file()
        ):
            self._preempt_other_speech()
            if self._stop_pending.is_set() or self._shutdown:
                self._set_speech_state(SPEECH_IDLE, "")
                return
            self._start_playback(cache)
            return

        if cache is not None:
            self._discard_cache_file()

        self._speech_text = cleaned
        self._speech_lang = lang
        cancel_ev = threading.Event()
        with self._speech_lock:
            self._speech_seq += 1
            seq = self._speech_seq
            self._active_synth_cancel = cancel_ev

        self._preempt_other_speech()
        if self._stop_pending.is_set() or self._shutdown:
            with self._speech_lock:
                if self._active_synth_cancel is cancel_ev:
                    self._active_synth_cancel = None
            self._set_speech_state(SPEECH_IDLE, "")
            return

        self._speech_phase = "generating"
        self._set_speech_state(SPEECH_GENERATING, "")
        self._start_synth_thread(seq, cleaned, lang, profile, cancel_ev)

    def _start_synth_thread(
        self,
        seq: int,
        text: str,
        lang: str,
        profile: dict[str, Any],
        cancel_ev: threading.Event,
    ) -> None:
        tts = self._tts
        events = self._job_events

        def runner() -> None:
            try:
                result = tts.synthesize(
                    text,
                    voice=profile["voice"],
                    speed=float(profile["speed"]),
                    lang=profile["lang"],
                    cancel_event=cancel_ev,
                )
            except TTSCancelled:
                events.put(("speech_cancelled", seq))
                return
            except (TTSError, VoiceError) as exc:
                events.put(
                    (
                        "speech_failed",
                        seq,
                        str(exc) or "Speech generation failed. Please try again.",
                    )
                )
                return
            except Exception:
                logger.exception("Unexpected speech generation error")
                events.put(
                    ("speech_failed", seq, "Speech generation failed. Please try again.")
                )
                return
            path = Path(result.path)
            self._register_temp_path(path)
            if cancel_ev.is_set() or self._shutdown_event.is_set():
                self._take_temp_path(path)
                self._unlink(path)
                events.put(("speech_cancelled", seq))
                return
            events.put(("speech_ready", seq, str(path)))

        threading.Thread(target=runner, name="translation-speech", daemon=True).start()

    def _handle_speak_event(self, event: tuple) -> None:
        kind = event[0]
        if kind == "speech_cancelled":
            seq = int(event[1])
            if seq != self._speech_seq:
                return
            with self._speech_lock:
                self._active_synth_cancel = None
            if self._speech_phase == "generating":
                self._speech_phase = SPEECH_IDLE
                self._set_speech_state(SPEECH_IDLE, "")
            return
        if kind == "speech_failed":
            seq = int(event[1])
            message = str(event[2])
            if seq != self._speech_seq:
                return
            with self._speech_lock:
                self._active_synth_cancel = None
            if self._speech_phase == "generating":
                self._speech_phase = SPEECH_IDLE
                self._set_speech_state(SPEECH_ERROR, message)
            return
        if kind == "speech_ready":
            seq = int(event[1])
            path = Path(str(event[2]))
            if seq != self._speech_seq or self._shutdown:
                self._take_temp_path(path)
                self._unlink(path)
                return
            with self._speech_lock:
                self._active_synth_cancel = None
            # The runner may have produced audio just as the UI cancelled; the
            # worker owns the event queue in order, so a cancel command already
            # queued would be handled after this. Keep the cache under the new
            # result's text; Stop will stop playback but keep the cached file.
            cache = _SpeechCache(text=self._speech_text, lang=self._speech_lang, path=path)
            self._cache = cache
            self._speech_phase = "idle"
            if self._stop_pending.is_set() or self._shutdown:
                # Stop was requested while audio was being generated: keep the
                # cached WAV for a later click, but do not start playback.
                self._take_temp_path(path)
                if not self._shutdown:
                    self._set_speech_state(SPEECH_IDLE, "")
                return
            self._preempt_other_speech()
            if self._shutdown or self._stop_pending.is_set():
                # Stop/shutdown arrived while waiting for other speech to end.
                # On Stop keep the cached WAV for a later click; on shutdown the
                # cleanup pass removes it.
                if self._shutdown and self._cache is cache:
                    self._cache = None
                elif not self._shutdown:
                    # Keep the WAV as the replay cache, outside transient tracking.
                    self._take_temp_path(path)
                    self._set_speech_state(SPEECH_IDLE, "")
                return
            if not self._take_temp_path(path):
                # Already cleaned up; do not play.
                if self._cache is cache:
                    self._cache = None
                return
            self._start_playback(cache)

    def _start_playback(self, cache: _SpeechCache) -> None:
        if self._shutdown:
            return
        if self._stop_pending.is_set():
            self._speech_phase = "idle"
            self._set_speech_state(SPEECH_IDLE, "")
            return
        with self._speech_lock:
            self._owns_playback = True
        try:
            self._audio.play_file(cache.path)
        except (PlaybackError, VoiceError) as exc:
            with self._speech_lock:
                self._owns_playback = False
            self._speech_phase = "idle"
            self._set_speech_state(
                SPEECH_ERROR, str(exc) or "Could not play the generated speech."
            )
            return
        except Exception:
            with self._speech_lock:
                self._owns_playback = False
            logger.exception("Unexpected playback error")
            self._speech_phase = "idle"
            self._set_speech_state(SPEECH_ERROR, "Could not play the generated speech.")
            return
        if self._stop_pending.is_set() or self._shutdown:
            # Stop arrived while play_file was starting: release the speaker
            # immediately and stay idle (the cached WAV is kept for replay).
            with self._speech_lock:
                self._owns_playback = False
            try:
                self._audio.stop_playback()
            except Exception:
                pass
            self._speech_phase = "idle"
            if not self._shutdown:
                self._set_speech_state(SPEECH_IDLE, "")
            return
        self._speech_phase = "playing"
        self._playback_started = time.monotonic()
        self._playback_saw_playing = False
        self._set_speech_state(SPEECH_SPEAKING, "", force=True)

    def _tick_playback(self) -> None:
        if self._speech_phase != "playing":
            return
        try:
            playing = bool(self._audio.is_playing())
        except Exception:
            playing = False
        if playing:
            self._playback_saw_playing = True
        elif self._playback_saw_playing or (
            time.monotonic() - self._playback_started
        ) > _PLAYBACK_START_GRACE_S:
            with self._speech_lock:
                self._owns_playback = False
            self._speech_phase = "idle"
            self._set_speech_state(SPEECH_IDLE, "")

    def _cancel_speech_job(self, *, stop_audio: bool, emit_idle: bool) -> None:
        """Invalidate the active speech attempt, stop our audio, keep the cache."""
        had_activity = (
            self._speech_phase in ("generating", "playing")
            or self._active_synth_cancel is not None
        )
        with self._speech_lock:
            self._speech_seq += 1
            cancel = self._active_synth_cancel
            self._active_synth_cancel = None
            owns_playback = self._owns_playback
            if stop_audio and owns_playback:
                self._owns_playback = False
            else:
                owns_playback = False
        if cancel is not None:
            cancel.set()
        if owns_playback:
            try:
                self._audio.stop_playback()
            except Exception:
                pass
        self._speech_phase = "idle"
        if emit_idle and had_activity:
            self._set_speech_state(SPEECH_IDLE, "")

    def _handle_stop_speech(self) -> None:
        with self._speech_lock:
            self._stop_pending.clear()
        self._cancel_speech_job(stop_audio=True, emit_idle=True)

    def _handle_discard_speech(self) -> None:
        self._cancel_speech_job(stop_audio=True, emit_idle=True)
        self._discard_cache_file()
        if self._speech_state != SPEECH_IDLE:
            self._set_speech_state(SPEECH_IDLE, "")

    # --------------------------------------------------------------- catalog
    def _handle_refresh_catalog(self) -> None:
        catalog = self._catalog
        if catalog is None:
            self._emit(CatalogChanged(self._catalog_snapshot))
            return
        with self._model_lock:
            if self._catalog_job is not None:
                self._emit(
                    CatalogChanged(self._catalog_snapshot),
                )
                return
        cancel_event = threading.Event()
        events = self._job_events

        def runner() -> None:
            try:
                snapshot = catalog.load(refresh=True, cancel_event=cancel_event)
            except ModelOperationCancelled:
                return
            except Exception:
                logger.exception("Could not refresh the translation catalog")
                events.put(("catalog_failed",))
                return
            events.put(("catalog_done", snapshot))

        thread = threading.Thread(
            target=runner, name="translation-catalog-refresh", daemon=True
        )
        with self._model_lock:
            self._catalog_job = (cancel_event, thread)
        thread.start()

    def _handle_catalog_done(self, snapshot: CatalogSnapshot | None) -> None:
        self._catalog_snapshot = snapshot
        self._sync_translator_codes(snapshot)
        self._emit(CatalogChanged(snapshot))
        self._emit(ModelStatusChanged(self._safe_statuses()))

    def _known_codes(self) -> set[str]:
        codes = set(SUPPORTED_CODES)
        getter = getattr(self._translator, "known_codes", None)
        if callable(getter):
            try:
                codes.update(str(item) for item in getter())
            except Exception:
                pass
        for status in self._safe_statuses():
            codes.update((status.from_code, status.to_code))
        return codes

    @staticmethod
    def _package_spec(package: Any) -> Any | None:
        if package is None:
            return None
        converter = getattr(package, "to_spec", None)
        if callable(converter):
            try:
                return converter()
            except Exception:
                return None
        return None

    def _resolve_package(
        self, from_code: str, to_code: str, package: Any | None
    ) -> Any | None:
        spec = self._package_spec(package)
        if spec is not None:
            return spec
        snapshot = self._catalog_snapshot
        if snapshot is not None:
            found = snapshot.find(from_code, to_code)
            if found is not None:
                spec = self._package_spec(found)
                if spec is not None:
                    return spec
        if self._catalog is not None:
            found = self._catalog.find(from_code, to_code)
            return self._package_spec(found)
        return None

    @staticmethod
    def _install_with_optional_spec(
        translator: Any,
        from_code: str,
        to_code: str,
        spec: Any | None,
        *,
        progress: Any,
        cancel_event: threading.Event,
    ) -> None:
        method = translator.install_model
        params = inspect.signature(method).parameters
        if spec is not None and "spec" in params:
            method(
                from_code,
                to_code,
                spec=spec,
                progress=progress,
                cancel_event=cancel_event,
            )
            return
        method(from_code, to_code, progress=progress, cancel_event=cancel_event)

    # -------------------------------------------------------------- model ops
    def _emit_model_finished(
        self,
        action: str,
        from_code: str,
        to_code: str,
        ok: bool,
        message: str,
        cancelled: bool = False,
    ) -> None:
        self._emit(
            ModelOperationFinished(
                action,
                from_code,
                to_code,
                ok,
                message,
                cancelled,
                self._safe_statuses(),
            )
        )

    def _handle_install_model(
        self, from_code: str, to_code: str, package: Any | None = None
    ) -> None:
        from_code = str(from_code or "").strip().lower()
        to_code = str(to_code or "").strip().lower()
        spec = self._resolve_package(from_code, to_code, package)
        known = self._known_codes()
        if from_code == to_code or (
            spec is None
            and (from_code not in known or to_code not in known)
        ):
            self._emit_model_finished(
                MODEL_OP_INSTALL,
                from_code,
                to_code,
                False,
                "That translation direction is not available. Refresh the model "
                "catalog and choose a package first.",
            )
            return
        if spec is not None:
            self._sync_translator_codes(
                CatalogSnapshot(
                    packages=(
                        CatalogPackage(
                            from_code=from_code,
                            to_code=to_code,
                            from_name=from_code,
                            to_name=to_code,
                            version=str(getattr(spec, "version", "") or ""),
                            url=str(getattr(spec, "url", "") or ""),
                            download_bytes=int(
                                getattr(spec, "download_bytes", 0) or 0
                            ),
                        ),
                    )
                )
            )
        with self._model_lock:
            busy = self._model_job is not None
        if busy:
            self._emit_model_finished(
                MODEL_OP_INSTALL,
                from_code,
                to_code,
                False,
                "Another offline model operation is already running. Wait for it "
                "to finish or cancel it first.",
            )
            return

        cancel_event = threading.Event()
        job = _ModelJob(MODEL_OP_INSTALL, from_code, to_code, cancel_event)
        translator = self._translator
        events = self._job_events

        def runner() -> None:
            def report(progress: InstallProgress) -> None:
                events.put(("model_progress", progress))

            try:
                self._install_with_optional_spec(
                    translator,
                    from_code,
                    to_code,
                    spec,
                    progress=report,
                    cancel_event=cancel_event,
                )
            except ModelOperationCancelled:
                events.put(
                    (
                        "model_done",
                        job,
                        "cancelled",
                        "Model installation was cancelled.",
                    )
                )
            except TranslationError as exc:
                events.put(("model_done", job, "error", str(exc)))
            except Exception:
                logger.exception("Unexpected offline model install error")
                events.put(
                    (
                        "model_done",
                        job,
                        "error",
                        "The offline model could not be installed. Please try again.",
                    )
                )
            else:
                events.put(
                    (
                        "model_done",
                        job,
                        "ok",
                        f"{pair_label(from_code, to_code)} offline model installed. "
                        "It works without internet now.",
                    )
                )

        thread = threading.Thread(
            target=runner, name="translation-model-install", daemon=True
        )
        with self._model_lock:
            self._model_job = job
            self._model_thread = thread
        thread.start()

    def _handle_cancel_install(self, from_code: str, to_code: str) -> None:
        with self._model_lock:
            job = self._model_job
        if (
            job is not None
            and job.action == MODEL_OP_INSTALL
            and job.from_code == from_code
            and job.to_code == to_code
        ):
            job.cancel_event.set()

    def _handle_remove_model(self, from_code: str, to_code: str) -> None:
        from_code = str(from_code or "").strip().lower()
        to_code = str(to_code or "").strip().lower()
        known = self._known_codes()
        if from_code == to_code or from_code not in known or to_code not in known:
            self._emit_model_finished(
                MODEL_OP_REMOVE,
                from_code,
                to_code,
                False,
                "That translation direction is not available.",
            )
            return
        with self._model_lock:
            busy = self._model_job is not None
        if busy:
            self._emit_model_finished(
                MODEL_OP_REMOVE,
                from_code,
                to_code,
                False,
                "Another offline model operation is already running. Wait for it "
                "to finish or cancel it first.",
            )
            return

        cancel_event = threading.Event()
        job = _ModelJob(MODEL_OP_REMOVE, from_code, to_code, cancel_event)
        translator = self._translator
        events = self._job_events

        def runner() -> None:
            try:
                translator.remove_model(from_code, to_code)
            except TranslationError as exc:
                events.put(("model_done", job, "error", str(exc)))
            except Exception:
                logger.exception("Unexpected offline model remove error")
                events.put(
                    (
                        "model_done",
                        job,
                        "error",
                        "The offline model could not be removed. Close any app "
                        "using it and try again.",
                    )
                )
            else:
                events.put(
                    (
                        "model_done",
                        job,
                        "ok",
                        f"{pair_label(from_code, to_code)} offline model removed.",
                    )
                )

        thread = threading.Thread(
            target=runner, name="translation-model-remove", daemon=True
        )
        with self._model_lock:
            self._model_job = job
            self._model_thread = thread
        thread.start()

    # -------------------------------------------------------- job event drain
    def _drain_job_events(self) -> None:
        while True:
            try:
                event = self._job_events.get_nowait()
            except queue.Empty:
                return
            kind = event[0]
            if kind == "translate_done":
                self._handle_translate_done(event)
            elif kind == "model_progress":
                self._emit(ModelInstallProgress(event[1]))
            elif kind == "model_done":
                self._handle_model_done(event)
            elif kind == "catalog_done":
                self._catalog_job = None
                self._handle_catalog_done(event[1])
            elif kind == "catalog_failed":
                self._catalog_job = None
                self._emit(
                    CatalogChanged(
                        CatalogSnapshot(
                            packages=self._catalog_snapshot.packages
                            if self._catalog_snapshot is not None
                            else (),
                            cached=True,
                            message="Could not refresh the catalog. Check your connection and try again.",
                            offline=True,
                        )
                    )
                )
            else:
                self._handle_speak_event(event)

    def _handle_translate_done(self, event: tuple) -> None:
        _kind, request_id, ok, value, code, elapsed = event
        if request_id != self._active_translate_id:
            return
        self._active_translate_id = None
        if ok:
            self._emit(
                TranslationCompleted(
                    request_id=request_id,
                    source_text=self._active_translate_text,
                    translated_text=value,
                    from_code=self._active_translate_from,
                    to_code=self._active_translate_to,
                    elapsed_s=float(elapsed),
                )
            )
        else:
            self._emit(TranslationFailed(request_id, value, code))

    def _handle_model_done(self, event: tuple) -> None:
        _kind, job, outcome, message = event
        with self._model_lock:
            if self._model_job is not job:
                return
            self._model_job = None
            self._model_thread = None
        statuses = self._safe_statuses()
        self._emit(ModelStatusChanged(statuses))
        self._emit(
            ModelOperationFinished(
                job.action,
                job.from_code,
                job.to_code,
                outcome == "ok",
                message,
                outcome == "cancelled",
                statuses,
            )
        )


__all__ = [
    "MAX_TEXT_CHARS",
    "MODEL_OP_INSTALL",
    "MODEL_OP_REMOVE",
    "SPEECH_ERROR",
    "SPEECH_GENERATING",
    "SPEECH_IDLE",
    "SPEECH_PROFILES",
    "SPEECH_SPEAKING",
    "ModelInstallProgress",
    "ModelOperationFinished",
    "ModelStatusChanged",
    "SpeechStateChanged",
    "TranslationCompleted",
    "TranslationEvent",
    "TranslationFailed",
    "TranslationManager",
    "TranslationStarted",
]

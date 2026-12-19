"""Assistant orchestrator: the Stage 4 streaming voice + text state machine.

Threading model
---------------
* One worker thread (``assistant-worker``, daemon) owns the whole state
  machine. Public methods only enqueue small commands (or read shared state).
* The worker never blocks for long without pumping commands: listening polls the
  microphone queue, provider streaming and per-sentence TTS run on daemon helper
  threads feeding bounded queues polled every ``poll_interval_s``, and playback
  is polled while microphone chunks are still fed to the VAD (barge-in).
* A monotonic turn id / per-turn cancellation view tags every reply; helpers
  use cooperative events and any audio from a cancelled turn is dropped and
  its temporary WAV deleted before it can play.
* Events are plain dataclasses (:mod:`app.core.events`) delivered to listeners
  on the worker thread. The Qt layer (``app.interface.bridge``) converts them
  into queued signals — this module stays PySide6-free.

Stage 4 flow (streaming, sentence-level speech)
-----------------------------------------------
* Provider ``stream_chat`` deltas are emitted as ``ReplyDelta`` events and fed
  through :class:`app.ai.streaming.SentenceBuffer`. Completed sentences go to
  a bounded queue -> Kokoro worker -> ordered, non-overlapping playback that
  starts when the first sentence is ready (before the full reply finishes).
* Voice turns play with barge-in; typed text-only turns never speak or open the
  mic; ``send_text(..., speak=True)`` speaks after/before ``ReplyFinished``
  without opening the mic. Stop/session-end/preemption cancel the stream and
  pending speech; stale sentence audio can never play.
* Errors are reported with user-safe messages via ``ErrorOccurred``; recoverable
  reply/TTS errors show the ERROR state for ``error_display_s`` seconds and
  then return to LISTENING (or IDLE for text-only turns). Failures that make
  listening impossible (missing API key, microphone cannot open) stay in ERROR
  until the session is restarted or stopped.
* Each turn emits one :class:`TimingEvent` (capture/STT/first token/completion/
  first audio/total/RAM).
"""

from __future__ import annotations

import itertools
import logging
import queue
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from app.ai.prompts import DEFAULT_SYSTEM_PROMPT, build_messages
from app.ai.providers.base import ChatProvider, ProviderError
from app.ai.streaming import SentenceBuffer
from app.voice.errors import TTSCancelled, VoiceError
from app.voice.microphone import CHUNK_SIZE
from app.voice.vad import DetectionSignal, SpeechDetector, VadConfig
from app.voice.wake_word import DEFAULT_WAKE_PHRASE, get_wake_phrase

from .events import (
    AssistantEvent,
    AssistantState,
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
from .timing import ProcessCpuSampler, sample_process_ram_mb

logger = logging.getLogger(__name__)

_DELTA_QUEUE_SIZE = 64
_SENTENCE_QUEUE_SIZE = 8
_AUDIO_QUEUE_SIZE = 4
_MAX_PENDING_SENTENCES = 16

_CMD_START = "start_session"
_CMD_STOP = "stop_session"
_CMD_RESTART = "restart_session"
_CMD_SEND_TEXT = "send_text"
_CMD_REGENERATE = "regenerate"
_CMD_STOP_RESPONSE = "stop_response"
_CMD_SET_MUTED = "set_muted"
_CMD_WARMUP_TTS = "warmup_tts"
_CMD_PREEMPT_SPEECH = "preempt_speech"
_CMD_SET_WAKE_ENABLED = "set_wake_enabled"
_CMD_SET_WAKE_PHRASE = "set_wake_phrase"
_CMD_SET_CONTINUOUS_LISTEN = "set_continuous_listen"
_CMD_PUSH_TO_TALK = "push_to_talk"
_CMD_SET_VAD_SENSITIVITY = "set_vad_sensitivity"
_CMD_SET_SILENCE_TIMEOUT = "set_silence_timeout"
_CMD_SET_TTS_VOICE = "set_tts_voice"
_CMD_SET_TTS_SPEED = "set_tts_speed"
_CMD_SET_TTS_LANG = "set_tts_lang"
_CMD_SET_SYSTEM_PROMPT = "set_system_prompt"
_CMD_SET_BARGE_IN = "set_barge_in"
_CMD_SET_INPUT_LANGUAGE = "set_input_language"
_CMD_END_CONVERSATION = "end_conversation"
_CMD_SHUTDOWN = "shutdown"

_SILENCE = np.zeros(CHUNK_SIZE, dtype=np.float32)


def _copy_history(history: Sequence[dict] | None) -> list[dict]:
    if not history:
        return []
    result: list[dict] = []
    for item in history:
        if isinstance(item, dict):
            result.append({"role": str(item.get("role", "")), "content": str(item.get("content", ""))})
    return result


class _TurnCancel:
    """Cancellation view passed to turn helpers.

    Combines the user-facing cancel event (Stop / preemption / session end)
    with a barge-in event, so helper threads stop on any of them while the
    barge-in capture phase can still distinguish an explicit Stop.
    """

    def __init__(self, external: threading.Event) -> None:
        self._external = external
        self._internal = threading.Event()

    def is_set(self) -> bool:
        return self._external.is_set() or self._internal.is_set()

    def set_internal(self) -> None:
        self._internal.set()


class Assistant:
    """Orchestrates microphone, VAD, STT, provider and TTS behind one event API."""

    def __init__(
        self,
        *,
        audio: Any,
        vad: Any,
        stt: Any,
        tts: Any,
        provider: ChatProvider,
        history_provider: Callable[[], Sequence[dict]] | None = None,
        memory_provider: Callable[[], Sequence[str]] | None = None,
        vad_config: VadConfig | None = None,
        voice: str = "jf_alpha",
        speed: float = 1.0,
        tts_lang: str = "j",
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
        max_history: int = 20,
        error_display_s: float = 2.0,
        interrupted_display_s: float = 0.5,
        poll_interval_s: float = 0.05,
        command_queue_size: int = 64,
        wake: Any = None,
        wake_enabled: bool = True,
        wake_phrase: str = DEFAULT_WAKE_PHRASE,
        continuous_listen: bool = False,
        push_to_talk_timeout_s: float = 8.0,
        wake_capture_timeout_s: float = 8.0,
    ) -> None:
        self._audio = audio
        self._vad = vad
        self._stt = stt
        self._tts = tts
        self._provider = provider
        self._history_provider = history_provider
        self._memory_provider = memory_provider
        self._vad_config = vad_config or VadConfig()
        self._voice = voice
        self._speed = float(speed)
        self._tts_lang = tts_lang
        self._system_prompt = system_prompt
        self._max_history = max_history
        self._error_display_s = max(0.0, float(error_display_s))
        self._interrupted_display_s = max(0.0, float(interrupted_display_s))
        self._poll_interval_s = max(0.005, float(poll_interval_s))
        self._sleep_s = min(0.02, self._poll_interval_s)

        # Listener registry (written from any thread, read on the worker thread).
        self._listeners: list[Callable[[AssistantEvent], None]] = []
        self._listener_lock = threading.Lock()
        self._history_lock = threading.Lock()
        self._memory_lock = threading.Lock()

        set_fb = getattr(self._provider, "set_fallback_listener", None)
        if callable(set_fb):
            set_fb(self._on_provider_fallback)

        # Worker lifecycle.
        self._commands: queue.Queue[tuple] = queue.Queue(maxsize=max(4, int(command_queue_size)))
        self._thread_lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._shutdown = False
        self._shutdown_event = threading.Event()
        self._tts_lifecycle_lock = threading.Lock()
        self._warmup_started = False
        self._warmup_thread: threading.Thread | None = None
        self._translation: Any = None
        self._preempt_lock = threading.Lock()
        self._preempt_waiters: list[threading.Event] = []

        # Worker-thread state.
        self._state: AssistantState = AssistantState.IDLE
        self._state_detail = ""
        self._session_token: threading.Event | None = None
        self._detector: SpeechDetector | None = None
        self._muted = False
        self._pending_start = False
        self._pending_restart = False
        self._active_cancel: threading.Event | None = None
        self._stop_requested = False
        # Streaming turn state.
        self._turn_ids = itertools.count(1)
        self._last_capture_s: float | None = None
        # Stage 5 wake-word / push-to-talk state (worker + command queue).
        self._wake = wake
        self._wake_mode = wake is not None
        self._wake_enabled = bool(wake_enabled) if wake is not None else False
        self._wake_phrase = (
            get_wake_phrase(wake_phrase).key if wake is not None else DEFAULT_WAKE_PHRASE
        )
        self._wake_available = True
        self._wake_failure = ""
        self._wake_reload = False
        self._ptt_requested = False
        self._continuous_listen = bool(continuous_listen)
        self._ptt_timeout_s = max(0.05, float(push_to_talk_timeout_s))
        self._wake_capture_timeout_s = max(0.05, float(wake_capture_timeout_s))
        self._mic_status: tuple[bool, bool, str] | None = None

        # Barge-in and input language settings
        self._barge_in = True
        self._input_language = "auto"

    # ------------------------------------------------------------- public API
    def add_listener(self, listener: Callable[[AssistantEvent], None]) -> None:
        with self._listener_lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove_listener(self, listener: Callable[[AssistantEvent], None]) -> None:
        with self._listener_lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    def set_history_provider(self, provider: Callable[[], Sequence[dict]] | None) -> None:
        with self._history_lock:
            self._history_provider = provider

    def set_memory_provider(self, provider: Callable[[], Sequence[str]] | None) -> None:
        with self._memory_lock:
            self._memory_provider = provider

    @property
    def translation(self) -> Any:
        """Optional offline translation manager attached by bootstrap."""
        return self._translation

    def attach_translation(self, translation: Any) -> None:
        """Attach the offline translation manager (shares audio/TTS resources)."""
        self._translation = translation

    def stop_speech_if_active(self, timeout: float = 1.5) -> bool:
        """Stop any assistant reply/speech before another feature speaks.

        Synchronous and thread-safe: waits until the current reply flow has
        released the speaker (or ``timeout`` elapses). Used by the offline
        translation page so speech from chat/voice and translation never
        overlap. Returns ``True`` when the engine acknowledged in time.
        """
        worker = self._worker
        if (
            self._shutdown
            or worker is None
            or not worker.is_alive()
            or worker is threading.current_thread()
        ):
            try:
                if self._audio.is_playing():
                    self._audio.stop_playback()
            except Exception:
                pass
            return False
        done = threading.Event()
        with self._preempt_lock:
            self._preempt_waiters.append(done)
        if self._shutdown:
            self._remove_preempt_waiter(done)
            return False
        self._submit((_CMD_PREEMPT_SPEECH,))
        acknowledged = done.wait(max(0.0, float(timeout)))
        if not acknowledged:
            self._remove_preempt_waiter(done)
        return acknowledged

    def _remove_preempt_waiter(self, waiter: threading.Event) -> None:
        with self._preempt_lock:
            if waiter in self._preempt_waiters:
                self._preempt_waiters.remove(waiter)

    def _release_preempt_waiters(self) -> None:
        with self._preempt_lock:
            waiters = list(self._preempt_waiters)
            self._preempt_waiters.clear()
        for waiter in waiters:
            waiter.set()

    def _stop_translation_speech(self) -> None:
        """Ask translation speech to stop (non-blocking) before we synthesize."""
        translation = self._translation
        if translation is None:
            return
        try:
            translation.stop_speech()
        except Exception:
            logger.debug("Failed to stop translation speech", exc_info=True)

    def start_session(self) -> None:
        self._ensure_worker()
        self._submit((_CMD_START,))

    def stop_session(self) -> None:
        if self._worker is None:
            return
        self._submit((_CMD_STOP,))

    def restart_session(self) -> None:
        self._ensure_worker()
        self._submit((_CMD_RESTART,))

    def send_text(self, text: str, history: Sequence[dict] | None = None, *, speak: bool = False) -> None:
        cleaned = (text or "").strip()
        if not cleaned:
            return
        self._ensure_worker()
        self._submit((_CMD_SEND_TEXT, cleaned, _copy_history(history), bool(speak)))

    def regenerate(self, history: Sequence[dict] | None, *, speak: bool = False) -> None:
        copied = _copy_history(history)
        if not copied:
            return
        self._ensure_worker()
        self._submit((_CMD_REGENERATE, copied, bool(speak)))

    def warmup_tts(self) -> None:
        """Start the speech worker in the background without loading ASR models."""
        self._ensure_worker()
        self._submit((_CMD_WARMUP_TTS,))

    def stop_response(self) -> None:
        if self._worker is None:
            return
        self._submit((_CMD_STOP_RESPONSE,))

    def set_muted(self, muted: bool) -> None:
        self._ensure_worker()
        self._submit((_CMD_SET_MUTED, bool(muted)))

    def set_wake_word_enabled(self, enabled: bool) -> None:
        """Enable/disable local wake-word listening at runtime (Stage 5)."""
        self._ensure_worker()
        self._submit((_CMD_SET_WAKE_ENABLED, bool(enabled)))

    def set_wake_phrase(self, phrase_key: str) -> None:
        """Select one of the built-in wake phrases (keyed catalog entry)."""
        self._ensure_worker()
        self._submit((_CMD_SET_WAKE_PHRASE, str(phrase_key)))

    def set_continuous_listen(self, enabled: bool) -> None:
        """Keep listening after replies without repeating the wake phrase."""
        self._ensure_worker()
        self._submit((_CMD_SET_CONTINUOUS_LISTEN, bool(enabled)))

    def push_to_talk(self) -> None:
        """Manually activate microphone capture without the wake phrase."""
        self._ensure_worker()
        self._submit((_CMD_PUSH_TO_TALK,))

    # --- Settings that affect runtime behavior ---
    def set_vad_sensitivity(self, sensitivity: float) -> None:
        """Update VAD sensitivity (0.0-1.0)."""
        self._ensure_worker()
        self._submit((_CMD_SET_VAD_SENSITIVITY, float(sensitivity)))

    def set_silence_timeout(self, timeout_ms: int) -> None:
        """Update silence timeout in milliseconds."""
        self._ensure_worker()
        self._submit((_CMD_SET_SILENCE_TIMEOUT, int(timeout_ms)))

    def set_tts_voice(self, voice: str) -> None:
        """Update TTS voice."""
        self._ensure_worker()
        self._submit((_CMD_SET_TTS_VOICE, str(voice)))

    def set_tts_speed(self, speed: float) -> None:
        """Update TTS speed multiplier."""
        self._ensure_worker()
        self._submit((_CMD_SET_TTS_SPEED, float(speed)))

    def set_tts_lang(self, lang: str) -> None:
        """Update TTS language code ('j' or 'a')."""
        self._ensure_worker()
        self._submit((_CMD_SET_TTS_LANG, str(lang)))

    def set_system_prompt(self, system_prompt: str) -> None:
        """Update system prompt (for custom instructions/reply language)."""
        self._ensure_worker()
        self._submit((_CMD_SET_SYSTEM_PROMPT, str(system_prompt)))

    def set_barge_in(self, enabled: bool) -> None:
        """Enable/disable barge-in (interrupting AI speech with voice)."""
        self._ensure_worker()
        self._submit((_CMD_SET_BARGE_IN, bool(enabled)))

    def set_input_language(self, language: str) -> None:
        """Update speech recognition expected language (auto, en, ja, ne)."""
        self._ensure_worker()
        self._submit((_CMD_SET_INPUT_LANGUAGE, str(language)))

    def end_conversation(self) -> None:
        """End the active voice conversation: stop playback/listening, cancel pending ops, return to wake detection if enabled."""
        self._ensure_worker()
        self._submit((_CMD_END_CONVERSATION,))

    def shutdown(self, timeout: float = 6.0) -> None:
        """Stop the worker, cancel work, close audio and terminate the TTS worker.

        The Assistant is the application owner of the shared audio and speech
        resources: attached translation is stopped first (it never closes the
        shared resources itself), then the speech worker and audio are closed
        exactly once here.
        """
        translation = self._translation
        if translation is not None:
            try:
                translation.shutdown()
            except Exception:
                logger.debug("Translation shutdown failed", exc_info=True)
        self._shutdown = True
        self._shutdown_event.set()
        self._release_preempt_waiters()
        worker = self._worker
        if worker is not None and worker.is_alive():
            self._submit((_CMD_SHUTDOWN,))
            try:
                self._audio.stop_playback()
            except Exception:
                pass
            if worker is not threading.current_thread():
                worker.join(timeout=timeout)
        with self._tts_lifecycle_lock:
            try:
                self._tts.shutdown(timeout=3.0)
            except Exception:
                logger.debug("TTS shutdown failed", exc_info=True)
        try:
            self._audio.close()
        except Exception:
            logger.debug("Audio close failed", exc_info=True)
        wake = self._wake
        if wake is not None:
            try:
                wake.close()
            except Exception:
                logger.debug("Wake word engine close failed", exc_info=True)
        set_fb = getattr(self._provider, "set_fallback_listener", None)
        if callable(set_fb):
            try:
                set_fb(None)
            except Exception:
                pass
        close_provider = getattr(self._provider, "close", None)
        if callable(close_provider):
            try:
                close_provider()
            except Exception:
                logger.debug("AI provider close failed", exc_info=True)

    def _on_provider_fallback(self, primary_label: str, backup_label: str, reason: str) -> None:
        self._emit(BackupFallbackUsed(primary_label=primary_label, backup_label=backup_label, reason=reason))

    @property
    def state(self) -> AssistantState:
        return self._state

    # ----------------------------------------------------------- commands / IO
    def _ensure_worker(self) -> None:
        with self._thread_lock:
            if self._shutdown:
                return
            worker = self._worker
            if worker is not None and worker.is_alive():
                return
            worker = threading.Thread(target=self._worker_loop, name="assistant-worker", daemon=True)
            self._worker = worker
            worker.start()

    def _submit(self, command: tuple) -> None:
        try:
            self._commands.put_nowait(command)
        except queue.Full:
            # Keep the engine responsive: drop the oldest pending command.
            try:
                self._commands.get_nowait()
            except queue.Empty:
                pass
            try:
                self._commands.put_nowait(command)
            except queue.Full:
                logger.warning("Assistant command queue full; dropped %s", command[0])

    def _worker_loop(self) -> None:
        while True:
            if self._pending_start and not self._shutdown:
                self._pending_start = False
                self._run_session()
                continue
            if self._shutdown:
                break
            try:
                command = self._commands.get(timeout=0.1)
            except queue.Empty:
                continue
            if command[0] == _CMD_SHUTDOWN:
                break
            self._execute_command(command)

    def _pump_commands(self) -> None:
        """Process queued commands from inside a running flow (worker thread only)."""
        while True:
            try:
                command = self._commands.get_nowait()
            except queue.Empty:
                return
            self._execute_command(command)

    def _execute_command(self, command: tuple) -> None:
        kind = command[0]
        if kind == _CMD_SHUTDOWN:
            self._shutdown = True
            self._shutdown_event.set()
            self._pending_start = False
            self._pending_restart = False
            self._end_session()
            cancel = self._active_cancel
            if cancel is not None:
                cancel.set()
            try:
                self._audio.stop_playback()
            except Exception:
                pass
        elif kind == _CMD_START:
            token = self._session_token
            if token is not None and token.is_set():
                return
            self._pending_start = True
        elif kind == _CMD_STOP:
            self._pending_start = False
            self._pending_restart = False
            self._end_session()
        elif kind == _CMD_RESTART:
            token = self._session_token
            if token is not None and token.is_set():
                self._pending_restart = True
                self._end_session()
            else:
                self._pending_start = True
        elif kind == _CMD_SEND_TEXT:
            self._handle_text_request(command[1], command[2], regenerate=False, speak=command[3])
        elif kind == _CMD_REGENERATE:
            self._handle_text_request(None, command[1], regenerate=True, speak=command[2])
        elif kind == _CMD_WARMUP_TTS:
            self._start_tts_worker()
        elif kind == _CMD_STOP_RESPONSE:
            cancel = self._active_cancel
            if cancel is not None:
                self._stop_requested = True
                cancel.set()
            try:
                if self._audio.is_playing():
                    self._audio.stop_playback()
            except Exception:
                pass
        elif kind == _CMD_SET_MUTED:
            self._muted = bool(command[1])
        elif kind == _CMD_SET_WAKE_ENABLED:
            if self._wake_mode:
                enabled = bool(command[1])
                if enabled != self._wake_enabled:
                    self._wake_enabled = enabled
                    if enabled:
                        self._wake_available = True
                        self._wake_failure = ""
                        self._wake_reload = True
                    self._emit_wake_state()
        elif kind == _CMD_SET_WAKE_PHRASE:
            if self._wake_mode:
                phrase = get_wake_phrase(str(command[1]))
                if phrase.key != self._wake_phrase:
                    self._wake_phrase = phrase.key
                    try:
                        self._wake.set_phrase(phrase.key)
                    except Exception:
                        logger.debug("Wake phrase selection failed", exc_info=True)
                    self._wake_reload = True
                    self._emit_wake_state()
        elif kind == _CMD_SET_CONTINUOUS_LISTEN:
            self._continuous_listen = bool(command[1])
        elif kind == _CMD_PUSH_TO_TALK:
            self._ptt_requested = True
        elif kind == _CMD_PREEMPT_SPEECH:
            self._handle_preempt_speech()
        # --- Settings commands ---
        elif kind == _CMD_SET_VAD_SENSITIVITY:
            sensitivity = float(command[1])
            if hasattr(self._vad, 'set_threshold'):
                self._vad.set_threshold(sensitivity)
            elif hasattr(self._vad, 'threshold'):
                self._vad.threshold = sensitivity
        elif kind == _CMD_SET_SILENCE_TIMEOUT:
            timeout_ms = int(command[1])
            if hasattr(self._vad, 'set_silence_timeout'):
                self._vad.set_silence_timeout(timeout_ms / 1000.0)
        elif kind == _CMD_SET_TTS_VOICE:
            self._voice = str(command[1])
        elif kind == _CMD_SET_TTS_SPEED:
            self._speed = float(command[1])
        elif kind == _CMD_SET_TTS_LANG:
            self._tts_lang = str(command[1])
        elif kind == _CMD_SET_SYSTEM_PROMPT:
            self._system_prompt = str(command[1])
        elif kind == _CMD_SET_BARGE_IN:
            self._barge_in = bool(command[1])
        elif kind == _CMD_SET_INPUT_LANGUAGE:
            self._input_language = str(command[1])
        elif kind == _CMD_END_CONVERSATION:
            self._handle_end_conversation()

    def _session_alive(self, token: threading.Event | None) -> bool:
        if self._shutdown or self._pending_restart:
            return False
        if token is None:
            return True
        return token.is_set()

    def _end_session(self) -> None:
        token = self._session_token
        if token is None:
            return
        token.clear()
        cancel = self._active_cancel
        if cancel is not None:
            cancel.set()
        try:
            self._audio.stop_playback()
        except Exception:
            pass

    def _handle_end_conversation(self) -> None:
        """End the active voice conversation: stop playback/listening, cancel pending ops, return to wake detection if enabled."""
        # Cancel any active reply/playback
        cancel = self._active_cancel
        if cancel is not None:
            cancel.set()
        try:
            self._audio.stop_playback()
        except Exception:
            pass
        # Close microphone input
        try:
            if self._audio.input_active():
                self._audio.close_input()
        except Exception:
            pass
        # Reset VAD/detector
        detector = self._detector
        if detector is not None:
            detector.reset()
        self._vad.reset()
        # If continuous listening was active, disable it
        if self._continuous_listen:
            self._continuous_listen = False
        # Emit mic status off
        self._emit_mic_status(False, "Conversation ended")
        # If wake mode is enabled, return to AWAITING_WAKE state
        if self._wake_mode and self._wake_enabled:
            self._set_state(AssistantState.AWAITING_WAKE, f'Say "{self._wake_label()}" to start a new conversation.')
        else:
            self._set_state(AssistantState.IDLE, "Conversation ended. Press Push to talk or enable wake word.")

    # -------------------------------------------------------------- events/state
    def _emit(self, event: AssistantEvent) -> None:
        with self._listener_lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception:
                logger.exception("Assistant listener failed")

    def _set_state(self, state: AssistantState, detail: str = "") -> None:
        if self._state is state and self._state_detail == detail:
            return
        self._state = state
        self._state_detail = detail
        self._emit(StateChanged(state, detail))

    def _snapshot_history(self) -> list[dict]:
        with self._history_lock:
            provider = self._history_provider
        if provider is None:
            return []
        try:
            raw = provider() or []
        except Exception:
            logger.exception("History provider failed")
            return []
        return _copy_history(raw)

    def _snapshot_memories(self) -> list[str]:
        with self._memory_lock:
            provider = self._memory_provider
        if provider is None:
            return []
        try:
            raw = provider() or []
        except Exception:
            logger.exception("Memory provider failed")
            return []
        return [str(item).strip() for item in raw if isinstance(item, str) and item.strip()]

    def _wait(self, seconds: float, token: threading.Event | None = None, cancel_ev: threading.Event | None = None) -> bool:
        """Sleep in small slices while pumping commands. Returns False if interrupted."""
        deadline = time.monotonic() + max(0.0, seconds)
        while True:
            self._pump_commands()
            if not self._session_alive(token):
                return False
            if cancel_ev is not None and cancel_ev.is_set():
                return False
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return True
            time.sleep(min(self._sleep_s, remaining))

    def _fail_and_wait(self, message: str, token: threading.Event | None) -> None:
        self._emit(ErrorOccurred(message, True))
        self._set_state(AssistantState.ERROR, message)
        self._wait(self._error_display_s, token)

    def _hold_error_until_restart(self, message: str, token: threading.Event, emit_error: bool = True) -> None:
        if emit_error:
            self._emit(ErrorOccurred(message, True))
        self._set_state(AssistantState.ERROR, message)
        while self._session_alive(token):
            self._pump_commands()
            if not self._session_alive(token):
                return
            time.sleep(self._sleep_s)

    def _interrupt_pause(self, token: threading.Event | None) -> None:
        self._set_state(AssistantState.INTERRUPTED)
        self._wait(self._interrupted_display_s, token)

    def _begin_reply(self) -> threading.Event:
        cancel_ev = threading.Event()
        self._active_cancel = cancel_ev
        self._stop_requested = False
        return cancel_ev

    def _end_reply(self) -> None:
        self._active_cancel = None
        self._stop_requested = False
        # The flow has fully unwound (audio released in its finally block):
        # wake any feature waiting to speak.
        self._release_preempt_waiters()

    def _handle_preempt_speech(self) -> None:
        """Cancel the active reply flow so another feature can use the speaker."""
        cancel = self._active_cancel
        if cancel is not None:
            cancel.set()
        try:
            if self._audio.is_playing():
                self._audio.stop_playback()
        except Exception:
            pass
        if cancel is None:
            self._release_preempt_waiters()

    def _wake_label(self) -> str:
        return get_wake_phrase(self._wake_phrase).label

    def _emit_wake_state(self, detail: str = "") -> None:
        if not self._wake_mode:
            return
        self._emit(
            WakeStateChanged(
                enabled=self._wake_enabled,
                phrase=self._wake_phrase,
                label=self._wake_label(),
                available=self._wake_available,
                detail=detail or self._wake_failure,
            )
        )

    def _emit_mic_status(
        self,
        active: bool | None = None,
        detail: str = "",
        *,
        force: bool = False,
    ) -> None:
        if active is None:
            try:
                active = bool(self._audio.input_active())
            except Exception:
                active = False
        status = (bool(active), bool(self._muted), detail)
        if not force and status == self._mic_status:
            return
        self._mic_status = status
        self._emit(
            MicStatusChanged(
                active=bool(active),
                muted=bool(self._muted),
                detail=detail,
            )
        )

    # ------------------------------------------------------------------ warmup
    def _start_warmup(self) -> None:
        with self._thread_lock:
            if self._warmup_started or self._shutdown:
                return
            self._warmup_started = True
            thread = threading.Thread(target=self._warmup, name="assistant-warmup", daemon=True)
            self._warmup_thread = thread
            thread.start()

    def _warmup(self) -> None:
        """Load VAD -> Whisper -> start the Kokoro worker once, in the background."""
        try:
            if self._shutdown_event.is_set():
                return
            self._vad.ensure_loaded()
            if self._shutdown_event.is_set():
                return
            self._stt.ensure_loaded()
            if self._shutdown_event.is_set():
                return
            if self._wake_mode and self._wake_enabled:
                try:
                    self._wake.ensure_ready()
                except Exception as exc:
                    logger.warning("Wake word warmup failed: %s", exc)
                if self._shutdown_event.is_set():
                    return
            self._start_tts_worker()
        except Exception as exc:
            logger.warning("Model warmup failed: %s", exc)

    def _start_tts_worker(self) -> None:
        """Start the persistent speech worker if needed (guarded against shutdown)."""
        try:
            with self._tts_lifecycle_lock:
                if not self._shutdown_event.is_set():
                    self._tts.start()
        except Exception as exc:
            logger.warning("Speech worker warmup failed: %s", exc)

    # ------------------------------------------------------------ text requests
    def _handle_text_request(
        self,
        user_text: str | None,
        history: list[dict],
        *,
        regenerate: bool,
        speak: bool = False,
    ) -> None:
        if self._active_cancel is not None:
            return
        if regenerate and not history:
            return
        token = self._session_token
        if token is not None and not token.is_set():
            token = None
        cancel_ev = self._begin_reply()
        try:
            status, _follow_up = self._run_stream_turn(
                None if regenerate else user_text,
                history,
                speak=bool(speak),
                cancel_ev=cancel_ev,
                token=token,
                allow_barge_in=False,
            )
        finally:
            self._end_reply()
        if status == "cancelled":
            self._interrupt_pause(token)
        if token is None:
            if not self._shutdown and not self._pending_restart and not self._pending_start:
                self._set_state(AssistantState.IDLE)
        elif self._session_alive(token) and not self._muted:
            self._set_state(AssistantState.LISTENING)

    # --------------------------------------------------------- streaming turn
    @staticmethod
    def _queue_put(
        q: "queue.Queue[Any]", item: Any, cancel: _TurnCancel, timeout: float = 0.05
    ) -> bool:
        """Bounded put that gives up as soon as the turn is cancelled."""
        while not cancel.is_set():
            try:
                q.put(item, timeout=timeout)
                return True
            except queue.Full:
                continue
        return False

    def _stream_provider_runner(
        self,
        messages: list[dict],
        delta_q: "queue.Queue[tuple[str, Any]]",
        cancel: _TurnCancel,
    ) -> None:
        try:
            for delta in self._provider.stream_chat(messages, cancel_event=cancel):
                if cancel.is_set():
                    return
                if not delta:
                    continue
                if not self._queue_put(delta_q, ("delta", str(delta)), cancel):
                    return
            if not cancel.is_set():
                self._queue_put(delta_q, ("done", None), cancel)
        except ProviderError as exc:
            if not cancel.is_set():
                self._queue_put(
                    delta_q,
                    ("error", str(exc) or "The AI request failed. Please try again."),
                    cancel,
                )
        except Exception:
            logger.exception("Unexpected provider error")
            if not cancel.is_set():
                self._queue_put(
                    delta_q, ("error", "The AI request failed. Please try again."), cancel
                )

    def _stream_tts_runner(
        self,
        sentence_q: "queue.Queue[Any]",
        audio_q: "queue.Queue[Any]",
        cancel: _TurnCancel,
        sentence_done: threading.Event,
        tts_done: threading.Event,
    ) -> None:
        try:
            while not cancel.is_set():
                try:
                    item = sentence_q.get(timeout=0.02)
                except queue.Empty:
                    if sentence_done.is_set() and sentence_q.empty():
                        break
                    continue
                if item is None:
                    continue
                index, text = item
                try:
                    result = self._tts.synthesize(
                        text,
                        voice=self._voice,
                        speed=self._speed,
                        lang=self._tts_lang,
                        cancel_event=cancel,
                    )
                except TTSCancelled:
                    break
                except VoiceError as exc:
                    self._queue_put(
                        audio_q,
                        (
                            "error",
                            (index, str(exc) or "Speech generation failed. Please try again."),
                        ),
                        cancel,
                    )
                    break
                except Exception:
                    logger.exception("Unexpected speech generation error")
                    self._queue_put(
                        audio_q,
                        ("error", (index, "Speech generation failed. Please try again.")),
                        cancel,
                    )
                    break
                if cancel.is_set():
                    self._unlink_result(result)
                    break
                if not self._queue_put(audio_q, ("ok", (index, result)), cancel):
                    self._unlink_result(result)
                    break
        finally:
            tts_done.set()

    def _run_stream_turn(
        self,
        user_text: str | None,
        history: list[dict],
        *,
        speak: bool,
        cancel_ev: threading.Event,
        token: threading.Event | None,
        allow_barge_in: bool = False,
        stt_s: float | None = None,
        capture_s: float | None = None,
    ) -> tuple[str, np.ndarray | None]:
        """Run one reply turn: stream text, synthesize sentences, play in order.

        Returns ``(status, follow_up)`` where status is ``ok`` / ``cancelled``
        / ``ended`` / ``error`` / ``barge_in``; ``follow_up`` is the utterance
        captured during a barge-in.
        """
        t0 = time.monotonic()
        cpu_sampler = ProcessCpuSampler()
        turn_id = next(self._turn_ids)
        self._set_state(AssistantState.THINKING)
        self._emit(ReplyStarted())
        memories = self._snapshot_memories()
        messages = build_messages(
            history,
            user_text,
            system_prompt=self._system_prompt,
            max_history=self._max_history,
            memories=memories,
        )

        cancel = _TurnCancel(cancel_ev)
        delta_q: "queue.Queue[Any]" = queue.Queue(maxsize=_DELTA_QUEUE_SIZE)
        sentence_q: "queue.Queue[Any]" = queue.Queue(maxsize=_SENTENCE_QUEUE_SIZE)
        audio_q: "queue.Queue[Any]" = queue.Queue(maxsize=_AUDIO_QUEUE_SIZE)
        sentence_done = threading.Event()
        tts_done = threading.Event()
        if not speak:
            tts_done.set()

        tts_thread: threading.Thread | None = None
        if speak:
            self._stop_translation_speech()
            tts_thread = threading.Thread(
                target=self._stream_tts_runner,
                args=(sentence_q, audio_q, cancel, sentence_done, tts_done),
                name="assistant-tts-stream",
                daemon=True,
            )
            tts_thread.start()
        provider_thread = threading.Thread(
            target=self._stream_provider_runner,
            args=(messages, delta_q, cancel),
            name="assistant-provider",
            daemon=True,
        )
        provider_thread.start()

        buffer = SentenceBuffer()
        accumulated: list[str] = []
        full_text = ""
        provider_finished = False
        reply_finished = False
        error_message: str | None = None
        status: str | None = None
        first_token_s: float | None = None
        text_complete_s: float | None = None
        first_audio_s: float | None = None
        pending_sentences: "deque[tuple[int, str]]" = deque()
        sentence_total = 0
        next_expected_audio = 0
        audio_items: dict[int, tuple[str, Any]] = {}
        current_audio: tuple[int, Path] | None = None
        play_started_at = 0.0
        saw_playing = False
        speaking_announced = False
        speech_pending_ticks = 0
        barge_in_follow_up: np.ndarray | None = None
        detector = self._detector if allow_barge_in else None
        first_play_prepared = False

        def enqueue_sentence(text: str) -> None:
            nonlocal sentence_total
            cleaned = text.strip()
            if not cleaned:
                return
            pending_sentences.append((sentence_total, cleaned))
            sentence_total += 1

        def pump_sentences() -> None:
            while pending_sentences and not sentence_q.full():
                try:
                    sentence_q.put_nowait(pending_sentences[0])
                except queue.Full:
                    break
                pending_sentences.popleft()

        def cleanup_audio() -> None:
            nonlocal current_audio
            try:
                self._audio.stop_playback()
            except Exception:
                pass
            if current_audio is not None:
                self._unlink_path(current_audio[1])
                current_audio = None
            for kind, payload in list(audio_items.values()):
                if kind == "ok":
                    self._unlink_result(payload)
            audio_items.clear()
            while True:
                try:
                    kind, (idx, payload) = audio_q.get_nowait()
                except queue.Empty:
                    break
                if kind == "ok":
                    self._unlink_result(payload)

        def partial_text() -> str:
            return "".join(accumulated).strip()

        try:
            while True:
                self._pump_commands()
                if not self._session_alive(token):
                    status = "ended"
                    break
                if cancel_ev.is_set():
                    status = "cancelled"
                    break

                if speak:
                    pump_sentences()

                # 1. Drain provider events (back-pressured by pending sentences).
                while len(pending_sentences) < _MAX_PENDING_SENTENCES:
                    try:
                        kind, payload = delta_q.get_nowait()
                    except queue.Empty:
                        break
                    if kind == "delta" and not provider_finished:
                        if first_token_s is None:
                            first_token_s = time.monotonic() - t0
                        accumulated.append(payload)
                        self._emit(ReplyDelta(payload))
                        if speak:
                            for sentence in buffer.push(payload):
                                enqueue_sentence(sentence)
                            pump_sentences()
                    elif kind == "done" and not provider_finished:
                        provider_finished = True
                        text_complete_s = time.monotonic() - t0
                        full_text = "".join(accumulated).strip()
                        if not full_text:
                            error_message = (
                                "The AI returned an empty response. Please try again."
                            )
                            sentence_done.set()
                            cancel.set_internal()
                            break
                        if speak:
                            tail = buffer.flush()
                            if tail:
                                enqueue_sentence(tail)
                            pump_sentences()
                            sentence_done.set()
                        self._emit(ReplyFinished(full_text, False))
                        reply_finished = True
                    elif kind == "error" and not provider_finished:
                        provider_finished = True
                        error_message = str(
                            payload or "The AI request failed. Please try again."
                        )
                        sentence_done.set()
                        cancel.set_internal()
                        break

                if error_message:
                    status = "error"
                    break

                if (
                    speak
                    and self._state is AssistantState.THINKING
                    and sentence_total > 0
                    and (provider_finished or speech_pending_ticks >= 1)
                ):
                    self._set_state(AssistantState.GENERATING_SPEECH)
                if speak and sentence_total > 0 and not provider_finished:
                    speech_pending_ticks += 1

                # 2. Speech results and ordered, non-overlapping playback.
                if speak:
                    while True:
                        try:
                            kind, (idx, payload) = audio_q.get_nowait()
                        except queue.Empty:
                            break
                        if idx < next_expected_audio:
                            if kind == "ok":
                                self._unlink_result(payload)
                            continue
                        if kind == "error":
                            error_message = str(
                                payload or "Speech generation failed. Please try again."
                            )
                            status = "error"
                            break
                        audio_items[idx] = (kind, payload)
                    if status == "error":
                        break

                    if current_audio is None and next_expected_audio in audio_items:
                        kind, payload = audio_items.pop(next_expected_audio)
                        if kind == "error":
                            error_message = str(
                                payload or "Speech generation failed. Please try again."
                            )
                            status = "error"
                            break
                        idx = next_expected_audio
                        next_expected_audio += 1
                        if cancel_ev.is_set() or not self._session_alive(token):
                            self._unlink_result(payload)
                            status = "cancelled" if cancel_ev.is_set() else "ended"
                            break
                        path = Path(payload.path)
                        if self._state is AssistantState.THINKING:
                            self._set_state(AssistantState.GENERATING_SPEECH)
                        if allow_barge_in and not first_play_prepared:
                            detector = self._detector
                            self._vad.reset()
                            if detector is not None:
                                detector.reset()
                            try:
                                self._audio.flush_input()
                            except Exception:
                                pass
                            first_play_prepared = True
                        if not speaking_announced:
                            speaking_announced = True
                            first_audio_s = time.monotonic() - t0
                            self._set_state(AssistantState.SPEAKING)
                        try:
                            self._audio.play_file(path)
                        except VoiceError as exc:
                            self._unlink_result(payload)
                            error_message = (
                                str(exc) or "Could not play audio through the speaker."
                            )
                            status = "error"
                            break
                        except Exception:
                            logger.exception("Unexpected audio playback error")
                            self._unlink_result(payload)
                            error_message = (
                                "Could not play audio through the speaker. "
                                "Check the output device."
                            )
                            status = "error"
                            break
                        current_audio = (idx, path)
                        play_started_at = time.monotonic()
                        saw_playing = False

                    if current_audio is not None:
                        now = time.monotonic()
                        if self._audio.is_playing():
                            saw_playing = True
                        elif saw_playing or (now - play_started_at) > 0.12:
                            self._unlink_path(current_audio[1])
                            current_audio = None
                        if current_audio is not None and allow_barge_in:
                            if self._muted:
                                self._close_mic_for_mute()
                                self._emit_mic_status(False, "Microphone muted")
                            else:
                                if not self._audio.input_active():
                                    try:
                                        self._ensure_mic_open()
                                    except VoiceError as exc:
                                        error_message = str(exc) or (
                                            "Could not open the microphone."
                                        )
                                        status = "error"
                                        break
                                    self._emit_mic_status(True, "Listening")
                                chunk = self._audio.read_chunk(timeout=self._sleep_s)
                                if chunk is not None and detector is not None:
                                    probability = self._vad.probability(chunk)
                                    signal = detector.feed(probability, chunk)
                                    if signal is DetectionSignal.SPEECH_STARTED:
                                        # Barge-in: stop generation/playback at once
                                        # and capture the new utterance from its first
                                        # chunk with the same detector.
                                        cancel.set_internal()
                                        try:
                                            self._audio.stop_playback()
                                        except Exception:
                                            pass
                                        self._unlink_path(current_audio[1])
                                        current_audio = None
                                        self._set_state(AssistantState.INTERRUPTED)
                                        capture, follow_up = self._capture_barge_in(
                                            cancel_ev, token, time.monotonic()
                                        )
                                        if capture == "ended":
                                            status = "ended"
                                        elif capture == "cancelled":
                                            status = "cancelled"
                                        elif capture == "utterance":
                                            status = "barge_in"
                                            barge_in_follow_up = follow_up
                                        else:
                                            status = "ok"
                                        break
                    if status is not None:
                        break

                    # 3. Done when provider, TTS and playback have all finished.
                    if reply_finished and not error_message:
                        if (
                            sentence_done.is_set()
                            and tts_done.is_set()
                            and not pending_sentences
                            and sentence_q.empty()
                            and next_expected_audio >= sentence_total
                            and current_audio is None
                            and not audio_items
                        ):
                            status = "ok"
                            break
                else:
                    if reply_finished:
                        status = "ok"
                        break

                time.sleep(self._sleep_s)
        finally:
            # Always stop helper work and drop any unplayed sentence audio so
            # a cancelled/superseded turn can never reach the speaker later.
            cancel.set_internal()
            sentence_done.set()
            if tts_thread is not None:
                tts_thread.join(timeout=0.5)
            cleanup_audio()

        total_s = time.monotonic() - t0
        self._emit(
            TimingEvent(
                turn_id=turn_id,
                capture_s=capture_s,
                stt_s=stt_s,
                first_token_s=first_token_s,
                text_complete_s=text_complete_s,
                first_audio_s=first_audio_s,
                total_s=total_s,
                ram_mb=sample_process_ram_mb(),
                cpu_percent=cpu_sampler.percent(total_s),
                cancelled=(status != "ok"),
            )
        )

        if status == "error" or error_message:
            message = error_message or "The AI request failed. Please try again."
            self._active_cancel = None
            self._emit(ErrorOccurred(message, True))
            if not reply_finished:
                self._emit(ReplyFinished("", True))
            self._set_state(AssistantState.ERROR, message)
            self._wait(self._error_display_s, token)
            return "error", None

        if status == "cancelled":
            if not reply_finished:
                self._emit(ReplyFinished(partial_text(), True))
            return "cancelled", None

        if status == "ended":
            if not reply_finished:
                self._emit(ReplyFinished(partial_text(), True))
            return "ended", None

        if status == "barge_in":
            if not reply_finished:
                self._emit(ReplyFinished(partial_text(), True))
            return "barge_in", barge_in_follow_up

        if not reply_finished:
            # Defensive: never return a successful-looking turn without finish.
            self._emit(ReplyFinished(partial_text(), True))
            return "ended", None
        return "ok", None

    # ----------------------------------------------------------- voice session
    def _run_session(self) -> None:
        token = threading.Event()
        token.set()
        self._session_token = token
        self._detector = SpeechDetector(self._vad_config)
        self._mic_status = None
        if self._wake_mode:
            self._emit_wake_state()
        try:
            if not self._provider.is_configured():
                self._hold_error_until_restart(self._provider.missing_configuration_message(), token)
                return
            self._start_warmup()
            if self._wake_mode:
                self._run_wake_session(token)
            else:
                self._session_loop(token)
        finally:
            try:
                self._audio.stop_playback()
            except Exception:
                pass
            try:
                self._audio.close_input()
            except Exception:
                pass
            if self._wake is not None:
                try:
                    self._wake.reset()
                except Exception:
                    pass
            self._detector = None
            self._session_token = None
            self._ptt_requested = False
            if self._pending_restart:
                self._pending_restart = False
                self._pending_start = True
            if not self._shutdown and not self._pending_start:
                self._set_state(AssistantState.IDLE)
            if not self._shutdown:
                self._emit_mic_status(False, "Microphone off", force=True)

    def _session_loop(self, token: threading.Event) -> None:
        detector = self._detector
        assert detector is not None
        muted_applied = False
        speech_started_at: float | None = None
        while True:
            self._pump_commands()
            if not self._session_alive(token):
                return
            if self._muted:
                if not muted_applied:
                    self._close_mic_for_mute()
                    muted_applied = True
                    self._set_state(AssistantState.LISTENING, "Microphone muted")
                    self._emit_mic_status(False, "Microphone muted")
                self._wait(self._sleep_s, token)
                continue
            muted_applied = False
            if not self._audio.input_active():
                try:
                    self._ensure_mic_open()
                except VoiceError as exc:
                    self._hold_error_until_restart(str(exc), token)
                    return
                self._set_state(AssistantState.LISTENING)
                self._emit_mic_status(True, "Listening")
            elif self._state not in (AssistantState.LISTENING, AssistantState.SPEECH_DETECTED):
                self._set_state(AssistantState.LISTENING)

            chunk = self._audio.read_chunk(timeout=self._sleep_s)
            if chunk is None:
                if not self._audio.input_active():
                    try:
                        self._ensure_mic_open()
                    except VoiceError as exc:
                        self._hold_error_until_restart(str(exc), token)
                        return
                continue

            probability = self._vad.probability(chunk)
            signal = detector.feed(probability, chunk)
            if signal is DetectionSignal.SPEECH_STARTED:
                speech_started_at = time.monotonic()
                self._set_state(AssistantState.SPEECH_DETECTED)
            elif signal is DetectionSignal.SPEECH_TOO_SHORT:
                speech_started_at = None
                self._vad.reset()
                self._set_state(AssistantState.LISTENING, "Microphone muted" if self._muted else "")
            elif signal is DetectionSignal.SPEECH_ENDED:
                capture_s = (
                    time.monotonic() - speech_started_at
                    if speech_started_at is not None
                    else None
                )
                speech_started_at = None
                audio, _duration = detector.take_utterance()
                self._vad.reset()
                follow_up: np.ndarray | None = audio
                next_capture_s = capture_s
                while follow_up is not None:
                    self._pump_commands()
                    if not self._session_alive(token) or self._muted:
                        break
                    self._last_capture_s = None
                    follow_up = self._process_voice_utterance(
                        follow_up, token, next_capture_s
                    )
                    next_capture_s = self._last_capture_s
                if not self._session_alive(token):
                    return
                self._flush_after_turn()
                self._set_state(AssistantState.LISTENING, "Microphone muted" if self._muted else "")

    # ------------------------------------------------------- wake-word session
    def _flush_mic_and_detector(self) -> None:
        try:
            if self._audio.input_active():
                self._audio.flush_input()
        except Exception:
            pass
        detector = self._detector
        if detector is not None:
            detector.reset()
        self._vad.reset()

    def _consume_ptt(self) -> bool:
        if not self._ptt_requested:
            return False
        self._ptt_requested = False
        return True

    def _wake_failed(self, message: str) -> None:
        self._wake_available = False
        self._wake_failure = message
        self._emit(ErrorOccurred(message, True))
        self._emit_wake_state(message)

    def _run_wake_session(self, token: threading.Event) -> None:
        """Session loop with local wake-word detection + push-to-talk fallback.

        * Wake listening feeds microphone chunks only to the wake engine, never
          to VAD/STT. After a wake detection the normal VAD capture path runs
          for one utterance (plus any barge-in follow-ups).
        * With wake word disabled, unavailable or muted the mic is closed and
          the session waits for Push to talk; enabling wake opens it again.
        """
        wake = self._wake
        assert wake is not None
        self._ptt_requested = False
        self._wake_available = True
        self._wake_failure = ""
        self._wake_reload = False
        try:
            wake.set_phrase(self._wake_phrase)
        except Exception:
            logger.debug("Wake phrase selection failed", exc_info=True)
        self._emit_wake_state()

        while self._session_alive(token):
            self._pump_commands()
            if not self._session_alive(token):
                return

            if self._muted:
                self._close_mic_for_mute()
                self._emit_mic_status(False, "Microphone muted")
                self._set_state(AssistantState.IDLE, "Microphone muted")
                self._wait(self._sleep_s, token)
                continue

            if not self._wake_enabled:
                self._close_mic_for_mute()
                self._emit_mic_status(False, "Microphone off")
                if self._state is not AssistantState.IDLE or not self._state_detail:
                    self._set_state(
                        AssistantState.IDLE,
                        "Wake word is off. Use Push to talk to speak.",
                    )
                self._wait(self._sleep_s, token)
                if self._consume_ptt():
                    self._run_manual_capture(token)
                continue

            if not self._wake_available:
                self._close_mic_for_mute()
                self._emit_mic_status(False, "Microphone off")
                if self._state is not AssistantState.IDLE or not self._state_detail:
                    self._set_state(
                        AssistantState.IDLE,
                        self._wake_failure
                        or "Wake word unavailable. Use Push to talk to speak.",
                    )
                self._wait(self._sleep_s, token)
                if self._consume_ptt():
                    self._run_manual_capture(token)
                continue

            if self._wake_reload or not wake.is_ready:
                try:
                    wake.set_phrase(self._wake_phrase)
                    wake.ensure_ready()
                except VoiceError as exc:
                    self._wake_failed(
                        str(exc) or "Wake word unavailable. Use Push to talk instead."
                    )
                    continue
                except Exception:
                    logger.exception("Unexpected wake word load error")
                    self._wake_failed(
                        "Wake word unavailable. Use Push to talk instead."
                    )
                    continue
                self._wake_reload = False
                self._wake_failure = ""
                self._wake_available = True
                self._emit_wake_state()

            try:
                self._ensure_mic_open()
            except VoiceError as exc:
                self._hold_error_until_restart(str(exc), token)
                return

            if self._consume_ptt():
                self._run_manual_capture(token)
                continue

            self._flush_mic_and_detector()
            try:
                wake.reset()
            except Exception:
                pass
            detail = f'Say "{self._wake_label()}" or press Push to talk.'
            self._set_state(AssistantState.AWAITING_WAKE, detail)
            self._emit_mic_status(True, f"Listening for {self._wake_label()}")

            outcome, payload = self._await_wake(token)
            if outcome == "session_end":
                return
            if outcome == "detected":
                self._emit(
                    WakeWordDetected(payload.phrase, float(payload.score))
                )
                try:
                    wake.reset()
                except Exception:
                    pass
                self._flush_mic_and_detector()
                self._emit_mic_status(True, "Listening")
                self._run_direct_listen(token, mode="wake")
                continue
            if outcome == "ptt":
                self._run_manual_capture(token)
                continue
            if outcome == "unavailable":
                self._wake_failed(
                    self._wake_failure
                    or "Wake word detection failed. Use Push to talk instead."
                )
                continue
            # muted / disabled / reload / microphone closed -> loop state again

    def _await_wake(self, token: threading.Event) -> tuple[str, Any]:
        """Wait for the wake phrase; returns (reason, optional detection)."""
        wake = self._wake
        while True:
            self._pump_commands()
            if not self._session_alive(token):
                return "session_end", None
            if self._muted:
                return "muted", None
            if not self._wake_enabled:
                return "disabled", None
            if self._wake_reload:
                return "reload", None
            if self._ptt_requested:
                self._ptt_requested = False
                return "ptt", None
            if not self._audio.input_active():
                return "mic_closed", None
            chunk = self._audio.read_chunk(timeout=self._sleep_s)
            if chunk is None:
                continue
            try:
                detection = wake.process(chunk)
            except VoiceError as exc:
                self._wake_failure = str(exc) or (
                    "Wake word detection failed. Use Push to talk instead."
                )
                return "unavailable", None
            except Exception:
                logger.exception("Unexpected wake word error")
                self._wake_failure = (
                    "Wake word detection failed. Use Push to talk instead."
                )
                return "unavailable", None
            if detection is not None:
                return "detected", detection

    def _run_manual_capture(self, token: threading.Event) -> None:
        """Push-to-talk: open the microphone and capture one utterance."""
        try:
            self._ensure_mic_open()
        except VoiceError as exc:
            self._hold_error_until_restart(str(exc), token)
            return
        self._flush_mic_and_detector()
        self._emit_mic_status(True, "Push-to-talk listening")
        self._run_direct_listen(token, mode="ptt")

    def _run_direct_listen(self, token: threading.Event, *, mode: str = "wake") -> None:
        """Normal VAD/STT listening after wake detection or Push to talk.

        When ``continuous_listen`` is enabled (and not muted/wake-disabled), a
        wake-triggered turn keeps listening for follow-up utterances instead of
        returning to wake-word waiting. Push-to-talk remains single-utterance.
        """
        continuous = bool(self._continuous_listen) and mode == "wake"
        detail = "Push-to-talk: speak now." if mode == "ptt" else ("Continuous listening" if continuous else "")
        self._set_state(AssistantState.LISTENING, detail)
        timeout_s = self._ptt_timeout_s if mode == "ptt" else self._wake_capture_timeout_s
        deadline = (time.monotonic() + timeout_s) if (mode == "ptt" or not continuous) else None
        speech_started_at: float | None = None
        while self._session_alive(token):
            self._pump_commands()
            if not self._session_alive(token):
                return
            if self._ptt_requested:
                # A capture window is already active (including continuous
                # listening); consume the redundant Push-to-talk request so it
                # cannot fire a stray manual capture after returning to wake.
                self._ptt_requested = False
            if mode == "wake":
                if continuous and not self._continuous_listen:
                    # Disabling continuous listening while active stops follow-up
                    # capture after the current turn and restores the wait timeout.
                    continuous = False
                    detail = ""
                    if speech_started_at is None:
                        if deadline is None:
                            deadline = time.monotonic() + timeout_s
                        self._set_state(AssistantState.LISTENING, detail)
                elif not continuous and self._continuous_listen:
                    # Re-enabling before the current capture window expires keeps
                    # the conversation going without repeating the wake phrase.
                    continuous = True
                    detail = "Continuous listening"
                    deadline = None
                    if speech_started_at is None:
                        self._set_state(AssistantState.LISTENING, detail)
            if self._muted:
                self._close_mic_for_mute()
                self._emit_mic_status(False, "Microphone muted")
                return
            if mode == "wake" and not self._wake_enabled:
                # Turning the wake word off always closes the microphone.
                self._close_mic_for_mute()
                self._emit_mic_status(False, "Wake word off")
                self._set_state(
                    AssistantState.IDLE,
                    "Wake word is off. Use Push to talk to speak.",
                )
                return
            if deadline is not None and speech_started_at is None and time.monotonic() >= deadline:
                if mode == "ptt":
                    self._close_mic_for_mute()
                    self._emit_mic_status(False, "Push to talk timed out")
                    self._set_state(
                        AssistantState.IDLE,
                        "Push to talk timed out. Press Push to talk to try again.",
                    )
                else:
                    self._set_state(AssistantState.LISTENING)
                return
            if not self._audio.input_active():
                try:
                    self._ensure_mic_open()
                except VoiceError as exc:
                    self._hold_error_until_restart(str(exc), token)
                    return
                self._emit_mic_status(
                    True, "Push-to-talk listening" if mode == "ptt" else "Listening"
                )
            chunk = self._audio.read_chunk(timeout=self._sleep_s)
            if chunk is None:
                continue
            probability = self._vad.probability(chunk)
            detector = self._detector
            signal = detector.feed(probability, chunk) if detector is not None else None
            if signal is DetectionSignal.SPEECH_STARTED:
                speech_started_at = time.monotonic()
                self._set_state(AssistantState.SPEECH_DETECTED)
            elif signal is DetectionSignal.SPEECH_TOO_SHORT:
                speech_started_at = None
                self._vad.reset()
                self._set_state(AssistantState.LISTENING, detail)
                deadline = (time.monotonic() + (
                    self._ptt_timeout_s if mode == "ptt" else self._wake_capture_timeout_s
                )) if (mode == "ptt" or not continuous) else None
            elif signal is DetectionSignal.SPEECH_ENDED:
                capture_s = (
                    time.monotonic() - speech_started_at
                    if speech_started_at is not None
                    else None
                )
                speech_started_at = None
                audio, _duration = detector.take_utterance() if detector is not None else (
                    np.zeros(0, dtype=np.float32),
                    0.0,
                )
                self._vad.reset()
                follow_up: np.ndarray | None = audio
                next_capture_s = capture_s
                while follow_up is not None:
                    self._pump_commands()
                    if not self._session_alive(token) or self._muted:
                        break
                    self._last_capture_s = None
                    follow_up = self._process_voice_utterance(
                        follow_up, token, next_capture_s
                    )
                    next_capture_s = self._last_capture_s
                if not self._session_alive(token):
                    return
                self._flush_after_turn()
                if continuous and self._continuous_listen and self._wake_enabled and not self._muted:
                    # Stay in conversation: listen for the next utterance without
                    # requiring the wake phrase again.
                    self._set_state(AssistantState.LISTENING, "Continuous listening")
                    speech_started_at = None
                    deadline = None
                    continue
                return

    def _flush_after_turn(self) -> None:
        try:
            if self._audio.input_active():
                self._audio.flush_input()
        except Exception:
            pass
        detector = self._detector
        if detector is not None:
            detector.reset()
        self._vad.reset()

    def _ensure_mic_open(self) -> None:
        if self._audio.input_active():
            return
        self._audio.open_input()
        self._audio.flush_input()
        detector = self._detector
        if detector is not None:
            detector.reset()
        self._vad.reset()

    def _close_mic_for_mute(self) -> None:
        try:
            if self._audio.input_active():
                self._audio.close_input()
        except Exception:
            pass
        detector = self._detector
        if detector is not None:
            detector.reset()
        self._vad.reset()

    def _process_voice_utterance(
        self,
        audio: np.ndarray,
        token: threading.Event,
        capture_s: float | None = None,
    ) -> np.ndarray | None:
        """Transcribe, reply and speak one utterance.

        Returns the follow-up utterance audio captured by barge-in, or ``None``.
        """
        self._set_state(AssistantState.TRANSCRIBING)
        stt_started = time.monotonic()
        # Pass input language to STT if not auto
        stt_language = self._input_language if self._input_language != "auto" else None
        try:
            result = self._stt.transcribe(audio, language=stt_language)
        except VoiceError as exc:
            self._fail_and_wait(str(exc), token)
            return None
        except Exception:
            logger.exception("Unexpected transcription error")
            self._fail_and_wait("Speech recognition failed. Please try again.", token)
            return None
        stt_s = time.monotonic() - stt_started

        text = (getattr(result, "text", "") or "").strip()
        if not text:
            return None
        language = getattr(result, "language", "") or ""

        # Snapshot history *before* the UI learns about the new utterance.
        history = self._snapshot_history()
        self._emit(UserUtterance(text=text, language=language, source="voice"))

        cancel_ev = self._begin_reply()
        outcome = "ok"
        follow_up: np.ndarray | None = None
        try:
            outcome, follow_up = self._run_stream_turn(
                text,
                history,
                speak=True,
                cancel_ev=cancel_ev,
                token=token,
                allow_barge_in=self._barge_in,
                stt_s=stt_s,
                capture_s=capture_s,
            )
        finally:
            self._end_reply()

        if outcome == "cancelled":
            self._interrupt_pause(token)
        if outcome == "barge_in":
            return follow_up
        return None

    @staticmethod
    def _unlink_path(path: Any) -> None:
        if path is None:
            return
        try:
            Path(path).unlink(missing_ok=True)
        except Exception:
            pass

    @staticmethod
    def _unlink_result(result: Any) -> None:
        path = getattr(result, "path", None)
        if path is None:
            return
        try:
            Path(path).unlink(missing_ok=True)
        except Exception:
            pass

    # ------------------------------------------------------- playback / barge-in
    def _capture_barge_in(
        self,
        cancel_ev: threading.Event,
        token: threading.Event,
        speech_started_at: float | None = None,
    ) -> tuple[str, np.ndarray | None]:
        """Capture the interrupting utterance until silence. Returns (state, audio)."""
        detector = self._detector
        while True:
            self._pump_commands()
            if not self._session_alive(token):
                return "ended", None
            if cancel_ev.is_set():
                return "cancelled", None
            if self._muted:
                return "aborted", None
            if not self._audio.input_active():
                return "aborted", None
            chunk = self._audio.read_chunk(timeout=self._sleep_s)
            if chunk is None:
                continue
            if detector is None:
                return "aborted", None
            probability = self._vad.probability(chunk)
            signal = detector.feed(probability, chunk)
            if signal is DetectionSignal.SPEECH_STARTED:
                speech_started_at = time.monotonic()
            elif signal is DetectionSignal.SPEECH_ENDED:
                self._last_capture_s = (
                    time.monotonic() - speech_started_at
                    if speech_started_at is not None
                    else None
                )
                audio, _duration = detector.take_utterance()
                self._vad.reset()
                return "utterance", audio
            elif signal is DetectionSignal.SPEECH_TOO_SHORT:
                self._last_capture_s = None
                self._vad.reset()
                return "too_short", None

    # ----------------------------------------------------------------- runtime
    def reset_capture(self) -> None:
        """Reset detector and Silero state (public wrapper, mainly for tests)."""
        detector = self._detector
        if detector is not None:
            detector.reset()
        self._vad.reset()

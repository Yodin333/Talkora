"""Assistant orchestrator: the Stage 3 voice + text state machine.

Threading model
---------------
* One worker thread (``assistant-worker``, daemon) owns the whole state
  machine. Public methods only enqueue small commands (or read shared state).
* The worker never blocks for long without pumping commands: listening polls the
  microphone queue, provider calls run on a short-lived helper thread polled
  every ``poll_interval_s``, TTS synthesis is cancelled through an event, and
  playback is polled while microphone chunks are still fed to the VAD (barge-in).
* Events are plain dataclasses (:mod:`app.core.events`) delivered to listeners
  on the worker thread. The Qt layer (``app.interface.bridge``) converts them
  into queued signals — this module stays PySide6-free.

Stage 3 flow (non-streaming, matching the existing prototype)
-------------------------------------------------------------
* Voice turn: transcribe -> ``UserUtterance`` (history snapshot is taken
  *before* the event) -> reply (``ReplyStarted``/``ReplyDelta``/``ReplyFinished``)
  -> Kokoro synthesis -> playback with voice barge-in.
* Text turn: reply only by default — plain text chat never speaks and never
  opens the mic. With ``speak=True`` the typed reply is also synthesized and
  played after ``ReplyFinished`` (Stop cancels it; the mic is never opened for
  typed replies).
* Errors are reported with user-safe messages via ``ErrorOccurred``; recoverable
  reply/TTS/STT errors show the ERROR state for ``error_display_s`` seconds and
  then return to LISTENING (or IDLE for text-only turns). Failures that make
  listening impossible (missing API key, microphone cannot open) stay in ERROR
  until the session is restarted or stopped.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from app.ai.prompts import DEFAULT_SYSTEM_PROMPT, build_messages
from app.ai.providers.base import ChatProvider, ProviderError
from app.voice.errors import TTSCancelled, VoiceError
from app.voice.microphone import CHUNK_SIZE
from app.voice.vad import DetectionSignal, SpeechDetector, VadConfig

from .events import (
    AssistantEvent,
    AssistantState,
    ErrorOccurred,
    ReplyDelta,
    ReplyFinished,
    ReplyStarted,
    StateChanged,
    UserUtterance,
)

logger = logging.getLogger(__name__)

_CMD_START = "start_session"
_CMD_STOP = "stop_session"
_CMD_RESTART = "restart_session"
_CMD_SEND_TEXT = "send_text"
_CMD_REGENERATE = "regenerate"
_CMD_STOP_RESPONSE = "stop_response"
_CMD_SET_MUTED = "set_muted"
_CMD_WARMUP_TTS = "warmup_tts"
_CMD_PREEMPT_SPEECH = "preempt_speech"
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
    ) -> None:
        self._audio = audio
        self._vad = vad
        self._stt = stt
        self._tts = tts
        self._provider = provider
        self._history_provider = history_provider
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
        elif kind == _CMD_PREEMPT_SPEECH:
            self._handle_preempt_speech()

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
            status, reply = self._generate_reply(
                None if regenerate else user_text, history, cancel_ev, token
            )
            if status == "ok" and speak and reply:
                status = self._speak_text_reply(reply, cancel_ev, token)
        finally:
            self._end_reply()
        if status == "cancelled":
            self._interrupt_pause(token)
        if token is None:
            if not self._shutdown and not self._pending_restart and not self._pending_start:
                self._set_state(AssistantState.IDLE)
        elif self._session_alive(token) and not self._muted:
            self._set_state(AssistantState.LISTENING)

    def _generate_reply(
        self,
        user_text: str | None,
        history: list[dict],
        cancel_ev: threading.Event,
        token: threading.Event | None,
    ) -> tuple[str, str | None]:
        """Run one provider call. Returns (status, reply) with status ok/cancelled/ended/error."""
        self._set_state(AssistantState.THINKING)
        self._emit(ReplyStarted())
        messages = build_messages(
            history,
            user_text,
            system_prompt=self._system_prompt,
            max_history=self._max_history,
        )
        status, value = self._call_provider(messages, cancel_ev, token)
        if status == "ok":
            text = (value or "").strip()
            if text:
                self._emit(ReplyDelta(text))
                self._emit(ReplyFinished(text, False))
                return "ok", text
            status, value = "error", "The AI returned an empty response. Please try again."

        if status == "error":
            message = value or "The AI request failed. Please try again."
            self._active_cancel = None
            self._emit(ErrorOccurred(message, True))
            self._emit(ReplyFinished("", True))
            self._set_state(AssistantState.ERROR, message)
            self._wait(self._error_display_s, token)
            return "error", None

        # Cancelled by Stop (status == "cancelled") or ended by session stop/shutdown.
        self._emit(ReplyFinished("", True))
        if status == "cancelled" and self._session_alive(token):
            return "cancelled", None
        return "ended", None

    def _call_provider(
        self,
        messages: list[dict],
        cancel_ev: threading.Event,
        token: threading.Event | None,
    ) -> tuple[str, str | None]:
        result_q: queue.Queue[tuple[str, str]] = queue.Queue(maxsize=1)

        def runner() -> None:
            try:
                text = self._provider.complete(messages)
            except ProviderError as exc:
                result_q.put(("error", str(exc) or "The AI request failed. Please try again."))
            except Exception:
                logger.exception("Unexpected provider error")
                result_q.put(("error", "The AI request failed. Please try again."))
            else:
                result_q.put(("ok", str(text or "")))

        thread = threading.Thread(target=runner, name="assistant-provider", daemon=True)
        thread.start()

        while True:
            self._pump_commands()
            if not self._session_alive(token):
                return "ended", None
            if cancel_ev.is_set():
                return ("cancelled" if self._stop_requested else "ended"), None
            try:
                status, value = result_q.get(timeout=self._poll_interval_s)
            except queue.Empty:
                continue
            if not self._session_alive(token):
                return "ended", None
            if cancel_ev.is_set():
                return ("cancelled" if self._stop_requested else "ended"), None
            return status, value

    # ----------------------------------------------------------- voice session
    def _run_session(self) -> None:
        token = threading.Event()
        token.set()
        self._session_token = token
        self._detector = SpeechDetector(self._vad_config)
        try:
            if not self._provider.is_configured():
                self._hold_error_until_restart(self._provider.missing_configuration_message(), token)
                return
            self._start_warmup()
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
            self._detector = None
            self._session_token = None
            if self._pending_restart:
                self._pending_restart = False
                self._pending_start = True
            if not self._shutdown and not self._pending_start:
                self._set_state(AssistantState.IDLE)

    def _session_loop(self, token: threading.Event) -> None:
        detector = self._detector
        assert detector is not None
        muted_applied = False
        while True:
            self._pump_commands()
            if not self._session_alive(token):
                return
            if self._muted:
                if not muted_applied:
                    self._close_mic_for_mute()
                    muted_applied = True
                    self._set_state(AssistantState.LISTENING, "Microphone muted")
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
                self._set_state(AssistantState.SPEECH_DETECTED)
            elif signal is DetectionSignal.SPEECH_TOO_SHORT:
                self._vad.reset()
                self._set_state(AssistantState.LISTENING, "Microphone muted" if self._muted else "")
            elif signal is DetectionSignal.SPEECH_ENDED:
                audio, _duration = detector.take_utterance()
                self._vad.reset()
                follow_up: np.ndarray | None = audio
                while follow_up is not None:
                    self._pump_commands()
                    if not self._session_alive(token) or self._muted:
                        break
                    follow_up = self._process_voice_utterance(follow_up, token)
                if not self._session_alive(token):
                    return
                self._flush_after_turn()
                self._set_state(AssistantState.LISTENING, "Microphone muted" if self._muted else "")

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

    def _process_voice_utterance(self, audio: np.ndarray, token: threading.Event) -> np.ndarray | None:
        """Transcribe, reply and speak one utterance.

        Returns the follow-up utterance audio captured by barge-in, or ``None``.
        """
        self._set_state(AssistantState.TRANSCRIBING)
        try:
            result = self._stt.transcribe(audio)
        except VoiceError as exc:
            self._fail_and_wait(str(exc), token)
            return None
        except Exception:
            logger.exception("Unexpected transcription error")
            self._fail_and_wait("Speech recognition failed. Please try again.", token)
            return None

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
            status, reply = self._generate_reply(text, history, cancel_ev, token)
            if status != "ok":
                outcome = status
            else:
                self._set_state(AssistantState.GENERATING_SPEECH)
                self._stop_translation_speech()
                tts_status, tts_value = self._synthesize_with_cancel(reply, cancel_ev, token)
                if tts_status == "ok":
                    outcome, follow_up = self._play_with_barge_in(tts_value, cancel_ev, token)
                elif tts_status == "error":
                    self._active_cancel = None
                    self._fail_and_wait(str(tts_value), token)
                    outcome = "error"
                else:
                    outcome = tts_status  # "cancelled" or "ended"
        finally:
            self._end_reply()

        if outcome == "cancelled":
            self._interrupt_pause(token)
        if outcome == "barge_in":
            return follow_up
        return None

    def _synthesize_with_cancel(
        self, text: str, cancel_ev: threading.Event, token: threading.Event
    ) -> tuple[str, Any]:
        """Run TTS on a helper thread so Stop / session end stay responsive.

        Returns (status, value) with status ``ok`` (value = TTSResult),
        ``error`` (value = user-safe message), ``cancelled`` or ``ended``.
        """
        result_q: queue.Queue[tuple[str, Any]] = queue.Queue(maxsize=1)

        def runner() -> None:
            try:
                result = self._tts.synthesize(
                    text,
                    voice=self._voice,
                    speed=self._speed,
                    lang=self._tts_lang,
                    cancel_event=cancel_ev,
                )
            except TTSCancelled:
                result_q.put(("cancelled", None))
            except VoiceError as exc:
                result_q.put(("error", str(exc) or "Speech generation failed. Please try again."))
            except Exception:
                logger.exception("Unexpected speech generation error")
                result_q.put(("error", "Speech generation failed. Please try again."))
            else:
                result_q.put(("ok", result))

        thread = threading.Thread(target=runner, name="assistant-tts-request", daemon=True)
        thread.start()

        while True:
            self._pump_commands()
            if not self._session_alive(token):
                cancel_ev.set()
                self._discard_late_result(result_q)
                return "ended", None
            if cancel_ev.is_set():
                if self._stop_requested and self._session_alive(token):
                    self._discard_late_result(result_q)
                    return "cancelled", None
                self._discard_late_result(result_q)
                return "ended", None
            try:
                status, value = result_q.get(timeout=self._poll_interval_s)
            except queue.Empty:
                continue
            if status == "ok" and cancel_ev.is_set():
                self._unlink_result(value)
                return ("cancelled" if self._stop_requested else "ended"), None
            return status, value

    def _discard_late_result(self, result_q: "queue.Queue[tuple[str, Any]]") -> None:
        try:
            status, value = result_q.get_nowait()
        except queue.Empty:
            return
        if status == "ok":
            self._unlink_result(value)

    @staticmethod
    def _unlink_result(result: Any) -> None:
        path = getattr(result, "path", None)
        if path is None:
            return
        try:
            Path(path).unlink(missing_ok=True)
        except Exception:
            pass

    # ------------------------------------------------- spoken typed replies
    def _speak_text_reply(self, text: str, cancel_ev: threading.Event, token: threading.Event | None) -> str:
        """Synthesize and play a typed reply; the microphone is never opened."""
        self._set_state(AssistantState.GENERATING_SPEECH)
        self._stop_translation_speech()
        tts_status, tts_value = self._synthesize_with_cancel(text, cancel_ev, token)
        if tts_status == "error":
            self._active_cancel = None
            self._fail_and_wait(str(tts_value), token)
            return "error"
        if tts_status != "ok":
            return tts_status  # "cancelled" or "ended"
        return self._play_text_audio(tts_value, cancel_ev, token)

    def _play_text_audio(self, tts_result: Any, cancel_ev: threading.Event, token: threading.Event | None) -> str:
        """Play a synthesized typed reply to the end or until Stop/shutdown."""
        path = Path(tts_result.path)
        self._set_state(AssistantState.SPEAKING)
        try:
            try:
                self._audio.play_file(path)
            except VoiceError as exc:
                self._active_cancel = None
                self._fail_and_wait(str(exc), token)
                return "error"
            started = time.monotonic()
            saw_playing = False
            while True:
                self._pump_commands()
                if not self._session_alive(token):
                    return "ended"
                if cancel_ev.is_set():
                    return "cancelled"
                if self._audio.is_playing():
                    saw_playing = True
                elif saw_playing or (time.monotonic() - started) > 0.12:
                    return "ok"
                time.sleep(self._sleep_s)
        finally:
            try:
                self._audio.stop_playback()
            except Exception:
                pass
            try:
                path.unlink(missing_ok=True)
            except Exception:
                pass

    # ------------------------------------------------------- playback / barge-in
    def _play_with_barge_in(self, tts_result: Any, cancel_ev: threading.Event, token: threading.Event) -> tuple[str, np.ndarray | None]:
        path = Path(tts_result.path)
        self._set_state(AssistantState.SPEAKING)
        detector = self._detector
        self._vad.reset()
        if detector is not None:
            detector.reset()
        try:
            try:
                self._audio.flush_input()
                self._audio.play_file(path)
            except VoiceError as exc:
                self._active_cancel = None
                self._fail_and_wait(str(exc), token)
                return "error", None

            started = time.monotonic()
            saw_playing = False
            while True:
                self._pump_commands()
                if not self._session_alive(token):
                    return "ended", None
                if cancel_ev.is_set():
                    return "cancelled", None
                playing = self._audio.is_playing()
                if playing:
                    saw_playing = True
                elif saw_playing or (time.monotonic() - started) > 0.12:
                    return "ok", None
                if self._muted:
                    self._close_mic_for_mute()
                    time.sleep(self._sleep_s)
                    continue
                if not self._audio.input_active():
                    try:
                        self._ensure_mic_open()
                    except VoiceError as exc:
                        self._active_cancel = None
                        self._fail_and_wait(str(exc), token)
                        return "error", None
                chunk = self._audio.read_chunk(timeout=self._sleep_s)
                if chunk is None:
                    continue
                if detector is None:
                    continue
                probability = self._vad.probability(chunk)
                signal = detector.feed(probability, chunk)
                if signal is DetectionSignal.SPEECH_STARTED:
                    # Barge-in: stop speaking immediately and keep capturing the
                    # new utterance from its start with the same detector.
                    try:
                        self._audio.stop_playback()
                    except Exception:
                        pass
                    self._set_state(AssistantState.INTERRUPTED)
                    capture, follow_up = self._capture_barge_in(cancel_ev, token)
                    if capture == "ended":
                        return "ended", None
                    if capture == "cancelled":
                        return "cancelled", None
                    if capture == "utterance":
                        return "barge_in", follow_up
                    # Too short or aborted (e.g. muted): nothing more to play.
                    return "ok", None
        finally:
            try:
                self._audio.stop_playback()
            except Exception:
                pass
            try:
                path.unlink(missing_ok=True)
            except Exception:
                pass

    def _capture_barge_in(self, cancel_ev: threading.Event, token: threading.Event) -> tuple[str, np.ndarray | None]:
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
            if signal is DetectionSignal.SPEECH_ENDED:
                audio, _duration = detector.take_utterance()
                self._vad.reset()
                return "utterance", audio
            if signal is DetectionSignal.SPEECH_TOO_SHORT:
                self._vad.reset()
                return "too_short", None

    # ----------------------------------------------------------------- runtime
    def reset_capture(self) -> None:
        """Reset detector and Silero state (public wrapper, mainly for tests)."""
        detector = self._detector
        if detector is not None:
            detector.reset()
        self._vad.reset()

"""Stage 5 orchestrator tests: wake-word waiting + push-to-talk with fakes."""

from __future__ import annotations

import threading
import time

import numpy as np
import pytest

from app.core.assistant import Assistant
from app.core.events import (
    ErrorOccurred,
    MicStatusChanged,
    ReplyFinished,
    StateChanged,
    UserUtterance,
    WakeStateChanged,
    WakeWordDetected,
)
from app.voice.audio_manager import AudioManager
from app.voice.errors import WakeWordError
from app.voice.microphone import CHUNK_SIZE
from app.voice.wake_word import WakeDetection, get_wake_phrase
from tests.unit.test_assistant import (
    SILENCE,
    VAD_CONFIG,
    FakeMic,
    FakePlayback,
    FakeProvider,
    FakeSTT,
    FakeTTS,
    FakeVad,
    speech,
    wait_until,
)

WAKE_PHRASE_CHUNK = np.full(CHUNK_SIZE, 0.95, dtype=np.float32)


class FakeWake:
    """Fake local wake engine: detects amplitude >= 0.9, never network/ONNX."""

    def __init__(
        self,
        phrase: str = "hey_jarvis",
        *,
        ready: bool = True,
        fail_ready: Exception | None = None,
        fail_process: Exception | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._phrase_key = phrase
        self._loaded_phrase = phrase if ready else None
        self.fail_ready = fail_ready
        self.fail_process = fail_process
        self.ensure_calls = 0
        self.set_phrase_calls: list[str] = []
        self.process_calls = 0
        self.processed: list[np.ndarray] = []
        self.resets = 0
        self.closed = False

    @property
    def phrase_key(self) -> str:
        with self._lock:
            return self._phrase_key

    @property
    def is_ready(self) -> bool:
        with self._lock:
            return self._loaded_phrase == self._phrase_key

    def set_phrase(self, phrase_key: str) -> None:
        with self._lock:
            self.set_phrase_calls.append(phrase_key)
            if phrase_key != self._phrase_key:
                self._phrase_key = phrase_key
                self._loaded_phrase = None

    def ensure_ready(self) -> None:
        with self._lock:
            self.ensure_calls += 1
            if self.fail_ready is not None:
                raise self.fail_ready
            self._loaded_phrase = self._phrase_key

    def process(self, chunk: np.ndarray):
        with self._lock:
            self.process_calls += 1
            self.processed.append(np.array(chunk, copy=True))
            if self.fail_process is not None:
                raise self.fail_process
            if float(np.max(np.abs(chunk))) >= 0.9:
                label = get_wake_phrase(self._phrase_key).label
                return WakeDetection(label, 0.93)
        return None

    def reset(self) -> None:
        with self._lock:
            self.resets += 1

    def close(self) -> None:
        with self._lock:
            self.closed = True
            self._loaded_phrase = None


class WakeHarness:
    def __init__(self, tmp_path, *, wake: FakeWake | None = None, wake_enabled: bool = True, **kwargs):
        self.mic = FakeMic()
        self.playback = FakePlayback()
        self.audio = AudioManager(microphone_factory=lambda: self.mic, playback=self.playback)
        self.vad = FakeVad()
        self.stt = FakeSTT()
        self.tts = FakeTTS(tmp_path)
        self.provider = FakeProvider(replies=["こんにちは"])
        self.wake = wake if wake is not None else FakeWake()
        self.events: list = []
        self.assistant = Assistant(
            audio=self.audio,
            vad=self.vad,
            stt=self.stt,
            tts=self.tts,
            provider=self.provider,
            wake=self.wake,
            wake_enabled=wake_enabled,
            wake_phrase="hey_jarvis",
            vad_config=VAD_CONFIG,
            error_display_s=0.1,
            interrupted_display_s=0.05,
            poll_interval_s=0.01,
            push_to_talk_timeout_s=kwargs.pop("push_to_talk_timeout_s", 0.5),
            wake_capture_timeout_s=kwargs.pop("wake_capture_timeout_s", 0.5),
            **kwargs,
        )
        self.assistant.add_listener(self.events.append)

    def close(self) -> None:
        self.assistant.shutdown(timeout=3.0)

    def of(self, cls) -> list:
        return [event for event in self.events if isinstance(event, cls)]

    def state_tuples(self) -> list[tuple[str, str]]:
        return [(e.state.value, e.detail) for e in self.events if isinstance(e, StateChanged)]

    def last_state(self) -> str:
        states = [e.state.value for e in self.events if isinstance(e, StateChanged)]
        return states[-1] if states else "idle"

    def last_detail(self) -> str:
        details = [e.detail for e in self.events if isinstance(e, StateChanged)]
        return details[-1] if details else ""

    def wait_state(self, state: str, timeout: float = 5.0) -> bool:
        return wait_until(lambda: self.last_state() == state, timeout)

    def push_utterance(self) -> None:
        for _ in range(5):
            self.mic.push(speech())
        for _ in range(8):
            self.mic.push(SILENCE)

    def wait_turn_and_finish_playback(self) -> None:
        assert wait_until(lambda: len(self.of(UserUtterance)) == 1)
        assert wait_until(lambda: self.playback.playing)
        self.playback.finish()


@pytest.fixture()
def make_wake(tmp_path):
    created: list[WakeHarness] = []

    def factory(**kwargs) -> WakeHarness:
        harness = WakeHarness(tmp_path, **kwargs)
        created.append(harness)
        return harness

    yield factory
    for harness in created:
        harness.close()
    created.clear()


def start_awaiting(harness: WakeHarness) -> None:
    harness.assistant.start_session()
    assert harness.wait_state("awaiting_wake"), harness.state_tuples()
    assert harness.mic.active
    assert harness.audio.input_active()


# --------------------------------------------------------------- wake + turn
def test_wake_detection_opens_capture_then_returns_to_awaiting_wake(make_wake):
    h = make_wake()
    start_awaiting(h)

    wake_states = h.of(WakeStateChanged)
    assert wake_states
    assert wake_states[0].enabled is True
    assert wake_states[0].phrase == "hey_jarvis"
    assert wake_states[0].label == "Hey Jarvis"
    assert wake_states[0].available is True
    assert any(e.active and not e.muted and "Listening" in e.detail for e in h.of(MicStatusChanged))

    # Ordinary audio while waiting goes only to wake-word scoring: no VAD/STT.
    h.mic.push(SILENCE)
    assert wait_until(lambda: h.wake.process_calls >= 1)
    time.sleep(0.04)
    assert h.vad.calls == 0
    assert h.stt.calls == []
    assert h.last_state() == "awaiting_wake"
    assert h.mic.active

    # The wake phrase triggers capture; STT does not run until speech ends.
    h.mic.push(WAKE_PHRASE_CHUNK)
    assert h.wait_state("listening"), h.state_tuples()
    assert wait_until(lambda: len(h.of(WakeWordDetected)) == 1)
    detected = h.of(WakeWordDetected)[0]
    assert detected.phrase == "Hey Jarvis"
    assert detected.score == pytest.approx(0.93)
    assert h.stt.calls == []
    assert h.wake.resets >= 1
    wake_calls_before_capture = h.wake.process_calls

    # Speak normally; VAD/STT process only this capture, then playback finishes.
    h.mic.push(speech())
    h.mic.push(SILENCE)
    for _ in range(5):
        h.mic.push(speech())
    for _ in range(8):
        h.mic.push(SILENCE)
    h.wait_turn_and_finish_playback()
    assert h.wait_state("awaiting_wake"), h.state_tuples()
    assert len(h.stt.calls) == 1
    assert len(h.of(ReplyFinished)) == 1
    assert h.vad.calls > 0
    # Captured speech never went through wake scoring.
    assert h.wake.process_calls == wake_calls_before_capture
    assert h.mic.active

    # The session is ready for a second wake activation.
    h.wake.process_calls = 0
    h.mic.push(WAKE_PHRASE_CHUNK)
    assert wait_until(lambda: len(h.of(WakeWordDetected)) == 2)
    assert h.wait_state("listening")
    assert h.mic.active


def test_wake_detection_without_speech_returns_to_waiting(make_wake):
    h = make_wake(wake_capture_timeout_s=0.12)
    start_awaiting(h)
    h.mic.push(WAKE_PHRASE_CHUNK)
    assert h.wait_state("listening")
    # No speech follows: timeout returns to awaiting wake without STT.
    assert wait_until(lambda: "listening" in [s for s, _ in h.state_tuples()] and h.last_state() == "awaiting_wake")
    assert h.stt.calls == []
    assert h.mic.active


# ------------------------------------------------------------------- mute/off
def test_mute_closes_microphone_and_unmute_resumes_wake_waiting(make_wake):
    h = make_wake()
    start_awaiting(h)

    h.assistant.set_muted(True)
    assert h.wait_state("idle")
    assert h.last_detail() == "Microphone muted"
    assert wait_until(lambda: not h.mic.active)
    status = h.of(MicStatusChanged)[-1]
    assert status.active is False and status.muted is True

    calls_before = h.wake.process_calls
    h.mic.push(SILENCE)
    time.sleep(0.06)
    assert h.wake.process_calls == calls_before
    assert not h.mic.active

    h.assistant.set_muted(False)
    assert h.wait_state("awaiting_wake")
    assert wait_until(lambda: h.mic.active)
    assert h.of(MicStatusChanged)[-1].active is True


def test_disabled_wake_keeps_mic_closed_and_push_to_talk_captures_one_turn(make_wake):
    h = make_wake()
    start_awaiting(h)
    h.assistant.set_wake_word_enabled(False)
    assert h.wait_state("idle")
    assert h.last_detail() == "Wake word is off. Use Push to talk to speak."
    assert wait_until(lambda: not h.mic.active)
    wake_state = h.of(WakeStateChanged)[-1]
    assert wake_state.enabled is False
    wake_calls_before = h.wake.process_calls

    # Push to talk opens the mic for one manual utterance without wake word.
    h.assistant.push_to_talk()
    assert h.wait_state("listening"), h.state_tuples()
    assert h.last_detail() == "Push-to-talk: speak now."
    assert wait_until(lambda: h.mic.active)
    h.push_utterance()
    h.wait_turn_and_finish_playback()
    assert h.wait_state("idle"), h.state_tuples()
    assert h.last_detail() == "Wake word is off. Use Push to talk to speak."
    assert wait_until(lambda: not h.mic.active)
    assert h.wake.process_calls == wake_calls_before
    assert len(h.stt.calls) == 1

    # Re-enabling opens the mic and returns to wake-word waiting.
    h.assistant.set_wake_word_enabled(True)
    assert h.wait_state("awaiting_wake"), h.state_tuples()
    assert wait_until(lambda: h.mic.active)
    assert h.of(WakeStateChanged)[-1].enabled is True


def test_wake_disabled_from_start_never_opens_mic_until_push_to_talk(make_wake):
    h = make_wake(wake_enabled=False)
    h.assistant.start_session()
    assert wait_until(
        lambda: h.last_state() == "idle"
        and h.last_detail() == "Wake word is off. Use Push to talk to speak."
    ), h.state_tuples()
    time.sleep(0.06)
    assert h.mic.started == 0
    assert not h.mic.active
    assert h.wake.process_calls == 0

    h.assistant.push_to_talk()
    assert h.wait_state("listening")
    assert wait_until(lambda: h.mic.active)
    assert h.mic.started == 1


def test_push_to_talk_while_wake_enabled_does_not_need_wake_phrase(make_wake):
    h = make_wake()
    start_awaiting(h)
    h.assistant.push_to_talk()
    assert h.wait_state("listening"), h.state_tuples()
    assert h.last_detail() == "Push-to-talk: speak now."
    h.push_utterance()
    h.wait_turn_and_finish_playback()
    assert h.wait_state("awaiting_wake"), h.state_tuples()
    assert h.mic.active
    assert len(h.stt.calls) == 1
    assert h.of(WakeWordDetected) == []


def test_push_to_talk_timeout_closes_mic_and_returns_idle(make_wake):
    h = make_wake(wake_enabled=False, push_to_talk_timeout_s=0.08)
    h.assistant.start_session()
    assert h.wait_state("idle")
    h.assistant.push_to_talk()
    assert h.wait_state("listening")
    assert wait_until(lambda: h.last_detail() == "Push to talk timed out. Press Push to talk to try again.")
    assert wait_until(lambda: not h.mic.active)
    assert h.last_state() == "idle"
    assert h.stt.calls == []


# ------------------------------------------------------------- phrase/unavail
def test_set_wake_phrase_reloads_and_reports_new_label(make_wake):
    h = make_wake()
    start_awaiting(h)
    h.assistant.set_wake_phrase("alexa")
    assert wait_until(lambda: h.of(WakeStateChanged)[-1].phrase == "alexa")
    state = h.of(WakeStateChanged)[-1]
    assert state.label == "Alexa"
    assert state.enabled is True and state.available is True
    assert "alexa" in h.wake.set_phrase_calls
    assert wait_until(lambda: "Alexa" in h.wake.set_phrase_calls or h.wake.phrase_key == "alexa")

    h.mic.push(WAKE_PHRASE_CHUNK)
    assert wait_until(lambda: len(h.of(WakeWordDetected)) == 1)
    assert h.of(WakeWordDetected)[0].phrase == "Alexa"
    assert h.wait_state("listening")


def test_unavailable_wake_engine_falls_back_to_push_to_talk(make_wake):
    failure = WakeWordError(
        "Could not download the wake word model. Check your internet connection "
        "once, or use Push to talk instead."
    )
    wake = FakeWake(ready=False, fail_ready=failure)
    h = make_wake(wake=wake)
    h.assistant.start_session()
    assert wait_until(lambda: h.of(WakeStateChanged) and not h.of(WakeStateChanged)[-1].available)
    assert h.last_state() == "idle", h.state_tuples()
    assert "Push to talk" in h.last_detail()
    assert wait_until(lambda: not h.mic.active)
    state = h.of(WakeStateChanged)[-1]
    assert state.available is False
    assert "Push to talk" in state.detail
    errors = h.of(ErrorOccurred)
    assert len(errors) == 1
    assert "Push to talk" in errors[0].message
    assert wake.process_calls == 0

    h.assistant.push_to_talk()
    assert h.wait_state("listening")
    assert wait_until(lambda: h.mic.active)
    h.push_utterance()
    h.wait_turn_and_finish_playback()
    assert h.wait_state("idle")
    assert wait_until(lambda: not h.mic.active)
    assert len(h.stt.calls) == 1
    # The failure is reported once, not retried forever.
    time.sleep(0.06)
    assert len(h.of(ErrorOccurred)) == 1


def test_wake_processing_error_marks_engine_unavailable_until_reenabled(make_wake):
    wake = FakeWake(fail_process=WakeWordError("Wake word detection failed. Use Push to talk instead."))
    h = make_wake(wake=wake)
    start_awaiting(h)
    h.mic.push(SILENCE)
    assert h.wait_state("idle"), h.state_tuples()
    assert h.last_detail() == "Wake word detection failed. Use Push to talk instead."
    assert wait_until(lambda: not h.mic.active)
    assert h.of(WakeStateChanged)[-1].available is False
    assert h.of(ErrorOccurred)[-1].message == "Wake word detection failed. Use Push to talk instead."

    # PTT still works even though wake detection failed.
    h.assistant.push_to_talk()
    assert h.wait_state("listening")
    h.push_utterance()
    h.wait_turn_and_finish_playback()
    assert h.wait_state("idle")

    # Disabling + re-enabling resets the failure and retries loading.
    wake.fail_process = None
    h.assistant.set_wake_word_enabled(False)
    assert wait_until(lambda: not h.mic.active)
    h.assistant.set_wake_word_enabled(True)
    assert h.wait_state("awaiting_wake"), h.state_tuples()
    assert h.of(WakeStateChanged)[-1].available is True
    assert h.mic.active


def test_shutdown_closes_mic_and_wake_engine(make_wake):
    h = make_wake()
    start_awaiting(h)
    h.assistant.shutdown(timeout=3.0)
    assert h.wake.closed is True
    assert not h.mic.active
    assert not h.audio.input_active()

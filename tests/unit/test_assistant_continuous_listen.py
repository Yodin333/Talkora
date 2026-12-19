"""Automated tests for continuous listening with fake audio/VAD/STT/TTS/wake."""

from __future__ import annotations

import threading
import time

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
from app.core.settings import create_settings_store
from app.storage import create_test_database
from app.voice.audio_manager import AudioManager
from app.voice.errors import WakeWordError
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
from tests.unit.test_assistant_wake import WAKE_PHRASE_CHUNK, FakeWake


class ContinuousHarness:
    def __init__(
        self,
        tmp_path,
        *,
        continuous_listen: bool = True,
        wake_enabled: bool = True,
        wake: FakeWake | None = None,
        stt_texts: list[str] | None = None,
        replies: list[str] | None = None,
        push_to_talk_timeout_s: float = 0.5,
        wake_capture_timeout_s: float = 0.5,
        interrupted_display_s: float = 0.05,
        error_display_s: float = 0.08,
    ) -> None:
        self.mic = FakeMic()
        self.playback = FakePlayback()
        self.audio = AudioManager(microphone_factory=lambda: self.mic, playback=self.playback)
        self.vad = FakeVad()
        self.stt = FakeSTT(stt_texts if stt_texts is not None else ["一回目", "二回目", "三回目"])
        self.tts = FakeTTS(tmp_path)
        self.provider = FakeProvider(replies=replies if replies is not None else ["返事一", "返事二", "返事三"])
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
            continuous_listen=continuous_listen,
            vad_config=VAD_CONFIG,
            error_display_s=error_display_s,
            interrupted_display_s=interrupted_display_s,
            poll_interval_s=0.01,
            push_to_talk_timeout_s=push_to_talk_timeout_s,
            wake_capture_timeout_s=wake_capture_timeout_s,
        )
        self.assistant.add_listener(self.events.append)

    def close(self) -> None:
        self.assistant.shutdown(timeout=3.0)

    def of(self, cls) -> list:
        return [e for e in self.events if isinstance(e, cls)]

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

    def wait_state_detail(self, state: str, detail: str, timeout: float = 5.0) -> bool:
        return wait_until(
            lambda: self.last_state() == state and self.last_detail() == detail,
            timeout,
        )

    def start_awaiting(self) -> None:
        self.assistant.start_session()
        assert self.wait_state("awaiting_wake"), self.state_tuples()
        assert self.mic.active

    def trigger_wake(self) -> None:
        before = len(self.of(WakeWordDetected))
        self.mic.push(WAKE_PHRASE_CHUNK)
        assert wait_until(lambda: len(self.of(WakeWordDetected)) == before + 1), self.state_tuples()
        assert self.wait_state("listening"), self.state_tuples()

    def push_utterance(self, amplitude: float = 0.6) -> None:
        for _ in range(5):
            self.mic.push(speech(amplitude))
        for _ in range(8):
            self.mic.push(SILENCE)

    def finish_turn_playback(self, expected_turn: int) -> None:
        assert wait_until(lambda: len(self.of(UserUtterance)) == expected_turn), self.state_tuples()
        assert wait_until(lambda: self.playback.playing and len(self.playback.played) == expected_turn), (
            len(self.playback.played),
            self.state_tuples(),
        )
        self.playback.finish()


@pytest.fixture()
def make_cont(tmp_path):
    created: list[ContinuousHarness] = []

    def factory(**kwargs) -> ContinuousHarness:
        h = ContinuousHarness(tmp_path, **kwargs)
        created.append(h)
        return h

    yield factory
    for h in created:
        h.close()
    created.clear()


# ------------------------------------------- A. Continuous listening enabled
def test_continuous_listen_keeps_listening_across_multiple_turns_without_wake(make_cont):
    h = make_cont(continuous_listen=True, wake_capture_timeout_s=0.15)
    h.start_awaiting()

    h.trigger_wake()
    assert h.last_detail() == "Continuous listening"
    wake_calls_after_trigger = h.wake.process_calls

    # Complete three consecutive turns without repeating the wake phrase.
    for turn in (1, 2, 3):
        h.push_utterance()
        h.finish_turn_playback(turn)
        assert h.wait_state_detail("listening", "Continuous listening"), h.state_tuples()
        assert h.mic.active
        # Even after longer than wake_capture_timeout_s, continuous mode stays listening.
        time.sleep(0.2)
        assert h.last_state() == "listening"
        assert h.last_detail() == "Continuous listening"

    assert len(h.of(WakeWordDetected)) == 1
    assert h.wake.process_calls == wake_calls_after_trigger
    assert [u.text for u in h.of(UserUtterance)] == ["一回目", "二回目", "三回目"]
    assert [r.text for r in h.of(ReplyFinished)] == ["返事一", "返事二", "返事三"]
    assert len(h.stt.calls) == 3
    assert all(not p.exists() for p in h.tts.paths)


# ------------------------------------------ B. Continuous listening disabled
def test_continuous_listen_disabled_returns_to_awaiting_wake_after_turn(make_cont):
    h = make_cont(continuous_listen=False, stt_texts=["最初", "次"], replies=["答え一", "答え二"])
    h.start_awaiting()

    h.trigger_wake()
    assert h.last_detail() != "Continuous listening"
    h.push_utterance()
    h.finish_turn_playback(1)
    assert h.wait_state("awaiting_wake"), h.state_tuples()
    assert len(h.of(WakeWordDetected)) == 1

    # Speaking without the wake phrase must NOT trigger VAD/STT when disabled.
    vad_before = h.vad.calls
    wake_before = h.wake.process_calls
    h.push_utterance()
    assert wait_until(lambda: h.wake.process_calls >= wake_before + 13)
    assert h.vad.calls == vad_before
    assert len(h.stt.calls) == 1
    assert h.last_state() == "awaiting_wake"

    # A second wake phrase activates the second turn normally.
    h.trigger_wake()
    h.push_utterance()
    h.finish_turn_playback(2)
    assert h.wait_state("awaiting_wake"), h.state_tuples()
    assert len(h.of(WakeWordDetected)) == 2
    assert len(h.stt.calls) == 2


def test_turning_continuous_off_mid_turn_returns_to_awaiting_wake_after_current_turn(make_cont):
    h = make_cont(continuous_listen=True, stt_texts=["一回目", "二回目"], replies=["返事一", "返事二"])
    gate = threading.Event()
    h.provider.release = gate
    h.start_awaiting()
    h.trigger_wake()

    h.push_utterance()
    assert wait_until(lambda: len(h.provider.calls) == 1), h.state_tuples()

    # Disable continuous listening while the current turn is still processing.
    h.assistant.set_continuous_listen(False)
    gate.set()

    h.finish_turn_playback(1)
    # After the current turn finishes, it must return to awaiting_wake instead of continuous listening.
    assert h.wait_state("awaiting_wake"), h.state_tuples()
    assert h.of(WakeStateChanged)[-1].enabled is True
    assert h.mic.active

    # Follow-up speech without wake phrase goes only to wake engine.
    wake_before = h.wake.process_calls
    vad_before = h.vad.calls
    h.push_utterance()
    assert wait_until(lambda: h.wake.process_calls >= wake_before + 13)
    assert h.vad.calls == vad_before
    assert len(h.stt.calls) == 1


def test_turning_continuous_off_while_waiting_restores_capture_timeout(make_cont):
    h = make_cont(continuous_listen=True, wake_capture_timeout_s=0.8)
    h.start_awaiting()
    h.trigger_wake()
    assert h.wait_state_detail("listening", "Continuous listening"), h.state_tuples()

    h.assistant.set_continuous_listen(False)
    # State detail/UI updates immediately and no longer says continuous listening.
    assert h.wait_state_detail("listening", "", timeout=0.4), h.state_tuples()
    assert h.last_state() == "listening"
    assert h.last_detail() == ""
    assert h.state_tuples()[-1] == ("listening", "")

    # Should leave continuous waiting and return to awaiting_wake after capture timeout.
    assert h.wait_state("awaiting_wake", timeout=2.0), h.state_tuples()
    assert h.of(WakeStateChanged)[-1].enabled is True
    assert h.mic.active


def test_turning_continuous_back_on_while_waiting_restores_continuous_listening(make_cont):
    h = make_cont(continuous_listen=True, wake_capture_timeout_s=0.8)
    h.start_awaiting()
    h.trigger_wake()
    assert h.wait_state_detail("listening", "Continuous listening"), h.state_tuples()

    h.assistant.set_continuous_listen(False)
    assert h.wait_state_detail("listening", "", timeout=0.4), h.state_tuples()
    # Re-enable before the restored capture window expires.
    h.assistant.set_continuous_listen(True)
    assert h.wait_state_detail("listening", "Continuous listening", timeout=0.4), h.state_tuples()

    # Past the old timeout, continuous listening must remain active with no deadline.
    time.sleep(0.9)
    assert h.last_state() == "listening"
    assert h.last_detail() == "Continuous listening"
    assert h.mic.active

    # No duplicate capture or wake handling: one turn completes and stays continuous.
    h.push_utterance()
    h.finish_turn_playback(1)
    assert h.wait_state_detail("listening", "Continuous listening"), h.state_tuples()
    assert len(h.of(WakeWordDetected)) == 1
    assert len(h.stt.calls) == 1
    assert len(h.of(ReplyFinished)) == 1


# ------------------------------------------------------- C. Wake-word behavior
def test_wake_word_failure_fallback_works_with_continuous_listen_enabled(make_cont):
    failure = WakeWordError("Wake word detection failed. Use Push to talk instead.")
    wake = FakeWake(fail_process=failure)
    h = make_cont(continuous_listen=True, wake=wake)
    h.start_awaiting()

    h.mic.push(SILENCE)
    assert h.wait_state("idle"), h.state_tuples()
    assert h.last_detail() == "Wake word detection failed. Use Push to talk instead."
    assert wait_until(lambda: not h.mic.active)
    assert h.of(WakeStateChanged)[-1].available is False
    assert h.of(ErrorOccurred)[-1].message == "Wake word detection failed. Use Push to talk instead."

    # Push-to-talk fallback still captures exactly one utterance and returns idle.
    h.assistant.push_to_talk()
    assert h.wait_state("listening")
    h.push_utterance()
    h.finish_turn_playback(1)
    assert h.wait_state("idle"), h.state_tuples()
    assert wait_until(lambda: not h.mic.active)
    assert len(h.stt.calls) == 1


def test_wake_word_load_failure_fallback_works_with_continuous_listen_enabled(make_cont):
    wake = FakeWake(ready=False, fail_ready=WakeWordError("Model missing. Use Push to talk instead."))
    h = make_cont(continuous_listen=True, wake=wake)
    h.assistant.start_session()
    assert wait_until(lambda: h.of(WakeStateChanged) and not h.of(WakeStateChanged)[-1].available)
    assert h.last_state() == "idle"
    assert wait_until(lambda: not h.mic.active)
    assert len(h.of(ErrorOccurred)) == 1


# ------------------------------------------------------------ D. Mute behavior
def test_mute_stops_continuous_listening_and_unmute_resumes_wake_flow(make_cont):
    h = make_cont(continuous_listen=True)
    h.start_awaiting()
    h.trigger_wake()
    assert h.last_detail() == "Continuous listening"

    # Mute during continuous listening closes the mic and blocks capture.
    h.assistant.set_muted(True)
    assert h.wait_state_detail("idle", "Microphone muted"), h.state_tuples()
    assert wait_until(lambda: not h.mic.active)
    assert h.of(MicStatusChanged)[-1].active is False
    assert h.of(MicStatusChanged)[-1].muted is True

    vad_before = h.vad.calls
    wake_before = h.wake.process_calls
    h.push_utterance()
    time.sleep(0.06)
    assert h.vad.calls == vad_before
    assert h.wake.process_calls == wake_before
    assert h.stt.calls == []
    assert not h.mic.active

    # Unmute resumes awaiting_wake (never bypasses mute or leaves mic closed).
    h.assistant.set_muted(False)
    assert h.wait_state("awaiting_wake"), h.state_tuples()
    assert wait_until(lambda: h.mic.active)
    assert h.of(MicStatusChanged)[-1].active is True

    # Wake word works again and re-enters continuous listening.
    h.trigger_wake()
    assert h.last_detail() == "Continuous listening"


def test_mute_during_reply_prevents_continuous_follow_up_listening(make_cont):
    h = make_cont(continuous_listen=True)
    gate = threading.Event()
    h.provider.release = gate
    h.start_awaiting()
    h.trigger_wake()
    h.push_utterance()
    assert wait_until(lambda: len(h.provider.calls) == 1)

    h.assistant.set_muted(True)
    gate.set()
    # Mute closes the microphone during playback and prevents follow-up listening after reply ends.
    assert wait_until(lambda: h.playback.playing and not h.mic.active), h.state_tuples()
    h.playback.finish()
    assert h.wait_state_detail("idle", "Microphone muted"), h.state_tuples()
    assert not h.mic.active


# ---------------------------------------------------- E. Push-to-talk behavior
def test_push_to_talk_remains_single_utterance_when_continuous_listen_on_and_wake_off(make_cont):
    h = make_cont(continuous_listen=True, wake_enabled=False, push_to_talk_timeout_s=0.5)
    h.assistant.start_session()
    assert h.wait_state("idle"), h.state_tuples()
    assert not h.mic.active

    h.assistant.push_to_talk()
    assert h.wait_state_detail("listening", "Push-to-talk: speak now."), h.state_tuples()
    h.push_utterance()
    h.finish_turn_playback(1)

    assert h.wait_state("idle"), h.state_tuples()
    assert h.last_detail() == "Wake word is off. Use Push to talk to speak."
    assert wait_until(lambda: not h.mic.active)
    assert len(h.stt.calls) == 1


def test_push_to_talk_remains_single_utterance_when_continuous_listen_on_and_wake_on(make_cont):
    h = make_cont(continuous_listen=True, wake_enabled=True, push_to_talk_timeout_s=0.5)
    h.start_awaiting()

    h.assistant.push_to_talk()
    assert h.wait_state_detail("listening", "Push-to-talk: speak now."), h.state_tuples()
    h.push_utterance()
    h.finish_turn_playback(1)

    assert h.wait_state("awaiting_wake"), h.state_tuples()
    assert h.of(WakeWordDetected) == []
    assert len(h.stt.calls) == 1


def test_push_to_talk_timeout_still_triggers_when_continuous_listen_on(make_cont):
    h = make_cont(continuous_listen=True, wake_enabled=False, push_to_talk_timeout_s=0.08)
    h.assistant.start_session()
    assert h.wait_state("idle")
    h.assistant.push_to_talk()
    assert h.wait_state_detail("listening", "Push-to-talk: speak now.")
    assert wait_until(lambda: h.last_detail() == "Push to talk timed out. Press Push to talk to try again.")
    assert wait_until(lambda: not h.mic.active)
    assert h.stt.calls == []


def test_push_to_talk_while_continuous_listening_is_not_queued_for_later(make_cont):
    h = make_cont(continuous_listen=True, wake_capture_timeout_s=0.15)
    h.start_awaiting()
    h.trigger_wake()
    assert h.wait_state_detail("listening", "Continuous listening"), h.state_tuples()

    # PTT is redundant while already actively listening. Queue it just before
    # disabling continuous listening (FIFO) so the bug would leave a stale
    # request that fires an unexpected manual capture after returning to wake.
    h.assistant.push_to_talk()
    h.assistant.set_continuous_listen(False)
    assert h.wait_state_detail("listening", "", timeout=1.0), h.state_tuples()
    assert h.wait_state("awaiting_wake", timeout=2.0), h.state_tuples()

    time.sleep(0.25)
    assert h.last_state() == "awaiting_wake", h.state_tuples()
    assert h.mic.active
    assert not any(
        detail == "Push-to-talk: speak now." for _state, detail in h.state_tuples()
    )
    assert h.stt.calls == []


# -------------------------------------------- F. Barge-in and Stop Speaking
def test_barge_in_during_continuous_listening_captures_and_resumes_continuous(make_cont):
    h = make_cont(continuous_listen=True, stt_texts=["最初", "割り込み", "三回目"], replies=["返事一", "返事二", "返事三"])
    h.start_awaiting()
    h.trigger_wake()

    h.push_utterance()
    assert wait_until(lambda: h.playback.playing and len(h.playback.played) == 1)
    first_wav = h.tts.paths[0]

    # Interrupt mid-playback with a new utterance.
    h.push_utterance(amplitude=0.8)
    assert wait_until(lambda: len(h.playback.played) == 2 and h.playback.playing), h.state_tuples()
    assert h.playback.stops >= 1
    assert wait_until(lambda: not first_wav.exists())
    assert abs(float(h.stt.calls[1][:512].max()) - 0.8) < 1e-3

    # Finish barge-in reply -> returns to continuous listening without wake word.
    h.playback.finish()
    assert h.wait_state_detail("listening", "Continuous listening"), h.state_tuples()
    assert len(h.of(WakeWordDetected)) == 1
    assert h.mic.active

    # Third utterance still works without wake phrase.
    h.push_utterance()
    h.finish_turn_playback(3)
    assert h.wait_state_detail("listening", "Continuous listening"), h.state_tuples()
    assert [u.text for u in h.of(UserUtterance)] == ["最初", "割り込み", "三回目"]
    assert all(not p.exists() for p in h.tts.paths)


def test_stop_speaking_cancels_reply_and_keeps_continuous_session_alive(make_cont):
    h = make_cont(continuous_listen=True, stt_texts=["最初", "次"], replies=["返事一", "返事二"])
    h.start_awaiting()
    h.trigger_wake()

    h.push_utterance()
    assert wait_until(lambda: h.last_state() == "speaking" and h.playback.playing), h.state_tuples()
    first_wav = h.tts.paths[0]

    # Stop speaking cancels only the current response, not the voice session.
    h.assistant.stop_response()
    assert wait_until(lambda: "interrupted" in [s for s, _ in h.state_tuples()])
    assert h.wait_state_detail("listening", "Continuous listening"), h.state_tuples()
    assert h.mic.active
    assert not h.playback.playing
    assert wait_until(lambda: not first_wav.exists())

    # Next utterance works cleanly without repeating wake phrase or restarting session.
    h.push_utterance()
    h.finish_turn_playback(2)
    assert h.wait_state_detail("listening", "Continuous listening"), h.state_tuples()
    assert [u.text for u in h.of(UserUtterance)] == ["最初", "次"]
    assert len(h.of(WakeWordDetected)) == 1


def test_no_second_capture_starts_while_previous_turn_is_processing(make_cont):
    h = make_cont(continuous_listen=True, stt_texts=["最初", "次"], replies=["返事一", "返事二"])
    gate = threading.Event()
    h.provider.release = gate
    h.start_awaiting()
    h.trigger_wake()

    h.push_utterance()
    assert wait_until(lambda: len(h.provider.calls) == 1), h.state_tuples()
    vad_while_thinking = h.vad.calls
    stt_while_thinking = len(h.stt.calls)

    # Extra utterance pushed while provider is blocked must not start a parallel capture/STT.
    h.push_utterance()
    time.sleep(0.06)
    assert h.vad.calls == vad_while_thinking
    assert len(h.stt.calls) == stt_while_thinking

    gate.set()
    h.finish_turn_playback(1)
    assert h.wait_state_detail("listening", "Continuous listening"), h.state_tuples()
    # Post-turn flush cleared stale audio pushed during processing.
    assert len(h.stt.calls) == 1


# ----------------------------------------- G. Session, state, and shutdown
def test_state_transitions_and_repeated_toggles_do_not_duplicate_loops(make_cont):
    h = make_cont(continuous_listen=False, stt_texts=["テスト"], replies=["はい"])
    h.start_awaiting()

    # Rapid repeated toggles while awaiting wake must not spawn extra worker threads.
    threads_before = [t.name for t in threading.enumerate() if t.name == "assistant-worker"]
    for _ in range(10):
        h.assistant.set_continuous_listen(True)
        h.assistant.set_continuous_listen(False)
    h.assistant.set_continuous_listen(True)
    # Wait deterministically until the queued command has been applied.
    assert wait_until(lambda: h.assistant._continuous_listen is True)
    threads_after = [t.name for t in threading.enumerate() if t.name == "assistant-worker"]
    assert len(threads_before) == 1
    assert len(threads_after) == 1

    h.trigger_wake()
    assert h.last_detail() == "Continuous listening"
    h.push_utterance()
    h.finish_turn_playback(1)
    assert h.wait_state_detail("listening", "Continuous listening"), h.state_tuples()
    # Exactly one STT call and one reply for the single utterance.
    assert len(h.stt.calls) == 1
    assert len(h.of(ReplyFinished)) == 1

    # Verify key state progression order.
    states = [s for s, _ in h.state_tuples()]
    for expected in ("awaiting_wake", "listening", "speech_detected", "transcribing", "thinking", "speaking"):
        assert expected in states, states

    # Stop session returns cleanly to idle with mic closed.
    h.assistant.stop_session()
    assert h.wait_state("idle"), h.state_tuples()
    assert wait_until(lambda: not h.mic.active)


def test_shutdown_while_continuous_listening_cleans_up_worker_mic_and_wake(make_cont):
    h = make_cont(continuous_listen=True)
    h.start_awaiting()
    h.trigger_wake()
    assert h.last_detail() == "Continuous listening"

    h.assistant.shutdown(timeout=3.0)
    assert h.wake.closed is True
    assert not h.mic.active
    assert not h.audio.input_active()
    assert h.tts.shutdown_called is True
    assert h.assistant._worker is None or not h.assistant._worker.is_alive()


# ----------------------------------------- H. Settings store specification
def test_continuous_listen_setting_default_validation_and_persistence(tmp_path):
    db = create_test_database(tmp_path)
    try:
        store = create_settings_store(db)
        assert store.get("voice.continuous_listen") is False
        ok, err = store.set("voice.continuous_listen", "yes")
        assert ok is False
        assert "voice.continuous_listen" in err
        ok, err = store.set("voice.continuous_listen", True)
        assert ok is True and err == ""
        assert store.get("voice.continuous_listen") is True

        # Re-open settings store against same DB to confirm persistence.
        store2 = create_settings_store(db)
        assert store2.get("voice.continuous_listen") is True
    finally:
        db.close()

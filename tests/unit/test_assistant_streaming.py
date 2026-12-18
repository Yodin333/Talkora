"""Stage 4 streaming pipeline tests (fakes only; no network/audio/models)."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import numpy as np
import pytest
import soundfile as sf

from app.ai.providers.base import ChatProvider, ProviderRateLimitError
from app.core.assistant import Assistant
from app.core.events import (
    AssistantState,
    ErrorOccurred,
    ReplyDelta,
    ReplyFinished,
    TimingEvent,
)
from app.voice.audio_manager import AudioManager
from app.voice.errors import TTSCancelled, TTSError
from app.voice.text_to_speech import TTSResult

from tests.unit.test_assistant import (
    BASE_HISTORY,
    SILENCE,
    VAD_CONFIG,
    FakeMic,
    FakePlayback,
    FakeSTT,
    FakeVad,
    speech,
    wait_until,
)


@dataclass
class Gated:
    """Provider stream item that blocks until ``gate`` or cancellation."""

    value: str
    gate: threading.Event


class StreamingProvider(ChatProvider):
    name = "StreamFake"
    model = "fake-stream"

    def __init__(self, streams=None, configured: bool = True) -> None:
        self.streams = [list(stream) for stream in (streams or [["ok"]])]
        self.configured = configured
        self.calls: list[list[dict]] = []
        self.started = threading.Event()
        self.finished = threading.Event()
        self.cancelled_seen = False
        self.error: Exception | None = None

    def is_configured(self) -> bool:
        return self.configured

    def complete(self, messages):  # pragma: no cover - must not be used here
        raise AssertionError("Assistant should use stream_chat")

    def stream_chat(self, messages, *, cancel_event=None):
        self.calls.append([dict(m) for m in messages])
        self.started.set()
        self.finished.clear()
        try:
            if self.error is not None and not self.streams:
                raise self.error
            items = self.streams.pop(0) if self.streams else ["ok"]
            for item in items:
                if cancel_event is not None and cancel_event.is_set():
                    self.cancelled_seen = True
                    return
                if isinstance(item, BaseException):
                    raise item
                if isinstance(item, Gated):
                    while not item.gate.wait(0.01):
                        if cancel_event is not None and cancel_event.is_set():
                            self.cancelled_seen = True
                            return
                    if cancel_event is not None and cancel_event.is_set():
                        self.cancelled_seen = True
                        return
                    value = item.value
                else:
                    value = str(item)
                yield value
        finally:
            self.finished.set()


class ControlledTTS:
    """Fake TTS with per-call gates/errors and deterministic WAV paths."""

    def __init__(self, tmp_path) -> None:
        self.dir = tmp_path
        self.started = False
        self.shutdown_called = False
        self.calls: list[tuple[str, str, float, str]] = []
        self.paths: list = []
        self.error: Exception | None = None
        self.error_at: int | None = None
        self.gates: dict[int, threading.Event] = {}
        self.call_started = threading.Event()
        self.completed = 0
        self.cancelled_count = 0

    def start(self) -> None:
        self.started = True

    def shutdown(self, timeout: float = 3.0) -> None:
        self.shutdown_called = True

    def synthesize(
        self,
        text,
        *,
        voice="jf_alpha",
        speed=1.0,
        lang="j",
        cancel_event=None,
        timeout=180.0,
    ):
        index = len(self.calls)
        self.calls.append((text, voice, speed, lang))
        self.call_started.set()
        gate = self.gates.get(index)
        if gate is not None:
            while not gate.wait(0.01):
                if cancel_event is not None and cancel_event.is_set():
                    self.cancelled_count += 1
                    raise TTSCancelled("Speech was cancelled.")
        if cancel_event is not None and cancel_event.is_set():
            self.cancelled_count += 1
            raise TTSCancelled("Speech was cancelled.")
        if self.error is not None and (self.error_at is None or self.error_at == index):
            raise self.error
        path = self.dir / f"stream_{index}.wav"
        sf.write(path, np.zeros(2400, dtype=np.float32), 24000)
        self.paths.append(path)
        self.completed += 1
        return TTSResult(
            request_id=f"stream-{index}",
            path=path,
            sample_rate=24000,
            duration_s=0.1,
            elapsed_s=0.01,
        )


class StreamHarness:
    def __init__(self, tmp_path, *, streams=None, stt_texts=None) -> None:
        self.mic = FakeMic()
        self.playback = FakePlayback()
        self.audio = AudioManager(microphone_factory=lambda: self.mic, playback=self.playback)
        self.vad = FakeVad()
        self.stt = FakeSTT(stt_texts)
        self.tts = ControlledTTS(tmp_path)
        self.provider = StreamingProvider(streams=streams)
        self.history: list[dict] = [dict(m) for m in BASE_HISTORY]
        self.events: list = []
        self.assistant = Assistant(
            audio=self.audio,
            vad=self.vad,
            stt=self.stt,
            tts=self.tts,
            provider=self.provider,
            history_provider=lambda: [dict(m) for m in self.history],
            vad_config=VAD_CONFIG,
            error_display_s=0.15,
            interrupted_display_s=0.1,
            poll_interval_s=0.01,
        )
        self.assistant.add_listener(self.events.append)

    def close(self) -> None:
        self.assistant.shutdown(timeout=3.0)

    def of(self, cls) -> list:
        return [event for event in self.events if isinstance(event, cls)]

    def states(self) -> list[str]:
        from app.core.events import StateChanged

        return [e.state.value for e in self.events if isinstance(e, StateChanged)]

    def state_tuples(self) -> list[tuple[str, str]]:
        from app.core.events import StateChanged

        return [(e.state.value, e.detail) for e in self.events if isinstance(e, StateChanged)]

    def last_state(self) -> str:
        states = self.states()
        return states[-1] if states else "idle"

    def wait_state(self, state: str, timeout: float = 5.0) -> bool:
        return wait_until(lambda: self.last_state() == state, timeout)

    def wait_event(self, predicate, timeout: float = 5.0) -> bool:
        return wait_until(lambda: any(predicate(e) for e in self.events), timeout)

    def start_listening(self) -> None:
        self.assistant.start_session()
        assert self.wait_state("listening"), self.state_tuples()
        assert self.mic.active

    def push_utterance(self, speech_chunks: int = 5, silence_chunks: int = 8, amplitude: float = 0.6) -> None:
        for _ in range(speech_chunks):
            self.mic.push(speech(amplitude))
        for _ in range(silence_chunks):
            self.mic.push(SILENCE)


@pytest.fixture()
def make_stream_harness(tmp_path):
    created: list[StreamHarness] = []

    def factory(**kwargs) -> StreamHarness:
        harness = StreamHarness(tmp_path, **kwargs)
        created.append(harness)
        return harness

    yield factory
    for harness in created:
        harness.close()


def _all_gone(paths) -> bool:
    return all(not p.exists() for p in paths)


# ------------------------------------------------------------------ text mode
def test_text_streaming_emits_incremental_deltas_without_tts_or_mic(make_stream_harness):
    h = make_stream_harness(streams=[["こん", "にちは。", "元気", "ですか？"]])
    h.assistant.send_text("調子は？", [])

    assert h.wait_event(lambda e: isinstance(e, ReplyFinished))
    assert [e.text for e in h.of(ReplyDelta)] == ["こん", "にちは。", "元気", "ですか？"]
    finished = h.of(ReplyFinished)[0]
    assert finished.text == "こんにちは。元気ですか？"
    assert finished.cancelled is False
    assert h.tts.calls == []
    assert h.playback.played == []
    assert h.mic.started == 0
    assert h.wait_state("idle")
    assert h.states() == ["thinking", "idle"]

    timings = h.of(TimingEvent)
    assert len(timings) == 1
    timing = timings[0]
    assert timing.turn_id >= 1
    assert timing.first_token_s is not None and timing.first_token_s >= 0
    assert timing.text_complete_s is not None
    assert timing.text_complete_s >= timing.first_token_s
    assert timing.first_audio_s is None
    assert timing.total_s is not None and timing.total_s >= timing.text_complete_s
    assert timing.ram_mb is None or timing.ram_mb > 0
    assert timing.cancelled is False


# --------------------------------------------------------- streamed speech
def test_streaming_speaks_sentences_in_order_without_overlap_before_reply_finishes(
    make_stream_harness,
):
    g2, g3 = threading.Event(), threading.Event()
    h = make_stream_harness(
        streams=[["一番目です。", Gated("二番目です。", g2), Gated("三番目です。", g3)]]
    )
    h.assistant.send_text("話して", [], speak=True)

    # First sentence is spoken while the provider stream is still open.
    assert wait_until(lambda: h.playback.playing and len(h.playback.played) == 1)
    assert h.tts.calls == [("一番目です。", "jf_alpha", 1.0, "j")]
    assert h.of(ReplyFinished) == []
    assert not h.provider.finished.is_set()
    assert h.states()[:3] == ["thinking", "generating_speech", "speaking"]

    # Second sentence finishes synthesizing while the first is still playing;
    # it must wait (no overlapping playback).
    g2.set()
    assert wait_until(lambda: len(h.tts.calls) == 2 and h.tts.completed >= 2)
    assert h.tts.calls[1][0] == "二番目です。"
    assert len(h.playback.played) == 1
    assert h.playback.playing is True

    # Finishing the first sentence plays the second, strictly in order.
    h.playback.finish()
    assert wait_until(lambda: len(h.playback.played) == 2 and h.playback.playing)

    g3.set()
    assert h.wait_event(lambda e: isinstance(e, ReplyFinished))
    finished = h.of(ReplyFinished)[0]
    assert finished.text == "一番目です。二番目です。三番目です。"
    assert finished.cancelled is False
    assert [e.text for e in h.of(ReplyDelta)] == ["一番目です。", "二番目です。", "三番目です。"]

    # Third sentence is ready but still waits for the second to finish.
    assert wait_until(lambda: len(h.tts.calls) == 3 and h.tts.completed >= 3)
    assert len(h.playback.played) == 2
    h.playback.finish()
    assert wait_until(lambda: len(h.playback.played) == 3 and h.playback.playing)
    h.playback.finish()

    assert h.wait_state("idle")
    assert wait_until(lambda: _all_gone(h.tts.paths))
    assert h.states() == ["thinking", "generating_speech", "speaking", "idle"]
    assert h.mic.started == 0

    timing = h.of(TimingEvent)[0]
    assert timing.first_token_s is not None
    assert timing.text_complete_s is not None
    assert timing.first_audio_s is not None
    assert timing.first_audio_s >= timing.first_token_s
    assert timing.total_s is not None and timing.total_s >= timing.text_complete_s
    assert timing.cancelled is False


# ------------------------------------------------------------- cancellation
def test_stop_mid_stream_discards_already_synthesized_stale_audio(make_stream_harness):
    g2, g3 = threading.Event(), threading.Event()
    h = make_stream_harness(
        streams=[["最初です。", Gated("二番目です。", g2), Gated("三番目です。", g3)]]
    )
    h.assistant.send_text("話して", [], speak=True)
    assert wait_until(lambda: h.playback.playing and len(h.playback.played) == 1)

    # Release the second delta and wait until its WAV exists and is queued.
    g2.set()
    assert wait_until(lambda: len(h.tts.calls) == 2 and h.tts.completed >= 2)
    second_wav = h.tts.paths[1]
    assert second_wav.exists()
    assert len(h.playback.played) == 1

    h.assistant.stop_response()
    assert wait_until(lambda: "interrupted" in h.states(), timeout=3.0)
    assert h.wait_state("idle")
    assert h.playback.playing is False
    assert h.playback.stops >= 1
    assert len(h.playback.played) == 1  # queued second sentence never played
    assert wait_until(lambda: _all_gone(h.tts.paths))

    finished = h.of(ReplyFinished)
    assert len(finished) == 1
    assert finished[0].cancelled is True
    assert finished[0].text == "最初です。二番目です。"
    assert [e.text for e in h.of(ReplyDelta)] == ["最初です。", "二番目です。"]

    # Late stream chunks/audio from the cancelled turn never surface.
    assert wait_until(lambda: h.provider.finished.is_set())
    g3.set()
    time.sleep(0.1)
    assert len(h.of(ReplyFinished)) == 1
    assert len(h.playback.played) == 1
    assert len(h.tts.calls) == 2
    assert h.of(ErrorOccurred) == []
    assert h.of(TimingEvent)[0].cancelled is True


def test_stop_mid_stream_before_first_sentence_produces_no_speech(make_stream_harness):
    gate = threading.Event()
    h = make_stream_harness(streams=[["途中", Gated("です。", gate)]])
    h.assistant.send_text("話して", [], speak=True)
    assert h.wait_event(lambda e: isinstance(e, ReplyDelta) and e.text == "途中")

    h.assistant.stop_response()
    assert h.wait_state("idle")
    assert h.tts.calls == []
    assert h.playback.played == []
    finished = h.of(ReplyFinished)[0]
    assert finished.text == "途中"
    assert finished.cancelled is True

    gate.set()
    assert wait_until(lambda: h.provider.finished.is_set())
    time.sleep(0.08)
    assert h.tts.calls == []
    assert h.playback.played == []
    assert len(h.of(ReplyFinished)) == 1


# ------------------------------------------------------- voice + barge-in
def test_barge_in_during_streamed_first_sentence_cancels_old_turn_and_discards_tail(
    make_stream_harness,
):
    gate = threading.Event()
    h = make_stream_harness(
        streams=[
            ["長い返事です。", Gated("あとです。", gate)],
            ["二番目の返事です。"],
        ],
        stt_texts=["最初の発話", "割り込み発話"],
    )
    h.start_listening()
    h.push_utterance()
    assert h.wait_state("speaking")
    assert wait_until(lambda: h.playback.playing and len(h.playback.played) == 1)
    assert h.of(ReplyFinished) == []
    assert not h.provider.finished.is_set()

    # Interrupt while the first sentence plays and the stream is still open.
    h.push_utterance(amplitude=0.8)
    assert wait_until(
        lambda: len(h.playback.played) == 2 and h.playback.playing, timeout=5.0
    ), h.state_tuples()
    assert len(h.stt.calls) == 2
    assert len(h.tts.calls) == 2
    assert [c[0] for c in h.tts.calls] == ["長い返事です。", "二番目の返事です。"]
    assert not any(c[0] == "あとです。" for c in h.tts.calls)
    assert h.provider.cancelled_seen is True

    gate.set()
    time.sleep(0.08)
    assert [c[0] for c in h.tts.calls] == ["長い返事です。", "二番目の返事です。"]
    assert len(h.playback.played) == 2

    finishes = h.of(ReplyFinished)
    assert len(finishes) == 2
    assert finishes[0].text == "長い返事です。" and finishes[0].cancelled is True
    assert finishes[1].text == "二番目の返事です。" and finishes[1].cancelled is False

    h.playback.finish()
    assert wait_until(lambda: h.last_state() == "listening", timeout=3.0)
    assert wait_until(lambda: _all_gone(h.tts.paths))
    states = h.states()
    assert states.count("speaking") == 2
    assert "interrupted" in states

    timings = h.of(TimingEvent)
    assert len(timings) == 2
    first, second = timings
    assert second.turn_id == first.turn_id + 1
    assert first.cancelled is True
    assert first.capture_s is not None and first.stt_s is not None
    assert first.first_token_s is not None and first.first_audio_s is not None
    assert second.cancelled is False
    assert second.capture_s is not None and second.stt_s is not None
    assert second.first_audio_s is not None


# ------------------------------------------------------------------- errors
def test_provider_error_mid_stream_cleans_audio_and_reports_error(make_stream_harness):
    h = make_stream_harness(
        streams=[
            [
                "途中の文です。",
                ProviderRateLimitError("Groq rate limit reached. Wait a moment and try again."),
            ]
        ]
    )
    h.assistant.send_text("hi", [], speak=True)
    assert h.wait_event(lambda e: isinstance(e, ErrorOccurred))
    assert h.of(ErrorOccurred)[0].message == (
        "Groq rate limit reached. Wait a moment and try again."
    )
    assert h.playback.played == []
    finished = h.of(ReplyFinished)
    assert len(finished) == 1
    assert finished[0].text == "" and finished[0].cancelled is True
    assert ("error", "Groq rate limit reached. Wait a moment and try again.") in h.state_tuples()
    assert h.wait_state("idle")
    assert wait_until(lambda: _all_gone(h.tts.paths))
    # ErrorOccurred arrives before the terminal ReplyFinished.
    kinds = [type(e).__name__ for e in h.events]
    assert kinds.index("ErrorOccurred") < kinds.index("ReplyFinished")
    assert h.of(TimingEvent)[0].cancelled is True


def test_tts_error_on_second_sentence_stops_playback_and_cleans_up(make_stream_harness):
    h = make_stream_harness(streams=[["一番目です。", "二番目です。"]])
    h.tts.error_at = 1
    h.tts.error = TTSError("Speech generation failed: boom")
    h.assistant.send_text("話して", [], speak=True)

    assert h.wait_event(lambda e: isinstance(e, ErrorOccurred))
    assert h.of(ErrorOccurred)[0].message == "Speech generation failed: boom"
    finished = h.of(ReplyFinished)
    assert len(finished) == 1
    assert finished[0].text == "一番目です。二番目です。" and finished[0].cancelled is False
    kinds = [type(e).__name__ for e in h.events]
    assert kinds.index("ReplyFinished") < kinds.index("ErrorOccurred")
    assert ("error", "Speech generation failed: boom") in h.state_tuples()
    assert h.wait_state("idle")
    # The first sentence may have started before the second failed, but the
    # second sentence must never play and all temporary WAVs are removed.
    assert len(h.tts.calls) == 2
    assert len(h.playback.played) <= 1
    assert h.playback.playing is False
    assert wait_until(lambda: _all_gone(h.tts.paths))
    assert h.of(TimingEvent)[0].cancelled is True

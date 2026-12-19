"""Stage 3 orchestrator tests: real AudioManager + fake mic/playback/VAD/STT/TTS/provider.

No real microphone, speaker, Whisper, Silero, Kokoro or network is used.
"""

from __future__ import annotations

import queue
import threading
import time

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
    ReplyStarted,
    StateChanged,
    UserUtterance,
)
from app.voice.audio_manager import AudioManager
from app.voice.errors import (
    MicrophoneError,
    PlaybackError,
    SpeechToTextError,
    TTSCancelled,
    TTSError,
)
from app.voice.microphone import CHUNK_SIZE
from app.voice.speech_to_text import TranscriptionResult
from app.voice.text_to_speech import TTSResult
from app.voice.vad import VadConfig

SPEECH_AMP = 0.6
MISSING_KEY = "Groq API key is missing. Add GROQ_API_KEY to the .env file in the project folder and restart Personal AI."


def speech(value: float = SPEECH_AMP) -> np.ndarray:
    return np.full(CHUNK_SIZE, value, dtype=np.float32)


SILENCE = np.zeros(CHUNK_SIZE, dtype=np.float32)


def wait_until(predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return bool(predicate())


# ----------------------------------------------------------------------- fakes
class FakeMic:
    def __init__(self) -> None:
        self.queue: queue.Queue[np.ndarray] = queue.Queue()
        self.active = False
        self.fail_start = False
        self.started = 0
        self.stopped = 0
        self.flushed = 0

    def start(self) -> None:
        if self.fail_start:
            raise MicrophoneError(
                "Could not open the microphone. Check that one is connected and not in use by another app."
            )
        self.active = True
        self.started += 1

    def stop(self) -> None:
        self.active = False
        self.stopped += 1

    def is_active(self) -> bool:
        return self.active

    def push(self, chunk: np.ndarray) -> None:
        self.queue.put(chunk)

    def read(self, timeout: float = 0.1):
        try:
            return self.queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def flush(self) -> None:
        self.flushed += 1
        while True:
            try:
                self.queue.get_nowait()
            except queue.Empty:
                break


class FakePlayback:
    def __init__(self) -> None:
        self.played: list[tuple[np.ndarray, int]] = []
        self.playing = False
        self.stops = 0
        self.closed = False
        self.error: Exception | None = None

    def play(self, audio, sample_rate) -> None:
        if self.error is not None:
            raise self.error
        self.played.append((audio, sample_rate))
        self.playing = True

    def is_playing(self) -> bool:
        return self.playing

    def finish(self) -> None:
        self.playing = False

    def stop(self) -> None:
        self.stops += 1
        self.playing = False

    def close(self) -> None:
        self.closed = True
        self.playing = False


class FakeVad:
    """Speech when chunk amplitude >= 0.2, silence otherwise."""

    def __init__(self) -> None:
        self.loaded = False
        self.calls = 0
        self.resets = 0

    def ensure_loaded(self) -> None:
        self.loaded = True

    def probability(self, chunk: np.ndarray) -> float:
        self.calls += 1
        return 0.9 if float(np.abs(chunk).max()) >= 0.2 else 0.02

    def reset(self) -> None:
        self.resets += 1


class FakeSTT:
    def __init__(self, texts: list[str] | None = None) -> None:
        self.texts = list(texts if texts is not None else ["こんにちは"])
        self.loaded = False
        self.calls: list[np.ndarray] = []
        self.call_languages: list[str | None] = []
        self.error: Exception | None = None

    def ensure_loaded(self) -> None:
        self.loaded = True

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> TranscriptionResult:
        self.calls.append(np.array(audio, copy=True))
        self.call_languages.append(language)
        if self.error is not None:
            raise self.error
        text = self.texts.pop(0) if self.texts else ""
        return TranscriptionResult(
            text=text,
            language="ja",
            language_probability=0.95,
            audio_duration_s=len(audio) / 16000.0,
            elapsed_s=0.01,
        )


class FakeTTS:
    def __init__(self, tmp_path) -> None:
        self.dir = tmp_path
        self.started = False
        self.shutdown_called = False
        self.calls: list[tuple[str, str, float, str]] = []
        self.paths: list = []
        self.error: Exception | None = None
        self.gate: threading.Event | None = None

    def start(self) -> None:
        self.started = True

    def shutdown(self, timeout: float = 3.0) -> None:
        self.shutdown_called = True

    def synthesize(self, text, *, voice="jf_alpha", speed=1.0, lang="j", cancel_event=None, timeout=180.0):
        self.calls.append((text, voice, speed, lang))
        if self.gate is not None:
            while not self.gate.wait(0.01):
                if cancel_event is not None and cancel_event.is_set():
                    raise TTSCancelled("Speech was cancelled.")
        if cancel_event is not None and cancel_event.is_set():
            raise TTSCancelled("Speech was cancelled.")
        if self.error is not None:
            raise self.error
        path = self.dir / f"fake_{len(self.calls)}.wav"
        sf.write(path, np.zeros(2400, dtype=np.float32), 24000)
        self.paths.append(path)
        return TTSResult(
            request_id=str(len(self.calls)),
            path=path,
            sample_rate=24000,
            duration_s=0.1,
            elapsed_s=0.01,
        )


class FakeProvider(ChatProvider):
    name = "Fake"
    model = "fake-model"

    def __init__(self, replies: list[str] | None = None, configured: bool = True) -> None:
        self.replies = list(replies if replies is not None else ["こんにちは！"])
        self.configured = configured
        self.calls: list[list[dict]] = []
        self.error: Exception | None = None
        self.release: threading.Event | None = None

    def is_configured(self) -> bool:
        return self.configured

    def missing_configuration_message(self) -> str:
        return MISSING_KEY

    def complete(self, messages):
        self.calls.append([dict(m) for m in messages])
        if self.release is not None:
            self.release.wait(timeout=5.0)
        if self.error is not None:
            raise self.error
        return self.replies.pop(0) if self.replies else "ok"


# --------------------------------------------------------------------- harness
BASE_HISTORY = [
    {"role": "user", "content": "前の質問"},
    {"role": "assistant", "content": "前の答え"},
]

VAD_CONFIG = VadConfig(silence_timeout_s=0.2, min_speech_s=0.1, pre_roll_chunks=2)
# int(0.2 / 0.032) == 6 silence chunks; 4 speech chunks == 0.128 s >= 0.1 s.


class Harness:
    def __init__(
        self,
        tmp_path,
        *,
        configured: bool = True,
        replies: list[str] | None = None,
        stt_texts: list[str] | None = None,
    ) -> None:
        self.mic = FakeMic()
        self.playback = FakePlayback()
        self.audio = AudioManager(microphone_factory=lambda: self.mic, playback=self.playback)
        self.vad = FakeVad()
        self.stt = FakeSTT(stt_texts)
        self.tts = FakeTTS(tmp_path)
        self.provider = FakeProvider(replies=replies, configured=configured)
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

    # ------------------------------------------------------------- helpers
    def of(self, cls) -> list:
        return [event for event in self.events if isinstance(event, cls)]

    def state_tuples(self) -> list[tuple[str, str]]:
        return [(e.state.value, e.detail) for e in self.events if isinstance(e, StateChanged)]

    def states(self) -> list[str]:
        return [e.state.value for e in self.events if isinstance(e, StateChanged)]

    def last_state(self) -> str:
        states = self.states()
        return states[-1] if states else "idle"

    def wait_state(self, state: str, timeout: float = 5.0) -> bool:
        return wait_until(lambda: self.last_state() == state, timeout)

    def wait_event(self, predicate, timeout: float = 5.0) -> bool:
        return wait_until(lambda: any(predicate(e) for e in self.events), timeout)

    def index_of(self, event) -> int:
        return self.events.index(event)

    def push_utterance(self, speech_chunks: int = 5, silence_chunks: int = 8, amplitude: float = SPEECH_AMP) -> None:
        for _ in range(speech_chunks):
            self.mic.push(speech(amplitude))
        for _ in range(silence_chunks):
            self.mic.push(SILENCE)


@pytest.fixture()
def make_harness(tmp_path):
    created: list[Harness] = []

    def factory(**kwargs) -> Harness:
        harness = Harness(tmp_path, **kwargs)
        created.append(harness)
        return harness

    yield factory
    for harness in created:
        harness.close()


def _start_listening(harness: Harness) -> None:
    harness.assistant.start_session()
    assert harness.wait_state("listening"), harness.state_tuples()
    assert harness.mic.active


# ------------------------------------------------------------------ text turns
def test_text_turn_replies_without_tts_or_microphone(make_harness):
    h = make_harness(replies=["こんにちは！元気です。"])
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
    h.assistant.send_text("調子はどう？", history)

    assert wait_until(lambda: len(h.of(ReplyFinished)) == 1)
    assert wait_until(lambda: h.last_state() == "idle")
    assert h.states() == ["thinking", "idle"]
    assert len(h.of(ReplyStarted)) == 1
    assert h.of(ReplyDelta)[0].text == "こんにちは！元気です。"
    finished = h.of(ReplyFinished)[0]
    assert finished.text == "こんにちは！元気です。"
    assert finished.cancelled is False
    assert h.of(UserUtterance) == []

    messages = h.provider.calls[0]
    assert messages[0]["role"] == "system"
    assert messages[1:] == history + [{"role": "user", "content": "調子はどう？"}]
    # Text turns never speak and never open the microphone.
    assert h.tts.calls == []
    assert h.mic.started == 0

    kinds = [type(e).__name__ for e in h.events]
    assert kinds.index("ReplyStarted") < kinds.index("ReplyDelta") < kinds.index("ReplyFinished")


def test_regenerate_uses_history_as_is(make_harness):
    h = make_harness(replies=["もう一度の返事"])
    history = [{"role": "user", "content": "最初の質問"}, {"role": "user", "content": "もう一度"}]
    h.assistant.regenerate(history)

    assert wait_until(lambda: len(h.of(ReplyFinished)) == 1)
    messages = h.provider.calls[0]
    assert messages[1:] == history
    assert [m["content"] for m in messages].count("もう一度") == 1
    assert h.of(ReplyDelta)[0].text == "もう一度の返事"


def test_empty_text_is_ignored(make_harness):
    h = make_harness()
    h.assistant.send_text("   ", [])
    h.assistant.regenerate([])
    time.sleep(0.08)
    assert h.events == []
    assert h.provider.calls == []


# ----------------------------------------------------- text + spoken replies
def test_text_turn_with_speak_plays_reply_without_opening_microphone(make_harness):
    h = make_harness(replies=["声に出す返事です。"])
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
    h.assistant.send_text("声で答えて", history, speak=True)

    assert h.wait_state("speaking"), h.state_tuples()
    assert wait_until(lambda: h.playback.playing and len(h.playback.played) == 1)
    finished = h.of(ReplyFinished)
    assert len(finished) == 1
    assert finished[0].text == "声に出す返事です。" and finished[0].cancelled is False
    assert h.states() == ["thinking", "generating_speech", "speaking"]
    assert h.tts.calls == [("声に出す返事です。", "jf_alpha", 1.0, "j")]
    assert h.playback.played[0][1] == 24000
    assert h.tts.paths[0].exists()

    # Typed messages are never echoed as voice utterances; the mic stays closed.
    assert h.of(UserUtterance) == []
    assert h.mic.started == 0
    assert not h.audio.input_active()

    # Reply events arrive before speech starts.
    kinds = [type(e).__name__ for e in h.events]
    speech_state_index = next(
        i
        for i, e in enumerate(h.events)
        if isinstance(e, StateChanged) and e.state is AssistantState.GENERATING_SPEECH
    )
    assert kinds.index("ReplyStarted") < kinds.index("ReplyDelta") < kinds.index("ReplyFinished")
    assert kinds.index("ReplyFinished") < speech_state_index

    # Playback ends naturally -> idle and the temporary WAV is deleted.
    h.playback.finish()
    assert h.wait_state("idle"), h.state_tuples()
    assert wait_until(lambda: not h.tts.paths[0].exists())
    assert h.states() == ["thinking", "generating_speech", "speaking", "idle"]
    assert h.of(ErrorOccurred) == []
    assert h.mic.started == 0


def test_regenerate_with_speak_plays_new_reply(make_harness):
    h = make_harness(replies=["もう一度、声で。"])
    history = [{"role": "user", "content": "最初の質問"}]
    h.assistant.regenerate(history, speak=True)

    assert h.wait_state("speaking"), h.state_tuples()
    assert wait_until(lambda: h.playback.playing)
    assert h.tts.calls == [("もう一度、声で。", "jf_alpha", 1.0, "j")]
    assert h.provider.calls[0][1:] == history
    assert h.mic.started == 0

    h.playback.finish()
    assert h.wait_state("idle"), h.state_tuples()
    assert wait_until(lambda: not h.tts.paths[0].exists())
    assert h.mic.started == 0


def test_stop_cancels_spoken_text_reply_and_returns_to_idle(make_harness):
    h = make_harness(replies=["長い返事です。"])
    h.assistant.send_text("話して", [], speak=True)
    assert h.wait_state("speaking"), h.state_tuples()
    assert wait_until(lambda: h.playback.playing)
    wav = h.tts.paths[0]

    h.assistant.stop_response()
    assert wait_until(lambda: "interrupted" in h.states(), timeout=3.0), h.state_tuples()
    assert h.playback.stops >= 1
    assert not h.playback.playing
    assert h.wait_state("idle"), h.state_tuples()
    assert wait_until(lambda: not wav.exists())

    # The reply text itself was complete; Stop only cancels the speech.
    finished = h.of(ReplyFinished)
    assert len(finished) == 1 and finished[0].text == "長い返事です。" and finished[0].cancelled is False
    assert h.of(ErrorOccurred) == []
    assert h.mic.started == 0


def test_stop_during_text_speech_synthesis_ends_without_playback(make_harness):
    h = make_harness(replies=["時間のかかる返事"])
    h.tts.gate = threading.Event()
    h.assistant.send_text("話して", [], speak=True)
    assert h.wait_state("generating_speech"), h.state_tuples()
    assert h.wait_event(lambda e: isinstance(e, ReplyFinished))

    h.assistant.stop_response()
    assert wait_until(lambda: "interrupted" in h.states(), timeout=3.0), h.state_tuples()
    assert h.wait_state("idle"), h.state_tuples()
    assert h.playback.played == []
    assert h.tts.paths == []
    assert h.of(ErrorOccurred) == []
    h.tts.gate.set()


def test_spoken_text_reply_tts_error_shows_error_then_idle(make_harness):
    h = make_harness(replies=["音声にできない返事"])
    h.tts.error = TTSError("Speech generation failed. Please try again.")
    h.assistant.send_text("話して", [], speak=True)

    assert h.wait_state("error"), h.state_tuples()
    assert h.of(ErrorOccurred)[0].message == "Speech generation failed. Please try again."
    assert h.of(ReplyFinished)[0].text == "音声にできない返事"
    kinds = [type(e).__name__ for e in h.events]
    assert kinds.index("ReplyFinished") < kinds.index("ErrorOccurred")
    assert h.wait_state("idle"), h.state_tuples()
    assert h.tts.calls == [("音声にできない返事", "jf_alpha", 1.0, "j")]
    assert h.playback.played == []
    assert h.mic.started == 0


def test_spoken_text_reply_playback_error_shows_error_then_idle(make_harness):
    h = make_harness(replies=["再生できない返事"])
    h.playback.error = PlaybackError("Could not play audio through the speaker. Check the output device.")
    h.assistant.send_text("話して", [], speak=True)

    assert h.wait_event(lambda e: isinstance(e, ErrorOccurred))
    assert "speaker" in h.of(ErrorOccurred)[0].message.lower()
    wav = h.tts.paths[0]
    assert wait_until(lambda: not wav.exists())
    assert h.wait_state("idle"), h.state_tuples()
    assert h.mic.started == 0


def test_spoken_text_reply_during_voice_session_returns_to_listening(make_harness):
    h = make_harness(replies=["セッション中の返事"], stt_texts=[])
    _start_listening(h)

    h.assistant.send_text("文字で質問", [], speak=True)
    assert h.wait_state("speaking"), h.state_tuples()
    assert wait_until(lambda: h.playback.playing)
    assert h.tts.calls == [("セッション中の返事", "jf_alpha", 1.0, "j")]

    h.playback.finish()
    assert h.wait_state("listening"), h.state_tuples()
    assert h.mic.active
    assert h.mic.started == 1
    assert h.of(UserUtterance) == []


def test_warmup_tts_starts_speech_worker_only(make_harness):
    h = make_harness()
    h.assistant.warmup_tts()
    assert wait_until(lambda: h.tts.started)
    time.sleep(0.05)
    assert h.mic.started == 0
    assert h.vad.loaded is False
    assert h.stt.loaded is False
    assert h.events == []


# ----------------------------------------------------------------- voice turns
def test_voice_turn_full_flow(make_harness):
    h = make_harness(replies=["やあ、元気だよ。"], stt_texts=["こんにちは"])
    _start_listening(h)
    h.push_utterance()

    assert h.wait_state("speaking"), h.state_tuples()
    assert wait_until(lambda: h.playback.playing and len(h.playback.played) == 1)
    utterance = h.of(UserUtterance)[0]
    assert (utterance.text, utterance.language, utterance.source) == ("こんにちは", "ja", "voice")

    # Provider got the history snapshot + the recognised text (exactly once).
    messages = h.provider.calls[0]
    assert messages[1:] == BASE_HISTORY + [{"role": "user", "content": "こんにちは"}]
    assert [m["content"] for m in messages].count("こんにちは") == 1

    # Speech synthesis + playback happened with the expected voice settings.
    assert h.tts.calls == [("やあ、元気だよ。", "jf_alpha", 1.0, "j")]
    assert len(h.playback.played) == 1
    assert h.playback.played[0][1] == 24000
    assert h.tts.paths[0].exists()

    # Event ordering: utterance -> reply -> speech states.
    kinds = [type(e).__name__ for e in h.events]
    assert kinds.index("UserUtterance") < kinds.index("ReplyStarted")
    assert kinds.index("ReplyStarted") < kinds.index("ReplyDelta") < kinds.index("ReplyFinished")
    assert h.states() == [
        "listening",
        "speech_detected",
        "transcribing",
        "thinking",
        "generating_speech",
        "speaking",
    ]

    # STT received the captured utterance audio (speech chunks + trailing silence).
    assert len(h.stt.calls) == 1
    assert h.stt.calls[0].size >= 5 * CHUNK_SIZE
    assert float(np.abs(h.stt.calls[0]).max()) == pytest.approx(SPEECH_AMP)

    # Playback ends naturally -> listening again and the WAV is deleted.
    h.playback.finish()
    assert h.wait_state("listening")
    assert wait_until(lambda: not h.tts.paths[0].exists())
    assert h.tts.shutdown_called is False
    assert h.assistant.state.value == "listening"


def test_history_snapshot_is_taken_before_user_utterance_event(make_harness):
    h = make_harness(replies=["ok"], stt_texts=["新しい発話"])

    def listener(event):
        if isinstance(event, UserUtterance):
            # Simulates the UI adding the message after receiving the event.
            h.history.append({"role": "user", "content": event.text})

    h.assistant.add_listener(listener)
    _start_listening(h)
    h.push_utterance()
    assert h.wait_state("speaking")
    messages = h.provider.calls[0]
    assert messages[1:] == BASE_HISTORY + [{"role": "user", "content": "新しい発話"}]
    assert [m["content"] for m in messages].count("新しい発話") == 1


def test_barge_in_stops_playback_and_captures_complete_new_utterance(make_harness):
    h = make_harness(replies=["最初の返事", "二番目の返事"], stt_texts=["最初の発話", "割り込み発話"])
    _start_listening(h)
    h.push_utterance()
    assert h.wait_state("speaking"), h.state_tuples()
    assert wait_until(lambda: h.playback.playing and len(h.playback.played) == 1)
    first_wav = h.tts.paths[0]
    assert h.playback.playing is True
    assert len(h.stt.calls) == 1

    # The user interrupts with louder speech; the new utterance must be captured
    # from its very first chunk.
    h.push_utterance(amplitude=0.8)
    assert wait_until(lambda: len(h.playback.played) == 2 and h.playback.playing, timeout=5.0), h.state_tuples()
    assert len(h.tts.calls) == 2
    assert len(h.stt.calls) == 2
    second_audio = h.stt.calls[1]
    # Complete capture starts with the first interrupting chunk (amplitude 0.8).
    assert float(second_audio[:CHUNK_SIZE].max()) == pytest.approx(0.8)
    assert float(np.abs(h.stt.calls[0]).max()) == pytest.approx(SPEECH_AMP)

    assert h.playback.stops >= 1
    assert wait_until(lambda: not first_wav.exists())
    assert [u.text for u in h.of(UserUtterance)] == ["最初の発話", "割り込み発話"]
    assert h.of(ReplyDelta)[1].text == "二番目の返事"
    states = h.states()
    assert states.count("speaking") == 2
    assert "interrupted" in states
    assert states.index("interrupted") > states.index("speaking")
    assert "transcribing" in states[states.index("interrupted"):]
    assert len(h.playback.played) == 2
    assert h.provider.calls[1][-1] == {"role": "user", "content": "割り込み発話"}

    # End the second playback; session returns to listening.
    h.playback.finish()
    assert wait_until(lambda: h.last_state() == "listening" and not h.tts.paths[1].exists(), timeout=3.0)


def test_too_short_speech_is_ignored(make_harness):
    h = make_harness()
    _start_listening(h)
    h.push_utterance(speech_chunks=2, silence_chunks=8)  # 0.064 s < 0.1 s
    assert wait_until(lambda: h.states().count("listening") >= 2, timeout=3.0), h.state_tuples()
    time.sleep(0.05)
    assert h.stt.calls == []
    assert h.of(UserUtterance) == []
    assert h.states() == ["listening", "speech_detected", "listening"]


def test_empty_transcription_returns_to_listening(make_harness):
    h = make_harness(stt_texts=["   "])
    _start_listening(h)
    h.push_utterance()
    assert wait_until(lambda: len(h.stt.calls) == 1)
    assert wait_until(lambda: h.last_state() == "listening" and "transcribing" in h.states())
    time.sleep(0.05)
    assert h.of(UserUtterance) == []
    assert h.of(ReplyStarted) == []
    assert h.tts.calls == []


# ------------------------------------------------------------- stop / cancel
def test_stop_during_text_thinking_emits_cancelled_finish(make_harness):
    h = make_harness(replies=["late reply", "second reply"])
    h.provider.release = threading.Event()
    h.assistant.send_text("止めて", [])
    assert h.wait_state("thinking")
    assert len(h.of(ReplyStarted)) == 1

    h.assistant.stop_response()
    assert wait_until(lambda: len(h.of(ReplyFinished)) == 1)
    finished = h.of(ReplyFinished)[0]
    assert finished.text == "" and finished.cancelled is True
    assert wait_until(lambda: h.last_state() == "idle")
    assert h.states() == ["thinking", "interrupted", "idle"]
    assert h.of(ReplyDelta) == []

    # The late provider answer is ignored.
    h.provider.release.set()
    time.sleep(0.08)
    assert len(h.of(ReplyFinished)) == 1
    assert len(h.of(ReplyDelta)) == 0

    # Engine is still usable for the next request.
    h.provider.release = None
    h.assistant.send_text("次", [])
    assert wait_until(lambda: len(h.of(ReplyFinished)) == 2)
    assert h.of(ReplyDelta)[0].text == "second reply"


def test_stop_during_voice_thinking_returns_to_listening(make_harness):
    h = make_harness(replies=["never"], stt_texts=["考え中"])
    h.provider.release = threading.Event()
    _start_listening(h)
    h.push_utterance()
    assert h.wait_state("thinking"), h.state_tuples()

    h.assistant.stop_response()
    assert wait_until(lambda: len(h.of(ReplyFinished)) == 1)
    assert h.of(ReplyFinished)[0].cancelled is True
    assert wait_until(lambda: h.last_state() == "listening" and "interrupted" in h.states())
    assert h.tts.calls == []
    assert h.playback.played == []
    assert h.mic.active
    h.provider.release.set()


def test_stop_during_tts_generation_cancels_and_listens_again(make_harness):
    h = make_harness(replies=["長い返事"], stt_texts=["話す"])
    h.tts.gate = threading.Event()
    _start_listening(h)
    h.push_utterance()
    assert h.wait_state("generating_speech"), h.state_tuples()
    # The text reply is already finalised before speech generation starts.
    assert h.of(ReplyFinished)[0].text == "長い返事"

    h.assistant.stop_response()
    assert wait_until(lambda: h.states()[-2:] == ["interrupted", "listening"], timeout=3.0), h.state_tuples()
    assert h.playback.played == []
    assert h.playback.playing is False


def test_stop_while_speaking_stops_playback_and_keeps_session(make_harness):
    h = make_harness(replies=["最初の返事", "次の返事"], stt_texts=["最初", "次"])
    _start_listening(h)
    h.push_utterance()
    assert h.wait_state("speaking"), h.state_tuples()
    assert wait_until(lambda: h.playback.playing)
    first_wav = h.tts.paths[0]

    h.assistant.stop_response()
    assert wait_until(lambda: h.last_state() == "listening" and "interrupted" in h.states(), timeout=3.0)
    assert h.playback.playing is False
    assert h.playback.stops >= 1
    assert wait_until(lambda: not first_wav.exists())
    assert len(h.stt.calls) == 1
    assert len(h.tts.calls) == 1

    # The session keeps listening for the next utterance.
    h.push_utterance()
    assert wait_until(lambda: len(h.playback.played) == 2 and h.playback.playing, timeout=5.0), h.state_tuples()
    h.playback.finish()
    assert wait_until(lambda: h.last_state() == "listening", timeout=3.0)


def test_second_utterance_after_reply_works(make_harness):
    h = make_harness(replies=["一", "二"], stt_texts=["ひとつ", "ふたつ"])
    _start_listening(h)
    h.push_utterance()
    assert h.wait_state("speaking")
    assert wait_until(lambda: h.playback.playing)
    h.playback.finish()
    assert wait_until(lambda: h.last_state() == "listening" and len(h.stt.calls) == 1)
    time.sleep(0.03)
    h.push_utterance()
    assert wait_until(lambda: h.playback.playing and len(h.playback.played) == 2, timeout=5.0), h.state_tuples()
    h.playback.finish()
    assert wait_until(lambda: h.last_state() == "listening", timeout=3.0)
    assert [u.text for u in h.of(UserUtterance)] == ["ひとつ", "ふたつ"]


# --------------------------------------------------------------------- errors
def test_provider_error_in_voice_turn_shows_error_then_listens_again(make_harness):
    h = make_harness(stt_texts=["エラー"])
    h.provider.error = ProviderRateLimitError("Groq rate limit reached. Wait a moment and try again.")
    _start_listening(h)
    h.push_utterance()

    assert h.wait_event(lambda e: isinstance(e, ErrorOccurred))
    assert h.of(ErrorOccurred)[0].message == "Groq rate limit reached. Wait a moment and try again."
    finished = h.of(ReplyFinished)[0]
    assert finished.text == "" and finished.cancelled is True
    assert ("error", "Groq rate limit reached. Wait a moment and try again.") in h.state_tuples()
    kinds = [type(e).__name__ for e in h.events]
    assert kinds.index("ReplyStarted") < kinds.index("ErrorOccurred") < kinds.index("ReplyFinished")

    assert wait_until(lambda: h.last_state() == "listening", timeout=3.0), h.state_tuples()
    assert h.tts.calls == []
    assert h.playback.played == []
    assert h.mic.active


def test_text_error_shows_error_state_then_idle(make_harness):
    h = make_harness()
    h.provider.error = ProviderRateLimitError("Groq rate limit reached. Wait a moment and try again.")
    h.assistant.send_text("hi", [])

    assert wait_until(lambda: len(h.of(ReplyFinished)) == 1)
    assert h.of(ErrorOccurred)[0].message == "Groq rate limit reached. Wait a moment and try again."
    assert h.of(ReplyFinished)[0].cancelled is True
    assert ("error", "Groq rate limit reached. Wait a moment and try again.") in h.state_tuples()
    assert wait_until(lambda: h.last_state() == "idle", timeout=3.0)


def test_empty_provider_reply_is_reported_as_error(make_harness):
    h = make_harness(replies=["   "])
    h.assistant.send_text("hi", [])
    assert wait_until(lambda: len(h.of(ErrorOccurred)) == 1)
    assert "empty response" in h.of(ErrorOccurred)[0].message.lower()
    assert h.of(ReplyFinished)[0].cancelled is True
    assert wait_until(lambda: h.last_state() == "idle", timeout=3.0)


def test_stt_error_returns_to_listening(make_harness):
    h = make_harness()
    h.stt.error = SpeechToTextError("Speech recognition failed. Please try again.")
    _start_listening(h)
    h.push_utterance()

    assert h.wait_event(lambda e: isinstance(e, ErrorOccurred))
    assert h.of(ErrorOccurred)[0].message == "Speech recognition failed. Please try again."
    assert ("error", "Speech recognition failed. Please try again.") in h.state_tuples()
    assert wait_until(lambda: h.last_state() == "listening", timeout=3.0), h.state_tuples()
    assert h.of(UserUtterance) == []
    assert h.of(ReplyStarted) == []


def test_tts_error_returns_to_listening_after_reply(make_harness):
    h = make_harness(replies=["返事"])
    h.tts.error = TTSError("Speech generation failed: boom")
    _start_listening(h)
    h.push_utterance()

    assert h.wait_event(lambda e: isinstance(e, ErrorOccurred))
    assert h.of(ReplyFinished)[0].text == "返事"
    assert ("error", "Speech generation failed: boom") in h.state_tuples()
    assert wait_until(lambda: h.last_state() == "listening", timeout=3.0), h.state_tuples()
    assert h.playback.played == []


def test_unconfigured_provider_holds_error_and_does_not_open_mic(make_harness):
    h = make_harness(configured=False)
    h.assistant.start_session()
    assert h.wait_event(lambda e: isinstance(e, ErrorOccurred))
    assert h.of(ErrorOccurred)[0].message == MISSING_KEY
    assert h.state_tuples() == [("error", MISSING_KEY)]
    time.sleep(0.25)
    # Stays in ERROR (no auto-return, no microphone, no model warmup).
    assert h.state_tuples() == [("error", MISSING_KEY)]
    assert h.mic.started == 0
    assert h.vad.loaded is False
    assert h.tts.started is False

    # Once configured, "Try again" (restart_session) starts listening.
    h.provider.configured = True
    h.assistant.restart_session()
    assert h.wait_state("listening"), h.state_tuples()
    assert h.mic.started == 1
    assert wait_until(lambda: h.tts.started and h.vad.loaded and h.stt.loaded)

    h.assistant.stop_session()
    assert wait_until(lambda: h.last_state() == "idle")
    assert h.mic.active is False


def test_microphone_failure_holds_error_until_restart(make_harness):
    h = make_harness()
    h.mic.fail_start = True
    h.assistant.start_session()
    assert h.wait_event(lambda e: isinstance(e, ErrorOccurred))
    assert "microphone" in h.of(ErrorOccurred)[0].message.lower()
    time.sleep(0.25)
    assert h.last_state() == "error"
    assert h.mic.active is False

    h.mic.fail_start = False
    h.assistant.restart_session()
    assert h.wait_state("listening"), h.state_tuples()
    assert h.mic.active is True
    assert h.states()[-1] == "listening"


# ---------------------------------------------------------------------- mute
def test_mute_closes_microphone_and_unmute_resumes(make_harness):
    h = make_harness(replies=["うん"], stt_texts=["戻った"])
    _start_listening(h)
    h.assistant.set_muted(True)
    assert wait_until(lambda: ("listening", "Microphone muted") in h.state_tuples())
    assert h.mic.active is False
    assert h.mic.stopped >= 1

    # Speech pushed while muted is never transcribed.
    h.push_utterance()
    time.sleep(0.1)
    assert h.stt.calls == []

    h.assistant.set_muted(False)
    assert wait_until(lambda: h.mic.active and h.state_tuples()[-1] == ("listening", ""))
    h.push_utterance()
    assert wait_until(lambda: len(h.stt.calls) == 1, timeout=5.0), h.state_tuples()
    assert len(h.stt.calls[0]) >= 5 * CHUNK_SIZE  # stale muted chunks were flushed
    assert h.wait_state("speaking")
    assert wait_until(lambda: h.playback.playing)
    h.playback.finish()
    assert wait_until(lambda: h.last_state() == "listening", timeout=3.0)


# ---------------------------------------------------------- session lifecycle
def test_stop_session_during_listening(make_harness):
    h = make_harness()
    _start_listening(h)
    h.assistant.stop_session()
    assert wait_until(lambda: h.last_state() == "idle")
    assert h.mic.active is False
    time.sleep(0.08)
    assert h.states() == ["listening", "idle"]


def test_stop_session_during_playback_stops_audio(make_harness):
    h = make_harness(replies=["返事"])
    _start_listening(h)
    h.push_utterance()
    assert h.wait_state("speaking")
    assert wait_until(lambda: h.playback.playing)
    wav = h.tts.paths[0]

    h.assistant.stop_session()
    assert wait_until(lambda: h.last_state() == "idle")
    assert h.playback.playing is False
    assert h.mic.active is False
    assert wait_until(lambda: not wav.exists())
    assert "interrupted" not in h.states()


def test_restart_session_restarts_listening_cleanly(make_harness):
    h = make_harness()
    _start_listening(h)
    assert h.mic.started == 1
    h.assistant.restart_session()
    assert wait_until(lambda: h.mic.started == 2 and h.mic.active, timeout=3.0)
    assert wait_until(lambda: h.last_state() == "listening")
    assert "idle" not in h.states()
    h.assistant.stop_session()
    assert wait_until(lambda: h.last_state() == "idle")


def test_shutdown_stops_worker_audio_and_tts(make_harness):
    h = make_harness()
    _start_listening(h)
    worker = h.assistant._worker
    h.assistant.shutdown(timeout=3.0)
    assert worker is not None and not worker.is_alive()
    assert h.tts.shutdown_called is True
    assert h.playback.closed is True
    assert h.mic.active is False
    # Idempotent + commands after shutdown do nothing.
    h.assistant.shutdown(timeout=3.0)
    h.assistant.start_session()
    time.sleep(0.08)
    assert h.mic.started == 1
    assert h.last_state() == "listening"


# ------------------------------------------- translation speech coordination
class FakeTranslation:
    def __init__(self) -> None:
        self.stop_calls = 0
        self.shutdown_calls = 0
        self.on_stop = None
        self.on_shutdown = None

    def stop_speech(self) -> None:
        self.stop_calls += 1
        if self.on_stop is not None:
            self.on_stop()

    def shutdown(self) -> None:
        self.shutdown_calls += 1
        if self.on_shutdown is not None:
            self.on_shutdown()


def test_spoken_text_reply_stops_translation_speech_before_synthesis(make_harness):
    h = make_harness(replies=["声に出す返事です。"])
    order: list[str] = []
    translation = FakeTranslation()
    translation.on_stop = lambda: order.append("translation_stop")
    h.assistant.attach_translation(translation)
    original_synthesize = h.tts.synthesize

    def recording_synthesize(*args, **kwargs):
        order.append("tts")
        return original_synthesize(*args, **kwargs)

    h.tts.synthesize = recording_synthesize

    h.assistant.send_text("話して", [], speak=True)
    assert h.wait_state("speaking"), h.state_tuples()
    assert wait_until(lambda: h.playback.playing)
    assert order == ["translation_stop", "tts"]
    assert translation.stop_calls == 1

    h.playback.finish()
    assert h.wait_state("idle"), h.state_tuples()
    assert h.mic.started == 0


def test_stop_speech_if_active_cancels_spoken_reply_and_acknowledges(make_harness):
    h = make_harness(replies=["長い返事です。"])
    h.assistant.send_text("話して", [], speak=True)
    assert h.wait_state("speaking"), h.state_tuples()
    assert wait_until(lambda: h.playback.playing)
    wav = h.tts.paths[0]

    acknowledged = h.assistant.stop_speech_if_active(timeout=1.5)
    assert acknowledged is True
    assert h.playback.stops >= 1
    assert not h.playback.playing
    assert wait_until(lambda: "interrupted" in h.states(), timeout=3.0), h.state_tuples()
    assert h.wait_state("idle"), h.state_tuples()
    assert wait_until(lambda: not wav.exists())
    assert h.mic.started == 0

    # While idle the preempt command is acknowledged immediately too.
    assert h.assistant.stop_speech_if_active(timeout=1.0) is True


def test_stop_speech_if_active_without_worker_stops_audio_and_reports_false(make_harness):
    h = make_harness()
    assert h.assistant._worker is None
    h.playback.playing = True
    assert h.assistant.stop_speech_if_active(timeout=0.2) is False
    assert h.playback.stops == 1
    assert not h.playback.playing


def test_shutdown_stops_attached_translation_before_shared_resources(make_harness):
    h = make_harness()
    order: list[str] = []
    translation = FakeTranslation()
    translation.on_shutdown = lambda: order.append("translation")
    h.assistant.attach_translation(translation)

    original_tts_shutdown = h.tts.shutdown

    def recording_tts_shutdown(*args, **kwargs):
        order.append("tts")
        return original_tts_shutdown(*args, **kwargs)

    h.tts.shutdown = recording_tts_shutdown
    original_playback_close = h.playback.close

    def recording_playback_close():
        order.append("audio")
        return original_playback_close()

    h.playback.close = recording_playback_close

    h.assistant.shutdown(timeout=3.0)
    assert translation.shutdown_calls == 1
    assert order == ["translation", "tts", "audio"]
    assert h.tts.shutdown_called is True
    assert h.playback.closed is True


def test_send_text_injects_memories_from_memory_provider(make_harness):
    memories = ["my name is hari"]
    h = make_harness(replies=["Your name is Hari.", "I do not know your name."])
    h.assistant.set_memory_provider(lambda: list(memories))

    h.assistant.send_text("What is my name?", [])
    assert wait_until(lambda: len(h.provider.calls) == 1)
    assert "my name is hari" in h.provider.calls[0][0]["content"]

    memories.clear()
    h.assistant.send_text("What is my name?", [])
    assert wait_until(lambda: len(h.provider.calls) == 2)
    assert "my name is hari" not in h.provider.calls[1][0]["content"]


def test_memory_provider_failure_does_not_break_turn(make_harness):
    def broken_provider():
        raise RuntimeError("db error")

    h = make_harness(replies=["Still working."])
    h.assistant.set_memory_provider(broken_provider)
    h.assistant.send_text("hello", [])
    assert wait_until(lambda: len(h.provider.calls) == 1)
    assert h.assistant.wait_state("idle") if hasattr(h.assistant, "wait_state") else h.wait_state("idle")

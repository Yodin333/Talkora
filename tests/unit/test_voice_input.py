"""Unit tests for microphone queue, Silero-VAD detector logic and AudioManager.

No real microphone or speaker is opened: fakes are injected.
"""

from __future__ import annotations

import numpy as np
import pytest

from app.voice.audio_manager import AudioManager
from app.voice.errors import MicrophoneError, PlaybackError
from app.voice.microphone import CHUNK_SIZE, MicrophoneStream
from app.voice.vad import DetectionSignal, SpeechDetector, VadConfig

SILENCE = np.zeros(CHUNK_SIZE, dtype=np.float32)


def _chunk(value: float) -> np.ndarray:
    return np.full(CHUNK_SIZE, value, dtype=np.float32)


# ----------------------------------------------------------------------- vad
def test_vad_config_matches_prototype_constants():
    config = VadConfig()
    assert config.threshold == 0.5
    assert config.silence_timeout_s == 0.7
    assert config.min_speech_s == 0.4
    assert config.pre_roll_chunks == 8
    assert config.chunk_duration_s == pytest.approx(0.032)
    assert config.required_silence_chunks == 21


def test_detector_captures_pre_roll_and_utterance():
    detector = SpeechDetector(VadConfig())
    # 3 silent chunks fill the pre-roll.
    for _ in range(3):
        assert detector.feed(0.05, _chunk(0.01)) is None
    # Speech starts: pre-roll + this chunk are recorded.
    assert detector.feed(0.9, _chunk(0.5)) is DetectionSignal.SPEECH_STARTED
    assert detector.is_speech_active is True
    # 14 more speech chunks -> 15 speech chunks = 0.48 s >= 0.4 s.
    for _ in range(14):
        assert detector.feed(0.8, _chunk(0.5)) is None
    # 20 silent chunks: still speaking; the 21st finishes the utterance.
    for _ in range(20):
        assert detector.feed(0.1, _chunk(0.02)) is None
    assert detector.feed(0.1, _chunk(0.02)) is DetectionSignal.SPEECH_ENDED
    assert detector.is_speech_active is False
    assert detector.has_utterance

    audio, speech_duration = detector.take_utterance()
    # 3 pre-roll + 15 speech + 21 trailing silence chunks.
    assert audio.shape == (39 * CHUNK_SIZE,)
    assert audio.dtype == np.float32
    assert audio[: 3 * CHUNK_SIZE].max() == pytest.approx(0.01)
    assert audio[3 * CHUNK_SIZE] == pytest.approx(0.5)
    assert speech_duration == pytest.approx(15 * 0.032)
    assert detector.has_utterance is False


def test_detector_ignores_speech_shorter_than_minimum():
    detector = SpeechDetector(VadConfig())
    assert detector.feed(0.9, _chunk(0.5)) is DetectionSignal.SPEECH_STARTED
    # Only 1 speech chunk (0.032 s); go silent until timeout.
    signal = None
    for _ in range(30):
        signal = detector.feed(0.0, SILENCE)
        if signal is not None:
            break
    assert signal is DetectionSignal.SPEECH_TOO_SHORT
    assert detector.is_speech_active is False
    assert detector.has_utterance is False
    empty, duration = detector.take_utterance()
    assert empty.size == 0 and duration == 0.0


def test_detector_reset_between_utterances_is_safe():
    config = VadConfig(silence_timeout_s=0.1, min_speech_s=0.09, pre_roll_chunks=2)
    detector = SpeechDetector(config)
    assert config.required_silence_chunks == 3

    for _ in range(2):
        assert detector.feed(0.9, _chunk(0.3)) is DetectionSignal.SPEECH_STARTED
        assert detector.feed(0.9, _chunk(0.3)) is None
        assert detector.feed(0.9, _chunk(0.3)) is None
        assert detector.feed(0.0, SILENCE) is None
        assert detector.feed(0.0, SILENCE) is None
        assert detector.feed(0.0, SILENCE) is DetectionSignal.SPEECH_ENDED
        audio, duration = detector.take_utterance()
        # 3 speech chunks + 3 trailing silence chunks are recorded.
        assert audio.shape == (6 * CHUNK_SIZE,)
        assert duration == pytest.approx(3 * 0.032)

    detector.reset()
    assert detector.is_speech_active is False
    assert detector.has_utterance is False
    assert detector.feed(0.9, _chunk(0.3)) is DetectionSignal.SPEECH_STARTED
    audio, _ = detector.take_utterance()
    assert audio.size == 0


def test_detector_accepts_column_vectors():
    detector = SpeechDetector(VadConfig())
    column = np.ones((CHUNK_SIZE, 1), dtype=np.float32)
    assert detector.feed(0.9, column) is DetectionSignal.SPEECH_STARTED
    assert detector.speech_duration_s == pytest.approx(0.032)


# ----------------------------------------------------------------- microphone
def test_microphone_queue_is_bounded_and_drops_oldest():
    mic = MicrophoneStream(max_queue_chunks=3)
    for value in (0.1, 0.2, 0.3, 0.4, 0.5):
        mic._callback(np.full((CHUNK_SIZE, 1), value, dtype=np.float32), CHUNK_SIZE, None, None)
    assert mic.dropped_chunks == 2
    values = [mic.read(timeout=0.01)[0] for _ in range(3)]
    assert values == pytest.approx([0.3, 0.4, 0.5])
    assert mic.read(timeout=0.01) is None
    mic._callback(np.ones((CHUNK_SIZE, 1), dtype=np.float32), CHUNK_SIZE, None, "overflow")
    assert mic.last_status == "overflow"
    mic.flush()
    assert mic.read(timeout=0.01) is None


def test_microphone_start_failure_raises_friendly_error(monkeypatch):
    import sounddevice as sd

    def boom(**kwargs):
        raise RuntimeError("no device")

    monkeypatch.setattr(sd, "InputStream", boom)
    mic = MicrophoneStream()
    with pytest.raises(MicrophoneError) as excinfo:
        mic.start()
    assert "microphone" in str(excinfo.value).lower()
    assert mic.is_active() is False


# --------------------------------------------------------------- audio manager
class _FakeMic:
    def __init__(self, fail_start: bool = False):
        self.chunks: list[np.ndarray] = []
        self.started = 0
        self.stopped = 0
        self.active = False
        self.fail_start = fail_start

    def start(self):
        if self.fail_start:
            raise MicrophoneError("Could not open the microphone.")
        self.started += 1
        self.active = True

    def stop(self):
        self.stopped += 1
        self.active = False

    def is_active(self):
        return self.active

    def read(self, timeout=0.1):
        if self.chunks:
            return self.chunks.pop(0)
        return None

    def flush(self):
        self.chunks.clear()


class _FakePlayback:
    def __init__(self):
        self.played: list[tuple[np.ndarray, int]] = []
        self.playing = False
        self.stops = 0
        self.devices: list[int | None] = []
        self.closed = False

    def play(self, audio, sample_rate):
        self.played.append((audio, sample_rate))
        self.playing = True

    def is_playing(self):
        return self.playing

    def stop(self):
        self.stops += 1
        self.playing = False

    def set_device(self, device):
        self.devices.append(device)

    def close(self):
        self.closed = True


def test_audio_manager_owns_input_and_playback():
    created: list[_FakeMic] = []

    def factory():
        mic = _FakeMic()
        created.append(mic)
        return mic

    playback = _FakePlayback()
    manager = AudioManager(microphone_factory=factory, playback=playback)

    assert manager.input_active() is False
    assert manager.read_chunk(timeout=0.01) is None

    manager.open_input()
    manager.open_input()  # idempotent
    assert len(created) == 1 and created[0].started == 1
    assert manager.input_active() is True

    created[0].chunks.extend([_chunk(0.1), _chunk(0.2)])
    assert manager.read_chunk(timeout=0.01) is not None
    manager.flush_input()
    assert manager.read_chunk(timeout=0.01) is None

    audio = np.zeros(2400, dtype=np.float32)
    manager.play_audio(audio, 24000)
    assert playback.playing is True and manager.is_playing() is True
    assert playback.played[0][1] == 24000
    manager.stop_playback()
    assert playback.stops == 1 and manager.is_playing() is False

    manager.set_output_device(5)
    assert manager.output_device() == 5
    assert playback.devices == [5]

    manager.close()
    assert manager.input_active() is False
    assert created[0].stopped == 1
    assert playback.closed is True


def test_audio_manager_open_failure_is_recoverable():
    attempts = {"count": 0}

    def factory():
        attempts["count"] += 1
        return _FakeMic(fail_start=attempts["count"] == 1)

    manager = AudioManager(microphone_factory=factory, playback=_FakePlayback())
    with pytest.raises(MicrophoneError):
        manager.open_input()
    assert manager.input_active() is False
    manager.open_input()  # retry succeeds
    assert manager.input_active() is True
    manager.close()


def test_audio_manager_play_file_errors(tmp_path):
    manager = AudioManager(microphone_factory=_FakeMic, playback=_FakePlayback())
    with pytest.raises(PlaybackError):
        manager.play_file(tmp_path / "missing.wav")

    silent = tmp_path / "silent.wav"
    import soundfile as sf

    sf.write(silent, np.zeros(2400, dtype=np.float32), 24000)
    manager.play_file(silent)
    assert manager.is_playing() is True
    manager.close()

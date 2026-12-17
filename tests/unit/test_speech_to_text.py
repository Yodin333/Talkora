"""Unit tests for the Faster-Whisper wrapper using a fake WhisperModel (no model load)."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from app.voice.errors import SpeechToTextError
from app.voice.speech_to_text import SpeechToText


class _FakeWhisperModel:
    instances: list["_FakeWhisperModel"] = []
    fail_init = False

    def __init__(self, model_size, device=None, compute_type=None, **kwargs):
        if _FakeWhisperModel.fail_init:
            raise RuntimeError("model download failed")
        self.init_args = (model_size, device, compute_type)
        self.calls: list[tuple[np.ndarray, dict]] = []
        self.fail_transcribe = False
        _FakeWhisperModel.instances.append(self)

    def transcribe(self, audio, **kwargs):
        self.calls.append((audio, kwargs))
        if self.fail_transcribe:
            raise RuntimeError("decode failed")
        segments = [SimpleNamespace(text=" こんにちは "), SimpleNamespace(text="世界 ")]
        info = SimpleNamespace(language="ja", language_probability=0.97)
        return iter(segments), info


@pytest.fixture()
def fake_whisper(monkeypatch):
    import faster_whisper

    _FakeWhisperModel.instances = []
    _FakeWhisperModel.fail_init = False
    monkeypatch.setattr(faster_whisper, "WhisperModel", _FakeWhisperModel)
    return _FakeWhisperModel


def test_transcribe_uses_prototype_parameters_and_returns_text(fake_whisper):
    stt = SpeechToText()
    audio = np.zeros(16000, dtype=np.float32)
    result = stt.transcribe(audio)

    assert len(fake_whisper.instances) == 1
    model = fake_whisper.instances[0]
    assert model.init_args == ("base", "cpu", "int8")
    passed_audio, kwargs = model.calls[0]
    assert passed_audio.shape == (16000,)
    assert passed_audio.dtype == np.float32
    assert kwargs == {
        "beam_size": 1,
        "best_of": 1,
        "vad_filter": False,
        "condition_on_previous_text": False,
    }
    assert result.text == "こんにちは 世界"
    assert result.language == "ja"
    assert result.language_probability == pytest.approx(0.97)
    assert result.audio_duration_s == pytest.approx(1.0)
    assert result.elapsed_s >= 0.0


def test_model_is_loaded_once_and_reused(fake_whisper):
    stt = SpeechToText()
    assert stt.is_loaded is False
    stt.ensure_loaded()
    stt.ensure_loaded()
    stt.transcribe(np.zeros(512, dtype=np.float32))
    stt.transcribe(np.zeros(512, dtype=np.float32))
    assert len(fake_whisper.instances) == 1
    assert len(fake_whisper.instances[0].calls) == 2
    assert stt.is_loaded is True


def test_empty_audio_skips_model(fake_whisper):
    stt = SpeechToText()
    result = stt.transcribe(np.zeros(0, dtype=np.float32))
    assert result.text == ""
    assert fake_whisper.instances == []
    assert stt.is_loaded is False


def test_model_load_failure_is_friendly(fake_whisper):
    fake_whisper.fail_init = True
    stt = SpeechToText()
    with pytest.raises(SpeechToTextError) as excinfo:
        stt.ensure_loaded()
    assert "model" in str(excinfo.value).lower()
    assert "download failed" not in str(excinfo.value)
    assert stt.is_loaded is False


def test_transcribe_failure_is_friendly(fake_whisper):
    stt = SpeechToText()
    stt.ensure_loaded()
    fake_whisper.instances[0].fail_transcribe = True
    with pytest.raises(SpeechToTextError) as excinfo:
        stt.transcribe(np.zeros(512, dtype=np.float32))
    assert "recognition failed" in str(excinfo.value).lower()

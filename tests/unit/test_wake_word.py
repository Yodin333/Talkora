"""Stage 5 wake-word engine unit tests (no network, no real ONNX files).

``OpenWakeWordEngine`` is exercised with fake model files, an injected
downloader and a fake ONNX model via the ``_load_onnx_model`` seam. The real
ONNX smoke measurement lives in ``scripts/measure_wakeword.py`` and
``docs/TESTING.md``.
"""

from __future__ import annotations

import io
import urllib.request

import numpy as np
import pytest

from app.voice.errors import WakeWordError
from app.voice.wake_word import (
    DEFAULT_WAKE_PHRASE,
    WAKE_PHRASES,
    OpenWakeWordEngine,
    WakeDetection,
    get_wake_phrase,
    wake_phrase_choices,
)


class FakeModel:
    def __init__(self) -> None:
        self.frames: list[np.ndarray] = []
        self.scores: list[float] = []
        self.successive: list[float] = []
        self.resets = 0
        self.error: Exception | None = None
        self.returned: list[float] = []

    def predict(self, frame: np.ndarray) -> dict[str, float]:
        if self.error is not None:
            raise self.error
        self.frames.append(np.array(frame, copy=True))
        score = self.successive.pop(0) if self.successive else 0.0
        self.scores.append(score)
        return {"fake_wake_v0.1": score}

    def reset(self) -> None:
        self.resets += 1


class FakeDownloader:
    def __init__(self, *, fail: bool = False, tiny: bool = False) -> None:
        self.calls: list[tuple[str, str]] = []
        self.fail = fail
        self.tiny = tiny

    def __call__(self, url: str, destination) -> None:
        self.calls.append((url, destination.name))
        if self.fail:
            raise OSError("offline")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"x" * (100 if self.tiny else 4096))


def make_engine(tmp_path, monkeypatch, **kwargs):
    loader_calls: list[tuple[str, str, str]] = []
    models: list[FakeModel] = []

    def loader(phrase_model, melspec, embedding):
        loader_calls.append(
            (phrase_model.name, melspec.name, embedding.name)
        )
        model = FakeModel()
        models.append(model)
        return model

    monkeypatch.setattr(
        OpenWakeWordEngine, "_load_onnx_model", staticmethod(loader)
    )
    downloader = kwargs.pop("downloader", FakeDownloader())
    engine = OpenWakeWordEngine(
        tmp_path / "models", downloader=downloader, **kwargs
    )
    return engine, downloader, loader_calls, models


# ------------------------------------------------------------------- catalog
def test_wake_phrase_catalog_and_fallback():
    keys = [phrase.key for phrase in WAKE_PHRASES]
    assert DEFAULT_WAKE_PHRASE == "hey_jarvis"
    assert keys == ["hey_jarvis", "alexa", "hey_mycroft", "hey_rhasspy"]
    labels = [phrase.label for phrase in WAKE_PHRASES]
    assert labels == ["Hey Jarvis", "Alexa", "Hey Mycroft", "Hey Rhasspy"]
    assert all(phrase.file.endswith(".onnx") for phrase in WAKE_PHRASES)
    assert len({phrase.file for phrase in WAKE_PHRASES}) == len(WAKE_PHRASES)
    assert wake_phrase_choices() == (
        ("hey_jarvis", "Hey Jarvis"),
        ("alexa", "Alexa"),
        ("hey_mycroft", "Hey Mycroft"),
        ("hey_rhasspy", "Hey Rhasspy"),
    )
    assert get_wake_phrase("alexa").label == "Alexa"
    # Unknown/empty keys fall back safely to the default phrase.
    assert get_wake_phrase("unknown").key == "hey_jarvis"
    assert get_wake_phrase(None).key == "hey_jarvis"
    assert get_wake_phrase("").key == "hey_jarvis"


def test_custom_wake_phrase_parsing_and_selection(tmp_path, monkeypatch):
    from app.voice.wake_word import parse_custom_wake_phrases, wake_phrase_choices

    custom = parse_custom_wake_phrases([
        {"key": "hey_computer", "label": "Hey Computer", "model_file": "hey_computer.onnx"},
        {"key": "alexa", "label": "Duplicate built-in", "model_file": "x.onnx"},  # ignored
        {"key": "", "label": "Bad", "model_file": "bad.onnx"},  # ignored
        "not-a-dict",
    ])
    assert [p.key for p in custom] == ["hey_computer"]
    assert custom[0].label == "Hey Computer"

    choices = wake_phrase_choices(custom)
    assert ("hey_computer", "Hey Computer") in choices
    assert choices.count(("alexa", "Alexa")) == 1

    # Engine can select a custom phrase and resolves its label.
    engine, _downloader, loader_calls, models = make_engine(tmp_path, monkeypatch, custom_phrases=custom)
    engine.set_phrase("hey_computer")
    assert engine.phrase_key == "hey_computer"
    # Model file will be requested for the custom phrase when loading.
    # We can't fully load without the file existing; ensure_ready will attempt download via fake downloader.
    engine.ensure_ready()
    assert engine.is_ready is True
    assert loader_calls[-1][0] == "hey_computer.onnx"


def test_engine_defaults_to_hey_jarvis_and_requires_16k(tmp_path):
    engine = OpenWakeWordEngine(tmp_path)
    assert engine.phrase_key == "hey_jarvis"
    assert engine.is_ready is False
    assert engine.models_dir == tmp_path
    with pytest.raises(ValueError):
        OpenWakeWordEngine(tmp_path, sample_rate=48000)
    with pytest.raises(WakeWordError):
        engine.process(np.zeros(512, dtype=np.float32))


# ---------------------------------------------------------------- downloading
def test_ensure_ready_downloads_once_loads_and_reuses(tmp_path, monkeypatch):
    engine, downloader, loader_calls, models = make_engine(tmp_path, monkeypatch)
    engine.ensure_ready()

    assert engine.is_ready is True
    assert [name for _url, name in downloader.calls] == [
        "melspectrogram.onnx",
        "embedding_model.onnx",
        "hey_jarvis_v0.1.onnx",
    ]
    assert all(
        url.startswith(
            "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/"
        )
        for url, _name in downloader.calls
    )
    assert loader_calls == [
        (
            "hey_jarvis_v0.1.onnx",
            "melspectrogram.onnx",
            "embedding_model.onnx",
        )
    ]
    assert len(models) == 1
    for name in ("melspectrogram.onnx", "embedding_model.onnx", "hey_jarvis_v0.1.onnx"):
        assert (tmp_path / "models" / name).is_file()

    # Already present + loaded -> no extra download or load.
    engine.ensure_ready()
    assert len(downloader.calls) == 3
    assert len(loader_calls) == 1


def test_existing_model_files_are_not_redownloaded(tmp_path, monkeypatch):
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    for name in ("melspectrogram.onnx", "embedding_model.onnx", "alexa_v0.1.onnx"):
        (models_dir / name).write_bytes(b"y" * 4096)
    engine, downloader, loader_calls, _models = make_engine(
        tmp_path, monkeypatch, phrase="alexa"
    )
    engine.ensure_ready()
    assert downloader.calls == []
    assert loader_calls == [
        ("alexa_v0.1.onnx", "melspectrogram.onnx", "embedding_model.onnx")
    ]


def test_download_errors_and_tiny_files_become_safe_wake_errors(tmp_path, monkeypatch):
    engine, _downloader, _loader_calls, _models = make_engine(
        tmp_path, monkeypatch, downloader=FakeDownloader(fail=True)
    )
    with pytest.raises(WakeWordError, match="Push to talk"):
        engine.ensure_ready()
    assert engine.is_ready is False

    engine_tiny, _d, _c, _m = make_engine(
        tmp_path / "tiny", monkeypatch, downloader=FakeDownloader(tiny=True)
    )
    with pytest.raises(WakeWordError, match="Push to talk"):
        engine_tiny.ensure_ready()
    assert engine_tiny.is_ready is False


def test_model_load_failure_is_wrapped_and_engine_stays_unready(tmp_path, monkeypatch):
    calls = []

    def bad_loader(*_args):
        calls.append(1)
        raise RuntimeError("corrupt onnx")

    monkeypatch.setattr(
        OpenWakeWordEngine, "_load_onnx_model", staticmethod(bad_loader)
    )
    engine = OpenWakeWordEngine(
        tmp_path / "models", downloader=FakeDownloader()
    )
    with pytest.raises(WakeWordError, match="Could not load"):
        engine.ensure_ready()
    assert engine.is_ready is False
    assert len(calls) == 1


def test_default_downloader_writes_atomically_and_wraps_errors(tmp_path, monkeypatch):
    destination = tmp_path / "sub" / "model.onnx"
    payload = b"z" * 4096

    class Response:
        def __init__(self, data: bytes) -> None:
            self._stream = io.BytesIO(data)

        def read(self, size: int) -> bytes:
            return self._stream.read(size)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(url, timeout=0):
        assert timeout == 30
        return Response(payload)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    from app.voice.wake_word import _download_model_file

    _download_model_file("https://example.invalid/model.onnx", destination)
    assert destination.read_bytes() == payload
    assert not destination.with_suffix(".onnx.part").exists()

    # Too-small response -> error, no final and no leftover .part file.
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda url, timeout=0: Response(b"tiny")
    )
    tiny = tmp_path / "tiny" / "model.onnx"
    with pytest.raises(WakeWordError):
        _download_model_file("https://example.invalid/tiny.onnx", tiny)
    assert not tiny.exists()
    assert not tiny.with_suffix(".onnx.part").exists()

    def offline(url, timeout=0):
        raise OSError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", offline)
    with pytest.raises(WakeWordError, match="Could not download"):
        _download_model_file("https://example.invalid/offline.onnx", destination)


# ------------------------------------------------------------------- phrasing
def test_set_phrase_switches_and_reloads_selected_model(tmp_path, monkeypatch):
    engine, downloader, loader_calls, models = make_engine(tmp_path, monkeypatch)
    engine.ensure_ready()
    assert engine.phrase_key == "hey_jarvis"

    engine.set_phrase("alexa")
    assert engine.phrase_key == "alexa"
    assert engine.is_ready is False
    engine.ensure_ready()
    assert engine.is_ready is True
    assert [name for _url, name in downloader.calls][-1] == "alexa_v0.1.onnx"
    assert loader_calls[-1][0] == "alexa_v0.1.onnx"
    assert len(models) == 2

    # Selecting the same phrase again is a no-op and keeps the loaded model.
    engine.set_phrase("alexa")
    assert engine.is_ready is True
    engine.ensure_ready()
    assert len(loader_calls) == 2

    # Unknown keys normalize to the default phrase.
    engine.set_phrase("not_a_real_phrase")
    assert engine.phrase_key == "hey_jarvis"


# -------------------------------------------------------------------- process
def test_process_accumulates_16k_frames_and_converts_float_to_int16(tmp_path, monkeypatch):
    engine, _d, _c, models = make_engine(tmp_path, monkeypatch)
    engine.ensure_ready()
    model = models[0]

    # 512 samples (one mic chunk) is less than one 1280-sample frame.
    chunk = np.full(512, 0.5, dtype=np.float32)
    assert engine.process(chunk) is None
    assert model.frames == []

    # Another 512 -> 1024, still no complete frame.
    assert engine.process(chunk) is None
    assert model.frames == []

    # Third chunk crosses 1280: exactly one frame is scored, 256 stay pending.
    engine.process(np.full(512, -0.25, dtype=np.float32))
    assert len(model.frames) == 1
    frame = model.frames[0]
    assert frame.dtype == np.int16
    assert frame.shape == (1280,)
    assert frame[0] == int(0.5 * 32767)
    assert frame[1279] == int(-0.25 * 32767)

    # Next 512-sample chunk finishes the pending 256 (768 pending), then one
    # more 512 completes the second frame.
    engine.process(np.full(512, 0.1, dtype=np.float32))
    engine.process(np.full(512, 0.1, dtype=np.float32))
    assert len(model.frames) == 2
    # Integer int16 chunks are preserved unscaled.
    engine.reset()
    model.frames.clear()
    raw = np.arange(1280, dtype=np.int16)
    assert engine.process(raw) is None
    assert len(model.frames) == 1
    assert np.array_equal(model.frames[0], raw)


def test_process_patience_threshold_cooldown_and_label(tmp_path, monkeypatch):
    engine, _d, _c, models = make_engine(
        tmp_path, monkeypatch, patience_frames=2, cooldown_s=10.0
    )
    engine.ensure_ready()
    model = models[0]
    chunk = np.zeros(1280, dtype=np.int16)

    # One above-threshold frame is not enough when patience_frames=2.
    model.successive = [0.4, 0.8]
    engine.process(chunk)
    assert engine.last_score == 0.4
    assert engine.process(chunk) is None
    assert engine.last_score == 0.8
    # An above-threshold frame followed by below resets the streak.
    engine.reset()
    model.successive = [0.9, 0.2, 0.8, 0.8]
    assert engine.process(chunk) is None  # 0.9
    assert engine.process(chunk) is None  # 0.2 resets
    assert engine.process(chunk) is None  # 0.8 streak=1
    detection = engine.process(chunk)  # 0.8 streak=2 -> trigger
    assert isinstance(detection, WakeDetection)
    assert detection.phrase == "Hey Jarvis"
    assert detection.score == pytest.approx(0.8)

    # Cooldown suppresses a second detection immediately after the first.
    model.successive = [0.9, 0.9]
    assert engine.process(chunk) is None
    assert engine.process(chunk) is None

    # reset() clears model + streaming state so a new sequence is scored.
    engine.reset()
    assert engine.is_ready is True
    assert model.resets >= 1
    model.successive = [0.9, 0.9]
    assert engine.process(chunk) is None
    detection = engine.process(chunk)
    assert detection is not None and detection.phrase == "Hey Jarvis"

    # Label follows the selected phrase.
    engine.set_phrase("alexa")
    engine.ensure_ready()
    model = models[-1]
    model.successive = [0.7, 0.7]
    engine.process(chunk)
    detection = engine.process(chunk)
    assert detection is not None and detection.phrase == "Alexa"


def test_process_ignores_empty_chunks_and_wraps_model_errors(tmp_path, monkeypatch):
    engine, _d, _c, models = make_engine(tmp_path, monkeypatch)
    engine.ensure_ready()
    model = models[0]

    assert engine.process(np.zeros(0, dtype=np.float32)) is None
    assert model.frames == []
    model.error = RuntimeError("onnx blew up")
    with pytest.raises(WakeWordError, match="Wake word detection failed"):
        engine.process(np.zeros(1280, dtype=np.int16))


def test_close_clears_loaded_model_and_reset_state(tmp_path, monkeypatch):
    engine, _d, _c, models = make_engine(tmp_path, monkeypatch)
    engine.ensure_ready()
    assert engine.is_ready is True
    engine.close()
    assert engine.is_ready is False
    with pytest.raises(WakeWordError):
        engine.process(np.zeros(1280, dtype=np.int16))
    # A closed engine can be loaded again on the next session.
    engine.ensure_ready()
    assert engine.is_ready is True
    assert len(models) == 2

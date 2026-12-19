"""Local wake-word detection (openWakeWord ONNX, PySide6-free).

A wake-word engine turns 16 kHz mono float32 microphone chunks into a single
``WakeDetection`` when the configured phrase is recognized. It is independent
of speech-to-text: audio fed to :meth:`WakeWordEngine.process` is only used
for local wake-word scoring and is never sent to STT or over the network.
The only network operation is an explicit one-time download of the small ONNX
model files (feature extractor + the selected phrase model) when they are not
already present under the user data directory.

The engine stays behind the small :class:`WakeWordEngine` interface so another
backend (for example Porcupine or a Vosk grammar) can replace it without
touching :mod:`app.core.assistant`.
"""

from __future__ import annotations

import logging
import threading
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol, runtime_checkable

import numpy as np

from .errors import WakeWordError
from .microphone import SAMPLE_RATE

logger = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_WAKE_PHRASE",
    "WAKE_PHRASES",
    "WakeDetection",
    "WakePhrase",
    "WakeWordEngine",
    "OpenWakeWordEngine",
    "get_wake_phrase",
    "wake_phrase_choices",
]


@dataclass(frozen=True)
class WakePhrase:
    """A built-in phrase supported by the local wake engine."""

    key: str
    label: str
    file: str


WAKE_PHRASES: tuple[WakePhrase, ...] = (
    WakePhrase("hey_jarvis", "Hey Jarvis", "hey_jarvis_v0.1.onnx"),
    WakePhrase("alexa", "Alexa", "alexa_v0.1.onnx"),
    WakePhrase("hey_mycroft", "Hey Mycroft", "hey_mycroft_v0.1.onnx"),
    WakePhrase("hey_rhasspy", "Hey Rhasspy", "hey_rhasspy_v0.1.onnx"),
)

DEFAULT_WAKE_PHRASE = "hey_jarvis"

_PHRASES_BY_KEY: dict[str, WakePhrase] = {phrase.key: phrase for phrase in WAKE_PHRASES}

# openWakeWord releases its ONNX/TFLite assets alongside the pip package; we
# only need the two shared feature models and one phrase model (~1 MB each).
_MODEL_BASE_URL = (
    "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/"
)
_MELSPEC_FILE = "melspectrogram.onnx"
_EMBEDDING_FILE = "embedding_model.onnx"

# openWakeWord consumes 80 ms (1280-sample) frames efficiently; microphone
# capture delivers 512-sample (32 ms) chunks, so we buffer up to 80 ms.
_FRAME_SAMPLES = 1280


def get_wake_phrase(
    key: str | None,
    custom_phrases: Sequence[WakePhrase] | None = None,
) -> WakePhrase:
    """Return the catalog entry for *key*, falling back to the default.

    ``custom_phrases`` (if provided) are checked after the built-in catalog,
    allowing user-defined wake phrases persisted in settings.
    """
    if key in _PHRASES_BY_KEY:
        return _PHRASES_BY_KEY[key]  # type: ignore[index]
    if custom_phrases:
        for phrase in custom_phrases:
            if phrase.key == key:
                return phrase
    return _PHRASES_BY_KEY[DEFAULT_WAKE_PHRASE]


def wake_phrase_choices(
    custom_phrases: Sequence[WakePhrase] | None = None,
) -> tuple[tuple[str, str], ...]:
    """Return ``(key, label)`` pairs for UI selectors (built-ins + custom)."""
    choices = [(phrase.key, phrase.label) for phrase in WAKE_PHRASES]
    if custom_phrases:
        built_in_keys = {phrase.key for phrase in WAKE_PHRASES}
        for phrase in custom_phrases:
            if phrase.key not in built_in_keys:
                choices.append((phrase.key, phrase.label))
    return tuple(choices)


def parse_custom_wake_phrases(raw: Any) -> tuple[WakePhrase, ...]:
    """Parse persisted custom wake phrase records into ``WakePhrase`` objects.

    Invalid/unknown-shape entries are ignored so a bad setting cannot break
    the engine or the UI.
    """
    if not isinstance(raw, list):
        return ()
    result: list[WakePhrase] = []
    seen: set[str] = {phrase.key for phrase in WAKE_PHRASES}
    for item in raw:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key", "")).strip()
        label = str(item.get("label", "")).strip()
        model_file = str(item.get("model_file", "")).strip()
        if not key or not label or key in seen:
            continue
        if not model_file:
            # Custom phrases without a local ONNX filename cannot be loaded by
            # openWakeWord's built-in downloader; keep the record but mark it as
            # requiring a user-provided model file.
            model_file = f"{key}.onnx"
        result.append(WakePhrase(key=key, label=label, file=model_file))
        seen.add(key)
    return tuple(result)


@dataclass(frozen=True)
class WakeDetection:
    """A recognized wake phrase (``phrase`` is the human-readable label)."""

    phrase: str
    score: float = 0.0


@runtime_checkable
class WakeWordEngine(Protocol):
    """Interface the orchestrator uses; any backend can implement it."""

    @property
    def phrase_key(self) -> str: ...

    @property
    def is_ready(self) -> bool: ...

    def set_phrase(self, phrase_key: str) -> None: ...

    def ensure_ready(self) -> None: ...

    def process(self, chunk: np.ndarray) -> WakeDetection | None: ...

    def reset(self) -> None: ...

    def close(self) -> None: ...


def _download_model_file(url: str, destination: Path) -> None:
    """Download one model file atomically; raises WakeWordError on failure."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_suffix(destination.suffix + ".part")
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            with open(temp, "wb") as handle:
                while True:
                    block = response.read(65536)
                    if not block:
                        break
                    handle.write(block)
        if not temp.is_file() or temp.stat().st_size < 1024:
            raise OSError("Downloaded wake word model file is incomplete.")
        temp.replace(destination)
    except Exception as exc:
        try:
            temp.unlink(missing_ok=True)
        except Exception:
            pass
        raise WakeWordError(
            "Could not download the wake word model. Check your internet "
            "connection once, or use Push to talk instead."
        ) from exc


class OpenWakeWordEngine:
    """openWakeWord ONNX backend behind the :class:`WakeWordEngine` interface.

    * Models are loaded once and reused across voice sessions.
    * Only the two shared feature models and the selected phrase model are
      downloaded, into ``models_dir`` (the user data directory).
    * Audio scoring is completely local; ``process`` never touches the network.
    """

    def __init__(
        self,
        models_dir: str | Path,
        phrase: str = DEFAULT_WAKE_PHRASE,
        *,
        threshold: float = 0.5,
        patience_frames: int = 2,
        cooldown_s: float = 1.5,
        downloader: Callable[[str, Path], None] | None = None,
        sample_rate: int = SAMPLE_RATE,
        custom_phrases: Sequence[WakePhrase] | None = None,
    ) -> None:
        if sample_rate != SAMPLE_RATE:
            raise ValueError("openWakeWord expects 16 kHz input audio.")
        self._models_dir = Path(models_dir)
        self._custom_phrases: tuple[WakePhrase, ...] = tuple(custom_phrases or ())
        self._phrase_key = get_wake_phrase(phrase, self._custom_phrases).key
        self._threshold = float(threshold)
        self._patience_frames = max(1, int(patience_frames))
        self._cooldown_s = max(0.0, float(cooldown_s))
        self._download = downloader or _download_model_file
        self._lock = threading.RLock()
        self._model = None
        self._model_name = ""
        self._loaded_phrase: str | None = None
        self._pending = np.zeros(0, dtype=np.int16)
        self._above = 0
        self._cooldown_until = 0.0
        self._last_score = 0.0
        self._reset_detection_state()

    # ---------------------------------------------------------------- state
    @property
    def phrase_key(self) -> str:
        return self._phrase_key

    @property
    def is_ready(self) -> bool:
        with self._lock:
            return self._model is not None and self._loaded_phrase == self._phrase_key

    @property
    def last_score(self) -> float:
        return self._last_score

    @property
    def models_dir(self) -> Path:
        return self._models_dir

    def _reset_detection_state(self) -> None:
        self._pending = np.zeros(0, dtype=np.int16)
        self._above = 0
        self._cooldown_until = 0.0
        self._last_score = 0.0

    # -------------------------------------------------------------- loading
    def _all_phrases(self) -> tuple[WakePhrase, ...]:
        # Built-ins take precedence; custom phrases extend the catalog.
        seen = {p.key for p in WAKE_PHRASES}
        merged = list(WAKE_PHRASES)
        for phrase in self._custom_phrases:
            if phrase.key not in seen:
                merged.append(phrase)
                seen.add(phrase.key)
        return tuple(merged)

    def _resolve_phrase(self, key: str | None) -> WakePhrase:
        if key in _PHRASES_BY_KEY:
            return _PHRASES_BY_KEY[key]  # type: ignore[index]
        for phrase in self._custom_phrases:
            if phrase.key == key:
                return phrase
        return _PHRASES_BY_KEY[DEFAULT_WAKE_PHRASE]

    def _ensure_file(self, filename: str) -> Path:
        path = self._models_dir / filename
        if path.is_file() and path.stat().st_size >= 1024:
            return path
        try:
            self._download(_MODEL_BASE_URL + filename, path)
        except WakeWordError:
            raise
        except Exception as exc:
            raise WakeWordError(
                "Could not download the wake word model. Check your internet "
                "connection once, or use Push to talk instead."
            ) from exc
        if not path.is_file() or path.stat().st_size < 1024:
            raise WakeWordError(
                "The wake word model could not be installed. Use Push to talk instead."
            )
        return path

    def set_custom_phrases(self, phrases: Sequence[WakePhrase] | None) -> None:
        """Replace the custom phrase catalog (keeps built-ins)."""
        with self._lock:
            self._custom_phrases = tuple(phrases or ())
            # If the active phrase was removed, fall back safely.
            resolved = self._resolve_phrase(self._phrase_key)
            if resolved.key != self._phrase_key:
                self._phrase_key = resolved.key
                self._model = None
                self._model_name = ""
                self._loaded_phrase = None
                self._reset_detection_state()

    def ensure_ready(self) -> None:
        """Download (once) and load the models for the selected phrase."""
        with self._lock:
            phrase = self._resolve_phrase(self._phrase_key)
            if self._model is not None and self._loaded_phrase == phrase.key:
                return
            self._model = None
            self._model_name = ""
            self._loaded_phrase = None
            self._reset_detection_state()

            melspec = self._ensure_file(_MELSPEC_FILE)
            embedding = self._ensure_file(_EMBEDDING_FILE)
            phrase_model = self._ensure_file(phrase.file)
            try:
                model = self._load_onnx_model(phrase_model, melspec, embedding)
            except Exception as exc:
                logger.warning("Failed to load wake word model: %s", exc)
                raise WakeWordError(
                    "Could not load the wake word model. Use Push to talk instead."
                ) from exc
            self._model = model
            self._model_name = Path(phrase.file).stem
            self._loaded_phrase = phrase.key
            self._reset_detection_state()
            try:
                model.reset()
            except Exception:
                pass

    @staticmethod
    def _load_onnx_model(phrase_model: Path, melspec: Path, embedding: Path):
        """Load openWakeWord's ONNX ``Model`` (single seam for local tests)."""
        from openwakeword.model import Model

        return Model(
            wakeword_models=[str(phrase_model)],
            inference_framework="onnx",
            melspec_model_path=str(melspec),
            embedding_model_path=str(embedding),
        )

    def set_phrase(self, phrase_key: str) -> None:
        phrase = self._resolve_phrase(phrase_key)
        with self._lock:
            if phrase.key == self._phrase_key:
                return
            self._phrase_key = phrase.key
            # Drop the previously loaded phrase model; the next
            # ``ensure_ready`` call loads the newly selected one.
            self._model = None
            self._model_name = ""
            self._loaded_phrase = None
            self._reset_detection_state()

    # ------------------------------------------------------------ detection
    @staticmethod
    def _to_int16(chunk: np.ndarray) -> np.ndarray:
        """Convert microphone audio to the 16-bit PCM openWakeWord expects.

        Microphone chunks are float32 in [-1, 1]. openWakeWord's mel-spectrogram
        preprocessor casts buffered samples to int16, so unscaled floats would
        collapse to near-silence; scale them into the int16 range explicitly.
        """
        array = np.asarray(chunk)
        if array.dtype == np.int16:
            return array.reshape(-1).copy()
        if np.issubdtype(array.dtype, np.integer):
            return np.clip(array, -32768, 32767).astype(np.int16).reshape(-1)
        scaled = np.asarray(array, dtype=np.float32).reshape(-1) * 32767.0
        return np.clip(scaled, -32768.0, 32767.0).astype(np.int16)

    def process(self, chunk: np.ndarray) -> WakeDetection | None:
        """Feed one microphone chunk; returns a detection when triggered."""
        with self._lock:
            if self._model is None or self._loaded_phrase != self._phrase_key:
                raise WakeWordError("The wake word engine is not ready.")
            audio = self._to_int16(chunk)
            if audio.size == 0:
                return None
            if self._pending.size:
                audio = np.concatenate((self._pending, audio))
            detection: WakeDetection | None = None
            offset = 0
            while audio.size - offset >= _FRAME_SAMPLES:
                frame = audio[offset : offset + _FRAME_SAMPLES]
                offset += _FRAME_SAMPLES
                found = self._process_frame(frame)
                if found is not None:
                    detection = found
            self._pending = np.array(audio[offset:], dtype=np.int16, copy=True)
            return detection

    def _process_frame(self, frame: np.ndarray) -> WakeDetection | None:
        try:
            scores = self._model.predict(frame)
        except Exception as exc:
            logger.warning("Wake word inference failed: %s", exc)
            raise WakeWordError(
                "Wake word detection failed. Use Push to talk instead."
            ) from exc
        score = 0.0
        if isinstance(scores, dict) and scores:
            try:
                score = float(max(float(value) for value in scores.values()))
            except Exception:
                score = 0.0
        self._last_score = score
        now = time.monotonic()
        if score >= self._threshold:
            self._above += 1
        else:
            self._above = 0
        if self._above < self._patience_frames:
            return None
        self._above = 0
        if now < self._cooldown_until:
            return None
        self._cooldown_until = now + self._cooldown_s
        phrase = self._resolve_phrase(self._phrase_key)
        return WakeDetection(phrase=phrase.label, score=score)

    def reset(self) -> None:
        """Clear streaming audio/model state (e.g. after a turn or barge-in)."""
        with self._lock:
            self._reset_detection_state()
            if self._model is not None:
                try:
                    self._model.reset()
                except Exception:
                    pass

    def close(self) -> None:
        with self._lock:
            self._model = None
            self._model_name = ""
            self._loaded_phrase = None
            self._reset_detection_state()

"""Voice activity detection: Silero wrapper + pure-Python utterance detector.

Constants are preserved from the prototype (decision D-010): threshold 0.5,
0.7 s silence timeout, 0.4 s minimum speech, 8-chunk pre-roll, 512-frame chunks.
``SpeechDetector`` has no torch dependency and is fully unit-testable;
``SileroVadModel`` loads the Silero model once and reuses it.
"""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass
from enum import Enum

import numpy as np

from .microphone import CHUNK_DURATION_S, CHUNK_SIZE, SAMPLE_RATE


@dataclass(frozen=True)
class VadConfig:
    threshold: float = 0.5
    silence_timeout_s: float = 0.7
    min_speech_s: float = 0.4
    pre_roll_chunks: int = 8
    sample_rate: int = SAMPLE_RATE
    chunk_size: int = CHUNK_SIZE

    @property
    def chunk_duration_s(self) -> float:
        return self.chunk_size / self.sample_rate

    @property
    def required_silence_chunks(self) -> int:
        # Matches the prototype: int(0.7 / 0.032) == 21 chunks (~0.67 s).
        return max(1, int(self.silence_timeout_s / self.chunk_duration_s))


class DetectionSignal(str, Enum):
    SPEECH_STARTED = "speech_started"
    SPEECH_ENDED = "speech_ended"
    SPEECH_TOO_SHORT = "speech_too_short"


class SpeechDetector:
    """Turns per-chunk speech probabilities into utterance boundaries.

    Feed every chunk with its Silero probability via :meth:`feed` and react to
    the returned signal. The detector buffers the pre-roll (so the start of
    speech is preserved) and the full utterance audio.
    """

    def __init__(self, config: VadConfig | None = None) -> None:
        self.config = config or VadConfig()
        self._pre_roll: deque[np.ndarray] = deque(maxlen=max(1, self.config.pre_roll_chunks))
        self._recorded: list[np.ndarray] = []
        self._speaking = False
        self._silence_chunks = 0
        self._speech_chunks = 0
        self._last_utterance: np.ndarray | None = None
        self._last_duration_s = 0.0

    # ------------------------------------------------------------------ state
    def reset(self) -> None:
        self._pre_roll.clear()
        self._recorded = []
        self._speaking = False
        self._silence_chunks = 0
        self._speech_chunks = 0
        self._last_utterance = None
        self._last_duration_s = 0.0

    @property
    def is_speech_active(self) -> bool:
        return self._speaking

    @property
    def speech_duration_s(self) -> float:
        """Duration of the detected-speech chunks in the current utterance."""
        return self._speech_chunks * self.config.chunk_duration_s

    @property
    def has_utterance(self) -> bool:
        return self._last_utterance is not None

    def take_utterance(self) -> tuple[np.ndarray, float]:
        """Return the finished utterance audio (float32) and speech duration."""
        if self._last_utterance is None:
            return np.zeros(0, dtype=np.float32), 0.0
        audio = self._last_utterance
        duration = self._last_duration_s
        self._last_utterance = None
        self._last_duration_s = 0.0
        return audio, duration

    # ------------------------------------------------------------------- feed
    def feed(self, probability: float, chunk: np.ndarray) -> DetectionSignal | None:
        audio = np.asarray(chunk, dtype=np.float32).reshape(-1)
        detected = float(probability) >= self.config.threshold

        if not self._speaking:
            if detected:
                self._speaking = True
                self._recorded = list(self._pre_roll)
                self._recorded.append(audio)
                self._pre_roll.clear()
                self._speech_chunks = 1
                self._silence_chunks = 0
                return DetectionSignal.SPEECH_STARTED
            self._pre_roll.append(audio)
            return None

        self._recorded.append(audio)
        if detected:
            self._silence_chunks = 0
            self._speech_chunks += 1
        else:
            self._silence_chunks += 1

        if self._silence_chunks >= self.config.required_silence_chunks:
            return self._finish_utterance()
        return None

    def _finish_utterance(self) -> DetectionSignal:
        duration = self.speech_duration_s
        self._speaking = False
        self._silence_chunks = 0
        if duration < self.config.min_speech_s:
            self._recorded = []
            self._pre_roll.clear()
            self._speech_chunks = 0
            return DetectionSignal.SPEECH_TOO_SHORT

        if self._recorded:
            self._last_utterance = np.concatenate(self._recorded).astype(np.float32, copy=False)
        else:
            self._last_utterance = np.zeros(0, dtype=np.float32)
        self._last_duration_s = duration
        self._recorded = []
        self._pre_roll.clear()
        self._speech_chunks = 0
        return DetectionSignal.SPEECH_ENDED


class SileroVadModel:
    """Lazily loaded Silero VAD model (loaded once, reused across turns)."""

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        self._sample_rate = sample_rate
        self._model = None
        self._lock = threading.Lock()

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def ensure_loaded(self) -> None:
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            from silero_vad import load_silero_vad

            model = load_silero_vad()
            if hasattr(model, "eval"):
                model.eval()
            self._model = model

    def probability(self, chunk: np.ndarray) -> float:
        self.ensure_loaded()
        import torch

        audio = np.ascontiguousarray(chunk, dtype=np.float32).reshape(-1)
        with self._lock:
            with torch.no_grad():
                value = self._model(torch.from_numpy(audio), self._sample_rate)
        return float(value.item() if hasattr(value, "item") else value)

    def reset(self) -> None:
        model = self._model
        if model is None:
            return
        try:
            model.reset_states()
        except Exception:
            pass

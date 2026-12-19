"""Faster-Whisper speech-to-text wrapper (singleton model, CPU int8).

Ported from the prototype: model ``base``, CPU, ``compute_type="int8"``,
``beam_size=1``, no VAD filter, no conditioning on previous text, language
auto-detected. The model is loaded once and reused for every request.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import numpy as np

from .errors import SpeechToTextError
from .microphone import SAMPLE_RATE


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str = ""
    language_probability: float = 0.0
    audio_duration_s: float = 0.0
    elapsed_s: float = 0.0


class SpeechToText:
    def __init__(
        self,
        model_size: str = "base",
        device: str = "cpu",
        compute_type: str = "int8",
        sample_rate: int = SAMPLE_RATE,
        beam_size: int = 1,
    ) -> None:
        self.model_size = model_size
        self._device = device
        self._compute_type = compute_type
        self._sample_rate = sample_rate
        self._beam_size = beam_size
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
            try:
                from faster_whisper import WhisperModel

                self._model = WhisperModel(
                    self.model_size,
                    device=self._device,
                    compute_type=self._compute_type,
                )
            except Exception as exc:
                raise SpeechToTextError(
                    "Speech recognition model could not be loaded. Check that the "
                    "Faster-Whisper model is available, then try again."
                ) from exc

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> TranscriptionResult:
        samples = np.ascontiguousarray(audio, dtype=np.float32).reshape(-1)
        if samples.size == 0:
            return TranscriptionResult(text="", language="", audio_duration_s=0.0, elapsed_s=0.0)

        self.ensure_loaded()
        started = time.perf_counter()
        try:
            transcribe_kwargs = {
                "beam_size": self._beam_size,
                "best_of": 1,
                "vad_filter": False,
                "condition_on_previous_text": False,
            }
            if language and language != "auto":
                transcribe_kwargs["language"] = language
            segments, info = self._model.transcribe(samples, **transcribe_kwargs)
            text = " ".join(segment.text.strip() for segment in segments).strip()
        except Exception as exc:
            raise SpeechToTextError("Speech recognition failed. Please try again.") from exc

        return TranscriptionResult(
            text=text,
            language=str(getattr(info, "language", "") or ""),
            language_probability=float(getattr(info, "language_probability", 0.0) or 0.0),
            audio_duration_s=samples.size / float(self._sample_rate),
            elapsed_s=time.perf_counter() - started,
        )

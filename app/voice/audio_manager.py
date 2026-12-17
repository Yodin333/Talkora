"""AudioManager — the single owner of audio input and output.

No other module opens audio devices: the orchestrator asks this class for
microphone chunks and playback. Playback can be stopped immediately from any
thread (used for stop-speaking and barge-in); input is flushed on demand.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Protocol

import numpy as np

from .errors import AudioError, PlaybackError
from .microphone import (
    CHUNK_SIZE,
    SAMPLE_RATE,
    AudioDevice,
    MicrophoneStream,
    list_input_devices,
    list_output_devices,
)

__all__ = [
    "AudioManager",
    "AudioDevice",
    "PlaybackBackend",
    "SoundDevicePlayback",
    "list_input_devices",
    "list_output_devices",
]


class PlaybackBackend(Protocol):
    """Speaker output used by :class:`AudioManager` (injectable for tests)."""

    def play(self, audio: np.ndarray, sample_rate: int) -> None: ...

    def is_playing(self) -> bool: ...

    def stop(self) -> None: ...

    def close(self) -> None: ...


class SoundDevicePlayback:
    """Non-blocking playback through sounddevice (same approach as prototype)."""

    def __init__(self, device: int | None = None) -> None:
        self._device = device

    def set_device(self, device: int | None) -> None:
        self.stop()
        self._device = device

    def play(self, audio: np.ndarray, sample_rate: int) -> None:
        import sounddevice as sd

        data = np.asarray(audio, dtype=np.float32)
        if data.size == 0:
            raise PlaybackError("There is no audio to play.")
        try:
            if self._device is None:
                sd.play(data, int(sample_rate), blocking=False)
            else:
                sd.play(data, int(sample_rate), device=self._device, blocking=False)
        except Exception as exc:
            raise PlaybackError(
                "Could not play audio through the speaker. Check the output device."
            ) from exc

    def is_playing(self) -> bool:
        try:
            import sounddevice as sd

            stream = sd.get_stream()
        except Exception:
            return False
        if stream is None:
            return False
        try:
            return bool(stream.active)
        except Exception:
            return False

    def stop(self) -> None:
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass

    def close(self) -> None:
        self.stop()


class AudioManager:
    def __init__(
        self,
        input_device: int | None = None,
        output_device: int | None = None,
        *,
        sample_rate: int = SAMPLE_RATE,
        chunk_size: int = CHUNK_SIZE,
        max_queue_chunks: int = 64,
        microphone_factory: Callable[[], MicrophoneStream] | None = None,
        playback: PlaybackBackend | None = None,
    ) -> None:
        self._input_device = input_device
        self._output_device = output_device
        self._sample_rate = sample_rate
        self._chunk_size = chunk_size
        self._max_queue_chunks = max_queue_chunks
        self._microphone_factory = microphone_factory
        self._playback: PlaybackBackend = playback or SoundDevicePlayback(output_device)
        self._mic: MicrophoneStream | None = None
        self._mic_lock = threading.RLock()
        self._playback_lock = threading.RLock()

    # ----------------------------------------------------------------- input
    def _make_mic(self) -> MicrophoneStream:
        if self._microphone_factory is not None:
            return self._microphone_factory()
        return MicrophoneStream(
            device=self._input_device,
            sample_rate=self._sample_rate,
            chunk_size=self._chunk_size,
            max_queue_chunks=self._max_queue_chunks,
        )

    def open_input(self) -> None:
        with self._mic_lock:
            if self._mic is None:
                mic = self._make_mic()
                try:
                    mic.start()
                except Exception:
                    try:
                        mic.stop()
                    except Exception:
                        pass
                    raise
                self._mic = mic

    def close_input(self) -> None:
        with self._mic_lock:
            mic = self._mic
            self._mic = None
        if mic is not None:
            try:
                mic.stop()
            except Exception:
                pass

    def input_active(self) -> bool:
        mic = self._mic
        return bool(mic is not None and mic.is_active())

    def read_chunk(self, timeout: float = 0.1) -> np.ndarray | None:
        mic = self._mic
        if mic is None:
            return None
        return mic.read(timeout)

    def flush_input(self) -> None:
        mic = self._mic
        if mic is not None:
            mic.flush()

    # ---------------------------------------------------------------- output
    def play_file(self, path: str | Path) -> None:
        try:
            import soundfile as sf

            data, sample_rate = sf.read(str(path), dtype="float32")
        except Exception as exc:
            raise PlaybackError("Could not read the generated speech audio.") from exc
        if data.size == 0:
            raise PlaybackError("The generated speech audio is empty.")
        self.play_audio(data, int(sample_rate))

    def play_audio(self, audio: np.ndarray, sample_rate: int) -> None:
        with self._playback_lock:
            self._playback.play(audio, sample_rate)

    def stop_playback(self) -> None:
        with self._playback_lock:
            try:
                self._playback.stop()
            except Exception:
                pass

    def is_playing(self) -> bool:
        with self._playback_lock:
            try:
                return bool(self._playback.is_playing())
            except Exception:
                return False

    # --------------------------------------------------------------- devices
    def input_device(self) -> int | None:
        return self._input_device

    def output_device(self) -> int | None:
        return self._output_device

    def set_input_device(self, device: int | None) -> None:
        """Change the microphone; an open input stream is reopened next time."""
        with self._mic_lock:
            if device == self._input_device:
                return
            self._input_device = device
            was_open = self._mic is not None
            self.close_input()
            if was_open:
                self.open_input()

    def set_output_device(self, device: int | None) -> None:
        with self._playback_lock:
            self._output_device = device
            setter = getattr(self._playback, "set_device", None)
            if callable(setter):
                setter(device)
            else:
                try:
                    self._playback.stop()
                except Exception:
                    pass

    # --------------------------------------------------------------- cleanup
    def close(self) -> None:
        self.close_input()
        self.stop_playback()
        try:
            self._playback.close()
        except Exception:
            pass

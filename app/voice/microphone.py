"""Microphone capture: 16 kHz mono float32, 512-frame blocks, bounded queue.

Ported from the prototype's ``sd.InputStream`` + queue logic. The queue is
bounded; when the consumer falls behind, the oldest chunk is dropped so the
audio callback never blocks.
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass

import numpy as np

from .errors import MicrophoneError

SAMPLE_RATE = 16000
CHUNK_SIZE = 512  # 32 ms at 16 kHz
CHUNK_DURATION_S = CHUNK_SIZE / SAMPLE_RATE


@dataclass(frozen=True)
class AudioDevice:
    index: int
    name: str
    max_input_channels: int
    max_output_channels: int
    default_samplerate: float
    is_default: bool


def _enumerate_devices(want_input: bool) -> list[AudioDevice]:
    """Return input or output devices; never raises (returns [] on failure)."""
    try:
        import sounddevice as sd

        devices = list(sd.query_devices())
        default_pair = sd.default.device
        default_index = default_pair[0] if want_input else default_pair[1]
    except Exception:
        return []
    result: list[AudioDevice] = []
    for index, info in enumerate(devices):
        channels = int(info.get("max_input_channels" if want_input else "max_output_channels", 0))
        if channels <= 0:
            continue
        result.append(
            AudioDevice(
                index=index,
                name=str(info.get("name", f"Device {index}")),
                max_input_channels=int(info.get("max_input_channels", 0)),
                max_output_channels=int(info.get("max_output_channels", 0)),
                default_samplerate=float(info.get("default_samplerate", 0.0) or 0.0),
                is_default=index == default_index,
            )
        )
    return result


def list_input_devices() -> list[AudioDevice]:
    return _enumerate_devices(want_input=True)


def list_output_devices() -> list[AudioDevice]:
    return _enumerate_devices(want_input=False)


class MicrophoneStream:
    """Bounded-queue wrapper around a sounddevice input stream."""

    def __init__(
        self,
        device: int | None = None,
        sample_rate: int = SAMPLE_RATE,
        chunk_size: int = CHUNK_SIZE,
        max_queue_chunks: int = 64,
    ) -> None:
        self._device = device
        self._sample_rate = sample_rate
        self._chunk_size = chunk_size
        self._queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=max(1, max_queue_chunks))
        self._stream = None
        self._lock = threading.Lock()
        self._dropped_chunks = 0
        self._last_status = ""

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        with self._lock:
            if self._stream is not None:
                return
            import sounddevice as sd

            stream = None
            try:
                stream = sd.InputStream(
                    samplerate=self._sample_rate,
                    channels=1,
                    dtype="float32",
                    blocksize=self._chunk_size,
                    device=self._device,
                    callback=self._callback,
                )
                stream.start()
            except Exception as exc:
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
                raise MicrophoneError(
                    "Could not open the microphone. Check that one is connected "
                    "and not in use by another app."
                ) from exc
            self._stream = stream

    def stop(self) -> None:
        with self._lock:
            stream = self._stream
            self._stream = None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

    def flush(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    # ------------------------------------------------------------------ state
    def is_active(self) -> bool:
        stream = self._stream
        if stream is None:
            return False
        try:
            return bool(stream.active)
        except Exception:
            return False

    @property
    def dropped_chunks(self) -> int:
        return self._dropped_chunks

    @property
    def last_status(self) -> str:
        return self._last_status

    def read(self, timeout: float = 0.1) -> np.ndarray | None:
        """Return the next 1-D float32 chunk, or None on timeout."""
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return None

    # --------------------------------------------------------------- callback
    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ARG002
        if status:
            self._last_status = str(status)
        chunk = np.array(indata[:, 0], dtype=np.float32, copy=True)
        try:
            self._queue.put_nowait(chunk)
            return
        except queue.Full:
            self._dropped_chunks += 1
        # Drop the oldest chunk to make room for the newest one.
        try:
            self._queue.get_nowait()
        except queue.Empty:
            pass
        try:
            self._queue.put_nowait(chunk)
        except queue.Full:
            self._dropped_chunks += 1

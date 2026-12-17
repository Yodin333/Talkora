"""Manager for the persistent Kokoro TTS worker subprocess.

The manager starts the worker lazily, sends JSON-line requests with unique
ids, waits for matching replies on a reader thread, supports cooperative
cancellation (late replies for cancelled ids are discarded and their WAV files
deleted) and restarts the worker if it crashes. PySide6-free.
"""

from __future__ import annotations

import itertools
import json
import logging
import os
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from .errors import TTSCancelled, TTSError

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class TTSResult:
    request_id: str
    path: Path
    sample_rate: int
    duration_s: float
    elapsed_s: float


@dataclass
class _Pending:
    request_id: str
    out_path: Path
    event: threading.Event = field(default_factory=threading.Event)
    result: TTSResult | None = None
    error: str | None = None
    cancelled: bool = False


class TTSManager:
    def __init__(
        self,
        cache_dir: str | Path,
        *,
        command: list[str] | None = None,
        cwd: str | Path | None = None,
    ) -> None:
        self._cache_dir = Path(cache_dir)
        self._command = list(command) if command else [sys.executable, "-m", "app.voice.tts_worker"]
        self._cwd = Path(cwd) if cwd else PROJECT_ROOT

        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._threads: list[threading.Thread] = []
        self._pending: dict[str, _Pending] = {}
        self._discard_ids: set[str] = set()
        self._ready_event = threading.Event()
        self._fatal_error: str | None = None
        self._sample_rate: int = 24000
        self._stderr_tail: deque[str] = deque(maxlen=30)
        self._counter = itertools.count(1)

    # ----------------------------------------------------------------- status
    def is_alive(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def is_ready(self) -> bool:
        with self._lock:
            return self.is_alive() and self._ready_event.is_set() and self._fatal_error is None

    def fatal_error(self) -> str | None:
        with self._lock:
            return self._fatal_error

    def stderr_tail(self) -> str:
        with self._lock:
            return "\n".join(self._stderr_tail)

    # -------------------------------------------------------------- lifecycle
    def _worker_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        return env

    def start(self) -> None:
        """Start the worker if it is not running. Returns immediately."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return
            self._proc = None
            self._threads = []
            self._fatal_error = None
            self._ready_event = threading.Event()
            self._discard_ids.clear()
            for pending in self._pending.values():
                pending.error = "Kokoro worker was restarted."
                pending.event.set()
            self._pending.clear()
            self._cache_dir.mkdir(parents=True, exist_ok=True)

            kwargs: dict = {}
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                proc = subprocess.Popen(
                    self._command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    cwd=str(self._cwd),
                    env=self._worker_env(),
                    **kwargs,
                )
            except Exception as exc:
                self._fatal_error = f"Kokoro worker could not be started: {exc}"
                self._ready_event.set()
                raise TTSError(self._fatal_error) from exc
            self._proc = proc

            stdout_thread = threading.Thread(
                target=self._read_stdout, args=(proc,), name="tts-stdout", daemon=True
            )
            stderr_thread = threading.Thread(
                target=self._read_stderr, args=(proc,), name="tts-stderr", daemon=True
            )
            self._threads = [stdout_thread, stderr_thread]
            stdout_thread.start()
            stderr_thread.start()

    def shutdown(self, timeout: float = 5.0) -> None:
        """Stop the worker subprocess and fail any pending requests."""
        with self._lock:
            proc = self._proc
            self._proc = None
            for pending in self._pending.values():
                pending.error = "Speech generation was stopped."
                pending.event.set()
            self._pending.clear()
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    # --------------------------------------------------------------- requests
    def _next_id(self) -> str:
        return f"{next(self._counter)}-{uuid.uuid4().hex[:8]}"

    def synthesize(
        self,
        text: str,
        *,
        voice: str = "jf_alpha",
        speed: float = 1.0,
        lang: str = "j",
        cancel_event: threading.Event | None = None,
        timeout: float = 180.0,
    ) -> TTSResult:
        """Generate speech for ``text`` and return the WAV path + metadata.

        Raises :class:`TTSCancelled` when ``cancel_event`` is set (or
        :meth:`cancel` is called) before the worker answers, and
        :class:`TTSError` on worker failures.
        """
        cleaned = " ".join(text.split()) if "\n" not in text else text.strip()
        if not cleaned:
            raise TTSError("There is no text to speak.")

        self.start()
        request_id = self._next_id()
        out_path = self._cache_dir / f"tts_{request_id}.wav"
        pending = _Pending(request_id=request_id, out_path=out_path)
        payload = {
            "id": request_id,
            "text": cleaned,
            "voice": voice,
            "speed": float(speed),
            "lang": lang,
            "out": str(out_path),
        }
        data = (json.dumps(payload, ensure_ascii=True) + "\n").encode("ascii")

        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None or proc.stdin is None:
                raise TTSError("Kokoro worker is not running.")
            self._pending[request_id] = pending
            try:
                proc.stdin.write(data)
                proc.stdin.flush()
            except Exception as exc:
                self._pending.pop(request_id, None)
                raise TTSError("Kokoro worker is not running.") from exc

        started = time.monotonic()
        deadline = started + max(1.0, timeout)
        while not pending.event.wait(0.05):
            if cancel_event is not None and cancel_event.is_set():
                self._abandon(pending)
                raise TTSCancelled("Speech was cancelled.")
            if time.monotonic() > deadline:
                self._abandon(pending)
                raise TTSError("Kokoro is taking too long to generate speech.")

        with self._lock:
            self._pending.pop(request_id, None)

        if pending.cancelled:
            self._unlink(out_path)
            raise TTSCancelled("Speech was cancelled.")
        if cancel_event is not None and cancel_event.is_set():
            # The reply arrived just as cancellation was requested: drop it.
            if pending.result is not None:
                self._unlink(pending.result.path)
            raise TTSCancelled("Speech was cancelled.")
        if pending.error is not None:
            raise TTSError(f"Speech generation failed: {pending.error}")
        if pending.result is None:
            raise TTSError("Kokoro worker stopped unexpectedly.")
        return TTSResult(
            request_id=pending.result.request_id,
            path=pending.result.path,
            sample_rate=pending.result.sample_rate,
            duration_s=pending.result.duration_s,
            elapsed_s=time.monotonic() - started,
        )

    def cancel(self, request_id: str) -> None:
        """Cancel a pending request; its late reply/file will be discarded."""
        with self._lock:
            pending = self._pending.pop(request_id, None)
            if pending is None:
                return
            pending.cancelled = True
            pending.event.set()
            self._discard_ids.add(request_id)
        self._unlink(pending.out_path)

    def _abandon(self, pending: _Pending) -> None:
        with self._lock:
            self._pending.pop(pending.request_id, None)
            pending.cancelled = True
            self._discard_ids.add(pending.request_id)
        self._unlink(pending.out_path)

    @staticmethod
    def _unlink(path: Path) -> None:
        try:
            Path(path).unlink(missing_ok=True)
        except Exception:
            pass

    # ------------------------------------------------------------ worker I/O
    def _read_stdout(self, proc: subprocess.Popen) -> None:
        stream = proc.stdout
        try:
            if stream is not None:
                for raw in iter(stream.readline, b""):
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except Exception:
                        logger.debug("TTS worker wrote non-protocol output: %s", line[:200])
                        continue
                    if isinstance(event, dict):
                        self._handle_event(event)
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("TTS stdout reader ended: %s", exc)
        finally:
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass
            self._on_worker_exit(proc)

    def _handle_event(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "ready":
            with self._lock:
                self._sample_rate = int(event.get("sample_rate") or 24000)
                self._ready_event.set()
            return
        if kind == "fatal":
            message = str(event.get("message") or "Kokoro failed to load.")
            with self._lock:
                self._fatal_error = message
                self._ready_event.set()
                self._fail_all_pending(message)
            return

        request_id = event.get("id")
        if not isinstance(request_id, str):
            return
        if kind == "done":
            with self._lock:
                pending = self._pending.pop(request_id, None)
                if pending is not None:
                    pending.result = TTSResult(
                        request_id=request_id,
                        path=Path(str(event.get("out") or pending.out_path)),
                        sample_rate=int(event.get("sample_rate") or self._sample_rate),
                        duration_s=float(event.get("duration_s") or 0.0),
                        elapsed_s=0.0,
                    )
                    pending.event.set()
                elif request_id in self._discard_ids:
                    self._discard_ids.discard(request_id)
                    out = event.get("out")
                    if out:
                        self._unlink(Path(str(out)))
        elif kind == "error":
            message = str(event.get("message") or "Unknown Kokoro error")
            with self._lock:
                pending = self._pending.pop(request_id, None)
                if pending is not None:
                    pending.error = message
                    pending.event.set()
                else:
                    self._discard_ids.discard(request_id)

    def _fail_all_pending(self, message: str) -> None:
        """Caller must hold the lock."""
        for pending in self._pending.values():
            if pending.error is None:
                pending.error = message
            pending.event.set()
        self._pending.clear()

    def _on_worker_exit(self, proc: subprocess.Popen) -> None:
        with self._lock:
            if proc is not self._proc:
                return
            code = proc.poll()
            self._proc = None
            if self._fatal_error is None:
                self._fatal_error = f"Kokoro worker stopped unexpectedly (exit code {code})."
            self._ready_event.set()
            self._fail_all_pending(self._fatal_error)

    def _read_stderr(self, proc: subprocess.Popen) -> None:
        stream = proc.stderr
        try:
            if stream is not None:
                for raw in iter(stream.readline, b""):
                    line = raw.decode("utf-8", errors="replace").rstrip()
                    if not line:
                        continue
                    with self._lock:
                        self._stderr_tail.append(line)
                    logger.debug("tts-worker: %s", line)
        except Exception:
            pass
        finally:
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass


__all__ = ["TTSManager", "TTSResult", "TTSError", "TTSCancelled"]
